"""Teams and Planning Center Services teams (2026-12-18, the owner's request: teams "almost identical to groups
(syncs, etc) but the planning center side will be teams", each with its positions and, per member, a multi-select of
the positions they hold on it). Works as planning_center_groups.py does for groups; read that module's notes first.

Which site teams go with which Planning Center team:
- every Planning Center team that is not archived has a site team of its own (member_groups.planning_center_team_id,
  kind 'team'): the one made from it before, else a new one (made_from_planning_center). A team made on the site is
  never taken for it because its name is the same (the owner's rule). Its name follows Planning Center's;
- a team made on the site may be linked to one of them on Change the team (member_groups.linked_planning_center_team_id,
  a drop-down). Teams that are neither are left alone.

Positions: the Planning Center team's positions are kept on the site team (and on the teams linked to it) by their
Planning Center id (team_positions.planning_center_position_id), never by name: added, renamed and put in Planning
Center's order, and deleted once Planning Center no longer has them. They are read only on the site. A team's own
positions (no Planning Center id) are the site's and never touched.

The import (import_teams = sync_teams: at the end of every finished sync): Planning Center to the site only, for every
team, adding only: each Planning Center team member with an open site account connected to them is added to the site
team unless they were taken off it on the site (group_member_removals), and given each position they hold there
(team_member_positions, from_planning_center) unless that position was taken off them on the site
(team_position_removals). Nobody and no position is ever taken off a site team. Planning Center's team leaders are
marked (group_members.planning_center_leader), shown beside the member; the team's leader on the site is its one
Drupal leader, as for groups. It makes no accounts and never writes to Planning Center.

Sync Team (sync_one_team, the button on one team's page): that site team and its Planning Center team only, both
ways, adding only. Planning Center to the site as the import, making the accounts of members who have none as the
sync makes them. The site to Planning Center: each connected member here who holds one of the team's Planning Center
positions on the site but not in Planning Center is given that position there
(planning_center.add_team_position_assignment; the owner approved it, 2026-12-18: "add missing position assignments
... never remove or change"), the only write to Planning Center. In Planning Center a person is on a team through a
position, so members here with none of its Planning Center positions are listed, not added; so are positions that are
the site's own, contacts and accounts not connected. A position that came from Planning Center (from_planning_center)
and is no longer held there is not put back: they gave it up in Planning Center.

Shares the group sync's lock (one group or team sync at a time, since both can make accounts); its own status file.
"""

import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pii
import planning_center
import planning_center_groups
import planning_center_login
from search import connect

log = logging.getLogger("planning_center_teams")

SYNC_LEADER_NAME = planning_center_groups.SYNC_LEADER_NAME
LOCK_NUMBER = planning_center_groups.LOCK_NUMBER
ML_DIRECTORY = Path(__file__).resolve().parent
STATUS_FILE = ML_DIRECTORY / "data" / "planning-center-team-sync.json"
LOG_FILE = ML_DIRECTORY / "data" / "planning-center-team-sync.log"
STARTING_SECONDS = planning_center_groups.STARTING_SECONDS

COUNT_NAMES = (
  "teams", "teams_created", "teams_renamed", "teams_had", "linked_teams", "members_added", "positions_added",
  "positions_renamed", "positions_removed", "member_positions_added", "leaders_marked", "not_connected",
  "accounts_created", "accounts_connected", "accounts_not_made", "added_to_planning_center", "not_in_planning_center",
  "left_in_planning_center", "not_added_to_planning_center",
)


class ImportProblem(Exception):
  pass


def service_type_names() -> dict[str, str]:
  """Planning Center's service types: id → name (read with the teams, to show beside each team's name)."""
  return {str(each["id"]): " ".join((each.get("name") or "").split()) for each in planning_center.service_types()}


def service_type_label(team: dict, names: dict[str, str]) -> str:
  """The name of a Planning Center team's service type, or of its service types joined with ", " for a shared team
  ('' when Planning Center names none). Planning Center may have teams of the same name in different service types
  (found 2026-12-18: two Communion teams, two Pulpit teams), so the lists show it after the team's name."""
  ids = team.get("service_type_ids") or ([team["service_type_id"]] if team.get("service_type_id") else [])
  found = [names[str(each)] for each in ids if names.get(str(each))]
  return ", ".join(dict.fromkeys(found))[:200]


