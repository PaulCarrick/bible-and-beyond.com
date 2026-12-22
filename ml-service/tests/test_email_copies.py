"""Tests for "Send me a copy" (email_copies.py) wherever an email is sent or scheduled. Mail and Telnyx are faked:
nothing is sent. They use the real tables with their own accounts, groups and tasks, and remove them after."""

import json
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import accounts
import admin_tasks
import contact
import custom_cards
import day_messages
import group_schedules
import groups
import pii
import pii_sql
import scheduled_cards
import scheduled_tasks
import sms
from contact import MailUnavailable
from main import app
from scripts import manage_groups
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "email-copies-test.example"
LEADER, ADMINISTRATOR = 990301, 990302
LEADER_ADDRESS, ADMINISTRATOR_ADDRESS = "dave@example.org", "office@example.org"
JOHN_3_16 = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16, "background": "plain"}
NOW = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)
SETTINGS = {"from_address": "site@example.test", "to_address": "owner@example.test", "subject": "Contact request"}
client = TestClient(app)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
  sent = {"emails": [], "refused": None}

  def send_email(settings, email, recipients=None):
    address = (recipients or [email["To"]])[0]
    if address == sent["refused"]:
      raise MailUnavailable("the mail server did not answer")
    sent["emails"].append((address, email))

  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(sms, "is_configured", lambda: False)
  for module in (groups, custom_cards, day_messages, scheduled_tasks, contact):
    monkeypatch.setattr(module, "load_mail_settings", lambda: SETTINGS)
    monkeypatch.setattr(module, "send_email", send_email)
  monkeypatch.setattr(groups, "PAUSE_BETWEEN_MEMBERS", 0)
  monkeypatch.setattr(day_messages, "PAUSE_SECONDS", 0)
  monkeypatch.setattr(scheduled_cards, "PAUSE_SECONDS", 0)
  monkeypatch.setenv("SITE_URL", "https://site.example")
  custom_cards._sends.clear()

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (LEADER,))
      connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (LEADER,))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield sent
  clear()


def addresses(outbox):
  return [address for address, _ in outbox["emails"]]


def last(outbox):
  return outbox["emails"][-1][1]


def plain(email):
  return email.get_body(("plain",)).get_content()


def register(name, confirmed=True):
  client.cookies.clear()
  user = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title(), "last_name": "Member"},
  ).json()["user"]
  with connect() as connection:
    connection.execute(
      "UPDATE users SET email_verified_at = CASE WHEN %s THEN now() END, use_conversations = true WHERE id = %s", (confirmed, user["id"])
    )
  return user


def group_of_two():
  group = groups.save_group(None, {"name": "Care list"}, LEADER, "Deacon Dave", LEADER_ADDRESS)
  for name in ("Pat", "Lee"):
    groups.add_member(group["id"], {"email": f"{name.lower()}@example.org", "name": name})
  return groups.get_group(group["id"])


def asked(uid=ADMINISTRATOR, address=ADMINISTRATOR_ADDRESS, send_copy=True):
  """What Drupal sends when the box is ticked."""
  return {"send_copy": send_copy, "copy_to": {"uid": uid, "email": address}}


def tool(monkeypatch, *arguments, **details):
  monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(details)))
  return manage_groups.run(manage_groups.parse_arguments(arguments))


def test_a_group_message_is_copied_to_a_sender_who_does_not_lead_the_group(outbox, monkeypatch):
  group = group_of_two()
  send = ("send", f"--group={group['id']}", "--kind=message")
  message = {"subject": "Picnic", "html": "<p>Bring a <strong>salad</strong>.</p>"}
  counts = tool(monkeypatch, *send, **message, **asked())["counts"]
  assert addresses(outbox) == ["pat@example.org", "lee@example.org", LEADER_ADDRESS, ADMINISTRATOR_ADDRESS]
  assert (counts["emailed"], counts["copied"]) == (2, True)
  email = last(outbox)
  assert email["To"] == ADMINISTRATOR_ADDRESS and email["Subject"] == "Picnic" and email["List-Unsubscribe"] is None
  assert "This is your copy: it went to 2 members" in plain(email) and "unsubscribe" not in plain(email)
  assert "<strong>salad</strong>" in email.get_body(("html",)).get_content()
  # The leader has a copy already, and without the box there is none.
  assert "copied" not in tool(monkeypatch, *send, **message, **asked(LEADER, LEADER_ADDRESS))["counts"]
  assert "copied" not in tool(monkeypatch, *send, **message)["counts"]
  assert addresses(outbox)[4:] == ["pat@example.org", "lee@example.org", LEADER_ADDRESS] * 2


def test_a_copy_that_fails_does_not_undo_the_sending(outbox, monkeypatch):
  group = group_of_two()
  outbox["refused"] = ADMINISTRATOR_ADDRESS
  counts = tool(monkeypatch, "send", f"--group={group['id']}", "--kind=message", subject="Picnic", text="Bring a salad.", **asked())["counts"]
  assert (counts["emailed"], counts["failed"], counts["copied"]) == (2, 0, False)


