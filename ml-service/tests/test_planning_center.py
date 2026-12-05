"""The Planning Center client (planning_center.py). Planning Center is faked."""

import httpx
import pytest

import planning_center
import service_settings

ROOT = planning_center.API_ADDRESS


class Answer:
  def __init__(self, status, body=None, headers=None):
    self.status_code = status
    self._body = body
    self.headers = headers or {}

  def json(self):
    return self._body


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
  planning_center._cache.clear()
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  yield
  planning_center._cache.clear()


def person(person_id, first, last, email_ids, phone_ids):
  return {
    "type": "Person", "id": person_id, "attributes": {"first_name": first, "last_name": last, "name": f"{first} {last}", "status": "active"},
    "relationships": {
      "emails": {"data": [{"type": "Email", "id": each} for each in email_ids]},
      "phone_numbers": {"data": [{"type": "PhoneNumber", "id": each} for each in phone_ids]},
    },
  }


def test_people_pages_are_followed_with_the_token_and_contacts_picked(monkeypatch):
  calls = []

  def fake_get(address, params=None, auth=None, headers=None, timeout=None):
    calls.append((address, params, auth, headers))
    if address == f"{ROOT}/people/v2/people":
      return Answer(200, {
        "data": [person("1", "Ruth", "Moab", ["e1", "e2"], ["p1"])],
        "included": [
          {"type": "Email", "id": "e1", "attributes": {"address": "old@example.org", "primary": False}},
          {"type": "Email", "id": "e2", "attributes": {"address": "ruth@example.org", "primary": True}},
          {"type": "PhoneNumber", "id": "p1", "attributes": {"number": "(555) 201-4567", "primary": True}},
        ],
        "links": {"next": f"{ROOT}/people/v2/people?offset=100"},
      })
    return Answer(200, {"data": [person("2", "Boaz", "Bethlehem", [], [])], "links": {}})

  monkeypatch.setattr(httpx, "get", fake_get)
  found = planning_center.people("ru")
  assert [each["name"] for each in found] == ["Ruth Moab", "Boaz Bethlehem"]
  assert found[0]["email"] == "ruth@example.org" and found[0]["phone"] == "(555) 201-4567" and found[1]["email"] == ""
  assert calls[0][1]["where[search_name_or_email]"] == "ru" and calls[0][1]["per_page"] == 100
  assert calls[0][2] == ("test-app", "test-secret") and "User-Agent" in calls[0][3]
  assert calls[1][0].endswith("offset=100") and calls[1][1] is None
  count = len(calls)
  planning_center.people("ru")
  assert len(calls) == count


def test_groups_members_and_schedules(monkeypatch):
  answers = {
    f"{ROOT}/groups/v2/groups": {"data": [{"type": "Group", "id": "7", "attributes": {"name": "Greeters", "memberships_count": 2}, "relationships": {"group_type": {"data": {"type": "GroupType", "id": "3"}}}}]},
    f"{ROOT}/groups/v2/groups/7/memberships": {
      "data": [{"type": "Membership", "id": "m1", "attributes": {"role": "leader"}, "relationships": {"person": {"data": {"type": "Person", "id": "1"}}}}],
      "included": [{"type": "Person", "id": "1", "attributes": {"first_name": "Ruth", "last_name": "Moab", "email_address": "ruth@example.org"}}],
    },
    f"{ROOT}/services/v2/service_types": {"data": [{"type": "ServiceType", "id": "5", "attributes": {"name": "Sunday"}}]},
    f"{ROOT}/services/v2/service_types/5/plans": {"data": [{"type": "Plan", "id": "9", "attributes": {"title": "", "dates": "December 7, 2026", "sort_date": "2026-12-07T10:00:00Z"}}]},
    f"{ROOT}/services/v2/service_types/5/plans/9/team_members": {
      "data": [
        {"type": "PlanPerson", "id": "a", "attributes": {"name": "Ruth Moab", "status": "C", "team_position_name": "Greeter"}, "relationships": {"person": {"data": {"type": "Person", "id": "1"}}, "team": {"data": {"type": "Team", "id": "t"}}}},
        {"type": "PlanPerson", "id": "b", "attributes": {"name": "Boaz Bethlehem", "status": "D", "decline_reason": "Away"}, "relationships": {"person": {"data": {"type": "Person", "id": "2"}}, "team": {"data": {"type": "Team", "id": "t"}}}},
      ],
      "included": [{"type": "Team", "id": "t", "attributes": {"name": "Hospitality"}}],
    },
  }
  monkeypatch.setattr(httpx, "get", lambda address, **options: Answer(200, answers[address]))
  assert planning_center.groups() == [{"id": "7", "name": "Greeters", "description": "", "members_count": 2, "group_type_id": "3", "archived": False}]
  assert planning_center.group_members("7")[0] | {"joined_at": None} == {
    "person_id": "1", "role": "leader", "first_name": "Ruth", "last_name": "Moab", "email": "ruth@example.org", "phone": "", "joined_at": None,
  }
  assert planning_center.service_types() == [{"id": "5", "name": "Sunday"}]
  assert planning_center.upcoming_plans("5")[0]["dates"] == "December 7, 2026"
  scheduled = planning_center.plan_team_members("5", "9")
  assert [(each["name"], each["team"], each["status"]) for each in scheduled] == [("Ruth Moab", "Hospitality", "confirmed"), ("Boaz Bethlehem", "Hospitality", "declined")]
  assert scheduled[1]["decline_reason"] == "Away"


