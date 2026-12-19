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
by Planning Center's position id. Names only: never an address or phone. Closed accounts are left out, as in every
other list."""

from datetime import date

import admin_tasks
import groups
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
      OR (u.drupal_uid IS NULL AND u.email_lookup IS NOT NULL AND g.owner_email_lookup = u.email_lookup)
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
  {on_date, groups: [{id, name, tasks: [{id, name, people: [{name, confirmed}], expected, open}]}]}.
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
      people.setdefault((task_id, day), {})[person_id] = {"name": _person_name(name), "confirmed": bool(confirmed)}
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
            person_id, {"name": _person_name(name), "confirmed": status == "confirmed"}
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
