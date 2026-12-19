"""Tests for members asking for a task and taking themselves off one (member_task_requests.py), the emails to
their group leader, and the email to the member when a leader confirms (scheduled_tasks.update_scheduled). Real
database; their own @task-requests-test.example accounts, a group and tasks owned by LEADER, all removed after."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import admin_tasks
import main
import member_task_requests
import scheduled_tasks
import pii
from search import connect
import pii_sql

LEADER = 990401
OTHER_OWNER = 990402
DOMAIN = "task-requests-test.example"
TODAY = date(2026, 11, 26)  # a Thursday
SUNDAY = {"name": "Greeter", "description": {"text": "Welcome people"}, "repeat": "weekly", "weekdays": [6],
          "interval_count": 1, "first_date": "2026-11-01", "owner_email": "dan@example.test"}


@pytest.fixture
def setup(monkeypatch):
  sent = []
  for module in (member_task_requests,):
    monkeypatch.setattr(module, "load_mail_settings", lambda: {"from_address": "site@example.test"})
    monkeypatch.setattr(module, "send_email", lambda settings, email, recipients=None: sent.append(email))

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid IN (%s, %s)", (LEADER, OTHER_OWNER))
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (LEADER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  with connect() as connection:
    member = pii_sql.insert_user(connection, email=f"grace@{DOMAIN}", password_hash="x", first_name="Grace", last_name="Sample", email_verified_at=pii_sql.Raw("now()"))
    outsider = pii_sql.insert_user(connection, email=f"sam@{DOMAIN}", password_hash="x", first_name="Sam", email_verified_at=pii_sql.Raw("now()"))
    group = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name, owner_email) VALUES ('Greeters', %s, 'Pastor Dan', %s) RETURNING id",
      (LEADER, pii.encrypt("dan@example.test")),
    ).fetchone()[0]
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, 'task-requests-token')", (group, member))
  sunday = SUNDAY
  greeter = admin_tasks.create_task({**sunday, "group_id": group}, LEADER, "Pastor Dan")
  # Owned by the same leader but with no group: offered to nobody.
  elsewhere = admin_tasks.create_task({**sunday, "name": "Ushers"}, LEADER, "Pastor Dan")
  yield {"member": member, "outsider": outsider, "greeter": greeter, "elsewhere": elsewhere, "sent": sent}
  clear()


def test_a_member_is_offered_their_leaders_tasks_for_two_months(setup):
  offered = member_task_requests.offered(setup["member"], TODAY)["tasks"]
  assert [task["name"] for task in offered] == ["Greeter"]
  # Each task names its group, so My schedule can list each group's tasks under its own heading.
  assert offered[0]["group"] == "Greeters"
  days = [day["value"] for day in offered[0]["dates"]]
  # Every Sunday from today to the same day two months on (November 26 to January 26).
  assert days == ["2026-11-29", "2026-12-06", "2026-12-13", "2026-12-20", "2026-12-27", "2027-01-03", "2027-01-10", "2027-01-17", "2027-01-24"]
  assert offered[0]["dates"][0]["label"] == "Sunday, November 29, 2026"
  assert member_task_requests.offered(setup["outsider"], TODAY) == {"tasks": [], "groups": []}


def test_asking_for_a_task_adds_it_unconfirmed_and_emails_the_group_leader(setup):
  added = member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-06", TODAY)
  assert added["scheduled"]["confirmed"] is False and added["scheduled"]["on_date"] == "2026-12-06"
  assert [task["group"] for task in scheduled_tasks.member_tasks(setup["member"], TODAY)["upcoming"]] == ["Greeters"]
  assert added["scheduled"]["created_by_name"] == "Grace Sample (on the site)"
  assert member_task_requests.tell_leaders(added["notice"]) == 1
  email = setup["sent"][0]
  assert email["To"] == "dan@example.test" and email["Reply-To"] == f"grace@{DOMAIN}"
  assert email["Subject"] == "Task request: Grace Sample for Greeter on Sunday, December 6, 2026"
  assert "not confirmed yet" in email.get_body(("plain",)).get_content()
  # The date is no longer offered, and asking again is refused.
  days = [day["value"] for day in member_task_requests.offered(setup["member"], TODAY)["tasks"][0]["dates"]]
  assert "2026-12-06" not in days
  with pytest.raises(member_task_requests.RequestProblem, match="not offered"):
    member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-06", TODAY)
  with pytest.raises(member_task_requests.RequestProblem, match="not offered"):
    member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-07", TODAY)
  with pytest.raises(member_task_requests.RequestProblem, match="not one you can ask for"):
    member_task_requests.request_task(setup["member"], setup["elsewhere"]["id"], "2026-12-06", TODAY)
  with pytest.raises(member_task_requests.RequestProblem) as refused:
    member_task_requests.request_task(setup["outsider"], setup["greeter"]["id"], "2026-12-06", TODAY)
  assert refused.value.status_code == 403


def test_taking_yourself_off_a_task_emails_the_group_leader(setup):
  added = member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-13", TODAY)
  scheduled_id = added["scheduled"]["id"]
  with pytest.raises(member_task_requests.RequestProblem) as refused:
    member_task_requests.withdraw(setup["outsider"], scheduled_id, TODAY)
  assert refused.value.status_code == 404
  removed = member_task_requests.withdraw(setup["member"], scheduled_id, TODAY)
  member_task_requests.tell_leaders(removed["notice"])
  assert setup["sent"][-1]["Subject"] == "Task removed: Grace Sample is off Greeter on Sunday, December 13, 2026"
  assert scheduled_tasks.member_tasks(setup["member"], TODAY) == {"upcoming": [], "past": [], "workflow_cards": [], "led_days": []}
  # A past one cannot be removed.
  past = member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-11-29", TODAY)
  with pytest.raises(member_task_requests.RequestProblem, match="already happened"):
    member_task_requests.withdraw(setup["member"], past["scheduled"]["id"], date(2026, 12, 1))


def test_the_member_is_told_when_a_leader_confirms(setup):
  added = member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-20", TODAY)
  scheduled_id = added["scheduled"]["id"]
  saved = scheduled_tasks.update_scheduled(scheduled_id, {"user_id": setup["member"], "on_date": "2026-12-20", "confirmed": True}, TODAY)
  assert saved["confirmed"] is True and saved["confirmation_notice"] == "Told by email"
  email = setup["sent"][-1]
  assert email["To"] == f"grace@{DOMAIN}" and email["Subject"] == "Confirmed: Greeter on Sunday, December 20, 2026"
  assert email["Reply-To"] == "dan@example.test"
  # Saving again while confirmed tells nobody.
  count = len(setup["sent"])
  again = scheduled_tasks.update_scheduled(scheduled_id, {"user_id": setup["member"], "on_date": "2026-12-20", "confirmed": True}, TODAY)
  assert "confirmation_notice" not in again and len(setup["sent"]) == count


def test_a_texts_only_member_whose_text_fails_is_told_by_email(setup, monkeypatch):
  import sms
  monkeypatch.setattr(scheduled_tasks.sms, "delivery_for_user", lambda connection, user_id: (False, "+15552345678"))
  monkeypatch.setattr(sms, "send_text", lambda number, text: False)
  added = member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-20", TODAY)
  count = len(setup["sent"])
  assert member_task_requests.tell_confirmed(added["scheduled"]["id"]) == "Told by email"
  assert len(setup["sent"]) == count + 1 and setup["sent"][-1]["To"] == f"grace@{DOMAIN}"


def test_the_endpoints_need_a_login(setup, monkeypatch):
  client = TestClient(main.app)
  assert client.get("/scheduled-tasks/offered").status_code == 401
  assert client.post("/scheduled-tasks/mine", json={"task_id": 1, "on_date": "2026-12-06"}).status_code == 401
  assert client.delete("/scheduled-tasks/mine/1").status_code == 401
  monkeypatch.setattr(main, "user_for_token", lambda token: {"id": setup["outsider"]})
  answer = client.post("/scheduled-tasks/mine", json={"task_id": setup["greeter"]["id"], "on_date": "2026-12-06"}, cookies={"session": "x"})
  assert answer.status_code == 403


def test_a_date_with_as_many_people_as_expected_is_not_offered(setup):
  with connect() as connection:
    connection.execute(
      "INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, created_by_uid) VALUES (%s, %s, '2026-12-06', %s)",
      (setup["greeter"]["id"], setup["outsider"], LEADER),
    )
  days = [day["value"] for day in member_task_requests.offered(setup["member"], TODAY)["tasks"][0]["dates"]]
  assert "2026-12-06" not in days  # it expects one person (the default) and has one
  admin_tasks.update_task(setup["greeter"]["id"], {**SUNDAY, "expected_occurrences": 2})  # keeps its group
  days = [day["value"] for day in member_task_requests.offered(setup["member"], TODAY)["tasks"][0]["dates"]]
  assert "2026-12-06" in days
  member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-06", TODAY)
  with connect() as connection:
    third = pii_sql.insert_user(connection, email=f"ruth@{DOMAIN}", password_hash="x", first_name="Ruth")
    group_id = connection.execute("SELECT id FROM member_groups WHERE owner_uid = %s", (LEADER,)).fetchone()[0]
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, 'task-requests-token-2')", (group_id, third))
  with pytest.raises(member_task_requests.RequestProblem, match="not offered"):
    member_task_requests.request_task(third, setup["greeter"]["id"], "2026-12-06", TODAY)


def test_a_member_can_change_the_note_on_their_own_coming_task_only(setup, monkeypatch):
  member, greeter = setup["member"], setup["greeter"]["id"]
  # Still to come both on TODAY and on the real date, which the page goes by.
  coming_day = (max(TODAY, date.today()) + timedelta(days=7)).isoformat()
  with connect() as connection:
    coming, past, others = (
      connection.execute(
        """INSERT INTO admin_scheduled_tasks (task_id, user_id, on_date, created_by_uid, confirmed, note_html, note_text)
        VALUES (%s, %s, %s, %s, true, '<p>Old</p>', 'Old') RETURNING id""",
        (greeter, user, day, LEADER),
      ).fetchone()[0]
      for user, day in ((member, coming_day), (member, "2026-11-22"), (setup["outsider"], "2026-12-13"))
    )
  member_task_requests.save_note(member, coming, {"html": "<p>I will <strong>bring</strong> coffee<script>x</script></p>"}, TODAY)
  scheduled = scheduled_tasks.get_scheduled(coming, TODAY)
  assert scheduled["note_html"] == "<p>I will <strong>bring</strong> coffee</p>"
  assert scheduled["note_text"] == "I will bring coffee"
  assert scheduled["confirmed"] is True  # nothing else changes
  for scheduled_id in (past, others, 999999999):
    with pytest.raises(member_task_requests.RequestProblem) as refused:
      member_task_requests.save_note(member, scheduled_id, {"html": "<p>No</p>"}, TODAY)
    assert refused.value.status_code == 404
  assert scheduled_tasks.get_scheduled(past, TODAY)["note_text"] == "Old"
  assert scheduled_tasks.get_scheduled(others, TODAY)["note_text"] == "Old"
  member_task_requests.save_note(member, coming, {"html": "<p></p>"}, TODAY)  # an empty note clears it
  assert scheduled_tasks.get_scheduled(coming, TODAY)["note_html"] == ""
  assert setup["sent"] == []  # nobody is told

  client = TestClient(main.app)
  assert client.patch(f"/scheduled-tasks/mine/{coming}", json={"note": {"html": "<p>Hi</p>"}}).status_code == 401
  monkeypatch.setattr(main, "user_for_token", lambda token: {"id": setup["outsider"]})
  assert client.patch(f"/scheduled-tasks/mine/{coming}", json={"note": {"html": "<p>Hi</p>"}}, cookies={"session": "x"}).status_code == 404
  monkeypatch.setattr(main, "user_for_token", lambda token: {"id": member})
  answer = client.patch(f"/scheduled-tasks/mine/{coming}", json={"note": {"html": "<p>Hi</p>"}}, cookies={"session": "x"})
  assert answer.status_code == 200
  assert [task["note_html"] for task in answer.json()["upcoming"] if task["id"] == coming] == ["<p>Hi</p>"]


def test_a_member_can_have_only_so_many_requests_waiting(setup, monkeypatch):
  monkeypatch.setattr(member_task_requests, "MAX_WAITING_REQUESTS", 1)
  member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-06", TODAY)
  with pytest.raises(member_task_requests.RequestProblem, match="waiting to be confirmed") as refused:
    member_task_requests.request_task(setup["member"], setup["greeter"]["id"], "2026-12-13", TODAY)
  assert refused.value.status_code == 409


def test_a_request_can_carry_a_note_for_the_leader(setup):
  added = member_task_requests.request_task(
    setup["member"], setup["greeter"]["id"], "2026-12-06", TODAY, note={"text": "I can only stay until noon"}
  )
  scheduled = scheduled_tasks.get_scheduled(added["scheduled"]["id"], TODAY)
  assert scheduled["note_text"] == "I can only stay until noon"
  assert scheduled["confirmed"] is False
  member_task_requests.tell_leaders(added["notice"])
  assert "Their note: I can only stay until noon" in setup["sent"][-1].get_body(("plain",)).get_content()
  offered = member_task_requests.offered(setup["member"], TODAY)
  assert offered["groups"] == ["Greeters"]
  assert member_task_requests.offered(setup["outsider"], TODAY) == {"tasks": [], "groups": []}