def test_refusals_are_explained_other_hosts_refused_and_no_token_asks_nothing(monkeypatch):
  monkeypatch.setattr(httpx, "get", lambda *arguments, **options: Answer(401))
  with pytest.raises(planning_center.PlanningCenterProblem, match="did not accept") as raised:
    planning_center.organization()
  assert raised.value.status == 401
  with pytest.raises(planning_center.PlanningCenterProblem, match="Only Planning Center"):
    planning_center.get("https://example.org/steal")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "")
  monkeypatch.setattr(httpx, "get", lambda *arguments, **options: pytest.fail("Planning Center was asked"))
  assert not planning_center.is_configured()
  with pytest.raises(planning_center.PlanningCenterProblem, match="No Planning Center"):
    planning_center.groups()
  assert service_settings.SETTINGS["planning_center_secret"][1] is True


def fake_people(monkeypatch, records):
  """People's search answers these records: (id, first, last, email or "", phone or "")."""
  data, included = [], []
  for person_id, first, last, email, phone in records:
    data.append(person(person_id, first, last, [f"e{person_id}"] if email else [], [f"p{person_id}"] if phone else []))
    if email:
      included.append({"type": "Email", "id": f"e{person_id}", "attributes": {"address": email, "primary": True}})
    if phone:
      included.append({"type": "PhoneNumber", "id": f"p{person_id}", "attributes": {"number": phone, "primary": True}})
  monkeypatch.setattr(httpx, "get", lambda *arguments, **keywords: Answer(200, {"data": data, "included": included, "links": {}}))


def test_a_person_is_found_by_full_name_only_when_the_name_matches_exactly(monkeypatch):
  fake_people(monkeypatch, [("1", "Ruth", "Moab", "ruth@example.org", "(555) 201-4567"), ("2", "Ruthie", "Moabite", "other@example.org", "")])
  found = planning_center.find_by_full_name("  ruth   MOAB ")
  assert (found["first_name"], found["email"], found["phone"], found["matches"]) == ("Ruth", "ruth@example.org", "(555) 201-4567", 1)
  with pytest.raises(planning_center.PlanningCenterProblem, match="No one named “Ruth Moa”"):
    planning_center.find_by_full_name("Ruth Moa")
  with pytest.raises(planning_center.PlanningCenterProblem, match="full name"):
    planning_center.find_by_full_name("   ")


def test_people_with_the_same_name_are_one_when_their_records_say_the_same(monkeypatch):
  fake_people(monkeypatch, [("1", "Ruth", "Moab", "Ruth@Example.org", "(555) 201-4567"), ("2", "ruth", "moab", "ruth@example.org", "+1 555-201-4567")])
  found = planning_center.find_by_full_name("Ruth Moab")
  assert found["matches"] == 2 and found["email"] == "Ruth@Example.org"
  planning_center._cache.clear()
  fake_people(monkeypatch, [("1", "Ruth", "Moab", "ruth@example.org", ""), ("2", "Ruth", "Moab", "ruth.moab@example.org", "")])
  with pytest.raises(planning_center.PlanningCenterProblem, match="2 people named “Ruth Moab” and their records differ"):
    planning_center.find_by_full_name("Ruth Moab")


def test_a_person_with_no_email_or_phone_has_nothing_to_import(monkeypatch):
  fake_people(monkeypatch, [("1", "Boaz", "Bethlehem", "", "")])
  with pytest.raises(planning_center.PlanningCenterProblem, match="no email address or phone number"):
    planning_center.find_by_full_name("Boaz Bethlehem")
  planning_center._cache.clear()
  fake_people(monkeypatch, [("1", "Boaz", "Bethlehem", "", "(555) 201-9999")])
  assert planning_center.find_by_full_name("Boaz Bethlehem")["phone"] == "(555) 201-9999"


def test_the_tool_says_when_the_person_already_has_a_site_account(monkeypatch):
  import importlib.util
  from pathlib import Path

  import pii_sql
  from search import connect

  spec = importlib.util.spec_from_file_location("import_tool", Path(__file__).resolve().parent.parent / "scripts" / "import_from_planning_center.py")
  tool = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(tool)
  address = "naomi@planning-center-test.example"
  with connect() as connection:
    pii_sql.delete_users(connection, "%@planning-center-test.example")
  try:
    fake_people(monkeypatch, [("1", "Naomi", "Moab", address, "")])
    answer = tool.look_up("Naomi Moab")
    assert answer["existing_user_id"] is None and answer["person"]["email"] == address
    with connect() as connection:
      user_id = pii_sql.insert_user(connection, email=address, password_hash="x")
    assert tool.look_up("Naomi Moab")["existing_user_id"] == user_id
  finally:
    with connect() as connection:
      pii_sql.delete_users(connection, "%@planning-center-test.example")


