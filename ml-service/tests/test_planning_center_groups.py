"""Groups imported from Planning Center (planning_center_groups.py) and the sync's import of them. Planning Center is
faked; the database is real, with @pc-groups-test.example accounts, person ids from 991000001 and Planning Center
group ids from 991000101."""

from datetime import datetime, timezone

import pytest

import groups
import pii_sql
import planning_center
import planning_center_groups
import planning_center_login
import planning_center_sync
from search import connect

DOMAIN = "pc-groups-test.example"
PREFIX = "991000"


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE planning_center_group_id LIKE %s", (PREFIX + "%",))
    connection.execute("DELETE FROM member_groups WHERE name LIKE 'PC groups test %%'")
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
    connection.execute("DELETE FROM planning_center_sync_state")


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  fake = {"groups": [], "members": {}, "added": [], "refuse": {}}
  monkeypatch.setattr(planning_center, "groups", lambda most=500: fake["groups"])

  def add_group_member(group_id, person_id):
    # Never Planning Center itself (it is live): the adds are only recorded, or refused as asked.
    if (group_id, person_id) in fake["refuse"]:
      raise planning_center.PlanningCenterProblem("Refused.", status=fake["refuse"][(group_id, person_id)])
    fake["added"].append((group_id, person_id))

  monkeypatch.setattr(planning_center, "add_group_member", add_group_member)
  monkeypatch.setattr(planning_center, "post", lambda *arguments, **options: pytest.fail("nothing else is sent"))
  monkeypatch.setattr(planning_center, "group_member_ids", lambda group_id: fake["members"].get(str(group_id), []))
  _clean()
  yield fake
  _clean()


def account(name, person=None, closed=False):
  with connect() as connection:
    return pii_sql.insert_user(
      connection, email=f"{name}@{DOMAIN}", first_name=name.title(), last_name="Test", password_hash="x",
      planning_center_person_id=(PREFIX + person) if person else None, planning_center_org_id="77" if person else None,
      disabled_at=pii_sql.Raw("now()") if closed else None,
    )


def pc_group(number, name, archived=False):
  return {"id": PREFIX + str(100 + number), "name": name, "archived": archived, "members_count": 0}


def site_group(name):
  with connect() as connection:
    row = connection.execute(
      "SELECT id, owner_uid, owner_name, planning_center_group_id FROM member_groups WHERE name = %s", (name,)
    ).fetchone()
  return row


def member_user_ids(group_id):
  with connect() as connection:
    return {row[0]: row[1] for row in connection.execute(
      "SELECT user_id, from_planning_center FROM group_members WHERE group_id = %s AND user_id IS NOT NULL", (group_id,)
    ).fetchall()}


def test_groups_are_made_with_their_connected_members_and_follow_planning_center(faked):
  ruth = account("ruth", "001")
  boaz = account("boaz", "002")
  closed = account("orpah", "003", closed=True)
  faked["groups"] = [pc_group(1, "PC groups test Deacons"), pc_group(2, "PC groups test Old", archived=True)]
  faked["members"] = {PREFIX + "101": [PREFIX + "001", PREFIX + "002", PREFIX + "003", PREFIX + "009"]}

  result = planning_center_groups.import_groups(5, "Pat Admin", f"pat@{DOMAIN}")

  assert result["counts"]["groups"] == 1
  assert result["counts"]["groups_created"] == 1
  assert result["counts"]["members_added"] == 2
  # The closed account and the person with no account are left out.
  assert result["counts"]["not_connected"] == 2
  made = site_group("PC groups test Deacons")
  assert made[1:] == (5, "Pat Admin", PREFIX + "101")
  # The Groups page lists it under Planning Center groups.
  assert groups.get_group(made[0])["planning_center_group_id"] == PREFIX + "101"
  assert member_user_ids(made[0]) == {ruth: True, boaz: True}
  assert site_group("PC groups test Old") is None
  assert closed not in member_user_ids(made[0])

  # Boaz leaves the group in Planning Center: he stays here (the sync only adds), a hand-added member stays, and the
  # name follows Planning Center. Nothing is sent to Planning Center by the import.
  naomi = account("naomi")
  groups.add_accounts(made[0], [naomi])
  faked["groups"] = [pc_group(1, "PC groups test Deacons Board")]
  faked["members"] = {PREFIX + "101": [PREFIX + "001"]}
  again = planning_center_groups.import_groups(9, "Someone Else", "")

  assert again["counts"]["groups_created"] == 0
  assert again["counts"]["groups_renamed"] == 1
  assert again["counts"]["members_added"] == 0
  renamed = site_group("PC groups test Deacons Board")
  # Same group, same leader.
  assert renamed[:3] == (made[0], 5, "Pat Admin")
  assert member_user_ids(made[0]) == {ruth: True, boaz: True, naomi: False}
  assert faked["added"] == []


