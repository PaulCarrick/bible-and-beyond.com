"""Teams, their positions and Planning Center Services teams (groups.py, planning_center_teams.py). Planning Center
is faked; the database is real, with @pc-teams-test.example accounts, person ids from 992000001 and Planning Center
team ids from 992000101."""

import pytest

import groups
import pii
import pii_sql
import planning_center
import planning_center_login
import planning_center_teams
from search import connect

DOMAIN = "pc-teams-test.example"
PREFIX = "992000"
LEADER = f"leader@{DOMAIN}"


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE planning_center_team_id LIKE %s", (PREFIX + "%",))
    connection.execute("DELETE FROM member_groups WHERE name LIKE 'PC teams test %%'")
    connection.execute("DELETE FROM member_groups WHERE owner_email_lookup = %s", (pii.email_lookup(LEADER),))
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  fake = {"teams": [], "positions": {}, "assignments": {}, "members": {}, "leaders": {}, "added": [], "refuse": {}, "person_positions": {}}
  monkeypatch.setattr(planning_center, "teams", lambda *arguments, **options: fake["teams"])
  monkeypatch.setattr(planning_center, "service_types", lambda: [{"id": "55", "name": "Sunday Service"}, {"id": "56", "name": "Wednesday Night"}])
  monkeypatch.setattr(planning_center, "team_positions", lambda team_id: fake["positions"].get(team_id, []))
  monkeypatch.setattr(planning_center, "team_position_assignments", lambda team_id: fake["assignments"].get(team_id, []))
  monkeypatch.setattr(planning_center, "team_member_ids", lambda team_id: fake["members"].get(team_id, []))
  monkeypatch.setattr(planning_center, "team_leader_ids", lambda team_id: fake["leaders"].get(team_id, []))
  # A person's own positions in Services (None: Services has no such person).
  monkeypatch.setattr(planning_center, "person_team_position_ids", lambda person_id: fake["person_positions"].get(person_id, set()))

  def add_assignment(service_type_id, position_id, person_id):
    # Never Planning Center itself (it is live): the adds are only recorded, or refused as asked.
    if (position_id, person_id) in fake["refuse"]:
      raise planning_center.PlanningCenterProblem("Refused.", status=fake["refuse"][(position_id, person_id)])
    fake["added"].append((service_type_id, position_id, person_id))

  monkeypatch.setattr(planning_center, "add_team_position_assignment", add_assignment)
  monkeypatch.setattr(planning_center, "post", lambda *arguments, **options: pytest.fail("nothing else is sent"))
  monkeypatch.setattr(planning_center, "add_group_member", lambda *arguments: pytest.fail("no group writes"))
  _clean()
  yield fake
  _clean()


def account(name, person=None):
  with connect() as connection:
    return pii_sql.insert_user(
      connection, email=f"{name}@{DOMAIN}", first_name=name.title(), last_name="Test", password_hash="x",
      planning_center_person_id=(PREFIX + person) if person else None, planning_center_org_id="77" if person else None,
    )


def pc(number):
  return PREFIX + str(number)


def hospitality(fake):
  """A Planning Center team "Hospitality" with Greeter and Coffee, Ruth a Greeter and its leader, Sam both."""
  team = pc(101)
  fake["teams"] = [{"id": team, "name": "Hospitality", "service_type_id": "55", "archived": False, "sequence": 1}]
  fake["positions"][team] = [{"id": pc(201), "name": "Greeter", "sequence": 1}, {"id": pc(202), "name": "Coffee", "sequence": 2}]
  fake["assignments"][team] = [(pc("001"), pc(201)), (pc("002"), pc(201)), (pc("002"), pc(202))]
  fake["members"][team] = [pc("001"), pc("002")]
  fake["leaders"][team] = [pc("001")]
  return team


def site_team(pc_id):
  with connect() as connection:
    return connection.execute("SELECT id FROM member_groups WHERE planning_center_team_id = %s", (pc_id,)).fetchone()[0]


def positions_by_user(group_id):
  found = {}
  for member in groups.list_members(group_id):
    found[member["user_id"]] = sorted(position["name"] for position in member["positions"])
  return found


