"""Who may see the Prayer Chain's requests, and which are shown (planning_center_prayers.py). Every condition must be
true; anything else shows nothing. Planning Center is faked and the requests are made up; the database is real, with
@pc-prayers-test.example accounts."""

import pytest
from fastapi.testclient import TestClient

import main
import pii_sql
import planning_center
import planning_center_login
import planning_center_prayers
from search import connect

DOMAIN = "pc-prayers-test.example"
PERSON = "993000001"
SOMEONE_ELSE = "993000002"
MEALS_SUBSCRIBED = "773484"
PASTORS_ONLY = "299675"


def _clean():
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


def field_row(value="true", person=PERSON, field=planning_center_prayers.SUBSCRIBED_FIELD_ID):
  return {"id": "1", "value": value, "relationships": {"customizable": person, "field_definition": field}}


def note(number, text, date, category=planning_center_prayers.PRAYER_CHAIN_CATEGORY_ID):
  return {
    "id": str(number), "note": text, "note_category_id": category, "person_id": PERSON, "display_date": date,
    "created_at": date, "relationships": {"person": PERSON},
  }


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  """Planning Center with one active person on the Prayer Chain and one request; "asked" lists what was read."""
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  fake = {
    "asked": [], "status": "active", "fields": [field_row()], "problem": "",
    "notes": [note(1, "A made-up request", "2026-12-01T00:00:00Z")],
  }

  def person(person_id):
    fake["asked"].append(("person", person_id))
    if fake["problem"] == "person":
      raise planning_center.PlanningCenterProblem("No answer.")
    return {"id": person_id, "status": fake["status"]}

  def get_all(path, params=None, **options):
    fake["asked"].append((path, params))
    if fake["problem"] == path:
      raise planning_center.PlanningCenterProblem("No answer.")
    if path == "people/v2/field_data":
      return fake["fields"], {}
    assert path == "people/v2/notes"
    return fake["notes"], {("Person", PERSON): {"id": PERSON, "name": "Pat Example"}}

  monkeypatch.setattr(planning_center, "person", person)
  monkeypatch.setattr(planning_center, "get_all", get_all)
  _clean()
  yield fake
  _clean()


def account(**changes):
  values = {
    "email": f"member@{DOMAIN}", "first_name": "Pat", "last_name": "Example", "password_hash": "x",
    "planning_center_person_id": PERSON, "planning_center_org_id": "77", "see_private_prayers": True, **changes,
  }
  with connect() as connection:
    return pii_sql.insert_user(connection, **values)


def refused(user_id):
  """The status the requests are refused with; the sidebar entry must not be offered either."""
  assert planning_center_prayers.may_see(user_id) is False
  with pytest.raises(planning_center_prayers.PrayerProblem) as problem:
    planning_center_prayers.requests(user_id)
  return problem.value.status


def notes_were_asked(faked):
  return any(path == "people/v2/notes" for path, _ in faked["asked"])


def test_a_member_for_whom_every_condition_is_true_sees_the_requests():
  user_id = account()
  assert planning_center_prayers.may_see(user_id) is True
  assert planning_center_prayers.requests(user_id) == [
    {"id": "1", "name": "Pat Example", "text": "A made-up request", "date": "2026-12-01T00:00:00Z"},
  ]


def test_being_on_the_prayer_chain_without_the_flag_is_not_enough(faked):
  assert refused(account(see_private_prayers=False)) == 403
  assert faked["asked"] == []


def test_the_flag_without_being_on_the_prayer_chain_is_not_enough(faked):
  faked["fields"] = []
  assert refused(account()) == 403
  assert not notes_were_asked(faked)


@pytest.mark.parametrize("changes", [
  {"planning_center_person_id": None, "planning_center_org_id": None},
  {"planning_center_org_id": "88"},
  {"login": False},
  {"disabled_at": pii_sql.Raw("now()")},
], ids=["not connected", "another church", "login off", "closed"])
def test_an_account_that_is_not_open_and_connected_to_this_church_sees_nothing(faked, changes):
  assert refused(account(**changes)) == 403
  assert faked["asked"] == []


