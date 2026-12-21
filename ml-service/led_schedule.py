"""What a group or team leader sees of their groups on My schedule (the owner's request, 2026-12-19: "If the user is
a Group/Team Leader, and there are scheduled tasks for a given date, can we add a Expandable/Collapsible Section
header (default collapsed) at the bottom of the box? ... one section for each group that the user leads. It should
contain all the positions/tasks and what member is doing that position/task and specify if a position does not have
someone.").

Who leads a group: a site account leads the groups whose leader on the site (member_groups.owner_uid, a Drupal user)
is its Drupal account, linked on Site users (users.drupal_uid), else the Drupal account with its email address when it
is linked to none (as saved_cards.account_for_admin finds it); and the teams where Planning Center marks it a team
leader (group_members.planning_center_leader).

Which dates: from today on, each date on which something is scheduled for one of those groups' tasks. On such a date,
every group they lead that has a task falling on it (admin_tasks.occurs_on) has a section listing each of those tasks
with the people on it. The people are the site's scheduled tasks (admin_scheduled_tasks) and, while Planning Center is
set up, the places imported from Planning Center (planning_center_schedule_items) of a task's team position, matched
by Planning Center's position id. The list gives names (and each person's account id) only; a leader who clicks a
name asks person_details for that person's email address, phone, picture and note on that task (the owner's request,
2026-12-21), which is given only for someone on a task of a group they lead on that date. Closed accounts are left
out, as in every other list."""

from datetime import date

import admin_tasks
import groups
import people_pictures
import pii
import planning_center
from search import connect

# A task's fields that say which days it falls on (admin_tasks.occurs_on), with how many people it expects.
TASK_COLUMNS = """
  t.id, t.name, t.repeat, t.first_date, t.day_of_month, t.interval_count, t.weekdays, t.weeks_of_month,
  t.expected_occurrences, t.sheet_order, t.group_id, tp.planning_center_position_id
"""


def led_group_ids(connection, user_id: int) -> list[int]:
  """The groups and teams the member leads, as described above."""
  rows = connection.execute(
    """
    SELECT g.id FROM member_groups g JOIN users u ON u.id = %(user)s
    WHERE u.disabled_at IS NULL AND (
      (g.owner_uid > 0 AND u.drupal_uid = g.owner_uid)
      OR (u.drupal_uid IS NULL AND NOT u.shares_login AND u.email_lookup IS NOT NULL AND g.owner_email_lookup = u.email_lookup)
      OR EXISTS (SELECT 1 FROM group_members m
                 WHERE m.group_id = g.id AND m.user_id = u.id AND m.planning_center_leader)
    )
    ORDER BY g.id
    """,
    {"user": user_id},
  ).fetchall()
  return [row[0] for row in rows]


def _person_name(name: str | None) -> str:
  return (name or "").strip() or "A member"


def led_days(user_id: int, today: date | None = None) -> list[dict]:
  """Each coming date on which something is scheduled for a group the member leads, soonest first:
  {on_date, groups: [{id, name, tasks: [{id, name, people: [{id, name, confirmed}], expected, open}]}]}.
  "open" is how many more people the task expects that day (its expected occurrences less those on it, never below
  0). Groups by name; tasks in their sign-up sheet order, then by name. [] for a member who leads nothing."""
  today = today or date.today()
  with connect() as connection:
    group_ids = led_group_ids(connection, user_id)
    if not group_ids:
      return []
    names = dict(connection.execute(
      f"SELECT g.id, {groups.shown_name('g')} FROM member_groups g WHERE g.id = ANY(%s)", (group_ids,),
    ).fetchall())
    task_rows = connection.execute(
      f"""SELECT {TASK_COLUMNS}
      FROM admin_tasks t LEFT JOIN team_positions tp ON tp.id = t.team_position_id
      WHERE t.group_id = ANY(%s)
      ORDER BY t.sheet_order, lower(t.name), t.id""",
      (group_ids,),
    ).fetchall()
    if not task_rows:
      return []
    task_ids = [row[0] for row in task_rows]
    # (task id, date) -> {user id: {name, confirmed}}, the site's own scheduled tasks first.
    people: dict[tuple[int, date], dict[int, dict]] = {}
    for task_id, day, person_id, name, confirmed in connection.execute(
      """SELECT s.task_id, s.on_date, u.id, trim(concat_ws(' ', u.first_name, u.last_name)), s.confirmed
      FROM admin_scheduled_tasks s JOIN users u ON u.id = s.user_id
      WHERE s.task_id = ANY(%s) AND s.on_date >= %s AND u.disabled_at IS NULL
      ORDER BY s.on_date, s.confirmed DESC, s.id""",
      (task_ids, today),
    ).fetchall():
      people.setdefault((task_id, day), {})[person_id] = {
        "id": person_id, "name": _person_name(name), "confirmed": bool(confirmed),
      }
    # The places imported from Planning Center, matched to a task by its team position's Planning Center id. A
    # sign-up the site sent comes back as an imported place too, so a person already on the task that day is kept once.
    tasks_of_position: dict[str, list[int]] = {}
    for row in task_rows:
      if row[11]:
        tasks_of_position.setdefault(str(row[11]), []).append(row[0])
    if tasks_of_position and planning_center.is_configured():
      for position_id, day, person_id, name, status in connection.execute(
        """SELECT i.planning_center_position_id, i.on_date, u.id, trim(concat_ws(' ', u.first_name, u.last_name)),
                  i.status
        FROM planning_center_schedule_items i JOIN users u ON u.id = i.user_id
        WHERE i.planning_center_position_id = ANY(%s) AND i.on_date >= %s AND u.disabled_at IS NULL
          AND i.status IS DISTINCT FROM 'declined'
        ORDER BY i.on_date, i.id""",
        (list(tasks_of_position), today),
      ).fetchall():
        for task_id in tasks_of_position.get(str(position_id), []):
          people.setdefault((task_id, day), {}).setdefault(
            person_id, {"id": person_id, "name": _person_name(name), "confirmed": status == "confirmed"}
          )
  days = sorted({day for (_, day), found in people.items() if found})
  shown = []
  for day in days:
    by_group: dict[int, list[dict]] = {}
    for row in task_rows:
      task_id, group_id = row[0], row[10]
      on_task = list(people.get((task_id, day), {}).values())
      rule = {
        "repeat": row[2], "first_date": row[3], "day_of_month": row[4], "interval_count": row[5],
        "weekdays": list(row[6] or []), "weeks_of_month": list(row[7] or []),
      }
      # A task falls on the day by its own repeat; one with people on a day it no longer falls on is shown too.
      if not on_task and not _falls_on(rule, day):
        continue
      expected = row[8] or 1
      by_group.setdefault(group_id, []).append({
        "id": task_id,
        "name": row[1],
        "people": on_task,
        "expected": expected,
        "open": max(expected - len(on_task), 0),
      })
    shown.append({
      "on_date": day.isoformat(),
      "groups": sorted(
        ({"id": group_id, "name": names.get(group_id, ""), "tasks": tasks} for group_id, tasks in by_group.items()),
        key=lambda group: (group["name"].lower(), group["id"]),
      ),
    })
  return shown


