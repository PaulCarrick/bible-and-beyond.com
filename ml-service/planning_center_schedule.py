"""Import from Planning Center on My schedule (2026-12-05, the owner's request: "a button in My Schedules that imports
all my scheduled items. If one already exists skip it just add new ones").

A member whose account is connected to a person in Planning Center (users.planning_center_person_id, set by Connect
Planning Center on My account or by an administrator's Import) presses Import from Planning Center: their coming
Services schedule (planning_center.person_schedules) is copied into planning_center_schedule_items, one row per
Planning Center schedule. An item already there, by Planning Center's schedule id, is skipped; declined ones are
not added. Nothing is ever changed in Planning Center (the client is read only), and the member's other tasks are
never touched.

The items are shown on My schedule with the tasks an administrator gave (scheduled_tasks.member_tasks) but kept in
their own table, so they never appear on the admin Scheduled tasks page and get no reminders from this site
(Planning Center sends its own). Team, position and service type names are the church's, not personal; only the
member's link to them is, so the table is left out of the public data like the other members' tables."""

import logging
from datetime import date
from html import escape

import groups
import planning_center
from planning_center import PlanningCenterProblem
from search import connect

logger = logging.getLogger(__name__)

# Planning Center's names are short; keep what we store bounded all the same.
NAME_LIMIT = 200


class ImportProblem(Exception):
  """The import could not run; the text is fit to show the member. status_code: the HTTP status to answer with."""

  def __init__(self, message: str, status_code: int = 400):
    super().__init__(message)
    self.status_code = status_code


def is_available() -> bool:
  """The site has its Planning Center Personal Access Token (Site settings, Planning Center)."""
  return planning_center.is_configured()


def _person_id(connection, user_id: int) -> str | None:
  row = connection.execute("SELECT planning_center_person_id FROM users WHERE id = %s", (user_id,)).fetchone()
  return row[0] if row else None


def _item_date(sort_date: str) -> date | None:
  """The day of a plan. Planning Center writes a plan's sort_date as the church's own clock time marked Z
  (2026-12-13T09:00:00Z for 9 in the morning there), so the date part is the day itself."""
  try:
    return date.fromisoformat((sort_date or "")[:10])
  except ValueError:
    return None


def _position_id(connection, team_id: str | None, position_name: str) -> str | None:
  """Planning Center's id of the item's team position, when Planning Center's schedule does not give it: the
  position of that same Planning Center team (by its id) as the teams import keeps it, whose Planning Center name
  is the one on the item. Both names are Planning Center's own, within one Planning Center team; nothing on the
  site is matched by name. None when the team is not imported or has no such position."""
  if not team_id or not position_name:
    return None
  row = connection.execute(
    """SELECT p.planning_center_position_id FROM team_positions p JOIN member_groups g ON g.id = p.group_id
    WHERE g.planning_center_team_id = %s AND p.planning_center_position_id IS NOT NULL
      AND lower(p.name) = lower(%s)
    ORDER BY p.id LIMIT 1""",
    (team_id, position_name),
  ).fetchone()
  return row[0] if row else None


