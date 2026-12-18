"""Groups and Planning Center Groups: the import (2026-12-18, the owner's request: "add importing groups from planning
center ... add it to the sync and add a button in groups that says import from planning center that just imports the
groups") and the two-way Sync Groups (the same day: "Add a button Sync Groups to the Group Admin page. When clicked it
will do a two way sync with very specific limitations").

Which site groups go with which Planning Center group:
- every Planning Center group that is not archived has a site group of its own (member_groups.planning_center_group_id):
  the one made from it before, else one site group with the same name (any case) that is not tied to another
  Planning Center group, else a new one. Its name follows Planning Center's; its notes, description, leader,
  schedules and messages are the site's own and never touched;
- a site group made on the site may also be linked to one of them on Change the group
  (member_groups.linked_planning_center_group_id, migration 133). Site groups that are neither are left alone.

Planning Center to the site (import_groups: at the end of every finished sync; and sync_groups, the Sync Groups
button): each Planning Center member with an open site account connected to them in the church's organization is
added to the site group (marked from_planning_center) when not in it already. Only adds (the owner's choice,
2026-12-18): nobody is taken off a site group, whoever left it in Planning Center. The button also makes the accounts
of members who have none, as the sync makes them (planning_center_sync._account_for: an unconnected account that is
theirs is connected, else a new one with nothing emailed); inactive people, children, closed accounts and people with
no free email address or cell phone are left out and listed.

The site to Planning Center (sync_groups with to_planning_center, the button only): each member of the site group
whose account is connected to a Planning Center person who is not in the Planning Center group is added to it there
as a plain member (planning_center.add_group_member), the only write to Planning Center. No person, group or
membership there is ever changed or removed. Left out: contacts and accounts not connected to Planning Center
(listed), closed accounts, and members who came from Planning Center (from_planning_center) and are no longer in the
group there: they left it in Planning Center, and putting them back would undo that.

A new group needs a leader on the site (a Drupal user): the button makes the administrator who pressed it the leader;
the sync, which no one is pressing, gives new groups the leader "Planning Center" (no Drupal user, uid 0), so Website
administrators see them and choose a leader with Change the group. Its emails' Reply-To is then the site's own
address.

One at a time (advisory lock LOCK_NUMBER), the button's run in the background (start_in_background), its progress and
result in STATUS_FILE for the Drupal page.
"""

import json
import logging
import os
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pii
import planning_center
import planning_center_login
from groups import MAX_MEMBERS
from search import connect

log = logging.getLogger("planning_center_groups")

SYNC_LEADER_NAME = "Planning Center"
# Only one group import or Sync Groups at a time (a Postgres advisory lock number; the sync uses 7281007).
LOCK_NUMBER = 7281009
ML_DIRECTORY = Path(__file__).resolve().parent
STATUS_FILE = ML_DIRECTORY / "data" / "planning-center-group-sync.json"
LOG_FILE = ML_DIRECTORY / "data" / "planning-center-group-sync.log"
# A run just started may not hold the lock yet.
STARTING_SECONDS = 120

COUNT_NAMES = (
  "groups", "groups_created", "groups_matched", "groups_renamed", "groups_had", "linked_groups", "members_added",
  "not_connected", "accounts_created", "accounts_connected", "accounts_not_made", "added_to_planning_center",
  "not_in_planning_center", "left_in_planning_center", "not_added_to_planning_center",
)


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
    """SELECT id FROM member_groups
    WHERE planning_center_group_id IS NULL AND linked_planning_center_group_id IS NULL AND lower(name) = lower(%s)
    ORDER BY id""",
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


def _linked_groups(connection) -> list[tuple[int, str, str]]:
  """The site groups made on the site and linked to a Planning Center group: (id, name, Planning Center group id)."""
  return [
    (row[0], row[1], str(row[2]))
    for row in connection.execute(
      """SELECT id, name, linked_planning_center_group_id FROM member_groups
      WHERE planning_center_group_id IS NULL AND linked_planning_center_group_id IS NOT NULL ORDER BY id"""
    ).fetchall()
  ]


