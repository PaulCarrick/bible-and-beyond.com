"""Groups imported from Planning Center (added 2026-12-18 at the owner's request: "add importing groups from
planning center ... add it to the sync and add a button in groups that says import from planning center that just
imports the groups").

import_groups() reads the church's groups in Planning Center Groups (planning_center.groups) and, for each one that
is not archived:
- finds the site group made from it before (member_groups.planning_center_group_id), else one site group with the
  same name (any case) that is not tied to another Planning Center group, else makes a new one. Its name follows
  Planning Center's; its notes, description, leader, schedules and messages are the site's own and never touched;
- adds as members the site accounts connected to its Planning Center members (users.planning_center_person_id in
  the church's organization; open accounts only), marked from_planning_center;
- takes off the members it added before who are no longer in the group in Planning Center. Members added on the
  site (by hand, by membership, contacts) are never taken off, and nothing is deleted when Planning Center does
  not answer.

People in Planning Center without a connected site account are not added (the sync makes and connects their
accounts first, then imports the groups). Archived groups are left out, and a site group made from one that is
archived or gone in Planning Center is kept as it is.

A new group needs a leader on the site (a Drupal user): the Groups page's button makes the administrator who
pressed it the leader; the sync, which no one is pressing, gives new groups the leader "Planning Center" (no
Drupal user, uid 0), so Website administrators see them and choose a leader with Change the group. Its emails'
Reply-To is then the site's own address.
"""

import logging
import secrets

import pii
import planning_center
import planning_center_login
from groups import MAX_MEMBERS
from search import connect

log = logging.getLogger("planning_center_groups")

SYNC_LEADER_NAME = "Planning Center"


class ImportProblem(Exception):
  pass


def _connected_accounts(connection, church: str) -> dict[str, int]:
  """Planning Center person id → the open site account connected to them."""
  rows = connection.execute(
    """SELECT planning_center_person_id, id FROM users
    WHERE planning_center_person_id IS NOT NULL AND planning_center_org_id = %s AND disabled_at IS NULL""",
    (church,),
  ).fetchall()
  return {str(row[0]): row[1] for row in rows}


def _site_group(connection, group: dict, owner_uid: int, owner_name: str, owner_email: str, counts: dict) -> int:
  """The site group of a Planning Center group: found, matched by name, or made. Its name follows Planning Center's."""
  pc_id = str(group["id"])
  name = " ".join((group.get("name") or "").split())[:200] or f"Planning Center group {pc_id}"
  row = connection.execute("SELECT id, name FROM member_groups WHERE planning_center_group_id = %s", (pc_id,)).fetchone()
  if row:
    if row[1] != name:
      connection.execute("UPDATE member_groups SET name = %s WHERE id = %s", (name, row[0]))
      counts["groups_renamed"] += 1
    else:
      counts["groups_had"] += 1
    return row[0]
  same_name = connection.execute(
    "SELECT id FROM member_groups WHERE planning_center_group_id IS NULL AND lower(name) = lower(%s) ORDER BY id",
    (name,),
  ).fetchall()
  if len(same_name) == 1:
    connection.execute("UPDATE member_groups SET planning_center_group_id = %s WHERE id = %s", (pc_id, same_name[0][0]))
    counts["groups_matched"] += 1
    return same_name[0][0]
  counts["groups_created"] += 1
  return connection.execute(
    """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, owner_email_lookup, planning_center_group_id)
    VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
    (name, owner_uid, owner_name, pii.encrypt(owner_email), pii.email_lookup(owner_email), pc_id),
  ).fetchone()[0]


def _members(connection, group_id: int, wanted_user_ids: set[int], counts: dict, problems: list, group_name: str) -> None:
  rows = connection.execute(
    "SELECT id, user_id, from_planning_center FROM group_members WHERE group_id = %s", (group_id,),
  ).fetchall()
  present = {row[1] for row in rows if row[1] is not None}
  for member_id, user_id, from_pc in rows:
    if from_pc and user_id not in wanted_user_ids:
      connection.execute("DELETE FROM group_members WHERE id = %s", (member_id,))
      counts["members_removed"] += 1
  room = MAX_MEMBERS - connection.execute("SELECT count(*) FROM group_members WHERE group_id = %s", (group_id,)).fetchone()[0]
  new = sorted(wanted_user_ids - present)
  if len(new) > room:
    problems.append({"group": group_name, "reason": f"a group can have at most {MAX_MEMBERS} members; {len(new) - max(room, 0)} were not added"})
    new = new[:max(room, 0)]
  for user_id in new:
    connection.execute(
      """INSERT INTO group_members (group_id, user_id, stop_token, from_planning_center) VALUES (%s, %s, %s, true)
      ON CONFLICT DO NOTHING""",
      (group_id, user_id, secrets.token_urlsafe(24)),
    )
    counts["members_added"] += 1


def import_groups(owner_uid: int = 0, owner_name: str = SYNC_LEADER_NAME, owner_email: str = "") -> dict:
  """Imports every group that is not archived (see the module's notes). owner_*: the leader of the groups it makes.
  Answers {counts, problems [{group, reason}]}; raises ImportProblem when Planning Center is not set up or does
  not answer (then nothing was changed)."""
  if not planning_center.is_configured():
    raise ImportProblem("Planning Center is not set up (Site settings, Planning Center).")
  church = planning_center_login._church_id()
  if not church:
    raise ImportProblem("Planning Center did not answer (the church's organization).")
  try:
    found = [group for group in planning_center.groups() if not group.get("archived")]
    # Every group's members are read before anything is changed, so a failure part way changes nothing.
    members_of = {str(group["id"]): planning_center.group_member_ids(group["id"]) for group in found}
  except planning_center.PlanningCenterProblem as problem:
    raise ImportProblem(str(problem)) from problem
  counts = dict.fromkeys(
    ("groups", "groups_created", "groups_matched", "groups_renamed", "groups_had", "members_added", "members_removed",
     "not_connected"), 0,
  )
  problems: list = []
  with connect() as connection:
    accounts = _connected_accounts(connection, church)
    for group in found:
      counts["groups"] += 1
      group_id = _site_group(connection, group, owner_uid, owner_name, owner_email, counts)
      person_ids = members_of[str(group["id"])]
      wanted = {accounts[person_id] for person_id in person_ids if person_id in accounts}
      counts["not_connected"] += sum(1 for person_id in set(person_ids) if person_id not in accounts)
      _members(connection, group_id, wanted, counts, problems, group.get("name") or "")
  log.info("Planning Center groups imported: %s", {key: value for key, value in counts.items() if value})
  return {"counts": counts, "problems": problems}


def summary(result: dict) -> str:
  """One sentence for the admin page."""
  counts = result["counts"]
  words = [
    f"{counts['groups']} groups in Planning Center",
    f"{counts['groups_created']} made",
    f"{counts['groups_matched']} matched to a group already here by name",
    f"{counts['members_added']} members added",
    f"{counts['members_removed']} taken off (no longer in the group in Planning Center)",
  ]
  sentence = "Imported: " + ", ".join(words) + "."
  if counts["not_connected"]:
    sentence += f" {counts['not_connected']} memberships were left out: those people have no site account connected to Planning Center yet."
  return sentence
