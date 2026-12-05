"""New accounts connected to Planning Center by themselves (planning_center_auto_connect.py): found by full name,
then checked by email address. Planning Center is faked; the database is real, with @pc-auto-test.example accounts."""

import pytest

import accounts
import pii_sql
import planning_center
import planning_center_auto_connect
import planning_center_login
from search import connect

DOMAIN = "pc-auto-test.example"


@pytest.fixture(autouse=True)
def setting_up(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  # Other addresses a person has besides the main one: {person id: [addresses]}.
  extra = {}
  monkeypatch.setattr(planning_center, "_has_address", lambda person_id, wanted: wanted in extra.get(person_id, []))
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
  yield extra
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


def account(name, first="Ruth", last="Moab", **columns):
  with connect() as connection:
    return pii_sql.insert_user(
      connection, email=f"{name}@{DOMAIN}", password_hash="x", first_name=first, last_name=last, **columns,
    )


def people_named(monkeypatch, people, exact=True):
  asked = []

  def find_matches(full_name):
    asked.append(full_name)
    if not people:
      raise planning_center.NoOneByThatName("no one")
    return {"exact": exact, "people": [{"id": person_id, "email": email} for person_id, email in people]}

  monkeypatch.setattr(planning_center, "find_matches", find_matches)
  return asked


def person_of(user_id):
  with connect() as connection:
    return connection.execute("SELECT planning_center_person_id FROM users WHERE id = %s", (user_id,)).fetchone()[0]


def test_the_one_person_with_the_name_and_the_email_is_connected(monkeypatch):
  user_id = account("ruth")
  asked = people_named(monkeypatch, [("100", "someone@example.org"), ("101", f"Ruth@{DOMAIN}")])
  assert planning_center_auto_connect.try_connect(user_id) == "connected"
  assert asked == ["Ruth Moab"]
  assert person_of(user_id) == "101"


def test_an_address_that_is_not_the_main_one_counts(monkeypatch, setting_up):
  user_id = account("ruth")
  people_named(monkeypatch, [("100", "main@example.org")])
  setting_up["100"] = [f"ruth@{DOMAIN}"]
  assert planning_center_auto_connect.try_connect(user_id) == "connected"
  assert person_of(user_id) == "100"


def test_the_name_alone_is_not_enough(monkeypatch):
  user_id = account("ruth")
  people_named(monkeypatch, [("100", "someone-else@example.org")])
  assert planning_center_auto_connect.try_connect(user_id) == "no-match"
  assert person_of(user_id) is None


def test_only_the_last_name_matching_is_not_enough(monkeypatch):
  user_id = account("ruth")
  people_named(monkeypatch, [("100", f"ruth@{DOMAIN}")], exact=False)
  assert planning_center_auto_connect.try_connect(user_id) == "no-match"


def test_no_one_by_that_name_several_or_taken_leave_the_account_alone(monkeypatch):
  user_id = account("ruth")
  people_named(monkeypatch, [])
  assert planning_center_auto_connect.try_connect(user_id) == "no-match"
  people_named(monkeypatch, [("100", f"ruth@{DOMAIN}"), ("101", f"ruth@{DOMAIN}")])
  assert planning_center_auto_connect.try_connect(user_id) == "several"
  account("naomi", first="Naomi", planning_center_person_id="100", planning_center_org_id="77")
  people_named(monkeypatch, [("100", f"ruth@{DOMAIN}")])
  assert planning_center_auto_connect.try_connect(user_id) == "taken"
  assert person_of(user_id) is None


def test_missing_names_an_existing_connection_or_no_token_do_nothing(monkeypatch):
  asked = people_named(monkeypatch, [("100", f"eli@{DOMAIN}")])
  assert planning_center_auto_connect.try_connect(account("eli", first="", last="")) == "no-name"
  assert planning_center_auto_connect.try_connect(account("boaz", planning_center_person_id="5", planning_center_org_id="77")) == "already"
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  assert planning_center_auto_connect.try_connect(account("orpah")) == "not-set-up"
  assert asked == []


def test_confirming_the_email_address_answers_the_account(monkeypatch):
  user_id = account("ruth")
  verification = accounts.start_verification(user_id)
  token = verification[1]
  assert accounts.verify_email(token) == user_id


def test_the_verification_link_connects_the_account(monkeypatch):
  from fastapi.testclient import TestClient

  from main import app

  user_id = account("ruth")
  people_named(monkeypatch, [("101", f"ruth@{DOMAIN}")])
  token = accounts.start_verification(user_id)[1]
  answer = TestClient(app).post("/account/verify", json={"token": token})
  assert answer.status_code == 200 and answer.json() == {"verified": True}
  assert person_of(user_id) == "101"