def _falls_on(rule: dict, day: date) -> bool:
  if rule["first_date"] is None:
    return False
  try:
    return admin_tasks.occurs_on(rule, day)
  except (KeyError, TypeError, ValueError):
    return False


class PersonProblem(Exception):
  """The leader may not see this person on this task and date (or they are not on it)."""


def _is_on_led_task(leader_id: int, person_id: int, task_id: int, day: date) -> bool:
  """Whether the person is listed on that task, on that date, in the leader's own view (led_days)."""
  for shown in led_days(leader_id, day):
    if shown["on_date"] != day.isoformat():
      continue
    for group in shown["groups"]:
      for task in group["tasks"]:
        if task["id"] == task_id and any(person["id"] == person_id for person in task["people"]):
          return True
  return False


def person_details(leader_id: int, person_id: int, task_id: int, day: date, today: date | None = None) -> dict:
  """What a leader sees on clicking a name in their groups' section of My schedule: {id, name, email, phone,
  note_html, has_picture}. Only for someone listed on a task of a group the leader leads on that coming date
  (PersonProblem otherwise, so nothing tells whether the account exists). The phone is the account's phone, else
  the number it gets texts on, else the one it logs in with. The note is the one on their scheduled task that day
  (a place imported from Planning Center has none)."""
  today = today or date.today()
  if day < today or not _is_on_led_task(leader_id, person_id, task_id, day):
    raise PersonProblem("That person was not found.")
  with connect() as connection:
    row = connection.execute(
      """SELECT trim(concat_ws(' ', first_name, last_name)), email, phone, sms_number, login_phone, head_shot_version,
                planning_center_person_id IS NOT NULL
      FROM users WHERE id = %s AND disabled_at IS NULL""",
      (person_id,),
    ).fetchone()
    if row is None:
      raise PersonProblem("That person was not found.")
    note = connection.execute(
      "SELECT note_html FROM admin_scheduled_tasks WHERE task_id = %s AND user_id = %s AND on_date = %s",
      (task_id, person_id, day),
    ).fetchone()
  name, email, phone, sms_number, login_phone, version, connected = row
  phone = next((number for number in (pii.decrypt(phone), pii.decrypt(sms_number), pii.decrypt(login_phone))
                if number), "")
  return {
    "id": person_id,
    "name": _person_name(name),
    "email": pii.decrypt(email) or "",
    "phone": phone,
    "note_html": (note[0] if note else "") or "",
    "has_picture": bool(version) or bool(connected and planning_center.is_configured()),
  }


def person_picture(leader_id: int, person_id: int, task_id: int, day: date, today: date | None = None) -> dict:
  """{"path", "media_type"} of the person's picture, by the admin lists' rules (people_pictures.photo: the Planning
  Center photo, fetched when first asked for and kept, else the head shot), for the same people as person_details.
  PersonProblem when they may not be seen or there is no picture."""
  today = today or date.today()
  if day < today or not _is_on_led_task(leader_id, person_id, task_id, day):
    raise PersonProblem("That person was not found.")
  try:
    return people_pictures.photo(person_id)
  except people_pictures.PictureProblem as problem:
    raise PersonProblem(str(problem)) from problem
