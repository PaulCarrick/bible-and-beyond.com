"""Tests for what a group or team leader sees of their groups on My schedule (led_schedule.py). Real database; their
own @led-schedule-test.example accounts, groups and tasks owned by LEADER, all removed after."""

from datetime import date

import pytest

import admin_tasks
import led_schedule
import pii
import pii_sql
import scheduled_tasks
from search import connect

LEADER = 990501
DOMAIN = "led-schedule-test.example"
TODAY = date(2026, 11, 26)  # a Thursday
SUNDAY = {"repeat": "weekly", "weekdays": [6], "interval_count": 1, "first_date": "2026-11-01",
          "owner_email": f"dan@{DOMAIN}"}


@pytest.fixture
def setup():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (LEADER,))
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (LEADER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  with connect() as connection:
    def person(first, last, **columns):
      return pii_sql.insert_user(connection, email=f"{first.lower()}@{DOMAIN}", password_hash="x",
                                 first_name=first, last_name=last, **columns)

    dan = person("Dan", "Leader", drupal_uid=LEADER)
    jane = person("Jane", "Doe")
    sam = person("Sam", "Smith")
    closed = person("Cal", "Closed", disabled_at=pii_sql.Raw("now()"))
    hospitality = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, owner_email_lookup) "
      "VALUES ('Hospitality', %s, 'Dan Leader', %s, %s) RETURNING id",
      (LEADER, pii.encrypt(f"dan@{DOMAIN}"), pii.email_lookup(f"dan@{DOMAIN}")),
    ).fetchone()[0]
    for member in (jane, sam):
      connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, %s)",
                         (hospitality, member, f"led-schedule-{member}"))
  baked = admin_tasks.create_task({**SUNDAY, "name": "Hospitality – Baked Goods", "expected_occurrences": 2,
                                   "sheet_order": 1, "group_id": hospitality}, LEADER, "Dan Leader")
  cleanup = admin_tasks.create_task({**SUNDAY, "name": "Cleanup", "sheet_order": 2, "group_id": hospitality},
                                    LEADER, "Dan Leader")
  with connect() as connection:
    def schedule(task, user, day, confirmed=True):
      connection.execute(
        "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, confirmed, created_by_uid, created_by_name) "
        "VALUES (%s, %s, %s, %s, %s, 'Dan Leader')",
        (task["id"], user, day, confirmed, LEADER),
      )

    schedule(baked, jane, date(2026, 11, 29))
    schedule(baked, closed, date(2026, 11, 29))
    schedule(cleanup, sam, date(2026, 12, 6), confirmed=False)
    connection.execute(
      "UPDATE admin_scheduled_tasks SET note_html = '<p>I will bring the urn.</p>' WHERE task_id = %s AND user_id = %s",
      (cleanup["id"], sam),
    )
    phone = pii.user_values(phone="+1 (360) 555-0101")
    connection.execute(
      f"UPDATE users SET {', '.join(f'{name} = %s' for name in phone)} WHERE id = %s", [*phone.values(), sam],
    )
    # Before today: never shown.
    schedule(cleanup, sam, date(2026, 11, 22))
  yield {"dan": dan, "jane": jane, "sam": sam, "group": hospitality, "baked": baked, "cleanup": cleanup}
  clear()


def test_a_leader_sees_each_scheduled_date_of_their_group_with_who_is_on_each_task(setup):
  days = led_schedule.led_days(setup["dan"], TODAY)
  # Only the dates with someone scheduled; December 13, with nobody, is left out.
  assert [day["on_date"] for day in days] == ["2026-11-29", "2026-12-06"]
  first = days[0]["groups"]
  assert [group["name"] for group in first] == ["Hospitality"]
  baked, cleanup = first[0]["tasks"]
  # Names only; the closed account is left out, so Baked Goods still needs one more.
  assert baked["name"] == "Hospitality – Baked Goods"
  assert baked["people"] == [{"id": setup["jane"], "name": "Jane Doe", "confirmed": True}]
  assert baked["expected"] == 2 and baked["open"] == 1
  # A task falling on the date with nobody on it is listed as open.
  assert cleanup["people"] == [] and cleanup["open"] == 1
  second = days[1]["groups"][0]["tasks"]
  assert second[1]["people"] == [{"id": setup["sam"], "name": "Sam Smith", "confirmed": False}]
  # The leader's own My schedule carries them.
  assert scheduled_tasks.member_tasks(setup["dan"], TODAY)["led_days"] == days


def test_a_member_who_leads_nothing_gets_nothing(setup):
  assert led_schedule.led_days(setup["jane"], TODAY) == []
  assert scheduled_tasks.member_tasks(setup["jane"], TODAY)["led_days"] == []


def test_a_leader_is_found_by_address_when_not_linked_and_by_the_planning_center_leader_mark(setup):
  with connect() as connection:
    connection.execute("UPDATE users SET drupal_uid = NULL WHERE id = %s", (setup["dan"],))
    assert led_schedule.led_group_ids(connection, setup["dan"]) == [setup["group"]]
    # Linked to another Drupal account: the address no longer counts.
    connection.execute("UPDATE users SET drupal_uid = %s WHERE id = %s", (LEADER + 1, setup["dan"]))
    assert led_schedule.led_group_ids(connection, setup["dan"]) == []
    connection.execute("UPDATE group_members SET planning_center_leader = true WHERE group_id = %s AND user_id = %s",
                       (setup["group"], setup["sam"]))
    assert led_schedule.led_group_ids(connection, setup["sam"]) == [setup["group"]]


def test_a_leader_sees_the_details_of_someone_on_their_groups_task_and_no_one_else(setup):
  sam = led_schedule.person_details(setup["dan"], setup["sam"], setup["cleanup"]["id"], date(2026, 12, 6), TODAY)
  assert sam == {
    "id": setup["sam"], "name": "Sam Smith", "email": f"sam@{DOMAIN}", "phone": "+1 (360) 555-0101",
    "note_html": "<p>I will bring the urn.</p>", "has_picture": False,
  }
  jane = led_schedule.person_details(setup["dan"], setup["jane"], setup["baked"]["id"], date(2026, 11, 29), TODAY)
  assert jane["note_html"] == "" and jane["phone"] == ""
  refused = [
    # Not a leader of the group.
    (setup["jane"], setup["sam"], setup["cleanup"]["id"], date(2026, 12, 6)),
    # Not on that task, or not on that date.
    (setup["dan"], setup["sam"], setup["baked"]["id"], date(2026, 12, 6)),
    (setup["dan"], setup["jane"], setup["cleanup"]["id"], date(2026, 12, 6)),
    # A date already past.
    (setup["dan"], setup["sam"], setup["cleanup"]["id"], date(2026, 11, 22)),
  ]
  for leader, person, task, day in refused:
    with pytest.raises(led_schedule.PersonProblem):
      led_schedule.person_details(leader, person, task, day, TODAY)
  # No picture of Sam: none is served.
  with pytest.raises(led_schedule.PersonProblem):
    led_schedule.person_picture(setup["dan"], setup["sam"], setup["cleanup"]["id"], date(2026, 12, 6), TODAY)
