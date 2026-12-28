"""Notices of the member's own day (2026-12-28, the owner's request: "add notices (... yellow) for any appointments or
scheduled tasks for that day. They expire the next day.").

Each appointment and scheduled task the member has today is a warning (yellow) notice, shown with the administrators'
messages (member_messages.py): once in the banner at the top of the Welcome page, then on My messages until the day is
over. They are made from the schedule each time they are asked for, so a cancelled appointment or a removed task has none;
only which ones were seen is kept (day_notices_seen). Today is the day in the member's own time zone, which the browser sends.

They cover what My appointments and My schedule list: appointments the member made or was invited to (not declined, not
cancelled) and Planning Center group events, until each has ended; and scheduled tasks, with the places imported from
Planning Center."""

import logging
from datetime import date, datetime, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

import appointments
import planning_center
import planning_center_group_events
import scheduled_tasks
from search import connect

logger = logging.getLogger(__name__)

LEVEL = "warning"


def _zone(name: str | None) -> ZoneInfo:
  try:
    return ZoneInfo(name or "UTC")
  except (ValueError, OSError, KeyError):
    return ZoneInfo("UTC")


def _notice(key: str, page: str, html: str) -> dict:
  """A notice in the shape of member_messages' ones; page is the page of the site that has the item."""
  return {
    "id": f"today-{key}", "html": html, "sent_by": "", "created_at": None, "read_at": None, "level": LEVEL, "video": None,
    "page": page,
  }


def _timed(title: str, starts_at: datetime, zone: ZoneInfo, details: list[str]) -> str:
  local = starts_at.astimezone(zone)
  clock = f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
  more = "".join(f"<br>{escape(detail)}" for detail in details if detail)
  return f"<p><strong>Today at {clock}: {escape(title)}</strong>{more}</p>"


def _appointments(user_id: int, today: date, zone: ZoneInfo, now: datetime) -> list[tuple[datetime, str, dict]]:
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT a.id, a.title, a.starts_at, a.duration_minutes, a.organizer_id, {appointments._NAME.format(table='o')}, i.status
      FROM appointments a JOIN users o ON o.id = a.organizer_id
        LEFT JOIN appointment_invitations i ON i.appointment_id = a.id AND i.user_id = %(user)s
      WHERE (a.organizer_id = %(user)s OR i.status IN ('waiting', 'confirmed')) AND a.cancelled_at IS NULL
        AND a.starts_at > %(now)s - interval '1 day' AND a.starts_at < %(now)s + interval '1 day'""",
      {"user": user_id, "now": now},
    ).fetchall()
  found = []
  for appointment_id, title, starts_at, minutes, organizer_id, organizer, status in rows:
    if starts_at.astimezone(zone).date() != today or starts_at + timedelta(minutes=minutes) <= now:
      continue
    is_own = organizer_id == user_id
    details = [appointments.length_label(minutes) + ("" if is_own else f", with {organizer}")]
    if not is_own and status == "waiting":
      details.append("You have not answered this invitation yet.")
    key = f"appointment-{appointment_id}-{int(starts_at.timestamp())}"
    found.append((starts_at, key, _notice(key, "appointments", _timed(title, starts_at, zone, details))))
  return found


def _group_events(user_id: int, today: date, zone: ZoneInfo, now: datetime) -> list[tuple[datetime, str, dict]]:
  found = []
  for event in planning_center_group_events.member_events(user_id, now):
    starts_at = datetime.fromisoformat(event["starts_at"])
    if starts_at.astimezone(zone).date() != today:
      continue
    group = event["group_name"] if event["group_name"] != event["name"] else ""
    key = f"event-{event['id']}-{int(starts_at.timestamp())}"
    html = _timed(event["name"], starts_at, zone, [", ".join(part for part in (group, event["location"]) if part)])
    found.append((starts_at, key, _notice(key, "appointments", html)))
  return found


def _tasks(user_id: int, today: date) -> list[tuple[str, dict]]:
  found = []
  for task in scheduled_tasks.own_tasks(user_id, today):
    if task["on_date"] != today.isoformat():
      continue
    key = f"{'place' if task.get('source') == 'planning_center' else 'task'}-{task['id']}"
    html = f"<p><strong>Today: {escape(task['task_name'])}</strong></p>{task['note_html']}"
    found.append((key, _notice(key, "tasks", html)))
  return found


def _of_today(user_id: int, zone: ZoneInfo, now: datetime) -> tuple[date, list[tuple[str, dict]]]:
  today = now.astimezone(zone).date()
  timed = _appointments(user_id, today, zone, now)
  if planning_center.is_configured():
    timed += _group_events(user_id, today, zone, now)
  timed.sort(key=lambda item: item[:2])
  return today, _tasks(user_id, today) + [(key, notice) for _, key, notice in timed]


def take_unseen(user_id: int, timezone_name: str | None, now: datetime | None = None) -> list[dict]:
  """Today's notices the member has not been shown, the tasks and then the appointments by time, counted as seen as they
  are handed over. [] when they cannot be made, so that the administrators' messages still show."""
  try:
    today, items = _of_today(user_id, _zone(timezone_name), now or datetime.now(timezone.utc))
    if not items:
      return []
    with connect() as connection:
      connection.execute("DELETE FROM day_notices_seen WHERE user_id = %s AND on_date < %s", (user_id, today - timedelta(days=1)))
      new = {
        row[0]
        for row in connection.execute(
          """INSERT INTO day_notices_seen (user_id, on_date, item_key) SELECT %s, %s, unnest(%s::text[])
          ON CONFLICT DO NOTHING RETURNING item_key""",
          (user_id, today, [key for key, _ in items]),
        ).fetchall()
      }
    return [notice for key, notice in items if key in new]
  except Exception:
    logger.exception("The notices of today could not be made for account %s", user_id)
    return []


def all_of_today(user_id: int, timezone_name: str | None, now: datetime | None = None) -> list[dict]:
  """Today's notices, seen or not (My messages). [] when they cannot be made."""
  try:
    return [notice for _, notice in _of_today(user_id, _zone(timezone_name), now or datetime.now(timezone.utc))[1]]
  except Exception:
    logger.exception("The notices of today could not be made for account %s", user_id)
    return []