def test_teams_come_with_their_positions_members_and_leaders(faked):
  ruth, sam = account("ruth", "001"), account("sam", "002")
  team = hospitality(faked)
  result = planning_center_teams.import_teams()
  assert result["counts"]["teams_created"] == 1 and result["counts"]["positions_added"] == 2
  site_id = site_team(team)
  group = groups.get_group(site_id)
  assert group["kind"] == "team" and [position["name"] for position in group["positions"]] == ["Greeter", "Coffee"]
  assert positions_by_user(site_id) == {ruth: ["Greeter"], sam: ["Coffee", "Greeter"]}
  leaders = {member["user_id"]: member["planning_center_leader"] for member in groups.list_members(site_id)}
  assert leaders == {ruth: True, sam: False}
  # Teams stay out of the list of groups, and groups out of the teams'.
  assert site_id in [each["id"] for each in groups.list_groups(kind="team")]
  assert site_id not in [each["id"] for each in groups.list_groups(kind="group")]
  # Planning Center renames a position and drops the other: followed by id, never by name.
  faked["positions"][team] = [{"id": pc(201), "name": "Welcome", "sequence": 1}]
  faked["assignments"][team] = [(pc("001"), pc(201))]
  result = planning_center_teams.import_teams()
  assert result["counts"]["positions_renamed"] == 1 and result["counts"]["positions_removed"] == 1
  # Nobody is taken off; Sam keeps Welcome (they held it before), Coffee is gone with the position.
  assert positions_by_user(site_id) == {ruth: ["Welcome"], sam: ["Welcome"]}
  assert faked["added"] == []


def test_a_team_made_here_with_the_same_name_is_left_alone_until_linked(faked):
  account("ruth", "001")
  team = hospitality(faked)
  own = groups.save_group(None, {"name": "Hospitality", "kind": "team"}, 1, "Leader", LEADER)["id"]
  planning_center_teams.import_teams()
  assert site_team(team) != own and groups.list_members(own) == []
  choices = groups.planning_center_link_choices(kind="team")
  assert [choice["id"] for choice in choices["groups"]] == [team]
  groups.save_group(own, {"name": "Hospitality", "linked_planning_center_team_id": team}, 1, "Leader", LEADER)
  planning_center_teams.import_teams()
  assert [position["name"] for position in groups.get_group(own)["positions"]] == ["Greeter", "Coffee"]
  assert len(groups.list_members(own)) == 1
  # A group cannot take a team, nor a made-up id.
  plain = groups.save_group(None, {"name": "PC teams test group"}, 1, "Leader", LEADER)["id"]
  with pytest.raises(groups.GroupProblem):
    groups.save_group(plain, {"name": "PC teams test group", "linked_planning_center_team_id": team}, 1, "Leader", LEADER)
  with pytest.raises(groups.GroupProblem):
    groups.save_group(own, {"name": "Hospitality", "linked_planning_center_team_id": "nope"}, 1, "Leader", LEADER)


def test_a_position_taken_off_here_is_not_given_back_until_added_again(faked):
  ruth = account("ruth", "001")
  account("sam", "002")
  team = hospitality(faked)
  planning_center_teams.import_teams()
  site_id = site_team(team)
  ruth_member = next(member for member in groups.list_members(site_id) if member["user_id"] == ruth)
  groups.set_member_positions(site_id, ruth_member["id"], [])
  planning_center_teams.import_teams()
  assert positions_by_user(site_id)[ruth] == []
  greeter = next(position["id"] for position in groups.get_group(site_id)["positions"] if position["name"] == "Greeter")
  groups.set_member_positions(site_id, ruth_member["id"], [greeter])
  assert positions_by_user(site_id)[ruth] == ["Greeter"]


def test_a_teams_own_positions_are_kept_and_planning_centers_are_read_only(faked):
  own = groups.save_group(None, {"name": "PC teams test own", "kind": "team"}, 1, "Leader", LEADER)["id"]
  usher = groups.save_position(own, None, "Usher")
  assert groups.save_position(own, usher["id"], "Head usher")["name"] == "Head usher"
  with pytest.raises(groups.GroupProblem):
    groups.save_position(own, None, "head usher")
  ruth = account("ruth")
  groups.add_accounts(own, [ruth], position_ids=[usher["id"]])
  assert positions_by_user(own) == {ruth: ["Head usher"]}
  groups.delete_position(own, usher["id"])
  assert positions_by_user(own) == {ruth: []}
  # Groups have no positions.
  plain = groups.save_group(None, {"name": "PC teams test plain"}, 1, "Leader", LEADER)["id"]
  with pytest.raises(groups.GroupProblem):
    groups.save_position(plain, None, "Usher")
  # Planning Center's positions cannot be changed or deleted here.
  account("sam", "002")
  team = hospitality(faked)
  planning_center_teams.import_teams()
  greeter = groups.get_group(site_team(team))["positions"][0]
  assert greeter["from_planning_center"]
  with pytest.raises(groups.GroupProblem):
    groups.save_position(site_team(team), greeter["id"], "Door")
  with pytest.raises(groups.GroupProblem):
    groups.delete_position(site_team(team), greeter["id"])


