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
  fake = {"groups": [], "members": {}}
  monkeypatch.setattr(planning_center, "groups", lambda most=500: fake["groups"])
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

  # Boaz leaves the group in Planning Center, a hand-added member stays, and the name follows Planning Center.
  naomi = account("naomi")
  groups.add_accounts(made[0], [naomi])
  faked["groups"] = [pc_group(1, "PC groups test Deacons Board")]
  faked["members"] = {PREFIX + "101": [PREFIX + "001"]}
  again = planning_center_groups.import_groups(9, "Someone Else", "")

  assert again["counts"]["groups_created"] == 0
  assert again["counts"]["groups_renamed"] == 1
  assert again["counts"]["members_removed"] == 1
  renamed = site_group("PC groups test Deacons Board")
  # Same group, same leader.
  assert renamed[:3] == (made[0], 5, "Pat Admin")
  assert member_user_ids(made[0]) == {ruth: True, naomi: False}


def test_a_group_made_here_with_the_same_name_is_used(faked):
  ruth = account("ruth", "001")
  existing = groups.save_group(None, {"name": "PC groups test Ushers"}, 5, "Pat Admin", f"pat@{DOMAIN}")
  faked["groups"] = [pc_group(3, "pc groups test ushers")]
  faked["members"] = {PREFIX + "103": [PREFIX + "001"]}

  result = planning_center_groups.import_groups()

  assert result["counts"]["groups_matched"] == 1
  assert result["counts"]["groups_created"] == 0
  with connect() as connection:
    linked = connection.execute(
      "SELECT planning_center_group_id FROM member_groups WHERE id = %s", (existing["id"],)
    ).fetchone()[0]
  assert linked == PREFIX + "103"
  assert member_user_ids(existing["id"]) == {ruth: True}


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