def test_a_group_made_here_with_the_same_name_is_left_alone(faked):
  """The owner's rule, 2026-12-18: "don't assume because something has the same name that it is linked"."""
  ruth = account("ruth", "001")
  existing = groups.save_group(None, {"name": "PC groups test Ushers"}, 5, "Pat Admin", f"pat@{DOMAIN}")
  faked["groups"] = [pc_group(3, "PC groups test Ushers")]
  faked["members"] = {PREFIX + "103": [PREFIX + "001"]}

  result = planning_center_groups.import_groups()

  assert result["counts"]["groups_created"] == 1
  mine = groups.get_group(existing["id"])
  assert mine["planning_center_group_id"] is None
  assert mine["linked_planning_center_group_id"] is None
  assert member_user_ids(existing["id"]) == {}
  with connect() as connection:
    made = connection.execute(
      "SELECT id, made_from_planning_center FROM member_groups WHERE planning_center_group_id = %s", (PREFIX + "103",)
    ).fetchone()
  assert made[0] != existing["id"] and made[1] is True
  assert member_user_ids(made[0]) == {ruth: True}


def test_a_member_taken_off_here_is_not_put_back_until_added_again(faked):
  """The owner, 2026-12-18: "I might want to change members on FSB without changing planning center"."""
  ruth = account("ruth", "001")
  ushers = groups.save_group(None, {"name": "PC groups test Ushers"}, 5, "Pat Admin", f"pat@{DOMAIN}")
  faked["groups"] = [pc_group(3, "PC groups test Choir")]
  faked["members"] = {PREFIX + "103": [PREFIX + "001"]}
  planning_center_groups.import_groups()
  groups.save_group(ushers["id"], {"name": "PC groups test Ushers", "linked_planning_center_group_id": PREFIX + "103"}, 5, "Pat Admin", f"pat@{DOMAIN}")
  planning_center_groups.import_groups()
  imported = site_group("PC groups test Choir")[0]
  for group_id in (imported, ushers["id"]):
    assert member_user_ids(group_id) == {ruth: True}
    member = next(each for each in groups.list_members(group_id) if each["user_id"] == ruth)
    groups.remove_member(group_id, member["id"])

  planning_center_groups.import_groups()
  planning_center_groups.sync_one_group(ushers["id"])
  assert member_user_ids(imported) == {}
  assert member_user_ids(ushers["id"]) == {}
  # Nothing is taken off in Planning Center.
  assert faked["added"] == []

  groups.add_accounts(ushers["id"], [ruth])
  assert member_user_ids(ushers["id"]) == {ruth: False}


def test_nothing_changes_when_planning_center_does_not_answer(faked, monkeypatch):
  def refuse(group_id):
    raise planning_center.PlanningCenterProblem("Planning Center did not answer.")

  faked["groups"] = [pc_group(4, "PC groups test Choir")]
  monkeypatch.setattr(planning_center, "group_member_ids", refuse)
  with pytest.raises(planning_center_groups.ImportProblem):
    planning_center_groups.import_groups()
  assert site_group("PC groups test Choir") is None