def import_schedule(user_id: int, today: date | None = None) -> dict:
  """Copies the member's coming Planning Center schedule into My schedule. Answers {"added", "skipped", "declined",
  "removed"}: the number of new items, of items already there, of declined ones left out, and of coming items
  imported before that Planning Center no longer lists (taken off the schedule there, or declined since; the
  owner's request, 2026-12-05). Past items, and today's (Planning Center's "future" may leave out a plan already
  begun), are kept. Nothing is removed unless Planning Center answered."""
  today = today or date.today()
  if not is_available():
    raise ImportProblem("This site is not connected to Planning Center yet. Ask an administrator to set it up.", 503)
  with connect() as connection:
    person_id = _person_id(connection, user_id)
  if not person_id:
    raise ImportProblem("Your account is not connected to Planning Center. Connect it on My account first.")
  try:
    schedules = planning_center.person_schedules(person_id)
  except PlanningCenterProblem as problem:
    raise ImportProblem(f"Your schedule could not be read from Planning Center. {problem}", 502) from problem
  added = skipped = declined = 0
  kept: list[str] = []
  with connect() as connection:
    for item in schedules:
      on_date = _item_date(item["sort_date"])
      if not on_date or on_date < today:
        continue
      if item["status"] == "declined":
        declined += 1
        continue
      kept.append(str(item["schedule_id"]))
      team_id = str(item.get("team_id") or "") or None
      position_id = str(item.get("position_id") or "") or _position_id(connection, team_id, item["position"])
      inserted = connection.execute(
        """INSERT INTO planning_center_schedule_items
          (user_id, schedule_id, plan_id, on_date, dates_text, service_type_name, team_name, position_name, status,
           planning_center_team_id, planning_center_position_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, schedule_id) DO UPDATE SET
          planning_center_team_id = COALESCE(EXCLUDED.planning_center_team_id,
            planning_center_schedule_items.planning_center_team_id),
          planning_center_position_id = COALESCE(EXCLUDED.planning_center_position_id,
            planning_center_schedule_items.planning_center_position_id)
        RETURNING (xmax = 0)""",
        (
          user_id, str(item["schedule_id"]), str(item["plan_id"] or ""), on_date, item["dates"][:NAME_LIMIT],
          item["service_type"][:NAME_LIMIT], item["team"][:NAME_LIMIT], item["position"][:NAME_LIMIT],
          item["status"] or "unconfirmed", team_id, position_id,
        ),
      ).fetchone()
      if inserted and inserted[0]:
        added += 1
      else:
        skipped += 1
    removed = len(connection.execute(
      """DELETE FROM planning_center_schedule_items
      WHERE user_id = %s AND on_date > %s AND NOT (schedule_id = ANY(%s)) RETURNING id""",
      (user_id, today, kept),
    ).fetchall())
  return {"added": added, "skipped": skipped, "declined": declined, "removed": removed}


def _title(row) -> str:
  """"Worship Team – Vocals" (team and position), else the service type, else a plain name."""
  team, position, service_type = row[4], row[5], row[3]
  if team and position:
    return f"{team} – {position}"
  return team or position or service_type or "Planning Center"


def _site_teams(connection, team_ids: list[str]) -> dict[str, list[dict]]:
  """The site's teams for each Planning Center team id: the team imported from it and any site team linked to it
  on Change the team (by id, never by name), each named as the lists show it (with its service type)."""
  if not team_ids:
    return {}
  rows = connection.execute(
    f"""SELECT g.id, {groups.shown_name("g")}, g.planning_center_team_id, g.linked_planning_center_team_id
    FROM member_groups g
    WHERE g.kind = 'team' AND (g.planning_center_team_id = ANY(%s) OR g.linked_planning_center_team_id = ANY(%s))
    ORDER BY g.name, g.id""",
    (team_ids, team_ids),
  ).fetchall()
  teams: dict[str, list[dict]] = {}
  for group_id, name, imported_from, linked_to in rows:
    for team_id in {imported_from, linked_to} - {None}:
      if team_id in team_ids:
        teams.setdefault(team_id, []).append({"id": group_id, "name": name, "imported": team_id == imported_from})
  return teams


