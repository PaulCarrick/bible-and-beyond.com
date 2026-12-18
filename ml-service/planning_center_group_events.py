"""Import from Planning Center on My appointments (2026-12-05, the owner's request: "In My Appointments we want an
import button as well. It will import all event for a given user from all their groups. Again ignoring any that are
already there.").

A member whose account is connected to a person in Planning Center (users.planning_center_person_id) presses Import
from Planning Center: the coming, not canceled events of every Planning Center group they are in
(planning_center.person_groups, people/{id}/groups, then planning_center.group_events, by start time) are copied into planning_center_group_events, one
row per event. An event already there, by Planning Center's event id, is skipped. Nothing is ever changed in Planning
Center (the client is read only), and the member's own appointments are never touched.

The events are listed on My appointments under From Planning Center, kept apart from appointments: no invitations,
answers or reminders from this site (Planning Center Groups sends its own). Times are shown in the church's time
zone (the organization's, as Planning Center gives it). Group and event names are the church's; only the member's
link to them is personal, so the table is left out of the public data like the other members' tables."""

import re
from datetime import datetime, timedelta, timezone
from html import unescape
from zoneinfo import ZoneInfo

import appointments
import planning_center
from planning_center import PlanningCenterProblem
from search import connect

NAME_LIMIT = 200
DESCRIPTION_LIMIT = 2000


class ImportProblem(Exception):
  """The import could not run; the text is fit to show the member. status_code: the HTTP status to answer with."""

  def __init__(self, message: str, status_code: int = 400):
    super().__init__(message)
    self.status_code = status_code


def is_available() -> bool:
  return planning_center.is_configured()


def _moment(text: str) -> datetime | None:
  try:
    moment = datetime.fromisoformat((text or "").replace("Z", "+00:00"))
  except ValueError:
    return None
  return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _plain(html_text: str) -> str:
  """Groups writes descriptions as HTML; keep the words only."""
  text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", html_text or "", flags=re.IGNORECASE)
  text = unescape(re.sub(r"<[^>]+>", "", text))
  return "\n".join(line.strip() for line in text.splitlines() if line.strip())[:DESCRIPTION_LIMIT]


def _church_zone() -> str:
  """The church's time zone in Planning Center (UTC when it does not say or is not a known zone)."""
  try:
    zone = str(planning_center.organization().get("time_zone") or "")
    ZoneInfo(zone)
    return zone
  except Exception:  # Planning Center not answering, or a zone name Python does not know
    return "UTC"


def import_events(
  user_id: int, now: datetime | None = None, groups: list[dict] | None = None,
  events_by_group: dict[str, list[dict]] | None = None,
) -> dict:
  """Copies the coming events of the member's Planning Center groups into My appointments. Answers {"added",
  "skipped", "canceled", "removed", "groups"}: new events, events already there, canceled ones left out, coming
  events imported before that Planning Center no longer lists (deleted or canceled there, or the member left the
  group; the owner's request, 2026-12-05), and how many groups. Past events are kept. Nothing is removed unless
  Planning Center answered.

  groups and events_by_group: the member's groups ({id, name}) and each group's coming events, when the caller has
  read them already (the Planning Center sync reads every group once, planning_center_sync.activity); left out,
  they are asked of Planning Center."""
  now = now or datetime.now(timezone.utc)
  if not is_available():
    raise ImportProblem("This site is not connected to Planning Center yet. Ask an administrator to set it up.", 503)
  with connect() as connection:
    row = connection.execute("SELECT planning_center_person_id FROM users WHERE id = %s", (user_id,)).fetchone()
  person_id = row[0] if row else None
  if not person_id:
    raise ImportProblem("Your account is not connected to Planning Center. Connect it on My account first.")
  try:
    if groups is None:
      groups = planning_center.person_groups(person_id)
    since = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    events = [
      (group, event) for group in groups
      for event in (
        events_by_group[str(group["id"])] if events_by_group is not None and str(group["id"]) in events_by_group
        else planning_center.group_events(group["id"], since)
      )
    ]
  except PlanningCenterProblem as problem:
    raise ImportProblem(f"Your groups' events could not be read from Planning Center. {problem}", 502) from problem
  zone = _church_zone() if events else "UTC"
  added = skipped = canceled = 0
  kept: list[str] = []
  with connect() as connection:
    for group, event in events:
      starts_at = _moment(event["starts_at"])
      if not starts_at or starts_at < now:
        continue
      if event["canceled"]:
        canceled += 1
        continue
      kept.append(str(event["id"]))
      inserted = connection.execute(
        """INSERT INTO planning_center_group_events
          (user_id, event_id, group_id, group_name, name, starts_at, ends_at, timezone, location_name, description_text)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, event_id) DO NOTHING RETURNING id""",
        (
          user_id, str(event["id"]), str(group["id"]), group["name"][:NAME_LIMIT], event["name"][:NAME_LIMIT],
          starts_at, _moment(event["ends_at"]), zone, event["location"][:NAME_LIMIT], _plain(event["description"]),
        ),
      ).fetchone()
      if inserted:
        added += 1
      else:
        skipped += 1
    removed = len(connection.execute(
      """DELETE FROM planning_center_group_events
      WHERE user_id = %s AND starts_at >= %s AND NOT (event_id = ANY(%s)) RETURNING id""",
      (user_id, now, kept),
    ).fetchall())
  return {"added": added, "skipped": skipped, "canceled": canceled, "removed": removed, "groups": len(groups)}


def member_events(user_id: int, now: datetime | None = None) -> list[dict]:
  """The member's imported events still to come, soonest first: id, name, group, when (in the church's time zone),
  starts_at, timezone, location and description."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, name, group_name, starts_at, ends_at, timezone, location_name, description_text
      FROM planning_center_group_events
      WHERE user_id = %s AND COALESCE(ends_at, starts_at + interval '1 hour') >= %s ORDER BY starts_at, id""",
      (user_id, now),
    ).fetchall()
  events = []
  for row in rows:
    minutes = int((row[4] - row[3]) / timedelta(minutes=1)) if row[4] and row[4] > row[3] else 0
    events.append({
      "id": row[0], "name": row[1] or row[2] or "Group event", "group_name": row[2],
      "starts_at": row[3].isoformat(), "timezone": row[5], "when": appointments.when_label(row[3], row[5]),
      "length": appointments.length_label(minutes) if minutes else "",
      "location": row[6], "description": row[7],
    })
  return events
