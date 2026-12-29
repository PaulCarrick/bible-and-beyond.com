"""Tests for My groups/teams (groups_and_teams.py): a member sees the names of their own groups and teams, and only a
group's leader sees who is in it. Real database; their own @groups-and-teams-test.example accounts and groups owned
by LEADER, all removed after."""

import pytest
from fastapi.testclient import TestClient

import accounts
import groups_and_teams
import head_shots
import main
import pii
import pii_sql
from search import connect

LEADER = 990601
DOMAIN = "groups-and-teams-test.example"


@pytest.fixture
def setup():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (LEADER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  with connect() as connection:
    def person(first, last, **columns):
      return pii_sql.insert_user(connection, email=f"{first.lower()}@{DOMAIN}", password_hash="x",
                                 first_name=first, last_name=last, **columns)

    def group(name, kind="group", service_type=""):
      return connection.execute(
        "INSERT INTO member_groups (name, kind, planning_center_service_type, owner_uid, owner_name, owner_email, "
        "owner_email_lookup) VALUES (%s, %s, %s, %s, 'Dan Leader', %s, %s) RETURNING id",
        (name, kind, service_type, LEADER, pii.encrypt(f"dan@{DOMAIN}"), pii.email_lookup(f"dan@{DOMAIN}")),
      ).fetchone()[0]

    def join(group_id, user_id, **columns):
      columns = {"group_id": group_id, "user_id": user_id, "stop_token": f"groups-{group_id}-{user_id}", **columns}
      return connection.execute(
        f"INSERT INTO group_members ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))}) RETURNING id",
        list(columns.values()),
      ).fetchone()[0]

    people = {
      "dan": person("Dan", "Leader", drupal_uid=LEADER),
      "jane": person("Jane", "Doe"),
      "sam": person("Sam", "Smith"),
      "lone": person("Lone", "Visitor"),
      "closed": person("Cal", "Closed", disabled_at=pii_sql.Raw("now()")),
    }
    hospitality = group("Hospitality")
    communion = group("Communion", kind="team", service_type="Sunday Service")
    members = {name: join(hospitality, people[name]) for name in ("jane", "sam", "closed")}
    members["contact"] = join(
      hospitality, None, name="Abby Contact", email=pii.encrypt(f"abby@{DOMAIN}"),
      email_lookup=pii.email_lookup(f"abby@{DOMAIN}"), phone=pii.encrypt("+1 (360) 555-0102"),
    )
    join(communion, people["sam"], planning_center_leader=True)
    join(communion, people["jane"])
    connection.execute(
      "UPDATE users SET phone = %s, birthday = %s, anniversary = %s WHERE id = %s",
      (pii.encrypt("+1 (360) 555-0101"), pii.encrypt("1980-03-04"), pii.encrypt("2005-06-18"), people["sam"]),
    )
  yield {**people, "hospitality": hospitality, "communion": communion, "members": members}
  clear()


def _account(user_id):
  with connect() as connection:
    return accounts._describe_user(connection.execute(
      f"SELECT {accounts._USER_COLUMNS} FROM users WHERE id = %s", (user_id,),
    ).fetchone())


def _client(monkeypatch, user_id):
  """A browser logged in as the account (None: logged out)."""
  monkeypatch.setattr(main, "user_for_token", lambda token: _account(user_id) if user_id else None)
  return TestClient(main.app, cookies={"session": "test"})


def test_a_member_sees_the_names_of_their_groups_and_teams_and_which_they_lead(setup):
  assert groups_and_teams.list_groups(setup["jane"]) == [
    {"id": setup["communion"], "name": "Communion (Sunday Service)", "kind": "team", "is_leader": False},
    {"id": setup["hospitality"], "name": "Hospitality", "kind": "group", "is_leader": False},
  ]
  # The leader on the site is in neither, yet sees both; Planning Center's mark makes Sam a leader of one.
  assert [group["is_leader"] for group in groups_and_teams.list_groups(setup["dan"])] == [True, True]
  assert [group["is_leader"] for group in groups_and_teams.list_groups(setup["sam"])] == [True, False]
  assert groups_and_teams.list_groups(setup["lone"]) == []


def test_the_menu_is_told_who_is_in_or_leads_a_group(setup):
  flags = {name: (_account(setup[name])["in_a_group"], _account(setup[name])["leads_a_group"])
           for name in ("dan", "jane", "sam", "lone")}
  assert flags == {"dan": (False, True), "jane": (True, False), "sam": (True, True), "lone": (False, False)}


def test_a_year_that_is_not_known_is_left_out():
  assert groups_and_teams._long_date("1885-03-04") == "March 4"
  assert groups_and_teams._long_date("1900-03-04") == "March 4, 1900"
  assert groups_and_teams._long_date("") == ""


def test_a_leader_sees_the_members_and_their_details(setup):
  members = groups_and_teams.list_members(setup["dan"], setup["hospitality"])
  # By name, the contact among them and the closed account left out.
  assert [member["name"] for member in members] == ["Abby Contact", "Jane Doe", "Sam Smith"]
  abby, jane, sam = members
  assert sam == {
    "id": setup["members"]["sam"], "name": "Sam Smith", "email": f"sam@{DOMAIN}", "phone": "+1 (360) 555-0101",
    "birthday": "March 4, 1980", "anniversary": "June 18, 2005", "picture": None, "has_photo": False,
  }
  assert (jane["phone"], jane["birthday"], jane["anniversary"]) == ("", "", "")
  assert (abby["email"], abby["phone"], abby["birthday"]) == (f"abby@{DOMAIN}", "+1 (360) 555-0102", "")


def test_no_one_but_the_groups_leader_gets_its_members(setup, monkeypatch):
  address = f"/my-groups-and-teams/{setup['hospitality']}/members"
  # A member of the group, a leader of another one, someone in none, and a visitor who is not logged in.
  for name, status in (("jane", 404), ("sam", 404), ("lone", 404), (None, 401)):
    client = _client(monkeypatch, setup[name] if name else None)
    for path in (address, f"{address}/{setup['members']['sam']}/picture"):
      answer = client.get(path)
      assert answer.status_code == status
      assert DOMAIN not in answer.text and "Smith" not in answer.text
  assert _client(monkeypatch, None).get("/my-groups-and-teams").status_code == 401

  answer = _client(monkeypatch, setup["dan"]).get(address)
  assert answer.status_code == 200
  assert answer.headers["cache-control"] == "private, no-store"
  assert len(answer.json()["members"]) == 3


def test_a_leader_opens_the_full_picture_of_a_member_of_that_group_only(setup, monkeypatch, tmp_path):
  import io

  from PIL import Image

  monkeypatch.setenv("HEAD_SHOTS_FOLDER", str(tmp_path / "head-shots"))
  photo = io.BytesIO()
  Image.new("RGB", (500, 500), "#8a5a2b").save(photo, "JPEG")
  head_shots.save(setup["sam"], photo.getvalue())

  sam = groups_and_teams.list_members(setup["dan"], setup["hospitality"])[-1]
  assert sam["picture"].startswith("data:image/webp;base64,") and sam["has_photo"]
  client = _client(monkeypatch, setup["dan"])
  answer = client.get(f"/my-groups-and-teams/{setup['hospitality']}/members/{sam['id']}/picture")
  assert (answer.status_code, answer.headers["content-type"]) == (200, "image/webp")
  # The same person's place in Hospitality is not found through another group, nor is a closed account's or one
  # with no picture.
  for group, member in ((setup["communion"], sam["id"]), (setup["hospitality"], setup["members"]["closed"]),
                        (setup["hospitality"], setup["members"]["jane"]),
                        (setup["hospitality"], setup["members"]["contact"])):
    assert client.get(f"/my-groups-and-teams/{group}/members/{member}/picture").status_code == 404