def test_an_email_to_one_member_is_copied_even_to_the_leader(outbox, monkeypatch):
  group = group_of_two()
  pat = next(member for member in group["members"] if member["name"] == "Pat")
  arguments = ("email-member", f"--group={group['id']}", f"--member={pat['id']}")
  answer = tool(monkeypatch, *arguments, subject="Hello", html="<p>See you Sunday.</p>", **asked(LEADER, LEADER_ADDRESS))
  assert answer["member"]["copied"] is True and addresses(outbox) == ["pat@example.org", LEADER_ADDRESS]
  # Pat's own email says nothing of the copy.
  assert "copy" not in plain(outbox["emails"][0][1])
  email = last(outbox)
  assert email["To"] == LEADER_ADDRESS and "See you Sunday." in plain(email) and "This is your copy of the message sent to Pat." in plain(email)
  assert "This is your copy" in email.get_body(("html",)).get_content()
  tool(monkeypatch, *arguments, subject="Hello", text="Again.", **asked(send_copy=False))
  assert addresses(outbox)[2:] == ["pat@example.org"]
  # Sent later: the copy goes with it.
  group_schedules.schedule_member_email(
    group["id"], pat["id"], {"text": "Later.", "on_date": "2026-11-17", "send_time": "09:00", "timezone": "UTC", **asked(LEADER, LEADER_ADDRESS)}, "dave", now=NOW
  )
  assert group_schedules.send_due(NOW + timedelta(days=1), pause=0)["sent"] == 1
  assert addresses(outbox)[3:] == ["pat@example.org", LEADER_ADDRESS]


def test_a_scheduled_group_email_is_copied_each_time_to_each_who_asked(outbox):
  group = group_of_two()
  weekly = {"kind": "message", "subject": "Prayer", "text": "Tonight at 7.", "repeat": "weekly", "weekday": 0, "send_time": "16:00", "timezone": "UTC"}
  schedule = group_schedules.add_schedule(group["id"], {**weekly, **asked()}, "office", now=NOW)
  with connect() as connection:
    kept = connection.execute("SELECT email FROM email_copies WHERE schedule_id = %s", (schedule["id"],)).fetchone()[0]
  assert pii.is_encrypted(kept) and pii.decrypt(kept) == ADMINISTRATOR_ADDRESS
  # Another administrator's choice, and a change without one, leave it.
  group_schedules.update_schedule(group["id"], schedule["id"], {**weekly, **asked(ADMINISTRATOR + 1, "other@example.org")}, now=NOW)
  group_schedules.update_schedule(group["id"], schedule["id"], weekly, now=NOW)
  assert group_schedules.get_schedule(group["id"], schedule["id"])["copy_uids"] == [ADMINISTRATOR, ADMINISTRATOR + 1]
  group_schedules.update_schedule(group["id"], schedule["id"], {**weekly, **asked(ADMINISTRATOR + 1, "other@example.org", False)}, now=NOW)
  for week in (0, 1):
    group_schedules.send_due(NOW + timedelta(days=7 * week, hours=2), pause=0)
  assert addresses(outbox) == ["pat@example.org", "lee@example.org", LEADER_ADDRESS, ADMINISTRATOR_ADDRESS] * 2
  # Whoever asked and leads the group since has the leader's copy only.
  with connect() as connection:
    connection.execute("UPDATE email_copies SET admin_uid = %s WHERE schedule_id = %s", (LEADER, schedule["id"]))
  group_schedules.send_due(NOW + timedelta(days=14, hours=2), pause=0)
  assert addresses(outbox)[8:] == ["pat@example.org", "lee@example.org", LEADER_ADDRESS]
  group_schedules.remove_schedule(group["id"], schedule["id"])
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM email_copies WHERE schedule_id = %s", (schedule["id"],)).fetchone()[0] == 0


def greeter_with_two_people(**changes):
  task = admin_tasks.create_task({
    "name": "Greeter", "repeat": "weekly", "weekdays": [6], "first_date": "2026-11-01", "first_notification": {"html": "<p>Hi [FIRST_NAME], you greet.</p>"},
    "first_notice_days": 7, "timezone": "UTC", "owner_email": LEADER_ADDRESS, **changes,
  }, LEADER, "Dave")
  people = [register("ann"), register("bob")]
  for person in people:
    scheduled_tasks.add_scheduled(task["id"], {"user_id": person["id"], "on_date": "2026-11-29"}, LEADER, "Dave", date(2026, 11, 19))
  return task, people