def test_sync_team_adds_missing_positions_in_planning_center_and_nothing_else(faked):
  ruth, sam = account("ruth", "001"), account("sam", "002")
  amy = account("amy", "003")
  ben = account("ben")
  team = hospitality(faked)
  planning_center_teams.import_teams()
  site_id = site_team(team)
  positions = {position["name"]: position["id"] for position in groups.get_group(site_id)["positions"]}
  members = {member["user_id"]: member["id"] for member in groups.list_members(site_id)}
  # Ruth is given Coffee here; Amy (connected, not on the team there) is added with Greeter; Ben is not connected.
  groups.set_member_positions(site_id, members[ruth], [positions["Greeter"], positions["Coffee"]])
  groups.add_accounts(site_id, [amy], position_ids=[positions["Greeter"]])
  groups.add_accounts(site_id, [ben])
  # Sam gave up Coffee in Planning Center: it is not put back.
  faked["assignments"][team] = [(pc("001"), pc(201)), (pc("002"), pc(201))]
  result = planning_center_teams.sync_one_team(site_id)
  assert sorted(faked["added"]) == sorted([("55", pc(202), pc("001")), ("55", pc(201), pc("003"))])
  assert result["counts"]["added_to_planning_center"] == 2
  assert result["counts"]["left_in_planning_center"] == 1
  assert any("not connected" in problem["reason"] for problem in result["problems"])
  assert sam in positions_by_user(site_id)
  # A refused token stops the adds.
  faked["added"].clear()
  groups.set_member_positions(site_id, members[sam], [positions["Greeter"]])
  carl = account("carl", "004")
  groups.add_accounts(site_id, [carl], position_ids=[positions["Greeter"], positions["Coffee"]])
  faked["refuse"][(pc(201), pc("004"))] = 403
  result = planning_center_teams.sync_one_team(site_id)
  assert faked["added"] == [] or all(person != pc("004") for _, _, person in faked["added"])
  assert any("refused" in problem["reason"] for problem in result["problems"])


def test_sync_team_skips_positions_a_person_holds_and_people_services_does_not_have(faked):
  # Found 2026-12-18 on Hospitality: positions people held were sent again, and people Services does not have were
  # refused "must exist", one line a position.
  ruth, sam = account("ruth", "001"), account("sam", "002")
  amy = account("amy", "003")
  team = hospitality(faked)
  planning_center_teams.import_teams()
  site_id = site_team(team)
  positions = {position["name"]: position["id"] for position in groups.get_group(site_id)["positions"]}
  carl = account("carl", "004")
  groups.add_accounts(site_id, [amy], position_ids=[positions["Greeter"], positions["Coffee"]])
  groups.add_accounts(site_id, [carl], position_ids=[positions["Greeter"], positions["Coffee"]])
  # Carl holds Greeter in Planning Center though the team's list did not show it; Services has no Amy.
  faked["person_positions"][pc("004")] = {pc(201)}
  faked["person_positions"][pc("003")] = None
  result = planning_center_teams.sync_one_team(site_id)
  assert faked["added"] == [("55", pc(202), pc("004"))]
  amy_lines = [problem for problem in result["problems"] if problem["name"] == "Amy Test"]
  assert len(amy_lines) == 1
  assert "Greeter" in amy_lines[0]["reason"] and "Coffee" in amy_lines[0]["reason"] and "no person" in amy_lines[0]["reason"]
  assert result["counts"]["not_added_to_planning_center"] == 2
  assert result["counts"]["added_to_planning_center"] == 1
  assert ruth and sam


def test_planning_centers_refusal_names_its_field():
  class Answer:
    status_code = 422
    def json(self):
      return {"errors": [{"detail": "must exist", "source": {"parameter": "person"}}, {"detail": "Team position must exist", "source": {"pointer": "/data/relationships/team_position"}}]}
  assert planning_center._refusal(Answer()) == "person must exist; Team position must exist"


def test_sync_team_is_refused_for_a_team_tied_to_nothing_and_for_a_group(faked):
  own = groups.save_group(None, {"name": "PC teams test loose", "kind": "team"}, 1, "Leader", LEADER)["id"]
  with pytest.raises(planning_center_teams.ImportProblem):
    planning_center_teams.sync_one_team(own)
  plain = groups.save_group(None, {"name": "PC teams test plain group"}, 1, "Leader", LEADER)["id"]
  assert planning_center_teams.tied_team(plain) is None


