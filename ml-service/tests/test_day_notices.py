"""The notices of a member's own day (day_notices.py): a yellow one for each appointment and scheduled task of today,
in the banner once and on My messages until the day is over. Real database; only its own @day-notices-test.example
accounts and the tasks of its own owner."""

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import admin_tasks
import day_notices
import member_messages
import pii_sql
import planning_center
from main import app
from search import connect
from site_users import create_user

DOMAIN = "day-notices-test.example"
PASSWORD = "a long enough password"
OWNER = 999168
CHICAGO = "America/Chicago"
# 9:00 AM on Monday, December 28, 2026 in Chicago.
NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
  monkeypatch.setattr(planning_center, "is_configured", lambda: False)

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (OWNER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  yield
  clear()


def member(name):
  return create_user(f"{name}@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, first_name=name.title())["id"]


def appointment(organizer, title, starts_at, invited=(), cancelled=False):
  with connect() as connection:
    appointment_id = connection.execute(
      """INSERT INTO appointments (organizer_id, title, starts_at, timezone, duration_minutes, organizer_token, cancelled_at)
      VALUES (%s, %s, %s, %s, 60, md5(random()::text), %s) RETURNING id""",
      (organizer, title, starts_at, CHICAGO, NOW if cancelled else None),
    ).fetchone()[0]
    for user_id, status in invited:
      connection.execute(
        "INSERT INTO appointment_invitations (appointment_id, user_id, required, status, token) VALUES (%s, %s, true, %s, md5(random()::text))",
        (appointment_id, user_id, status),
      )
  return appointment_id


def task(user_id, on_date, name="Greeter", note=""):
  made = admin_tasks.create_task({"name": name, "repeat": "weekly", "weekdays": [0], "first_date": "2026-01-01"}, OWNER, "Paul")
  with connect() as connection:
    connection.execute(
      "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, created_by_uid, note_html) VALUES (%s, %s, %s, %s, %s)",
      (made["id"], user_id, on_date, OWNER, note),
    )


def html(notices):
  return [notice["html"] for notice in notices]


def test_todays_tasks_and_appointments_are_yellow_and_shown_once_in_the_banner():
  ruth, paul = member("ruth"), member("paul")
  task(ruth, TODAY, "Greeter <A>", "<p>Bring the bulletins</p>")
  task(ruth, TODAY + timedelta(days=7), "Next week")
  task(paul, TODAY, "Not hers")
  appointment(paul, "Coffee & cake", NOW + timedelta(hours=5), [(ruth, "waiting")])
  appointment(ruth, "Her own", NOW + timedelta(hours=2), [(paul, "waiting")])
  appointment(paul, "Declined", NOW + timedelta(hours=3), [(ruth, "declined")])
  appointment(paul, "Cancelled", NOW + timedelta(hours=3), [(ruth, "confirmed")], cancelled=True)
  appointment(paul, "Over", NOW - timedelta(hours=2), [(ruth, "confirmed")])
  appointment(paul, "Tomorrow", NOW + timedelta(hours=20), [(ruth, "confirmed")])
  first = day_notices.take_unseen(ruth, CHICAGO, NOW)
  assert html(first) == [
    "<p><strong>Today: Greeter &lt;A&gt;</strong></p><p>Bring the bulletins</p>",
    "<p><strong>Today at 11:00 AM: Her own</strong><br>1 hour</p>",
    "<p><strong>Today at 2:00 PM: Coffee &amp; cake</strong><br>1 hour, with Paul<br>You have not answered this invitation yet.</p>",
  ]
  assert {notice["level"] for notice in first} == {"warning"}
  assert [notice["page"] for notice in first] == ["tasks", "appointments", "appointments"]
  assert day_notices.take_unseen(ruth, CHICAGO, NOW) == []
  assert html(day_notices.all_of_today(ruth, CHICAGO, NOW)) == html(first)


def test_they_are_gone_the_next_day_and_a_moved_appointment_is_told_again():
  ruth = member("ruth")
  task(ruth, TODAY)
  appointment_id = appointment(ruth, "Lunch", NOW + timedelta(hours=3))
  assert len(day_notices.take_unseen(ruth, CHICAGO, NOW)) == 2
  with connect() as connection:
    connection.execute("UPDATE appointments SET starts_at = starts_at + interval '1 hour' WHERE id = %s", (appointment_id,))
  assert html(day_notices.take_unseen(ruth, CHICAGO, NOW)) == ["<p><strong>Today at 1:00 PM: Lunch</strong><br>1 hour</p>"]
  # Midnight in Chicago is 6:00 AM UTC: still today just before it, over at it.
  midnight = datetime(2026, 12, 29, 6, 0, tzinfo=timezone.utc)
  assert len(day_notices.all_of_today(ruth, CHICAGO, midnight - timedelta(minutes=1))) == 1
  assert day_notices.all_of_today(ruth, CHICAGO, midnight) == []


def test_planning_centers_places_and_events_are_told_only_while_it_is_set_up(monkeypatch):
  ruth = member("ruth")
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_group_events (user_id, event_id, name, group_name, starts_at, ends_at, timezone)
      VALUES (%s, 'e1', 'Bible study', 'Young adults', %s, %s, %s)""",
      (ruth, NOW + timedelta(hours=9), NOW + timedelta(hours=10), CHICAGO),
    )
    connection.execute(
      """INSERT INTO planning_center_schedule_items (user_id, schedule_id, on_date, team_name, position_name, status)
      VALUES (%s, 's1', %s, 'Ushers', 'Usher', 'confirmed')""",
      (ruth, TODAY),
    )
  assert day_notices.all_of_today(ruth, CHICAGO, NOW) == []
  monkeypatch.setattr(planning_center, "is_configured", lambda: True)
  found = html(day_notices.all_of_today(ruth, CHICAGO, NOW))
  assert len(found) == 2 and "Usher" in found[0]
  assert found[1] == "<p><strong>Today at 6:00 PM: Bible study</strong><br>Young adults</p>"


def test_the_endpoints_give_them_before_the_messages_and_a_failure_loses_no_message(monkeypatch):
  ruth = member("ruth")
  task(ruth, datetime.now(timezone.utc).date())
  member_messages.send(ruth, {"text": "Welcome"}, "Paul")
  client = TestClient(app)
  assert client.get("/messages/unread").status_code == 401
  client.post("/account/login", json={"email": f"ruth@{DOMAIN}", "password": PASSWORD})
  # An unknown time zone is taken as UTC.
  unread = client.get("/messages/unread?timezone=Nowhere/Land").json()["messages"]
  assert [message["level"] for message in unread] == ["warning", "notification"]
  assert client.get("/messages/unread").json() == {"messages": []}
  assert len(client.get("/messages?timezone=UTC").json()["messages"]) == 2
  monkeypatch.setattr(day_notices, "_of_today", lambda *given: 1 / 0)
  assert len(client.get("/messages").json()["messages"]) == 1