def test_an_account_that_does_not_exist_sees_nothing():
  assert refused(0) == 403


def test_an_inactive_person_sees_nothing(faked):
  faked["status"] = "inactive"
  assert refused(account()) == 403
  assert not notes_were_asked(faked)


@pytest.mark.parametrize("rows", [
  [field_row("false")],
  [field_row("")],
  [field_row(None)],
  [field_row("maybe")],
  [field_row("true"), field_row("false")],
  [field_row(person=SOMEONE_ELSE)],
  [field_row(field=MEALS_SUBSCRIBED)],
  [{"id": "1", "value": "true", "relationships": {}}],
], ids=["no", "empty", "none", "unknown", "both", "someone else", "another tab", "names nobody"])
def test_only_a_clear_yes_on_the_persons_own_prayer_chain_tab_counts(faked, rows):
  faked["fields"] = rows
  assert refused(account()) == 403
  assert not notes_were_asked(faked)


@pytest.mark.parametrize("path", ["person", "people/v2/field_data"])
def test_when_planning_center_cannot_confirm_nothing_is_shown(faked, path):
  faked["problem"] = path
  assert refused(account()) == 503
  assert not notes_were_asked(faked)


def test_when_the_church_is_not_known_nothing_is_shown(faked, monkeypatch):
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "")
  assert refused(account()) == 503
  assert faked["asked"] == []


def test_without_planning_center_nothing_is_shown(faked, monkeypatch):
  monkeypatch.setattr(planning_center, "is_configured", lambda: False)
  assert refused(account()) == 403
  assert faked["asked"] == []


def test_only_the_prayer_chains_own_category_is_asked_for_and_shown(faked):
  faked["notes"] = [
    note(1, "Kept", "2026-12-01T00:00:00Z"),
    note(2, "Not for the Prayer Chain", "2026-12-02T00:00:00Z", category=PASTORS_ONLY),
    note(3, "Names no category", "2026-12-03T00:00:00Z", category=None),
    note(4, "  ", "2026-12-04T00:00:00Z"),
  ]
  assert [request["text"] for request in planning_center_prayers.requests(account())] == ["Kept"]
  asked = [params for path, params in faked["asked"] if path == "people/v2/notes"]
  assert [params["where[note_category_id]"] for params in asked] == ["10050"]


def test_the_newest_request_is_first_and_its_words_are_plain_text(faked):
  faked["notes"] = [
    note(1, "Older", "2026-11-01T00:00:00Z"), note(2, "Tom &amp; Ann\nsecond line", "2026-12-01T00:00:00Z"),
  ]
  found = planning_center_prayers.requests(account())
  assert [request["text"] for request in found] == ["Tom & Ann\nsecond line", "Older"]


def test_the_api_refuses_a_visitor_and_never_lets_a_browser_keep_an_answer(monkeypatch):
  client = TestClient(main.app)
  assert client.get("/prayer-chain").status_code == 401
  assert client.get("/prayer-chain/access").status_code == 401
  allowed, other = account(), account(email=f"other@{DOMAIN}", planning_center_person_id=SOMEONE_ELSE)
  current = {"id": allowed}
  monkeypatch.setattr(main, "require_user", lambda *arguments: current)
  answer = client.get("/prayer-chain")
  assert answer.status_code == 200 and len(answer.json()["requests"]) == 1
  assert answer.headers["cache-control"] == "no-store"
  assert client.get("/prayer-chain/access").json() == {"may_see": True}
  current["id"] = other
  answer = client.get("/prayer-chain")
  assert answer.status_code == 403 and "requests" not in answer.json()
  assert answer.headers["cache-control"] == "no-store"
  assert client.get("/prayer-chain/access").json() == {"may_see": False}