def member_items(user_id: int, since: date) -> list[dict]:
  """The member's imported items from `since` on, in the shape of scheduled_tasks.member_tasks's tasks, with
  source "planning_center" (the page offers Remove on the coming ones, which takes them off the plan in Planning
  Center too, remove_item; no Edit: they belong to Planning Center), and
  `teams`: the site's teams tied to the item's Planning Center team by id ([] when none)."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, on_date, dates_text, service_type_name, team_name, position_name, status,
        planning_center_team_id, planning_center_position_id
      FROM planning_center_schedule_items WHERE user_id = %s AND on_date >= %s ORDER BY on_date, id""",
      (user_id, since),
    ).fetchall()
    teams = _site_teams(connection, sorted({row[7] for row in rows if row[7]}))
  items = []
  for row in rows:
    details = [part for part in (row[3], row[2]) if part]
    site_teams = teams.get(row[7], []) if row[7] else []
    description = f"<p>{escape(' · '.join(details))}</p>" if details else ""
    if site_teams:
      names = ", ".join(escape(team["name"]) for team in site_teams)
      description += f"<p>Team on this site: {names}</p>"
    items.append({
      "id": row[0],
      "source": "planning_center",
      "task_name": _title(row),
      "on_date": row[1].isoformat(),
      "confirmed": row[6] == "confirmed",
      "owner_name": "Planning Center",
      "description_html": description,
      "note_html": "",
      "planning_center_team_id": row[7],
      "planning_center_position_id": row[8],
      "teams": site_teams,
      # The heading My schedule puts it under: the site team imported from its Planning Center team, else one
      # linked to it, else "Planning Center".
      "group": next((team["name"] for team in site_teams if team["imported"]), site_teams[0]["name"] if site_teams else "Planning Center"),
    })
  return items


def remove_item(user_id: int, item_id: int, today: date | None = None) -> dict:
  """The member takes themselves off one of their own coming imported items (Remove on My schedule; the owner's
  request, 2026-12-19: "have it remove it from the schedule in planning center (and of course locally)"). Their place
  on the plan is deleted in Planning Center (planning_center.remove_plan_person, the PlanPerson of that schedule item,
  read with planning_center.schedule_place, else found on the plan by person, team and position), then the item is
  deleted here. One already gone from Planning Center is only deleted here. When Planning Center refuses or does not
  answer, nothing is deleted and the reason is raised (ImportProblem). Answers the item's title, date, whether it
  was confirmed and its Planning Center team id, for the email to the team's leader."""
  today = today or date.today()
  with connect() as connection:
    row = connection.execute(
      # The first eight in member_items's order, for _title.
      """SELECT id, on_date, dates_text, service_type_name, team_name, position_name, status, planning_center_team_id,
        schedule_id, plan_id
      FROM planning_center_schedule_items WHERE id = %s AND user_id = %s""",
      (item_id, user_id),
    ).fetchone()
    if row is None:
      raise ImportProblem("That item was not found. It may have been removed already.", 404)
    if row[1] < today:
      raise ImportProblem("An item that has already happened cannot be removed.")
    person_id = _person_id(connection, user_id)
  if not is_available():
    raise ImportProblem("Planning Center is not set up on this site, so this can only be changed in Planning Center.", 503)
  if not person_id:
    raise ImportProblem("Your account is not connected to Planning Center, so this can only be changed there.", 409)
  try:
    place = planning_center.schedule_place(person_id, row[8])
    if place is not None:
      plan_person_id = place["plan_person_id"]
      plan_id = place["plan_id"] or row[9]
      if not plan_person_id and place["service_type_id"] and plan_id:
        plan_person_id = planning_center.plan_person_on(
          place["service_type_id"], plan_id, person_id, place["team_id"] or (row[7] or ""), place["position_name"] or row[5],
        ) or ""
      if not (place["service_type_id"] and plan_id and plan_person_id):
        raise ImportProblem("Your place on the Planning Center plan could not be found, so nothing was changed. "
                            "Please remove it in Planning Center itself.", 502)
      planning_center.remove_plan_person(place["service_type_id"], plan_id, plan_person_id)
  except PlanningCenterProblem as problem:
    logger.warning("A Planning Center schedule item of account %s could not be taken off its plan: %s", user_id, problem)
    raise ImportProblem(f"Planning Center did not take you off the plan, so nothing was changed: {problem}", 502) from problem
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_schedule_items WHERE id = %s AND user_id = %s", (item_id, user_id))
  logger.info("Account %s took itself off a Planning Center plan (schedule item %s).", user_id, item_id)
  return {"task_name": _title(row), "on_date": row[1].isoformat(), "was_confirmed": row[6] == "confirmed",
          "team_id": row[7] or ""}
