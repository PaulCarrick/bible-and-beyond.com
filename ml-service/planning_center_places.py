"""The places imported from Planning Center onto members' My schedule (planning_center_schedule_items), as people on
the site's tasks (the owner's request, 2026-12-21: Virginia's Coffee place on Jan 3 was on her My schedule but not on
the admin Scheduled tasks list).

A place belongs to a task when the task stands for its Planning Center team position (admin_tasks.team_position_id,
whose team_positions.planning_center_position_id is the place's planning_center_position_id; matched by Planning
Center's id, never by name). They are shown read only, beside the site's own scheduled tasks, on the Scheduled tasks
list, the Scheduled Task Report, the sign-up sheet and Message a day. Nothing is copied into admin_scheduled_tasks, so
the site sends them no reminders (Planning Center sends its own) and nothing can drift apart.

Left out: everything while Planning Center is not set up (the owner's rule: nothing of Planning Center without it),
closed accounts, declined places, and a place whose person already has that task on that date on the site (a sign-up
the site sent comes back from Planning Center as an imported place too: shown once, as the site's)."""

from datetime import date

import planning_center

COLUMNS = """
  i.id, t.id, t.name, t.owner_uid, t.owner_name, t.group_id, i.on_date, i.status, u.id,
  NULLIF(trim(concat_ws(' ', u.first_name, u.last_name)), ''), u.email, u.phone
"""


def places(connection, *, task_ids: list[int] | None = None, owner_uid: int | None = None,
           start: date | None = None, end: date | None = None) -> list[dict]:
  """The imported places on the site's tasks, by date, task name and person: {item_id, task_id, task_name,
  owner_uid, owner_name, group_id, on_date (a date), confirmed, user_id, name ('' when none), email, phone (both
  encrypted, as stored)}. task_ids keeps those tasks, owner_uid one person's tasks, start and end the dates (each
  included)."""
  if not planning_center.is_configured():
    return []
  rows = connection.execute(
    f"""SELECT {COLUMNS}
    FROM planning_center_schedule_items i
      JOIN team_positions tp ON tp.planning_center_position_id = i.planning_center_position_id
      JOIN admin_tasks t ON t.team_position_id = tp.id
      JOIN users u ON u.id = i.user_id
    WHERE i.planning_center_position_id IS NOT NULL AND i.planning_center_position_id <> ''
      AND i.status IS DISTINCT FROM 'declined' AND u.disabled_at IS NULL
      AND (%(tasks)s::int[] IS NULL OR t.id = ANY(%(tasks)s))
      AND (%(owner)s::int IS NULL OR t.owner_uid = %(owner)s)
      AND (%(start)s::date IS NULL OR i.on_date >= %(start)s)
      AND (%(end)s::date IS NULL OR i.on_date <= %(end)s)
      AND NOT EXISTS (SELECT 1 FROM admin_scheduled_tasks s
                      WHERE s.task_id = t.id AND s.user_id = i.user_id AND s.on_date = i.on_date)
    ORDER BY i.on_date, lower(t.name), i.id""",
    {"tasks": task_ids, "owner": owner_uid, "start": start, "end": end},
  ).fetchall()
  found = []
  seen = set()
  for row in rows:
    # The same person on the same task and day once, even if Planning Center lists the place twice.
    key = (row[1], row[8], row[6])
    if key in seen:
      continue
    seen.add(key)
    found.append({
      "item_id": row[0], "task_id": row[1], "task_name": row[2], "owner_uid": row[3], "owner_name": row[4],
      "group_id": row[5], "on_date": row[6], "confirmed": row[7] == "confirmed", "user_id": row[8],
      "name": row[9] or "", "email": row[10], "phone": row[11],
    })
  return found