def _site_team(connection, team: dict, owner_uid: int, owner_name: str, owner_email: str, counts: dict, service_type: str = "") -> int:
  """The site team of a Planning Center team: the one made from it before, else a new one. Its name and service type
  follow Planning Center's."""
  pc_id = str(team["id"])
  name = " ".join((team.get("name") or "").split())[:200] or f"Planning Center team {pc_id}"
  row = connection.execute("SELECT id, name FROM member_groups WHERE planning_center_team_id = %s", (pc_id,)).fetchone()
  if row:
    if row[1] != name:
      connection.execute("UPDATE member_groups SET name = %s WHERE id = %s", (name, row[0]))
      counts["teams_renamed"] += 1
    else:
      counts["teams_had"] += 1
    connection.execute("UPDATE member_groups SET planning_center_service_type = %s WHERE id = %s", (service_type, row[0]))
    return row[0]
  counts["teams_created"] += 1
  return connection.execute(
    """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, owner_email_lookup, planning_center_team_id,
      made_from_planning_center, kind, planning_center_service_type)
    VALUES (%s, %s, %s, %s, %s, %s, true, 'team', %s) RETURNING id""",
    (name, owner_uid, owner_name, pii.encrypt(owner_email), pii.email_lookup(owner_email), pc_id, service_type),
  ).fetchone()[0]


def _linked_teams(connection) -> list[tuple[int, str, str]]:
  """The teams made on the site and linked to a Planning Center team: (id, name, Planning Center team id)."""
  return [
    (row[0], row[1], str(row[2]))
    for row in connection.execute(
      """SELECT id, name, linked_planning_center_team_id FROM member_groups
      WHERE kind = 'team' AND planning_center_team_id IS NULL AND linked_planning_center_team_id IS NOT NULL ORDER BY id"""
    ).fetchall()
  ]


def _keep_positions(connection, site_id: int, positions: list[dict], counts: dict) -> dict[str, int]:
  """Keeps the team's Planning Center positions in step on the site team (by Planning Center id): answers Planning
  Center position id → site position id."""
  found = {
    row[1]: (row[0], row[2], row[3])
    for row in connection.execute(
      "SELECT id, planning_center_position_id, name, sequence FROM team_positions WHERE group_id = %s AND planning_center_position_id IS NOT NULL",
      (site_id,),
    ).fetchall()
  }
  mapping = {}
  for position in positions:
    pc_id = str(position["id"])
    name = " ".join((position.get("name") or "").split())[:120] or f"Position {pc_id}"
    sequence = int(position.get("sequence") or 0)
    if pc_id in found:
      position_id, old_name, old_sequence = found.pop(pc_id)
      if old_name != name or old_sequence != sequence:
        connection.execute("UPDATE team_positions SET name = %s, sequence = %s WHERE id = %s", (name, sequence, position_id))
        if old_name != name:
          counts["positions_renamed"] += 1
    else:
      position_id = connection.execute(
        "INSERT INTO team_positions (group_id, name, planning_center_position_id, sequence) VALUES (%s, %s, %s, %s) RETURNING id",
        (site_id, name, pc_id, sequence),
      ).fetchone()[0]
      counts["positions_added"] += 1
    mapping[pc_id] = position_id
  # Positions Planning Center no longer has go (with who held them on the site).
  for position_id, _, _ in found.values():
    connection.execute("DELETE FROM team_positions WHERE id = %s", (position_id,))
    counts["positions_removed"] += 1
  return mapping


def _give_positions(connection, site_id: int, assignments: list[tuple[str, str]], accounts: dict, mapping: dict, counts: dict) -> None:
  """Gives the team's members here the positions they hold in Planning Center, leaving out those taken off them on
  the site (team_position_removals). Never takes a position off."""
  members = {
    row[1]: row[0]
    for row in connection.execute(
      "SELECT id, user_id FROM group_members WHERE group_id = %s AND user_id IS NOT NULL", (site_id,),
    ).fetchall()
  }
  for person_id, pc_position_id in assignments:
    user_id = accounts.get(person_id)
    member_id = members.get(user_id)
    position_id = mapping.get(pc_position_id)
    if not (member_id and position_id):
      continue
    if connection.execute(
      "SELECT 1 FROM team_position_removals WHERE position_id = %s AND user_id = %s", (position_id, user_id),
    ).fetchone():
      continue
    added = connection.execute(
      """INSERT INTO team_member_positions (member_id, position_id, from_planning_center) VALUES (%s, %s, true)
      ON CONFLICT DO NOTHING RETURNING member_id""",
      (member_id, position_id),
    ).fetchone()
    if added:
      counts["member_positions_added"] += 1


