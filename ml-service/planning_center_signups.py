"""Team sign-ups sent to Planning Center (2026-12-18, the owner's request: "When a user signs up for a position by
clicking and saving in FSB. I want a real time sync to apply it to the teams schedule. If there isn't a schedule yet
for that date, then we need to queue a retry on the next scheduled sync").

A task may stand for a team position that came from Planning Center (admin_tasks.team_position_id). Whenever someone
is scheduled for such a task on a date (a member's sign-up on My schedule, or an administrator's Schedule or Schedule
tasks), queue() keeps a row in planning_center_signups (migration 137) and start() sends it at once in a process of
its own (scripts/sync_planning_center.py signups):

  - the person must be connected to Planning Center (users.planning_center_person_id), else "not sent";
  - the plan is the first plan of that day among the team's service types (the owner's rule: "just go with the first
    service for that day"); none yet means "waiting", tried again at each Planning Center sync (retry(), run by
    planning_center_sync.run), and "expired" once the date has passed;
  - they are added to the plan in the team and position, confirmed, with no email from Planning Center (the owner:
    "By submitting it they are accepting it"), unless they are on it there already.

A scheduled task removed on the site, however it is removed (a member's Remove, an administrator's Remove, the task or
the account deleted, a new date or person on Edit), leaves its row without a scheduled task (ON DELETE SET NULL, or
detach()); a row that the site put on a plan is then taken off it again (the owner's request the same day), only for a
date not yet past and only a place the site itself added (created_here). A removal Planning Center refuses is tried
again at each sync.

These are writes to Planning Center beyond the earlier ones (forms, Sync Group, Sync Team), approved by the owner on
2026-12-18. Nothing here matches anything by name: the team and position are Planning Center's ids, the person is the
connected account's Planning Center person id.
"""

import logging
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import planning_center
from search import connect

log = logging.getLogger("planning_center_signups")

FOLDER = Path(__file__).resolve().parent
LOG_FILE = FOLDER / "data" / "planning-center-signups.log"
LOCK_NUMBER = 7281010
MOST_AT_ONCE = 200

STATE_WORDS = {
  "new": "Being sent to Planning Center",
  "waiting": "Waiting for Planning Center to have a plan on that date",
  "sent": "On the Planning Center plan",
  "not_sent": "Not sent to Planning Center",
  "expired": "Not sent: Planning Center had no plan on that date",
}


def describe(state: str | None, message: str = "") -> str | None:
  """Words for a scheduled task's Planning Center state, or None when its task is the site's alone."""
  if not state:
    return None
  words = STATE_WORDS.get(state, state)
  return f"{words}: {message}" if state == "not_sent" and message else words


# --- the team positions a task may stand for --------------------------------------------------------------

def position_choices() -> list[dict]:
  """The team positions a task may stand for: those that came from Planning Center, of teams tied to a Planning
  Center team (imported, or linked on Change the team), by team then position. hide_from_tasks
  marks a team the task form leaves out ("Hide from tasks"), unless the task has it already."""
  from groups import shown_name

  with connect() as connection:
    rows = connection.execute(
      f"""SELECT p.id, {shown_name("g")}, p.name, g.id, g.hide_from_tasks FROM team_positions p JOIN member_groups g ON g.id = p.group_id
      WHERE g.kind = 'team' AND p.planning_center_position_id IS NOT NULL
        AND COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id) IS NOT NULL
      ORDER BY lower(g.name), g.id, p.sequence, lower(p.name), p.id"""
    ).fetchall()
  return [
    {"id": row[0], "team": row[1], "position": row[2], "team_id": row[3], "label": f"{row[1]} – {row[2]}",
     "hide_from_tasks": row[4]}
    for row in rows
  ]


def check_position(value) -> int | None:
  """A task's team position from its details: one of position_choices(), or None for none ("", 0 or None)."""
  if value in (None, "", 0, "0"):
    return None
  try:
    position_id = int(value)
  except (TypeError, ValueError):
    position_id = 0
  if position_id not in {choice["id"] for choice in position_choices()}:
    raise ValueError("Choose a team position from the list (one that came from Planning Center).")
  return position_id


# --- keeping the rows -------------------------------------------------------------------------------------

def queue(connection, scheduled_id: int) -> bool:
  """Keeps a 'new' row for the scheduled task when its task stands for a team position from Planning Center (inside
  the caller's transaction). Answers whether one was kept."""
  row = connection.execute(
    """INSERT INTO planning_center_signups (scheduled_task_id, user_id, team_id, position_id, position_name, on_date)
    SELECT s.id, s.user_id, COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id),
           p.planning_center_position_id, p.name, s.on_date
    FROM admin_scheduled_tasks s JOIN admin_tasks t ON t.id = s.task_id
      JOIN team_positions p ON p.id = t.team_position_id JOIN member_groups g ON g.id = p.group_id
    WHERE s.id = %s AND p.planning_center_position_id IS NOT NULL
      AND COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id) IS NOT NULL
    ON CONFLICT (scheduled_task_id) DO NOTHING RETURNING id""",
    (scheduled_id,),
  ).fetchone()
  return row is not None


