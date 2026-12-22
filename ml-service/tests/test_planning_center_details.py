"""Birthday, anniversary and address (planning_center_details.py): taken from Planning Center, compared so only what
changed is written, kept encrypted, typed by hand only for an account not connected; and the sync keeping email and
phone of the accounts it made in line. The database is real, with @pc-details-test.example accounts."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

import main
import pii
import pii_sql
import planning_center
import planning_center_details
import planning_center_group_events
import planning_center_login
import planning_center_schedule
import planning_center_sync
import site_users
import accounts
from accounts import hash_password, log_in
from main import SESSION_COOKIE
from search import connect

DOMAIN = "pc-details-test.example"
ADDRESS = {"street_line_1": "12 Main St", "street_line_2": "", "city": "Eastsound", "state": "WA", "zip": "98245", "country_code": "US"}


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM users WHERE planning_center_person_id LIKE '99100%%'")
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
    connection.execute("DELETE FROM planning_center_sync_state")


@pytest.fixture(autouse=True)
def cleaning():
  _clean()
  yield
  _clean()


def account(name="ruth", **columns):
  with connect() as connection:
    return pii_sql.insert_user(connection, email=f"{name}@{DOMAIN}", password_hash="x", first_name="Ruth", **columns)


def stored(user_id):
  with connect() as connection:
    return connection.execute(
      "SELECT birthday, anniversary, postal_address, planning_center_details_at FROM users WHERE id = %s", (user_id,)
    ).fetchone()


def test_from_person_takes_the_main_address_and_real_dates():
  person = {"birthdate": "1961-05-04", "anniversary": "not a date"}
  addresses = [
    {"street_line_1": "PO Box 1", "city": "Olga", "location": "Work"},
    {"street_line_1": "12 Main St", "city": "Eastsound", "state": "WA", "zip": "98245", "country_code": "US", "primary": True},
  ]
  details = planning_center_details.from_person(person, addresses)
  assert details["birthday"] == "1961-05-04" and details["anniversary"] == ""
  assert details["address"]["street_line_1"] == "12 Main St"
  assert planning_center_details.from_person({}, [])["address"] is None


def test_a_street_given_only_on_line_2_is_moved_to_line_1():
  details = planning_center_details.from_person({}, [{"street_line_2": "12 Main St", "city": "Eastsound", "primary": True}])
  assert details["address"]["street_line_1"] == "12 Main St" and details["address"]["street_line_2"] == ""
  both = {"street_line_1": "12 Main St", "street_line_2": "Apt 3"}
  assert planning_center_details.street_first(both) == both


def test_update_writes_encrypted_and_only_what_changed():
  user_id = account()
  wanted = {"birthday": "1961-05-04", "anniversary": "1985-06-01", "address": ADDRESS}
  assert planning_center_details.update(user_id, wanted) == ["birthday", "anniversary", "address"]
  birthday, anniversary, address, copied_at = stored(user_id)
  assert pii.is_encrypted(birthday) and pii.is_encrypted(anniversary) and pii.is_encrypted(address)
  assert copied_at is not None
  assert planning_center_details.update(user_id, wanted) == []
  moved = {**wanted, "address": {**ADDRESS, "street_line_1": "40 Orcas Rd"}}
  assert planning_center_details.update(user_id, moved) == ["address"]
  assert planning_center_details.update(user_id, {**moved, "anniversary": ""}) == ["anniversary"]
  held = planning_center_details.describe(*stored(user_id)[:3])
  assert held == {"birthday": "1961-05-04", "anniversary": "", "address": {**ADDRESS, "street_line_1": "40 Orcas Rd"}}
  assert planning_center_details.one_line(held["address"]) == "40 Orcas Rd, Eastsound, WA 98245"


def test_typed_by_hand_only_when_not_connected(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  free = account("free")
  assert planning_center_details.set_by_hand(free, "1961-05-04", "", ADDRESS) == ["birthday", "address"]
  assert stored(free)[3] is None
  connected = account("connected", planning_center_person_id="991000009")
  with pytest.raises(planning_center_details.DetailsProblem) as refused:
    planning_center_details.set_by_hand(connected, "1961-05-04", "", None)
  assert refused.value.status_code == 409
  # Without Planning Center set up, a connected account's details are typed here like anyone's.
  monkeypatch.delenv("PLANNING_CENTER_APP_ID")
  assert planning_center_details.set_by_hand(connected, "1961-05-04", "", None) == ["birthday"]


@pytest.mark.parametrize("birthday", ["05/04/1961", "1850-01-01", "2999-01-01"])
def test_dates_that_are_not_plausible_are_refused(birthday):
  user_id = account()
  with pytest.raises(planning_center_details.DetailsProblem):
    planning_center_details.set_by_hand(user_id, birthday, "", None, today=date(2026, 12, 5))


def test_an_address_line_must_be_one_line():
  user_id = account()
  with pytest.raises(planning_center_details.DetailsProblem):
    planning_center_details.set_by_hand(user_id, "", "", {**ADDRESS, "city": "East\nsound"})


def test_the_member_saves_their_own_on_my_account(monkeypatch):
  user_id = account("member")
  with connect() as connection:
    connection.execute("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password("a-good-password"), user_id))
  _, token = log_in(f"member@{DOMAIN}", "a-good-password")
  client = TestClient(main.app)
  client.cookies.set(SESSION_COOKIE, token)
  answer = client.put("/account/details", json={"birthday": "1961-05-04", "anniversary": "", "address": ADDRESS})
  assert answer.status_code == 200
  user = answer.json()["user"]
  assert user["birthday"] == "1961-05-04" and user["address"]["city"] == "Eastsound" and user["anniversary"] == ""
  with connect() as connection:
    connection.execute("UPDATE users SET planning_center_person_id = '991000010' WHERE id = %s", (user_id,))
  # A connected account is refused only while Planning Center is set up.
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  assert client.put("/account/details", json={"birthday": "", "anniversary": "", "address": None}).status_code == 409


# The sync keeps them, and the email and phone of the accounts it made, in line with Planning Center.

NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


def person(number, emails=(), phones=(), details=None):
  return {
    "id": str(991000000 + number), "first_name": "Ruth", "last_name": "Moab", "name": "Ruth Moab",
    "first_names": {"ruth"}, "active": True, "child": False, "emails": list(emails), "phones": list(phones),
    "details": details or {"birthday": "", "anniversary": "", "address": None},
  }


@pytest.fixture
def syncing(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_schedule, "import_schedule", lambda user_id, today=None: {})
  monkeypatch.setattr(planning_center_group_events, "import_events", lambda user_id, now=None: {})
  people = []
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: people)
  # The groups are imported at the end of a finished sync; tested in test_planning_center_groups.py.
  monkeypatch.setattr(
    planning_center_sync.planning_center_groups, "import_groups",
    lambda *arguments: {"counts": {"groups_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_teams, "import_teams",
    lambda *arguments: {"counts": {"teams_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_workflows, "import_cards",
    lambda: {"added": 0, "updated": 0, "removed": 0},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_songs, "sync_songs",
    lambda: {"counts": {"songs_added": 0, "arrangements_added": 0}, "problems": []},
  )
  return people


def made_account(person_id):
  with connect() as connection:
    row = connection.execute(
      "SELECT id, email, phone, email_verified_at FROM users WHERE planning_center_person_id = %s", (person_id,)
    ).fetchone()
  return {"id": row[0], "email": pii.decrypt(row[1]), "phone": pii.decrypt(row[2]), "verified": row[3] is not None}


def test_a_sync_copies_the_details_and_then_only_their_changes(syncing):
  details = {"birthday": "1961-05-04", "anniversary": "", "address": ADDRESS}
  syncing.append(person(1, emails=[f"ruth@{DOMAIN}"], details=details))
  first = planning_center_sync.run(now=NOW)
  assert first["counts"]["birthday_changed"] == 1 and first["counts"]["address_changed"] == 1
  second = planning_center_sync.run(now=NOW)
  assert second["counts"]["birthday_changed"] == 0 and second["counts"]["address_changed"] == 0
  syncing[0] = person(1, emails=[f"ruth@{DOMAIN}"], details={**details, "birthday": "1961-05-14"})
  third = planning_center_sync.run(now=NOW)
  assert third["counts"]["birthday_changed"] == 1 and third["counts"]["address_changed"] == 0
  user_id = made_account("991000001")["id"]
  assert planning_center_details.describe(*stored(user_id)[:3])["birthday"] == "1961-05-14"


def test_a_sync_keeps_the_membership_encrypted_for_site_users_only(syncing):
  details = {"birthday": "", "anniversary": "", "address": None, "membership": "Regular Attender"}
  syncing.append(person(1, emails=[f"ruth@{DOMAIN}"], details=details))
  assert planning_center_sync.run(now=NOW)["counts"]["membership_changed"] == 1
  user_id = made_account("991000001")["id"]
  with connect() as connection:
    held = connection.execute("SELECT planning_center_membership FROM users WHERE id = %s", (user_id,)).fetchone()[0]
  assert pii.is_encrypted(held)
  assert site_users.get_user(user_id)["membership"] == "Regular Attender"
  assert planning_center_sync.run(now=NOW)["counts"]["membership_changed"] == 0
  syncing[0] = person(1, emails=[f"ruth@{DOMAIN}"], details={**details, "membership": "Member"})
  assert planning_center_sync.run(now=NOW)["counts"]["membership_changed"] == 1
  assert site_users.get_user(user_id)["membership"] == "Member"
  # Never on My account, and a change by hand leaves it alone.
  with connect() as connection:
    row = connection.execute(f"SELECT {accounts._USER_COLUMNS} FROM users WHERE id = %s", (user_id,)).fetchone()
  assert "membership" not in accounts._describe_user(row)
  assert planning_center_details.update(user_id, {"birthday": "", "anniversary": "", "address": None}, False) == []
  assert site_users.get_user(user_id)["membership"] == "Member"


def test_a_sync_keeps_when_the_person_was_added_to_planning_center(syncing):
  # An account connected before the date was kept, whose record has not changed since the last sync.
  user_id = account("own", planning_center_person_id="991000001", planning_center_org_id="77")
  syncing.append({**person(1, emails=[f"own@{DOMAIN}"]), "key": "same"})
  planning_center_sync.run(now=NOW)
  assert site_users.get_user(user_id)["planning_center_created_at"] is None
  syncing[0]["created_at"] = "2019-03-04T18:22:11Z"
  result = planning_center_sync.run(now=NOW)
  assert not result["full"]
  kept = site_users.get_user(user_id)["planning_center_created_at"]
  assert datetime.fromisoformat(kept) == datetime(2019, 3, 4, 18, 22, 11, tzinfo=timezone.utc)
  # An answer without a date leaves it; connecting the same person again too; someone else, or no one, clears it.
  planning_center_details.keep_created_at(user_id, "")
  planning_center_login.connect_account(user_id, "991000001", "77")
  assert site_users.get_user(user_id)["planning_center_created_at"] == kept
  planning_center_login.connect_account(user_id, "991000002", "77")
  assert site_users.get_user(user_id)["planning_center_created_at"] is None
  planning_center_details.keep_created_at(user_id, "2019-03-04T18:22:11Z")
  planning_center_login.disconnect_account(user_id)
  assert site_users.get_user(user_id)["planning_center_created_at"] is None


def test_from_person_takes_the_membership_on_one_line():
  assert planning_center_details.from_person({"membership": "  Regular\nAttender "}, [])["membership"] == "Regular Attender"
  assert planning_center_details.from_person({}, [])["membership"] == ""


def test_a_sync_made_account_follows_a_new_email_and_phone(syncing):
  syncing.append(person(1, emails=[f"ruth@{DOMAIN}"], phones=["206-555-0111"]))
  planning_center_sync.run(now=NOW)
  syncing[0] = person(1, emails=[f"ruth.new@{DOMAIN}"], phones=["206-555-0122"])
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["email_changed"] == 1 and result["counts"]["phone_changed"] == 1
  made = made_account("991000001")
  assert made["email"] == f"ruth.new@{DOMAIN}" and "555-0122" in made["phone"] and not made["verified"]
  again = planning_center_sync.run(now=NOW)
  assert again["counts"]["email_changed"] == 0 and again["counts"]["phone_changed"] == 0


def test_an_email_still_theirs_is_kept_and_a_taken_one_is_not_moved_to(syncing):
  syncing.append(person(1, emails=[f"ruth@{DOMAIN}"]))
  planning_center_sync.run(now=NOW)
  account("someone")
  syncing[0] = person(1, emails=[f"someone@{DOMAIN}", f"ruth@{DOMAIN}"])
  assert planning_center_sync.run(now=NOW)["counts"]["email_changed"] == 0
  syncing[0] = person(1, emails=[f"someone@{DOMAIN}"])
  assert planning_center_sync.run(now=NOW)["counts"]["email_changed"] == 0
  assert made_account("991000001")["email"] == f"ruth@{DOMAIN}"


def test_a_members_own_account_keeps_the_email_and_phone_they_chose(syncing):
  user_id = account("own", planning_center_person_id="991000001", phone="+1 (206) 555-0133")
  syncing.append(person(1, emails=[f"other@{DOMAIN}"], phones=["206-555-0144"]))
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["had"] == 1 and result["counts"]["email_changed"] == 0 and result["counts"]["phone_changed"] == 0
  with connect() as connection:
    email = connection.execute("SELECT email FROM users WHERE id = %s", (user_id,)).fetchone()[0]
  assert pii.decrypt(email) == f"own@{DOMAIN}"