def test_a_shared_team_takes_its_service_type_from_its_list_of_service_types():
  # Found 2026-12-18: a team shared by service types has no `service_type`, only `service_types`.
  assert planning_center._team_service_type({"relationships": {"service_type": "55"}}) == "55"
  assert planning_center._team_service_type({"relationships": {"service_types": ["66", "67"]}}) == "66"
  assert planning_center._team_service_type({"relationships": {}}) is None


def test_sync_team_says_why_when_planning_center_names_no_service_type(faked):
  ruth = account("ruth", "001")
  account("sam", "002")
  team = hospitality(faked)
  faked["teams"][0]["service_type_id"] = None
  planning_center_teams.import_teams()
  site_id = site_team(team)
  positions = {position["name"]: position["id"] for position in groups.get_group(site_id)["positions"]}
  members = {member["user_id"]: member["id"] for member in groups.list_members(site_id)}
  groups.set_member_positions(site_id, members[ruth], [positions["Greeter"], positions["Coffee"]])
  result = planning_center_teams.sync_one_team(site_id)
  assert faked["added"] == []
  assert result["counts"]["not_added_to_planning_center"] == 1
  assert any("service type" in problem["reason"] and "Coffee" in problem["reason"] for problem in result["problems"])
  assert not any("NoneType" in problem["reason"] for problem in result["problems"])


def test_every_member_can_be_given_every_position_of_the_team_on_the_site_only(faked):
  ruth, sam = account("ruth", "001"), account("sam", "002")
  team = hospitality(faked)
  planning_center_teams.import_teams()
  site_id = site_team(team)
  groups.save_position(site_id, None, "Setup")
  members = {member["user_id"]: member["id"] for member in groups.list_members(site_id)}
  # Sam gave up Coffee here; the button gives it back, as ticking it would.
  greeter = next(position["id"] for position in groups.get_group(site_id)["positions"] if position["name"] == "Greeter")
  groups.set_member_positions(site_id, members[sam], [greeter])
  result = groups.give_every_position(site_id)
  assert result == {"members": 2, "positions": 3, "added": 4}
  held = positions_by_user(site_id)
  assert sorted(held[ruth]) == sorted(held[sam]) == ["Coffee", "Greeter", "Setup"]
  assert faked["added"] == []
  assert groups.give_every_position(site_id)["added"] == 0


def test_teams_of_one_name_are_told_apart_by_their_service_type(faked):
  """Planning Center may have teams of one name in different service types (two Communion teams on the live site,
  2026-12-18): each is its own site team, never joined by name, and the lists show its service type after it."""
  import planning_center_signups

  sunday, wednesday, shared = pc(301), pc(302), pc(303)
  faked["teams"] = [
    {"id": sunday, "name": "Communion", "service_type_id": "55", "service_type_ids": ["55"], "archived": False},
    {"id": wednesday, "name": "Communion", "service_type_id": "56", "service_type_ids": ["56"], "archived": False},
    {"id": shared, "name": "PC teams test shared", "service_type_id": "55", "service_type_ids": ["55", "56"], "archived": False},
  ]
  faked["positions"][sunday] = [{"id": pc(401), "name": "Server", "sequence": 1}]
  faked["positions"][wednesday] = [{"id": pc(402), "name": "Server", "sequence": 1}]
  planning_center_teams.import_teams()
  sunday_id, wednesday_id, shared_id = site_team(sunday), site_team(wednesday), site_team(shared)
  assert len({sunday_id, wednesday_id, shared_id}) == 3
  # The team's own name is unchanged (Change the team edits it); the lists add the service type.
  assert groups.get_group(sunday_id)["name"] == "Communion"
  shown = {group["id"]: group["name"] for group in groups.list_groups(kind="team")}
  assert shown[sunday_id] == "Communion (Sunday Service)"
  assert shown[wednesday_id] == "Communion (Wednesday Night)"
  assert shown[shared_id] == "PC teams test shared (Sunday Service, Wednesday Night)"
  labels = {choice["team_id"]: choice["label"] for choice in planning_center_signups.position_choices()}
  assert labels[sunday_id] == "Communion (Sunday Service) – Server"
  assert labels[wednesday_id] == "Communion (Wednesday Night) – Server"
  links = {each["id"]: each["name"] for each in groups.planning_center_link_choices("team")["groups"]}
  assert links[wednesday] == "Communion (Wednesday Night)"
  # A later sync follows Planning Center when a team moves to another service type.
  faked["teams"][1]["service_type_ids"] = ["55"]
  planning_center_teams.import_teams()
  assert {group["id"]: group["name"] for group in groups.list_groups(kind="team")}[wednesday_id] == "Communion (Sunday Service)"