def test_a_finished_sync_imports_the_groups_led_by_planning_center(faked, monkeypatch):
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: [])
  # No one is in People here, so the sync would disconnect Ruth as gone before the groups are imported.
  monkeypatch.setattr(planning_center_sync, "_gone", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_sync, "activity", lambda now: {"services": {}, "groups": {}, "groups_keys": {}, "events_by_group": {}})
  # The workflow cards imported after the groups are tested in test_planning_center_workflows.py.
  monkeypatch.setattr(
    planning_center_sync.planning_center_workflows, "import_cards", lambda: {"added": 0, "updated": 0, "removed": 0},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_songs, "sync_songs",
    lambda: {"counts": {"songs_added": 0, "arrangements_added": 0}, "problems": []},
  )
  # The teams imported after the groups are tested in test_planning_center_teams.py.
  monkeypatch.setattr(
    planning_center_sync.planning_center_teams, "import_teams",
    lambda *arguments: {"counts": {"teams_created": 0, "members_added": 0}, "problems": []},
  )
  ruth = account("ruth", "001")
  faked["groups"] = [pc_group(5, "PC groups test Greeters")]
  faked["members"] = {PREFIX + "105": [PREFIX + "001"]}

  result = planning_center_sync.run(now=datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc))

  assert result["finished"]
  assert result["counts"]["groups_created"] == 1
  assert result["counts"]["group_members_added"] == 1
  made = site_group("PC groups test Greeters")
  assert made[1:3] == (0, "Planning Center")
  assert member_user_ids(made[0]) == {ruth: True}


def test_a_site_group_can_be_linked_to_an_imported_planning_center_group(faked):
  """The group form's drop-down (2026-12-18): only groups imported from Planning Center are offered, none to start,
  a change without the field keeps the link, "" takes it off, and an imported group cannot be linked."""
  faked["groups"] = [pc_group(1, "PC groups test Choir")]
  planning_center_groups.import_groups(5, "Leader", "leader@" + DOMAIN)
  choices = groups.planning_center_link_choices()
  assert choices["set_up"] is True
  assert {"id": PREFIX + "101", "name": "PC groups test Choir"} in choices["groups"]

  made = groups.save_group(None, {"name": "PC groups test Ushers"}, 5, "Leader", "leader@" + DOMAIN)
  assert made["linked_planning_center_group_id"] is None
  linked = groups.save_group(made["id"], {"name": "PC groups test Ushers", "linked_planning_center_group_id": PREFIX + "101"}, 5, "Leader", "leader@" + DOMAIN)
  assert linked["linked_planning_center_group_id"] == PREFIX + "101"
  assert linked["linked_planning_center_group_name"] == "PC groups test Choir"
  kept = groups.save_group(made["id"], {"name": "PC groups test Ushers"}, 5, "Leader", "leader@" + DOMAIN)
  assert kept["linked_planning_center_group_id"] == PREFIX + "101"
  with pytest.raises(groups.GroupProblem):
    groups.save_group(made["id"], {"name": "PC groups test Ushers", "linked_planning_center_group_id": PREFIX + "999"}, 5, "Leader", "leader@" + DOMAIN)
  imported = site_group("PC groups test Choir")
  with pytest.raises(groups.GroupProblem):
    groups.save_group(imported[0], {"name": "PC groups test Choir", "linked_planning_center_group_id": PREFIX + "101"}, 5, "Leader", "leader@" + DOMAIN)
  cleared = groups.save_group(made["id"], {"name": "PC groups test Ushers", "linked_planning_center_group_id": ""}, 5, "Leader", "leader@" + DOMAIN)
  assert cleared["linked_planning_center_group_id"] is None