def detach(connection, scheduled_id: int) -> None:
  """The scheduled task got a new date or person (Edit): its row is let go, so it comes off the plan as a removed
  one would (inside the caller's transaction)."""
  connection.execute(
    "UPDATE planning_center_signups SET scheduled_task_id = NULL, updated_at = now() WHERE scheduled_task_id = %s",
    (scheduled_id,),
  )


def states(connection, scheduled_ids: list[int]) -> dict[int, tuple[str, str]]:
  """{scheduled task id: (state, message)} for those that have a row."""
  if not scheduled_ids:
    return {}
  rows = connection.execute(
    "SELECT scheduled_task_id, state, message FROM planning_center_signups WHERE scheduled_task_id = ANY(%s)",
    (list(scheduled_ids),),
  ).fetchall()
  return {row[0]: (row[1], row[2]) for row in rows}


# --- sending ----------------------------------------------------------------------------------------------

def start() -> bool:
  """Sends the new sign-ups and the removals at once, in a process of its own (the admin page and the member's page
  do not wait). Nothing when Planning Center is not set up or PLANNING_CENTER_SIGNUPS=off (the tests). Never
  raises."""
  try:
    if os.environ.get("PLANNING_CENTER_SIGNUPS", "on").strip().lower() == "off" or not planning_center.is_configured():
      return False
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    output = open(LOG_FILE, "a")
    subprocess.Popen(
      [sys.executable, str(FOLDER / "scripts" / "sync_planning_center.py"), "signups"],
      cwd=FOLDER, stdout=output, stderr=output, stdin=subprocess.DEVNULL, start_new_session=True,
    )
    return True
  except Exception as problem:  # The sign-up itself is saved; it is sent at the next sync instead.
    log.warning("Team sign-ups were not started: %s", type(problem).__name__)
    return False


def _set(connection, row_id: int, state: str, message: str = "", **values) -> None:
  names = ["state = %s", "message = %s", "tried_at = now()", "updated_at = now()"]
  parameters = [state, message[:500]]
  for name, value in values.items():
    names.append(f"{name} = %s")
    parameters.append(value)
  connection.execute(f"UPDATE planning_center_signups SET {', '.join(names)} WHERE id = %s", (*parameters, row_id))


def _first_plan(team_id: str, day: str) -> tuple[str, str] | None:
  """(service type id, plan id) of the first plan on that day among the team's service types, or None."""
  plans = []
  for service_type_id in planning_center.team_service_type_ids(team_id):
    for plan in planning_center.plans_on(service_type_id, day):
      plans.append((plan["sort_date"], service_type_id, plan["id"]))
  if not plans:
    return None
  plans.sort()
  return plans[0][1], plans[0][2]


def _send(connection, row: dict, today: date) -> str:
  """Puts one sign-up on its plan. Answers its new state."""
  if row["on_date"] < today:
    _set(connection, row["id"], "expired", "Planning Center had no plan on that date.")
    return "expired"
  person = connection.execute(
    "SELECT planning_center_person_id FROM users WHERE id = %s AND disabled_at IS NULL", (row["user_id"],),
  ).fetchone()
  if person is None or not person[0]:
    _set(connection, row["id"], "not_sent", "their account is not connected to Planning Center")
    return "not_sent"
  person_id = str(person[0])
  try:
    plan = _first_plan(row["team_id"], row["on_date"].isoformat())
    if plan is None:
      _set(connection, row["id"], "waiting", "", person_id=person_id)
      return "waiting"
    service_type_id, plan_id = plan
    existing = planning_center.plan_person_on(service_type_id, plan_id, person_id, row["team_id"], row["position_name"])
    if existing:
      _set(connection, row["id"], "sent", "", person_id=person_id, service_type_id=service_type_id, plan_id=plan_id,
           plan_person_id=existing, created_here=False)
      return "sent"
    plan_person_id = planning_center.add_plan_person(service_type_id, plan_id, row["team_id"], person_id, row["position_name"])
    _set(connection, row["id"], "sent", "", person_id=person_id, service_type_id=service_type_id, plan_id=plan_id,
         plan_person_id=plan_person_id or None, created_here=True)
    return "sent"
  except planning_center.PlanningCenterProblem as problem:
    _set(connection, row["id"], "not_sent", str(problem))
    return "not_sent"