def _add_members(connection, group_id: int, wanted_user_ids: set[int], counts: dict, problems: list, group_name: str) -> None:
  """Adds the accounts not in the group yet. Never takes anyone off (the owner's choice, 2026-12-18)."""
  present = {
    row[0] for row in connection.execute(
      "SELECT user_id FROM group_members WHERE group_id = %s AND user_id IS NOT NULL", (group_id,),
    ).fetchall()
  }
  room = MAX_MEMBERS - connection.execute("SELECT count(*) FROM group_members WHERE group_id = %s", (group_id,)).fetchone()[0]
  new = sorted(wanted_user_ids - present)
  if len(new) > room:
    problems.append({
      "group": group_name, "name": "",
      "reason": f"a group can have at most {MAX_MEMBERS} members; {len(new) - max(room, 0)} were not added",
    })
    new = new[:max(room, 0)]
  for user_id in new:
    connection.execute(
      """INSERT INTO group_members (group_id, user_id, stop_token, from_planning_center) VALUES (%s, %s, %s, true)
      ON CONFLICT DO NOTHING""",
      (group_id, user_id, secrets.token_urlsafe(24)),
    )
    counts["members_added"] += 1


def _make_accounts(missing: set[str], people: list[dict], church: str, accounts: dict, counts: dict, problems: list) -> None:
  """The accounts of Planning Center group members who have none connected, as the sync makes them; each one made or
  connected is added to accounts. Those left out are listed."""
  import planning_center_sync
  from site_users import UserProblem

  people_by_id = {each["id"]: each for each in people}
  by_email, by_phone = planning_center_sync._index(people)
  now, used = datetime.now(timezone.utc), set()
  for person_id in sorted(missing, key=lambda each: int(each) if each.isdigit() else 0):
    person = people_by_id.get(person_id)
    if not person:
      reason = "not found in Planning Center People"
    elif not person["active"]:
      reason = "inactive in Planning Center"
    elif person["child"]:
      reason = "a child in Planning Center"
    else:
      try:
        outcome, user_id = planning_center_sync._account_for(person, people_by_id, by_email, by_phone, church, now, False, used)
      except (UserProblem, planning_center_login.PlanningCenterLoginProblem) as problem:
        outcome, user_id = f"not made: {problem}", None
      if outcome in ("had", "connected", "created") and user_id:
        accounts[person_id] = user_id
        if outcome != "had":
          counts["accounts_created" if outcome == "created" else "accounts_connected"] += 1
        continue
      reason = planning_center_sync.REASONS.get(outcome, outcome)
    counts["accounts_not_made"] += 1
    problems.append({"group": "", "name": (person or {}).get("name") or f"Planning Center person {person_id}", "reason": f"no site account: {reason}"})


def _add_to_planning_center(pairs: list[tuple[str, int, str]], members_of: dict, church: str, counts: dict, problems: list) -> None:
  """Adds the site group's connected members who are not in the Planning Center group to it there. Nothing else."""
  # One set per Planning Center group, shared by the site groups tied to it, so nobody is added there twice.
  in_groups = {pc_id: set(person_ids) for pc_id, person_ids in members_of.items()}
  for pc_id, site_id, group_name in pairs:
    in_planning_center = in_groups.setdefault(pc_id, set())
    with connect() as connection:
      rows = connection.execute(
        """SELECT gm.name, gm.from_planning_center, u.id, u.first_name, u.last_name, u.planning_center_person_id,
          u.planning_center_org_id, u.disabled_at IS NOT NULL
        FROM group_members gm LEFT JOIN users u ON u.id = gm.user_id
        WHERE gm.group_id = %s ORDER BY gm.id""",
        (site_id,),
      ).fetchall()
    for member_name, from_planning_center, user_id, first_name, last_name, person_id, org_id, closed in rows:
      who = " ".join(part for part in (first_name or "", last_name or "") if part) or member_name or "A member"
      if user_id is None:
        counts["not_in_planning_center"] += 1
        problems.append({"group": group_name, "name": who, "reason": "not added in Planning Center: a contact without a site account"})
        continue
      if closed:
        continue
      if not person_id or str(org_id or "") != church:
        counts["not_in_planning_center"] += 1
        problems.append({"group": group_name, "name": who, "reason": "not added in Planning Center: their site account is not connected to Planning Center"})
        continue
      person_id = str(person_id)
      if person_id in in_planning_center:
        continue
      if from_planning_center:
        # They came from this Planning Center group and have left it there since: putting them back would undo that.
        counts["left_in_planning_center"] += 1
        continue
      try:
        planning_center.add_group_member(pc_id, person_id)
      except planning_center.PlanningCenterProblem as problem:
        counts["not_added_to_planning_center"] += 1
        if problem.status in (401, 403):
          problems.append({"group": group_name, "name": "", "reason": f"Planning Center refused adding members, so no more were tried: {problem}"})
          return
        problems.append({"group": group_name, "name": who, "reason": f"not added in Planning Center: {problem}"})
        continue
      in_planning_center.add(person_id)
      counts["added_to_planning_center"] += 1