def test_sync_group_adds_both_ways_for_that_group_only_and_never_takes_anyone_off(faked):
  """Sync Group on one group (2026-12-18): Planning Center's connected members are added to that group here, and its
  connected members who are not in its Planning Center group are added there. No other group, on either side, is
  touched, and nobody is taken off."""
  ruth = account("ruth", "001")
  boaz = account("boaz", "002")
  naomi = account("naomi", "003")
  orpah = account("orpah")  # not connected
  faked["groups"] = [pc_group(1, "PC groups test Deacons"), pc_group(2, "PC groups test Choir")]
  faked["members"] = {PREFIX + "101": [PREFIX + "001"], PREFIX + "102": [PREFIX + "002"]}
  planning_center_groups.import_groups(5, "Pat Admin", f"pat@{DOMAIN}")
  deacons = site_group("PC groups test Deacons")[0]
  choir = site_group("PC groups test Choir")[0]

  # Added here by hand: Naomi (connected), Orpah (not connected) and a contact to the Deacons; Naomi to the Choir.
  groups.add_accounts(deacons, [naomi, orpah])
  groups.add_member(deacons, {"email": f"contact@{DOMAIN}", "name": "A Contact"})
  groups.add_accounts(choir, [naomi])
  # A group made on the site, linked to the Choir, with Ruth in it.
  ushers = groups.save_group(None, {"name": "PC groups test Ushers", "linked_planning_center_group_id": PREFIX + "102"},
                             5, "Pat Admin", f"pat@{DOMAIN}")["id"]
  groups.add_accounts(ushers, [ruth])
  # Planning Center has since changed both groups: Boaz joined the Deacons, Ruth joined the Choir.
  faked["members"] = {PREFIX + "101": [PREFIX + "001", PREFIX + "002"], PREFIX + "102": [PREFIX + "002", PREFIX + "001"]}

  result = planning_center_groups.sync_one_group(deacons)

  # Only the Deacons, both ways.
  assert faked["added"] == [(PREFIX + "101", PREFIX + "003")]
  assert member_user_ids(deacons) == {ruth: True, boaz: True, naomi: False, orpah: False}
  assert member_user_ids(choir) == {boaz: True, naomi: False}
  assert member_user_ids(ushers) == {ruth: False}
  assert result["counts"]["groups"] == 1
  assert result["counts"]["added_to_planning_center"] == 1
  assert result["counts"]["not_in_planning_center"] == 2
  reasons = {(each["group"], each["name"]): each["reason"] for each in result["problems"]}
  assert "not connected" in reasons[("PC groups test Deacons", "Orpah Test")]
  assert "contact" in reasons[("PC groups test Deacons", "A Contact")]

  # A site group linked to the Choir: only it and the Choir in Planning Center.
  faked["added"].clear()
  linked = planning_center_groups.sync_one_group(ushers)
  assert linked["counts"]["linked_groups"] == 1
  assert faked["added"] == []  # Ruth is in the Choir there already
  assert member_user_ids(ushers) == {ruth: False, boaz: True}
  assert member_user_ids(choir) == {boaz: True, naomi: False}

  # Ruth left the Deacons in Planning Center: she stays here and is not put back there.
  faked["members"] = {PREFIX + "101": [PREFIX + "002", PREFIX + "003"], PREFIX + "102": [PREFIX + "002"]}
  again = planning_center_groups.sync_one_group(deacons)
  assert faked["added"] == []
  assert again["counts"]["left_in_planning_center"] == 1
  assert ruth in member_user_ids(deacons)

  # The import at the end of every sync never sends anything to Planning Center.
  planning_center_groups.import_groups()
  assert faked["added"] == []

  # A group tied to no Planning Center group cannot be synced.
  other = groups.save_group(None, {"name": "PC groups test Other"}, 5, "Pat Admin", f"pat@{DOMAIN}")["id"]
  with pytest.raises(planning_center_groups.ImportProblem, match="not tied"):
    planning_center_groups.sync_one_group(other)