def test_a_misspelt_first_name_lists_everyone_with_that_last_name(monkeypatch):
  fake_people(monkeypatch, [
    ("1", "Virginia", "Carrick", "v@example.org", ""), ("2", "Paul", "Carrick", "paul@example.org", ""),
    ("3", "paul", "CARRICK", "Paul@Example.org", ""), ("4", "Sam", "Carrick", "", ""), ("5", "Ruth", "Moab", "ruth@example.org", ""),
  ])
  with pytest.raises(planning_center.NoOneByThatName) as raised:
    planning_center.find_by_full_name("Pual Carrick")
  listed = raised.value.suggestions
  assert [(each["first_name"], each["matches"], each["can_import"]) for each in listed] == [("Paul", 2, True), ("Sam", 1, False), ("Virginia", 1, True)]
  planning_center._cache.clear()
  fake_people(monkeypatch, [("1", "Ann", "van Dyke", "ann@example.org", "")])
  with pytest.raises(planning_center.NoOneByThatName) as raised:
    planning_center.find_by_full_name("Anne Van Dyke")
  assert raised.value.suggestions[0]["first_name"] == "Ann"
  with pytest.raises(planning_center.NoOneByThatName) as raised:
    planning_center.find_by_full_name("Carrick")
  assert raised.value.suggestions == []


def test_the_tool_offers_the_people_with_that_last_name(monkeypatch):
  import importlib.util
  from pathlib import Path

  spec = importlib.util.spec_from_file_location("import_tool", Path(__file__).resolve().parent.parent / "scripts" / "import_from_planning_center.py")
  tool = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(tool)
  fake_people(monkeypatch, [("1", "Paul", "Carrick", "paul@planning-center-test.example", ""), ("2", "Jane", "Carrick", "", "")])
  answer = tool.look_up("Pual Carrick")
  assert answer["person"] is None and "No one named “Pual Carrick”" in answer["message"]
  assert [(each["name"], each["can_import"], each["existing_user_id"]) for each in answer["suggestions"]] == [("Jane Carrick", False, None), ("Paul Carrick", True, None)]
  planning_center._cache.clear()
  fake_people(monkeypatch, [("1", "Ruth", "Moab", "ruth@example.org", "")])
  with pytest.raises(planning_center.NoOneByThatName):
    tool.look_up("Pual Carrick")


def test_find_shows_everyone_with_the_full_name_else_everyone_with_the_last_name(monkeypatch):
  import importlib.util
  from pathlib import Path

  spec = importlib.util.spec_from_file_location("import_tool", Path(__file__).resolve().parent.parent / "scripts" / "import_from_planning_center.py")
  tool = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(tool)
  fake_people(monkeypatch, [
    ("1", "Ruth", "Moab", "ruth@example.org", ""), ("2", "Ruth", "Moab", "ruth.moab@example.org", ""),
    ("3", "Naomi", "Moab", "", ""), ("4", "Boaz", "Bethlehem", "boaz@example.org", ""),
  ])
  # Several with the full name, even with different details, are all shown (the import would refuse).
  answer = tool.show("ruth moab")
  assert answer["exact"] is True and [each["email"] for each in answer["people"]] == ["ruth.moab@example.org", "ruth@example.org"]
  answer = tool.show("Rtuh Moab")
  assert answer["exact"] is False and [each["first_name"] for each in answer["people"]] == ["Naomi", "Ruth", "Ruth"]
  with pytest.raises(planning_center.NoOneByThatName, match="no one with that last name"):
    tool.show("Ruth Nobody")


def test_find_with_one_word_shows_everyone_whose_first_or_last_name_it_is_but_the_import_does_not(monkeypatch):
  fake_people(monkeypatch, [
    ("1", "Paul", "Carrick", "paul@example.org", ""), ("2", "Ann", "Paul", "ann@example.org", ""),
    ("3", "Pauline", "Moab", "pauline@example.org", ""), ("4", "Ruth", "Moab", "ruth@example.org", ""),
  ])
  found = planning_center.find_matches("  PAUL ")
  assert found["one_name"] is True and found["total"] == 2
  assert [each["first_name"] for each in found["people"]] == ["Ann", "Paul"]
  with pytest.raises(planning_center.NoOneByThatName, match="first or last name “Zed”"):
    planning_center.find_matches("Zed")
  with pytest.raises(planning_center.NoOneByThatName) as raised:
    planning_center.find_by_full_name("Paul")
  assert raised.value.suggestions == []