def _mark_leaders(connection, site_id: int, leaders: set[str], accounts: dict, counts: dict) -> None:
  """Marks the members who lead the team in Planning Center (and unmarks those who no longer do: it is only shown)."""
  leader_users = [accounts[person_id] for person_id in leaders if person_id in accounts]
  connection.execute(
    "UPDATE group_members SET planning_center_leader = (user_id = ANY(%s)) WHERE group_id = %s AND user_id IS NOT NULL",
    (leader_users, site_id),
  )
  counts["leaders_marked"] += connection.execute(
    "SELECT count(*) FROM group_members WHERE group_id = %s AND planning_center_leader", (site_id,),
  ).fetchone()[0]


def _read_team(team_id: str) -> dict:
  """Everything the sync needs of one Planning Center team, read before anything is changed."""
  assignments = planning_center.team_position_assignments(team_id)
  member_ids = set(planning_center.team_member_ids(team_id)) | {person_id for person_id, _ in assignments}
  return {
    "positions": planning_center.team_positions(team_id),
    "assignments": assignments,
    "member_ids": member_ids,
    "leaders": set(planning_center.team_leader_ids(team_id)),
  }


def _bring_in(connection, site_id: int, site_name: str, found: dict, accounts: dict, counts: dict, problems: list) -> dict:
  """Planning Center to one site team: positions, members, their positions and the leaders. Answers the positions'
  mapping."""
  mapping = _keep_positions(connection, site_id, found["positions"], counts)
  wanted = {accounts[person_id] for person_id in found["member_ids"] if person_id in accounts}
  team_counts = {"members_added": 0}
  planning_center_groups._add_members(connection, site_id, wanted, team_counts, problems, site_name)
  counts["members_added"] += team_counts["members_added"]
  _give_positions(connection, site_id, found["assignments"], accounts, mapping, counts)
  _mark_leaders(connection, site_id, found["leaders"], accounts, counts)
  return mapping


def _locked(work):
  if not planning_center.is_configured():
    raise ImportProblem("Planning Center is not set up (Site settings, Planning Center).")
  church = planning_center_login._church_id()
  if not church:
    raise ImportProblem("Planning Center did not answer (the church's organization).")
  with connect() as lock:
    if not lock.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      raise ImportProblem("A group or team is being synced with Planning Center already; try again when that has finished.")
    try:
      return work(church)
    finally:
      lock.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))


def sync_teams(owner_uid: int = 0, owner_name: str = SYNC_LEADER_NAME, owner_email: str = "") -> dict:
  """Every Planning Center team to the site (the end of each finished sync): see the module's notes. Never writes to
  Planning Center and makes no accounts. Answers {counts, problems [{group, name, reason}]}; raises ImportProblem when
  Planning Center is not set up or does not answer while being read (then nothing was changed), or another run is
  going."""
  return _locked(lambda church: _sync(church, owner_uid, owner_name, owner_email))


def _sync(church, owner_uid, owner_name, owner_email) -> dict:
  counts = dict.fromkeys(COUNT_NAMES, 0)
  problems: list = []
  with connect() as connection:
    linked = _linked_teams(connection)
  try:
    found_teams = [team for team in planning_center.teams() if not team.get("archived")]
    type_names = service_type_names()
    # Every team is read before anything is changed, so a failure part way changes nothing.
    read = {team["id"]: _read_team(team["id"]) for team in found_teams}
  except planning_center.PlanningCenterProblem as problem:
    raise ImportProblem(str(problem)) from problem
  for site_id, site_name, pc_id in linked:
    if pc_id not in read:
      problems.append({"group": site_name, "name": "", "reason": "its Planning Center team is archived or no longer in Planning Center, so it was not synced"})
  linked = [each for each in linked if each[2] in read]
  with connect() as connection:
    accounts = planning_center_groups._connected_accounts(connection, church)
  everyone = {person_id for found in read.values() for person_id in found["member_ids"]}
  counts["not_connected"] = len(everyone - set(accounts))
  with connect() as connection:
    for team in found_teams:
      counts["teams"] += 1
      site_id = _site_team(connection, team, owner_uid, owner_name, owner_email, counts, service_type_label(team, type_names))
      _bring_in(connection, site_id, team.get("name") or "", read[team["id"]], accounts, counts, problems)
    for site_id, site_name, pc_id in linked:
      counts["linked_teams"] += 1
      _bring_in(connection, site_id, site_name, read[pc_id], accounts, counts, problems)
  log.info("Planning Center teams synced: %s", {key: value for key, value in counts.items() if value})
  return {"counts": counts, "problems": problems}