def sync_groups(owner_uid: int = 0, owner_name: str = SYNC_LEADER_NAME, owner_email: str = "",
                to_planning_center: bool = False, make_accounts: bool = False) -> dict:
  """Planning Center's groups to the site (always) and, with to_planning_center, the site's members to Planning Center
  (see the module's notes). make_accounts: members without a connected account get one, as the sync makes them.
  owner_*: the leader of the groups it makes. Answers {counts, problems [{group, name, reason}]}; raises ImportProblem
  when Planning Center is not set up or does not answer while being read (then nothing was changed), or another run
  is going."""
  if not planning_center.is_configured():
    raise ImportProblem("Planning Center is not set up (Site settings, Planning Center).")
  church = planning_center_login._church_id()
  if not church:
    raise ImportProblem("Planning Center did not answer (the church's organization).")
  with connect() as lock:
    if not lock.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      raise ImportProblem("The groups are being synced with Planning Center already; try again when that has finished.")
    try:
      return _sync(church, owner_uid, owner_name, owner_email, to_planning_center, make_accounts)
    finally:
      lock.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))


def _sync(church, owner_uid, owner_name, owner_email, to_planning_center, make_accounts) -> dict:
  counts = dict.fromkeys(COUNT_NAMES, 0)
  problems: list = []
  with connect() as connection:
    linked = _linked_groups(connection)
  try:
    found = [group for group in planning_center.groups() if not group.get("archived")]
    found_ids = {str(group["id"]) for group in found}
    # Every group's members (and, for new accounts, everyone in People) are read before anything is changed, so a
    # failure part way changes nothing.
    members_of = {str(group["id"]): planning_center.group_member_ids(group["id"]) for group in found}
    people = None
    if make_accounts:
      import planning_center_sync
      people = planning_center_sync.everyone()
  except planning_center.PlanningCenterProblem as problem:
    raise ImportProblem(str(problem)) from problem
  for site_id, site_name, pc_id in linked:
    if pc_id not in found_ids:
      problems.append({"group": site_name, "name": "", "reason": "its Planning Center group is archived or no longer in Planning Center, so it was not synced"})
  linked = [each for each in linked if each[2] in found_ids]
  with connect() as connection:
    accounts = _connected_accounts(connection, church)
  everyone_in_groups = {person_id for person_ids in members_of.values() for person_id in person_ids}
  if make_accounts:
    _make_accounts(everyone_in_groups - set(accounts), people, church, accounts, counts, problems)
  counts["not_connected"] = len(everyone_in_groups - set(accounts))
  pairs: list[tuple[str, int, str]] = []
  with connect() as connection:
    for group in found:
      counts["groups"] += 1
      pc_id = str(group["id"])
      site_id = _site_group(connection, group, owner_uid, owner_name, owner_email, counts)
      wanted = {accounts[person_id] for person_id in members_of[pc_id] if person_id in accounts}
      _add_members(connection, site_id, wanted, counts, problems, group.get("name") or "")
      pairs.append((pc_id, site_id, group.get("name") or ""))
    for site_id, site_name, pc_id in linked:
      counts["linked_groups"] += 1
      wanted = {accounts[person_id] for person_id in members_of[pc_id] if person_id in accounts}
      _add_members(connection, site_id, wanted, counts, problems, site_name)
      pairs.append((pc_id, site_id, site_name))
  if to_planning_center:
    _add_to_planning_center(pairs, members_of, church, counts, problems)
  log.info("Planning Center groups synced: %s", {key: value for key, value in counts.items() if value})
  return {"counts": counts, "problems": problems}


def import_groups(owner_uid: int = 0, owner_name: str = SYNC_LEADER_NAME, owner_email: str = "") -> dict:
  """Planning Center to the site only, with the accounts already there (the end of every finished sync, which has
  made and connected the accounts it could)."""
  return sync_groups(owner_uid, owner_name, owner_email)


# The Sync Groups button: in the background, its progress and result kept in STATUS_FILE.

def _write_status(status: dict) -> None:
  STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
  waiting = STATUS_FILE.with_suffix(".tmp")
  waiting.write_text(json.dumps(status))
  os.replace(waiting, STATUS_FILE)