def _take_off(connection, row: dict, today: date) -> str:
  """A sign-up whose scheduled task was removed: off the plan when the site put it there, then forgotten."""
  if row["state"] in ("sent", "remove_failed") and row["created_here"] and row["plan_person_id"] and row["on_date"] >= today:
    try:
      planning_center.remove_plan_person(row["service_type_id"], row["plan_id"], row["plan_person_id"])
    except planning_center.PlanningCenterProblem as problem:
      _set(connection, row["id"], "remove_failed", str(problem))
      return "remove_failed"
    # The same place imported from Planning Center (My schedule's Planning Center items) is gone there now, so it goes
    # here too, rather than showing until the next import (found 2026-12-18: a removed Usher stayed on My schedule).
    connection.execute(
      """DELETE FROM planning_center_schedule_items
      WHERE user_id = %s AND on_date = %s AND planning_center_team_id = %s AND planning_center_position_id = %s""",
      (row["user_id"], row["on_date"], str(row["team_id"]), str(row["position_id"] or "")),
    )
  connection.execute("DELETE FROM planning_center_signups WHERE id = %s", (row["id"],))
  return "removed"


COLUMNS = (
  "id, scheduled_task_id, user_id, team_id, position_id, position_name, on_date, state, service_type_id, plan_id, plan_person_id, "
  "created_here"
)


def _rows(connection, retrying: bool) -> list[dict]:
  states_to_send = ["new", "waiting"] if retrying else ["new"]
  removals = ["sent", "remove_failed", "new", "waiting", "not_sent", "expired"] if retrying else ["sent", "new", "waiting", "not_sent", "expired"]
  found = connection.execute(
    f"""SELECT {COLUMNS} FROM planning_center_signups
    WHERE (scheduled_task_id IS NOT NULL AND state = ANY(%s)) OR (scheduled_task_id IS NULL AND state = ANY(%s))
    ORDER BY on_date, id LIMIT %s""",
    (states_to_send, removals, MOST_AT_ONCE),
  ).fetchall()
  names = [name.strip() for name in COLUMNS.split(",")]
  return [dict(zip(names, row)) for row in found]


def process(retrying: bool = False, today: date | None = None) -> dict:
  """Sends the new sign-ups (and, retrying, the waiting ones) and takes removed ones off their plans. retrying is the
  sync's run (retry()); the run right after a sign-up leaves the waiting ones alone, as a plan missing now will not
  be there minutes later. One run at a time. Answers the counts."""
  today = today or date.today()
  counts = {"sent": 0, "waiting": 0, "not_sent": 0, "expired": 0, "removed": 0, "remove_failed": 0}
  if not planning_center.is_configured():
    return counts
  with connect() as connection:
    connection.autocommit = True
    if not connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      return counts
    try:
      for row in _rows(connection, retrying):
        if row["scheduled_task_id"] is None:
          counts[_take_off(connection, row, today)] += 1
        else:
          counts[_send(connection, row, today)] += 1
    finally:
      connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  if any(counts.values()):
    log.info("Team sign-ups: %s", {key: value for key, value in counts.items() if value})
  return counts


def retry(today: date | None = None) -> dict:
  """At each Planning Center sync: the waiting sign-ups and the removals Planning Center refused, tried again."""
  return process(retrying=True, today=today)


# --- places already filled (read only) ---------------------------------------------------------------------

FILLED_SECONDS = 300
_filled: dict = {}


def filled_days(connection, task_id: int, days: list[date]) -> set[date]:
  """The days, among `days`, on which the first plan of the day needs nobody more in the team position the task stands
  for (planning_center.position_filled), so My schedule does not offer them (2026-12-18, the owner's request: "I'd like
  to not display the checkbox just as we do for FSB tasks"). Only reads from Planning Center. A day with no plan yet,
  a task that stands for no Planning Center position, a task whose expected occurrences are locked ("Don't sync with
  Planning Center": the site's own number decides, 2026-12-22, the owner's choice), Planning Center not set up, or
  Planning Center not answering leave the day offered. Answers are kept five minutes."""
  if not days or not planning_center.is_configured():
    return set()
  row = connection.execute(
    """SELECT COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id), p.name
    FROM admin_tasks t JOIN team_positions p ON p.id = t.team_position_id JOIN member_groups g ON g.id = p.group_id
    WHERE t.id = %s AND p.planning_center_position_id IS NOT NULL AND NOT t.expected_occurrences_locked""",
    (task_id,),
  ).fetchone()
  if row is None or not row[0]:
    return set()
  team_id, position_name = str(row[0]), row[1]
  full = set()
  now = time.monotonic()
  for day in days:
    key = (team_id, position_name.lower(), day)
    kept = _filled.get(key)
    if kept and kept[0] > now:
      if kept[1]:
        full.add(day)
      continue
    try:
      plan = _first_plan(team_id, day.isoformat())
      is_full = plan is not None and planning_center.position_filled(plan[0], plan[1], team_id, position_name)
    except planning_center.PlanningCenterProblem as problem:
      log.warning("Could not ask Planning Center whether a place is filled (%s); the date stays offered.", problem)
      return full
    if len(_filled) > 2000:
      _filled.clear()
    _filled[key] = (now + FILLED_SECONDS, is_full)
    if is_full:
      full.add(day)
  return full