def import_teams(owner_uid: int = 0, owner_name: str = SYNC_LEADER_NAME, owner_email: str = "") -> dict:
  """Planning Center to the site only, with the accounts already there (the end of every finished sync)."""
  return sync_teams(owner_uid, owner_name, owner_email)


def tied_team(group_id: int) -> dict | None:
  """The site team with its Planning Center team: {id, name, planning_center_team_id, made_from_planning_center}, or
  None when it is not a team or tied to none."""
  with connect() as connection:
    row = connection.execute(
      "SELECT id, name, planning_center_team_id, linked_planning_center_team_id, kind FROM member_groups WHERE id = %s",
      (group_id,),
    ).fetchone()
  if not row or row[4] != "team" or not (row[2] or row[3]):
    return None
  return {"id": row[0], "name": row[1], "planning_center_team_id": str(row[2] or row[3]), "made_from_planning_center": bool(row[2])}


def sync_one_team(group_id: int) -> dict:
  """Sync Team: this site team and its Planning Center team, both ways, adding only, and nothing else (see the
  module's notes). Answers {counts, problems}."""
  return _locked(lambda church: _sync_one(church, group_id))


def _sync_one(church, group_id: int) -> dict:
  counts = dict.fromkeys(COUNT_NAMES, 0)
  problems: list = []
  tied = tied_team(group_id)
  if not tied:
    raise ImportProblem("This team is not tied to a Planning Center team (link one on Change the team).")
  pc_id, site_name = tied["planning_center_team_id"], tied["name"]
  try:
    team = next((each for each in planning_center.teams() if each["id"] == pc_id and not each.get("archived")), None)
    if team is None:
      raise ImportProblem("Its Planning Center team is archived or no longer in Planning Center, so it was not synced.")
    found = _read_team(pc_id)
    service_type = service_type_label(team, service_type_names())
    with connect() as connection:
      accounts = planning_center_groups._connected_accounts(connection, church)
    missing = found["member_ids"] - set(accounts)
    people = None
    if missing:
      import planning_center_sync
      people = planning_center_sync.everyone()
  except planning_center.PlanningCenterProblem as problem:
    raise ImportProblem(str(problem)) from problem
  counts["teams" if tied["made_from_planning_center"] else "linked_teams"] = 1
  if missing:
    planning_center_groups._make_accounts(missing, people, church, accounts, counts, problems)
  counts["not_connected"] = len(found["member_ids"] - set(accounts))
  with connect() as connection:
    if tied["made_from_planning_center"]:
      name = " ".join((team.get("name") or "").split())[:200]
      if name and name != site_name:
        connection.execute("UPDATE member_groups SET name = %s WHERE id = %s", (name, group_id))
        counts["teams_renamed"] = 1
        site_name = name
      connection.execute("UPDATE member_groups SET planning_center_service_type = %s WHERE id = %s", (service_type, group_id))
    _bring_in(connection, group_id, site_name, found, accounts, counts, problems)
  _add_to_planning_center(group_id, site_name, team, found, church, counts, problems)
  _update_expected(group_id, site_name, counts, problems)
  log.info("Planning Center team synced (site team %s): %s", group_id, {key: value for key, value in counts.items() if value})
  return {"counts": counts, "problems": problems}