def test_a_tasks_reminders_have_one_copy_for_each_date(outbox):
  task, _ = greeter_with_two_people(**asked())
  assert admin_tasks.get_task(task["id"])["copy_uids"] == [ADMINISTRATOR]
  assert scheduled_tasks.send_due(datetime(2026, 11, 22, 9, tzinfo=timezone.utc))["sent"] == 2
  assert addresses(outbox) == [f"ann@{DOMAIN}", f"bob@{DOMAIN}", ADMINISTRATOR_ADDRESS]
  assert "Hi Ann, you greet." in plain(last(outbox))
  assert "as it went to Ann Member. The reminder went to Ann Member and Bob Member." in plain(last(outbox))
  assert scheduled_tasks.send_due(datetime(2026, 11, 22, 10, tzinfo=timezone.utc))["sent"] == 0 and len(outbox["emails"]) == 3


def test_a_message_of_a_day_has_one_copy(outbox):
  _, people = greeter_with_two_people()
  details = {
    "on_date": "2026-11-29", "user_ids": [person["id"] for person in people], "subject": "Sunday", "message": {"text": "Hi [FIRST_NAME]"},
    "sender_name": "Dave", "sender_email": LEADER_ADDRESS,
  }
  assert "copied" not in day_messages.send(details, LEADER, LEADER)
  assert day_messages.send({**details, "send_copy": True}, LEADER, LEADER)["copied"] is True
  assert addresses(outbox)[2:] == [f"ann@{DOMAIN}", f"bob@{DOMAIN}", LEADER_ADDRESS]
  assert "Hi Ann" in plain(last(outbox)) and "The message went to Ann Member and Bob Member." in plain(last(outbox))


def test_a_card_is_copied_to_its_sender_now_and_later(outbox):
  register("ann")
  card = {**JOHN_3_16, "email": "friend@example.test"}
  assert client.post("/day-card/send", json=card).json()["copied"] is False
  assert client.post("/day-card/send", json={**card, "send_copy": True}).json()["copied"] is True
  assert addresses(outbox) == ["friend@example.test", "friend@example.test", f"ann@{DOMAIN}"]
  email = last(outbox)
  assert email["To"] == f"ann@{DOMAIN}" and "as it went to friend@example.test." in plain(email)
  # The picture is in the copy too.
  assert any(part.get_content_type() == "image/jpeg" for part in email.walk())
  later = datetime.now(timezone.utc) + timedelta(hours=1)
  client.post("/day-card/send", json={**card, "send_copy": True, "send_at": later.isoformat(), "timezone": "UTC"})
  assert len(outbox["emails"]) == 3
  assert scheduled_cards.send_due(later + timedelta(minutes=1))["sent"] == 1
  assert addresses(outbox)[3:] == ["friend@example.test", f"ann@{DOMAIN}"]


def test_no_copy_goes_to_an_address_that_is_not_confirmed(outbox):
  register("ann", confirmed=False)
  assert client.post("/day-card/send", json={**JOHN_3_16, "email": "friend@example.test", "send_copy": True}).json()["copied"] is False
  assert addresses(outbox) == ["friend@example.test"]


def test_a_prayer_request_emailed_to_a_group_is_copied_unless_its_author_leads_it(outbox):
  group = group_of_two()
  ann = register("ann")
  groups.add_accounts(group["id"], [ann["id"]])
  request = {"title": "Surgery", "body": "<p>Please pray.</p>", "board": "prayer", "share_group_id": group["id"], "send_copy": True}
  assert client.post("/conversations", json={**request, "share_with": "group"}).status_code == 200
  assert addresses(outbox) == ["pat@example.org", "lee@example.org", LEADER_ADDRESS, f"ann@{DOMAIN}"]
  assert "Please pray." in plain(last(outbox)) and "This is your copy of what went to the group “Care list”." in plain(last(outbox))
  client.post("/conversations", json={**request, "share_with": "leader"})
  assert addresses(outbox)[4:] == [LEADER_ADDRESS, f"ann@{DOMAIN}"]
  # Ann's site account is the leader's own from now on.
  with connect() as connection:
    connection.execute("UPDATE users SET drupal_uid = %s WHERE id = %s", (LEADER, ann["id"]))
  assert client.get("/my-groups").json()["groups"][0]["is_leader"] is True
  client.post("/conversations", json={**request, "share_with": "group"})
  assert addresses(outbox)[6:] == ["pat@example.org", "lee@example.org", LEADER_ADDRESS]


def test_a_contact_message_is_copied_only_to_a_members_own_address(outbox, monkeypatch):
  monkeypatch.setattr("main.verify_recaptcha", lambda token, remote_address: None)
  message = {"name": "Ann", "email": "someone.else@example.com", "message": "<p>Hello</p>", "recaptcha_token": "x", "send_copy": True}
  monkeypatch.setitem(SETTINGS, "default_domain", "example.test")
  # Logged out, the address typed could be anyone's.
  assert client.post("/contact", json=message).json() == {"sent": True, "copied": False}
  register("ann")
  assert client.post("/contact", json=message).json() == {"sent": True, "copied": True}
  assert addresses(outbox) == ["owner@example.test", "owner@example.test", f"ann@{DOMAIN}"]
  assert "Hello" in plain(last(outbox)) and "owner@example.test" not in last(outbox).as_string()