def test_a_refusal_is_listed_and_a_refused_token_stops_the_adds(faked):
  ruth = account("ruth", "001")
  boaz = account("boaz", "002")
  faked["groups"] = [pc_group(1, "PC groups test Deacons")]
  faked["members"] = {PREFIX + "101": []}
  planning_center_groups.import_groups()
  deacons = site_group("PC groups test Deacons")[0]
  groups.add_accounts(deacons, [ruth, boaz])

  faked["refuse"] = {(PREFIX + "101", PREFIX + "001"): 422}
  result = planning_center_groups.sync_one_group(deacons)
  assert faked["added"] == [(PREFIX + "101", PREFIX + "002")]
  assert result["counts"]["not_added_to_planning_center"] == 1

  faked["added"].clear()
  faked["refuse"] = {(PREFIX + "101", PREFIX + "001"): 403}
  result = planning_center_groups.sync_one_group(deacons)
  assert faked["added"] == []
  assert any("no more were tried" in each["reason"] for each in result["problems"])


def test_sync_group_makes_the_accounts_of_its_members_who_have_none(faked, monkeypatch):
  people = [
    {"id": PREFIX + "001", "name": "Ruth Test", "active": True, "child": False},
    {"id": PREFIX + "002", "name": "Little One", "active": True, "child": True},
    {"id": PREFIX + "003", "name": "Gone Person", "active": False, "child": False},
    {"id": PREFIX + "004", "name": "Other Group", "active": True, "child": False},
  ]
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: people)
  monkeypatch.setattr(planning_center_sync, "_index", lambda found: ({}, {}))
  made = {}

  def account_for(person, *arguments):
    made[person["id"]] = account("ruth", person["id"][len(PREFIX):])
    return "created", made[person["id"]]

  monkeypatch.setattr(planning_center_sync, "_account_for", account_for)
  faked["groups"] = [pc_group(1, "PC groups test Deacons"), pc_group(2, "PC groups test Choir")]
  faked["members"] = {PREFIX + "101": [], PREFIX + "102": []}
  planning_center_groups.import_groups()
  faked["members"] = {PREFIX + "101": [PREFIX + "001", PREFIX + "002", PREFIX + "003"], PREFIX + "102": [PREFIX + "004"]}
  deacons = site_group("PC groups test Deacons")[0]

  result = planning_center_groups.sync_one_group(deacons)

  # Only the Deacons' members: not the Choir's.
  assert list(made) == [PREFIX + "001"]
  assert result["counts"]["accounts_created"] == 1
  assert result["counts"]["accounts_not_made"] == 2
  assert member_user_ids(deacons) == {made[PREFIX + "001"]: True}
  assert member_user_ids(site_group("PC groups test Choir")[0]) == {}


def test_one_sync_at_a_time_and_the_button_runs_in_the_background(faked, monkeypatch, tmp_path):
  faked["groups"] = [pc_group(1, "PC groups test Deacons")]
  planning_center_groups.import_groups()
  deacons = site_group("PC groups test Deacons")[0]
  with connect() as holder:
    holder.execute("SELECT pg_advisory_lock(%s)", (planning_center_groups.LOCK_NUMBER,))
    try:
      with pytest.raises(planning_center_groups.ImportProblem, match="already"):
        planning_center_groups.sync_one_group(deacons)
      assert planning_center_groups.is_running()
    finally:
      holder.execute("SELECT pg_advisory_unlock(%s)", (planning_center_groups.LOCK_NUMBER,))

  monkeypatch.setattr(planning_center_groups, "STATUS_FILE", tmp_path / "status.json")
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: [])
  monkeypatch.setattr(planning_center_sync, "is_running", lambda: True)
  with pytest.raises(planning_center_groups.ImportProblem, match="Sync with Planning Center is running"):
    planning_center_groups.start_in_background(deacons, "Pat Admin")
  assert planning_center_groups.status(deacons) == {"state": "none", "other_running": False}

  planning_center_groups.run_in_background(deacons, "Pat Admin")
  finished = planning_center_groups.status(deacons)
  assert finished["state"] == "finished"
  assert finished["group_id"] == deacons
  assert "To the Planning Center group: 0 members added" in finished["summary"]
  # Another group's page shows nothing of it.
  assert planning_center_groups.status(deacons + 1)["state"] == "none"