def _add_to_planning_center(group_id: int, team_name: str, team: dict, found: dict, church: str, counts: dict, problems: list) -> None:
  """Gives the team's connected members here, in Planning Center, the team's Planning Center positions they hold on
  the site and not there. Nothing else is written."""
  held_there = set(found["assignments"])
  with connect() as connection:
    rows = connection.execute(
      """SELECT gm.id, gm.name, u.id, u.first_name, u.last_name, u.planning_center_person_id, u.planning_center_org_id,
        u.disabled_at IS NOT NULL
      FROM group_members gm LEFT JOIN users u ON u.id = gm.user_id WHERE gm.group_id = %s ORDER BY gm.id""",
      (group_id,),
    ).fetchall()
    positions_of: dict[int, list[tuple[str | None, str, bool]]] = {}
    for member_id, pc_position_id, position_name, from_planning_center in connection.execute(
      """SELECT tm.member_id, p.planning_center_position_id, p.name, tm.from_planning_center FROM team_member_positions tm
      JOIN team_positions p ON p.id = tm.position_id WHERE p.group_id = %s""",
      (group_id,),
    ).fetchall():
      positions_of.setdefault(member_id, []).append((pc_position_id, position_name, from_planning_center))
  for member_id, member_name, user_id, first_name, last_name, person_id, org_id, closed in rows:
    who = " ".join(part for part in (first_name or "", last_name or "") if part) or member_name or "A member"
    if user_id is None:
      counts["not_in_planning_center"] += 1
      problems.append({"group": team_name, "name": who, "reason": "not added in Planning Center: a contact without a site account"})
      continue
    if closed:
      continue
    if not person_id or str(org_id or "") != church:
      counts["not_in_planning_center"] += 1
      problems.append({"group": team_name, "name": who, "reason": "not added in Planning Center: their site account is not connected to Planning Center"})
      continue
    person_id = str(person_id)
    held = positions_of.get(member_id, [])
    if not any(pc_position for pc_position, _, _ in held) and person_id not in found["member_ids"]:
      counts["not_in_planning_center"] += 1
      problems.append({"group": team_name, "name": who, "reason": "not added in Planning Center: they hold none of the team's Planning Center positions here (a person is on a team there through a position)"})
      continue
    to_add = []
    for pc_position_id, position_name, from_planning_center in held:
      if pc_position_id is None:
        problems.append({"group": team_name, "name": who, "reason": f"“{position_name}” is the site's own position, so it is not in Planning Center"})
        continue
      if (person_id, pc_position_id) in held_there:
        continue
      if from_planning_center:
        # Held there once and given up there since: putting it back would undo that.
        counts["left_in_planning_center"] += 1
        continue
      to_add.append((pc_position_id, position_name))
    if not to_add:
      continue
    names = "“" + "”, “".join(name for _, name in to_add) + "”"
    if not team.get("service_type_id"):
      counts["not_added_to_planning_center"] += len(to_add)
      problems.append({"group": team_name, "name": who, "reason": f"{names} not added in Planning Center: Planning Center does not say which service type the team belongs to, so its positions cannot be given from here"})
      continue
    # Asked of the person too before adding (2026-12-18: Sync Team on Hospitality tried to add positions people
    # held and was refused "must exist" for people Services does not have): read only.
    try:
      own = planning_center.person_team_position_ids(person_id)
    except planning_center.PlanningCenterProblem:
      own = set()
    if own is None:
      counts["not_added_to_planning_center"] += len(to_add)
      problems.append({"group": team_name, "name": who, "reason": f"{names} not added in Planning Center: Planning Center Services has no person {person_id}, the Planning Center person this account is connected to (they may need adding to Services there, or the account may be connected to another Planning Center record of theirs)"})
      continue
    refused: dict[str, list[str]] = {}
    for pc_position_id, position_name in to_add:
      if str(pc_position_id) in own:
        held_there.add((person_id, pc_position_id))
        continue
      try:
        planning_center.add_team_position_assignment(team.get("service_type_id"), pc_position_id, person_id)
      except (planning_center.PlanningCenterProblem, TypeError, ValueError) as problem:
        counts["not_added_to_planning_center"] += 1
        if getattr(problem, "status", None) in (401, 403):
          problems.append({"group": team_name, "name": "", "reason": f"Planning Center refused adding positions, so no more were tried: {problem}"})
          return
        refused.setdefault(str(problem), []).append(position_name)
        continue
      held_there.add((person_id, pc_position_id))
      counts["added_to_planning_center"] += 1
    # One line a person and reason, not one a position.
    for reason, refused_names in refused.items():
      problems.append({"group": team_name, "name": who, "reason": "“" + "”, “".join(refused_names) + f"” not added in Planning Center: {reason}"})


# The Sync Team button: in the background, its progress and result in STATUS_FILE (the last run, with its group_id).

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


