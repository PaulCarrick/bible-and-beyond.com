"""Workflow cards from Planning Center People (added 2026-12-18 at the owner's request: "Can we add a workflow
import?").

In People a workflow is a follow-up checklist ("New visitor", "Benevolence request"); each person put through it has
a card that moves from step to step and is assigned to a staff member or volunteer. import_cards() reads every
workflow's open cards (not completed, not removed; planning_center.workflow_cards) and copies those assigned to a
site account connected to its Planning Center person (users.planning_center_person_id in the church's organization,
open accounts only) into planning_center_workflow_cards. The set is replaced each time: a card completed, removed,
or given to someone else in Planning Center goes, and a moved card shows its new step. Nothing is changed in
Planning Center (the client only reads), and nothing is removed when Planning Center does not answer.

It runs at the end of each finished sync (planning_center_sync._import_workflow_cards), and by hand with
scripts/sync_planning_center.py import-workflows. The cards show read only on the assignee's My schedule
(member_cards), with a link to the workflow in Planning Center, where the card is worked."""

import logging
from datetime import datetime

import planning_center
import planning_center_login
from search import connect

log = logging.getLogger("planning_center_workflows")

# Planning Center's names are short; keep what we store bounded all the same.
NAME_LIMIT = 200

# Where a workflow is opened in Planning Center People.
WORKFLOW_ADDRESS = "https://people.planningcenteronline.com/workflows/{workflow_id}"


class ImportProblem(Exception):
  pass


def _time(value: str) -> datetime | None:
  try:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
  except ValueError:
    return None


def _connected_accounts(connection, church: str) -> dict[str, int]:
  rows = connection.execute(
    """SELECT planning_center_person_id, id FROM users
    WHERE planning_center_person_id IS NOT NULL AND planning_center_org_id = %s AND disabled_at IS NULL""",
    (church,),
  ).fetchall()
  return {str(row[0]): row[1] for row in rows}


def import_cards() -> dict:
  """Reads every workflow's open cards and keeps those assigned to connected accounts. Answers {"workflows",
  "cards" (open cards read), "added", "updated", "removed", "not_connected" (open cards whose assignee has no
  connected account), "unassigned"}. Everything is read before anything changes, so a failure changes nothing."""
  church = planning_center_login._church_id()
  if not church:
    raise ImportProblem("Planning Center did not answer (the church's organization).")
  try:
    found = [(workflow, planning_center.workflow_cards(workflow["id"])) for workflow in planning_center.workflows()]
  except planning_center.PlanningCenterProblem as problem:
    raise ImportProblem(str(problem)) from problem
  counts = {
    "workflows": len(found), "cards": 0, "added": 0, "updated": 0, "removed": 0, "not_connected": 0, "unassigned": 0,
  }
  with connect() as connection:
    accounts = _connected_accounts(connection, church)
    kept: list[tuple[int, str]] = []
    for workflow, cards in found:
      for card in cards:
        counts["cards"] += 1
        if not card["assignee_id"]:
          counts["unassigned"] += 1
          continue
        user_id = accounts.get(card["assignee_id"])
        if not user_id:
          counts["not_connected"] += 1
          continue
        kept.append((user_id, str(card["id"])))
        due = card["due_days_ago"]
        row = connection.execute(
          """INSERT INTO planning_center_workflow_cards
            (user_id, card_id, workflow_id, workflow_name, step_name, person_id, person_name, stage, overdue,
             snooze_until, due_days_ago, moved_to_step_at, card_created_at)
          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
          ON CONFLICT (user_id, card_id) DO UPDATE SET workflow_id = EXCLUDED.workflow_id,
            workflow_name = EXCLUDED.workflow_name, step_name = EXCLUDED.step_name, person_id = EXCLUDED.person_id,
            person_name = EXCLUDED.person_name, stage = EXCLUDED.stage, overdue = EXCLUDED.overdue,
            snooze_until = EXCLUDED.snooze_until, due_days_ago = EXCLUDED.due_days_ago,
            moved_to_step_at = EXCLUDED.moved_to_step_at, imported_at = now()
          RETURNING (xmax = 0)""",
          (
            user_id, str(card["id"]), str(workflow["id"]), workflow["name"][:NAME_LIMIT], card["step"][:NAME_LIMIT],
            card["person_id"], card["person_name"][:NAME_LIMIT], card["stage"][:40], card["overdue"],
            _time(card["snooze_until"]), int(due) if isinstance(due, (int, float)) else None,
            _time(card["moved_to_step_at"]), _time(card["created_at"]),
          ),
        ).fetchone()
        counts["added" if row[0] else "updated"] += 1
    rows = connection.execute("SELECT id, user_id, card_id FROM planning_center_workflow_cards").fetchall()
    wanted = set(kept)
    gone = [row[0] for row in rows if (row[1], row[2]) not in wanted]
    if gone:
      connection.execute("DELETE FROM planning_center_workflow_cards WHERE id = ANY(%s)", (gone,))
    counts["removed"] = len(gone)
  log.info("Workflow cards imported: %s", counts)
  return counts


def _due_label(row) -> str:
  """"Overdue by 3 days", "Due in 2 days", "Due today", "Snoozed until Dec 20", or ""."""
  snooze_until, due_days_ago, overdue, stage = row[7], row[8], row[6], row[5]
  if stage == "snoozed" and snooze_until:
    return f"Snoozed until {snooze_until.strftime('%b')} {snooze_until.day}"
  if due_days_ago is None:
    return "Overdue" if overdue else ""
  if due_days_ago > 0:
    days = due_days_ago
    return f"Overdue by {days} {'day' if days == 1 else 'days'}"
  if overdue:
    return "Overdue"
  if due_days_ago == 0:
    return "Due today"
  days = -due_days_ago
  return f"Due in {days} {'day' if days == 1 else 'days'}"


def member_cards(user_id: int) -> list[dict]:
  """The open workflow cards assigned to the member: overdue first, then by workflow and person. Each has id,
  workflow_name, step_name, person_name, due (words), overdue, snoozed and address (the workflow in Planning
  Center)."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, workflow_id, workflow_name, step_name, person_name, stage, overdue, snooze_until, due_days_ago
      FROM planning_center_workflow_cards WHERE user_id = %s
      ORDER BY overdue DESC, coalesce(due_days_ago, -100000) DESC, lower(workflow_name), lower(person_name), id""",
      (user_id,),
    ).fetchall()
  return [
    {
      "id": row[0],
      "workflow_name": row[2],
      "step_name": row[3],
      "person_name": row[4] or "Someone",
      "due": _due_label(row),
      "overdue": bool(row[6]) or (row[8] or 0) > 0,
      "snoozed": row[5] == "snoozed",
      "address": WORKFLOW_ADDRESS.format(workflow_id=row[1]) if row[1].isdigit() else "",
    }
    for row in rows
  ]