def sent_places(connection, user_id: int) -> set[tuple[str, str, str]]:
  """(date, Planning Center team id, Planning Center position id) of the member's sign-ups that are on a plan, so My
  schedule shows each once (the import brings the same place back from Planning Center)."""
  rows = connection.execute(
    """SELECT on_date, team_id, position_id FROM planning_center_signups
    WHERE user_id = %s AND state = 'sent' AND scheduled_task_id IS NOT NULL""",
    (user_id,),
  ).fetchall()
  return {(row[0].isoformat(), str(row[1]), str(row[2] or "")) for row in rows}


# --- expected occurrences from Planning Center's people needed ------------------------------------------------

# How many coming plans of each service type are read for the people needed (about three months of weekly services).
PLANS_AHEAD = 12


def _chosen(counts: list[int]) -> int | None:
  """The count a task takes from its coming plans' counts: the most any of them needs (the owner's choice,
  2026-12-19, so the sign-up sheet always has enough rows), or None when none needs anyone."""
  wanted = [count for count in counts if count > 0]
  return max(wanted) if wanted else None


def update_expected(group_id: int | None = None) -> dict:
  """Sets each task's expected occurrences (admin_tasks.expected_occurrences, the rows of the sign-up sheet and how
  many My schedule lets sign up) to the people Planning Center's coming plans need in the team position it stands for
  (2026-12-19, the owner's request: "update expected occurrences to match the people needed in planning center"):
  the most planning_center.people_needed gives for the next PLANS_AHEAD plans of the team's service types, at
  most admin_tasks.MAX_EXPECTED. A task whose position no coming plan needs keeps its own, and so does one whose number is
  locked ("Don't sync with Planning Center", admin_tasks._expected_lock). Only reads from Planning Center. With group_id, only that team's tasks (Sync Team does so). Answers {"tasks": looked at, "updated": changed}."""
  import admin_tasks

  with connect() as connection:
    tasks = connection.execute(
      """SELECT t.id, t.expected_occurrences, COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id), p.name
      FROM admin_tasks t JOIN team_positions p ON p.id = t.team_position_id JOIN member_groups g ON g.id = p.group_id
      WHERE p.planning_center_position_id IS NOT NULL AND NOT t.expected_occurrences_locked
        AND COALESCE(g.planning_center_team_id, g.linked_planning_center_team_id) IS NOT NULL
        AND (%s::integer IS NULL OR g.id = %s::integer)""",
      (group_id, group_id),
    ).fetchall()
  if not tasks:
    return {"tasks": 0, "updated": 0}
  plans_of: dict[str, list] = {}
  needs_of: dict[tuple[str, str], dict] = {}
  changes = []
  for task_id, expected, team_id, position_name in tasks:
    team_id = str(team_id)
    plans = []
    for service_type_id in planning_center.team_service_type_ids(team_id):
      if service_type_id not in plans_of:
        plans_of[service_type_id] = planning_center.upcoming_plans(service_type_id, PLANS_AHEAD)
      plans += [(plan.get("sort_date") or "", service_type_id, str(plan["id"])) for plan in plans_of[service_type_id]]
    counts = []
    for _, service_type_id, plan_id in sorted(plans):
      if (service_type_id, plan_id) not in needs_of:
        needs_of[(service_type_id, plan_id)] = planning_center.people_needed(service_type_id, plan_id)
      counts.append(needs_of[(service_type_id, plan_id)].get((team_id, position_name.strip().lower()), 0))
    chosen = _chosen(counts)
    if chosen is not None:
      chosen = min(chosen, admin_tasks.MAX_EXPECTED)
      if chosen != expected:
        changes.append((chosen, task_id))
  updated = 0
  if changes:
    with connect() as connection:
      for chosen, task_id in changes:
        # Asked again: the number may have been locked while Planning Center was being read.
        updated += connection.execute(
          "UPDATE admin_tasks SET expected_occurrences = %s WHERE id = %s AND NOT expected_occurrences_locked",
          (chosen, task_id),
        ).rowcount
  return {"tasks": len(tasks), "updated": updated}