def status(group_id: int) -> dict:
  """For a team's Sync Team page: as planning_center_groups.status, about that team."""
  found = _read_status()
  running = planning_center_groups.is_running()
  if not found or found.get("group_id") != group_id:
    return {"state": "none", "other_running": running}
  if found.get("state") == "running" and not running:
    started = found.get("started_at") or ""
    try:
      age = (datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds()
    except ValueError:
      age = STARTING_SECONDS + 1
    if age > STARTING_SECONDS:
      found["state"] = "failed"
      found["error"] = "It stopped before it finished (the server may have restarted). Press Sync Team again."
  return found


def start_in_background(group_id: int, started_by: str) -> dict:
  """Starts Sync Team for one team in a process of its own and answers its status."""
  if not planning_center.is_configured():
    raise ImportProblem("Planning Center is not set up (Site settings, Planning Center).")
  if not tied_team(group_id):
    raise ImportProblem("This team is not tied to a Planning Center team (link one on Change the team).")
  if planning_center_groups.is_running():
    raise ImportProblem("A group or team is being synced with Planning Center already; try again when that has finished.")
  import planning_center_sync
  if planning_center_sync.is_running():
    raise ImportProblem("Sync with Planning Center is running; press Sync Team again once it has finished.")
  _write_status({"state": "running", "group_id": group_id, "started_at": datetime.now(timezone.utc).isoformat(), "started_by": started_by})
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log_file:
    process = subprocess.Popen(
      [sys.executable, str(ML_DIRECTORY / "scripts" / "manage_groups.py"), "run-planning-center-sync", f"--group={int(group_id)}"],
      cwd=str(ML_DIRECTORY), stdin=subprocess.PIPE, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
    )
  process.stdin.write(json.dumps({"started_by": started_by}).encode())
  process.stdin.close()
  return status(group_id)


def run_in_background(group_id: int, started_by: str) -> None:
  """The background process's work: Sync Team for one team, its result kept for the page."""
  started = _read_status()
  base = {"group_id": group_id, "started_at": started.get("started_at") or datetime.now(timezone.utc).isoformat(), "started_by": started_by}
  planning_center.set_pace(40, 20)
  try:
    result = sync_one_team(group_id)
  except ImportProblem as problem:
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": str(problem)})
    return
  except Exception:
    log.exception("Sync Team failed.")
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": "Something went wrong; it is in the server's log."})
    return
  _write_status({**base, "state": "finished", "finished_at": datetime.now(timezone.utc).isoformat(), "result": result, "summary": summary(result)})


def _update_expected(group_id: int, site_name: str, counts: dict, problems: list) -> None:
  """Sets the expected occurrences of this team's tasks from the people its coming plans need, as the main sync does
  for every task (2026-12-19, the owner pressed Sync Team on Greeters and expected it). Only reads from Planning
  Center; a failure is one problem line and never undoes the rest."""
  import planning_center_signups

  try:
    counts["expected_updated"] = planning_center_signups.update_expected(group_id)["updated"]
  except Exception as problem:  # noqa: BLE001 - the team is synced already
    log.warning("Expected occurrences not set for site team %s: %s", group_id, problem)
    problems.append({"group": site_name, "name": "", "reason": "the expected occurrences of its tasks could not be set from Planning Center"})


def summary(result: dict) -> str:
  """A few sentences for the team's Sync Team page."""
  counts = {name: 0 for name in COUNT_NAMES} | result["counts"]
  sentences = [
    f"To this team: {counts['members_added']} members added, {counts['member_positions_added']} positions given"
    + (f", {counts['positions_added']} positions added from Planning Center" if counts["positions_added"] else "")
    + (f", {counts['positions_removed']} positions gone from Planning Center removed" if counts["positions_removed"] else "")
    + (f", {counts['accounts_created']} site accounts made and {counts['accounts_connected']} connected for them" if counts["accounts_created"] or counts["accounts_connected"] else "")
    + ".",
  ]
  if counts["not_connected"]:
    sentences.append(f"{counts['not_connected']} people on the Planning Center team have no site account connected, so were not added.")
  sentences.append(
    f"To the Planning Center team: {counts['added_to_planning_center']} positions given"
    + (f", {counts['not_added_to_planning_center']} refused" if counts["not_added_to_planning_center"] else "")
    + (f", {counts['not_in_planning_center']} members left out (see below)" if counts["not_in_planning_center"] else "")
    + (f", {counts['left_in_planning_center']} not put back (given up in Planning Center)" if counts["left_in_planning_center"] else "")
    + "."
  )
  if result["counts"].get("expected_updated"):
    sentences.append(f"{result['counts']['expected_updated']} of this team's tasks now expect the people Planning Center needs.")
  return " ".join(sentences)
