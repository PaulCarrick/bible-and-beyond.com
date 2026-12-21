"""Tests for the places imported from Planning Center shown on the site's tasks (planning_center_places.py): the
Scheduled tasks list, the sign-up sheet and Message a day. Real database; their own @pc-places-test.example accounts
and a team and tasks owned by OWNER, all removed after. Planning Center itself is never called."""

from datetime import date

import pytest

import admin_tasks
import day_messages
import planning_center
import pii_sql
import scheduled_tasks
import signup_sheet
from search import connect

OWNER = 990601
DOMAIN = "pc-places-test.example"
TODAY = date(2026, 12, 21)
SUNDAY = date(2027, 1, 3)
WEEKLY = {"repeat": "weekly", "weekdays": [6], "interval_count": 1, "first_date": "2026-11-01",
          "owner_email": f"owner@{DOMAIN}"}


@pytest.fixture
def setup(monkeypatch):
  monkeypatch.setattr(planning_center, "is_configured", lambda: True)

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (OWNER,))
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (OWNER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  with connect() as connection:
    def person(first, last, **columns):
      return pii_sql.insert_user(connection, email=f"{first.lower()}@{DOMAIN}", password_hash="x",
                                 first_name=first, last_name=last, email_verified_at=pii_sql.Raw("now()"), **columns)

    virginia = person("Virginia", "Test")
    paul = person("Paul", "Test")
    closed = person("Cal", "Closed", disabled_at=pii_sql.Raw("now()"))
    team = connection.execute(
      "INSERT INTO member_groups (name, kind, owner_uid, owner_name) VALUES ('Hospitality', 'team', %s, 'Owner') "
      "RETURNING id", (OWNER,),
    ).fetchone()[0]
    coffee_position = connection.execute(
      "INSERT INTO team_positions (group_id, name, planning_center_position_id) VALUES (%s, 'Coffee', 'pcp-9901') "
      "RETURNING id", (team,),
    ).fetchone()[0]

    def place(user, day, status="unconfirmed", position="pcp-9901", schedule="1"):
      connection.execute(
        "INSERT INTO planning_center_schedule_items (user_id, schedule_id, on_date, team_name, position_name, status, "
        "planning_center_team_id, planning_center_position_id) VALUES (%s, %s, %s, 'Hospitality', 'Coffee', %s, "
        "'pct-1', %s)",
        (user, f"pc-places-{user}-{schedule}", day, status, position),
      )

    place(virginia, SUNDAY)
    # Declined, of a closed account, or of a position no task stands for: never shown.
    place(virginia, date(2027, 1, 10), status="declined", schedule="2")
    place(closed, SUNDAY, schedule="3")
    place(virginia, date(2027, 1, 17), position="pcp-other", schedule="4")
    # Paul has it on the site too (a sign-up that came back from Planning Center): shown once, as the site's.
    place(paul, SUNDAY, status="confirmed", schedule="5")
  coffee = admin_tasks.create_task({**WEEKLY, "name": "Coffee", "group_id": team}, OWNER, "Owner")
  with connect() as connection:
    connection.execute("UPDATE admin_tasks SET team_position_id = %s WHERE id = %s", (coffee_position, coffee["id"]))
    connection.execute(
      "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, confirmed, created_by_uid, created_by_name) "
      "VALUES (%s, %s, %s, true, %s, 'Owner')",
      (coffee["id"], paul, SUNDAY, OWNER),
    )
  yield {"virginia": virginia, "paul": paul, "team": team, "coffee": coffee}
  clear()


def test_planning_center_places_are_listed_read_only_with_the_tasks(setup):
  listed = [item for item in scheduled_tasks.list_scheduled(OWNER, TODAY) if item["task_id"] == setup["coffee"]["id"]]
  assert [(item["user_name"], item["on_date"], item["source"]) for item in listed] == [
    ("Paul Test", "2027-01-03", "site"), ("Virginia Test", "2027-01-03", "planning_center"),
  ]
  virginia = listed[1]
  assert virginia["id"].startswith("pc-") and virginia["confirmed"] is False
  assert virginia["created_by_name"] == "Planning Center" and virginia["first_notice_date"] is None
  assert virginia["email"] == f"virginia@{DOMAIN}" and virginia["group_id"] == setup["team"]


def test_nothing_from_planning_center_while_it_is_not_set_up(setup, monkeypatch):
  monkeypatch.setattr(planning_center, "is_configured", lambda: False)
  listed = scheduled_tasks.list_scheduled(OWNER, TODAY)
  assert [item["user_name"] for item in listed] == ["Paul Test"]


def test_the_sign_up_sheet_and_message_a_day_include_them(setup):
  with connect() as connection:
    people = signup_sheet._people(connection, [setup["coffee"]["id"]], SUNDAY, SUNDAY)
  assert [person["name"] for person in people[(setup["coffee"]["id"], SUNDAY)]] == ["Paul Test", "Virginia Test"]
  days = day_messages.dates(OWNER, TODAY)
  assert {"value": "2027-01-03", "label": "Sunday, January 3, 2027", "people": 2} in days
  on_the_day = day_messages.people(SUNDAY, OWNER)
  assert [(person["label"].split(" (")[0], person["tasks"]) for person in on_the_day] == [
    ("Paul Test", ["Coffee"]), ("Virginia Test", ["Coffee"]),
  ]
  assert day_messages._groups_of_people(SUNDAY, {setup["virginia"]}, OWNER) == {setup["virginia"]: [setup["team"]]}