def _read_status() -> dict:
  try:
    return json.loads(STATUS_FILE.read_text())
  except (OSError, ValueError):
    return {}


def is_running() -> bool:
  """A group import or Sync Groups holds the lock now."""
  with connect() as connection:
    free = connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]
    if free:
      connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return not free


def status() -> dict:
  """For the Groups page: {state: none|running|finished|failed, started_at, finished_at, started_by, result, summary,
  error}."""
  found = _read_status()
  if not found:
    return {"state": "none"}
  if found.get("state") == "running" and not is_running():
    started = found.get("started_at") or ""
    try:
      age = (datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds()
    except ValueError:
      age = STARTING_SECONDS + 1
    if age > STARTING_SECONDS:
      found["state"] = "failed"
      found["error"] = "It stopped before it finished (the server may have restarted). Press Sync Groups again."
  return found


def start_in_background(owner_uid: int, owner_name: str, owner_email: str) -> dict:
  """Starts Sync Groups (both ways, making accounts) in a process of its own and answers its status."""
  if not planning_center.is_configured():
    raise ImportProblem("Planning Center is not set up (Site settings, Planning Center).")
  if is_running():
    raise ImportProblem("The groups are being synced with Planning Center already.")
  import planning_center_sync
  if planning_center_sync.is_running():
    raise ImportProblem("Sync with Planning Center is running; press Sync Groups again once it has finished.")
  _write_status({"state": "running", "started_at": datetime.now(timezone.utc).isoformat(), "started_by": owner_name})
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log_file:
    process = subprocess.Popen(
      [sys.executable, str(ML_DIRECTORY / "scripts" / "manage_groups.py"), "run-planning-center-sync", f"--owner={int(owner_uid)}"],
      cwd=str(ML_DIRECTORY), stdin=subprocess.PIPE, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
    )
  # The leader's name and address go on its standard input, never as arguments.
  process.stdin.write(json.dumps({"owner_name": owner_name, "owner_email": owner_email}).encode())
  process.stdin.close()
  return status()


def run_in_background(owner_uid: int, owner_name: str, owner_email: str) -> None:
  """The background process's work: Sync Groups both ways, its result kept for the page."""
  started = _read_status()
  base = {"started_at": started.get("started_at") or datetime.now(timezone.utc).isoformat(), "started_by": owner_name}
  # Within Planning Center's request limit (shared with the site's pages), as the sync does.
  planning_center.set_pace(40, 20)
  try:
    result = sync_groups(owner_uid, owner_name, owner_email, to_planning_center=True, make_accounts=True)
  except ImportProblem as problem:
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": str(problem)})
    return
  except Exception:
    log.exception("Sync Groups failed.")
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": "Something went wrong; it is in the server's log."})
    return
  _write_status({
    **base, "state": "finished", "finished_at": datetime.now(timezone.utc).isoformat(), "result": result,
    "summary": summary(result),
  })


def summary(result: dict) -> str:
  """A few sentences for the admin page."""
  counts = {name: 0 for name in COUNT_NAMES} | result["counts"]
  sentences = [
    f"{counts['groups']} groups in Planning Center ({counts['groups_created']} made here, {counts['groups_matched']} "
    f"matched to a group here by name) and {counts['linked_groups']} site groups linked to one.",
    f"To the site: {counts['members_added']} members added to groups"
    + (f", {counts['accounts_created']} site accounts made and {counts['accounts_connected']} connected for them" if counts["accounts_created"] or counts["accounts_connected"] else "")
    + ".",
  ]
  if counts["not_connected"]:
    sentences.append(f"{counts['not_connected']} people in Planning Center groups have no site account connected, so were not added.")
  if counts["added_to_planning_center"] or counts["not_added_to_planning_center"] or counts["not_in_planning_center"] or counts["left_in_planning_center"]:
    sentences.append(
      f"To Planning Center: {counts['added_to_planning_center']} members added to groups there"
      + (f", {counts['not_added_to_planning_center']} refused" if counts["not_added_to_planning_center"] else "")
      + (f", {counts['not_in_planning_center']} left out (contacts or accounts not connected)" if counts["not_in_planning_center"] else "")
      + (f", {counts['left_in_planning_center']} not put back (they left the group in Planning Center)" if counts["left_in_planning_center"] else "")
      + "."
    )
  return " ".join(sentences)
