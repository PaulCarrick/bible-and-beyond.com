"""Tests for verse cards sent later (scheduled_cards.py). Mail and Telnyx are faked: nothing is sent. They use the real
tables with their own accounts, a temporary folder for the pictures (conftest.py), and remove their rows after."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import accounts
import custom_cards
import pii
import pii_sql
import saved_cards
import scheduled_cards
import site_users
import sms
from contact import MailUnavailable
from main import app
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "scheduled-cards-test.example"
JOHN_3_16 = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16, "background": "plain"}
FRIEND = "friend@example.test"
client = TestClient(app)


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
  sent = {"emails": [], "texts": [], "fails": False}

  def send_email(settings, email, recipients=None):
    if sent["fails"]:
      raise MailUnavailable("the mail server did not answer")
    sent["emails"].append(email)

  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(sms, "is_configured", lambda: True)
  monkeypatch.setattr(sms, "send_text", lambda number, text, media_url=None: sent["texts"].append((number, text, media_url)) or True)
  monkeypatch.setattr(custom_cards, "load_mail_settings", lambda: {"from_address": "site@example.test"})
  monkeypatch.setattr(custom_cards, "send_email", send_email)
  monkeypatch.setattr(scheduled_cards, "PAUSE_SECONDS", 0)
  monkeypatch.setenv("SITE_URL", "https://site.example")
  custom_cards._sends.clear()

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield sent
  clear()


def register(name):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title(), "last_name": "Member"},
  )
  assert response.status_code == 200, response.text
  user = response.json()["user"]
  with connect() as connection:
    connection.execute("UPDATE users SET email_verified_at = now() WHERE id = %s", (user["id"],))
  return user


def ahead(**amount):
  return datetime.now(timezone.utc) + timedelta(**amount)


def send(send_at=None, **changes):
  body = {**JOHN_3_16, "email": FRIEND, **changes}
  if send_at is not None:
    body |= {"send_at": send_at.isoformat(), "timezone": "America/Los_Angeles"}
  return client.post("/day-card/send", json=body)


def listed():
  return client.get("/scheduled-cards").json()["cards"]


def files():
  folder = saved_cards.picture_path("x").parent
  return set(folder.iterdir()) if folder.is_dir() else set()


def test_a_card_for_now_goes_at_once_and_a_wrong_time_is_refused(outbox):
  register("ann")
  assert send().json()["ways"] == ["email"]
  assert send(ahead(seconds=30)).json()["ways"] == ["email"]
  # The box stood open a few minutes.
  assert send(ahead(minutes=-4)).json()["ways"] == ["email"]
  assert len(outbox["emails"]) == 3 and listed() == []
  assert "has not passed" in send(ahead(hours=-2)).json()["detail"]
  assert "next year" in send(ahead(days=400)).json()["detail"]
  assert send(ahead(hours=1), email="not an address").status_code == 422
  assert client.post("/day-card/send", json={**JOHN_3_16, "email": FRIEND, "send_at": "2027-01-01T09:00:00"}).status_code == 422
  assert len(outbox["emails"]) == 3 and listed() == []


def test_a_later_card_waits_for_its_time_and_goes_once(outbox):
  user = register("ann")
  answer = send(datetime(2027, 1, 1, 17, 0, tzinfo=timezone.utc)).json()
  assert answer["scheduled"] == "Friday, January 1, 2027 at 9:00 AM PST" and answer["ways"] == []
  # It is kept on My cards too, and nothing went yet.
  assert client.get("/saved-cards").json()["cards"][0]["id"] == answer["card"]["id"]
  waiting = listed()[0]
  assert (waiting["to"], waiting["state"], waiting["title"]) == (FRIEND, "waiting", "John 3:16 (BSB)")
  assert client.get(waiting["thumbnail"]).content[:3] == b"\xff\xd8\xff"
  with connect() as connection:
    kept = connection.execute("SELECT email FROM scheduled_cards WHERE user_id = %s", (user["id"],)).fetchone()[0]
  assert FRIEND not in kept and pii.decrypt(kept) == FRIEND
  # The card on My cards is deleted since: the scheduled one still goes as it was.
  client.delete(f"/saved-cards/{answer['card']['id']}")
  scheduled_cards.send_due(datetime(2027, 1, 1, 16, 59, tzinfo=timezone.utc))
  assert outbox["emails"] == []
  at = datetime(2027, 1, 1, 17, 2, tzinfo=timezone.utc)
  assert scheduled_cards.send_due(at)["sent"] == 1
  assert scheduled_cards.send_due(at)["sent"] == 0
  (email,) = outbox["emails"]
  assert email["To"] == FRIEND and email["Subject"] == "Ann Member sent you a verse: John 3:16"
  assert "For God so loved the world" in email.get_body(("plain",)).get_content()
  assert (listed()[0]["state"], listed()[0]["sent_by"]) == ("sent", "email")
  # A week later it is gone from the list, with its picture.
  scheduled_cards.send_due(at + timedelta(days=8))
  assert listed() == [] and files() == set()


def test_a_saved_card_goes_to_a_member_the_way_they_chose(outbox):
  ruth = register("ruth")
  register("ann")
  card = client.post("/saved-cards", json={**JOHN_3_16, "message": "<p>Happy birthday!</p>"}).json()["card"]
  answer = client.post("/day-card/send", json={"saved_card_id": card["id"], "recipient_id": ruth["id"], "send_at": ahead(hours=1).isoformat(), "timezone": "nowhere"})
  assert answer.json()["sent_to"] == "Ruth Member" and answer.json()["scheduled"].endswith("UTC")
  assert listed()[0]["title"] == "Happy birthday!"
  assert scheduled_cards.send_due(ahead(hours=2))["sent"] == 1
  assert outbox["emails"][0]["To"] == f"ruth@{DOMAIN}" and outbox["emails"][0]["Subject"] == "Ann Member sent you a card"


def test_only_its_member_sees_or_cancels_a_scheduled_card(outbox):
  register("ann")
  send(ahead(hours=1))
  card = listed()[0]
  before = files()
  register("bob")
  assert listed() == []
  assert client.get(card["thumbnail"]).status_code == 404
  assert client.delete(f"/scheduled-cards/{card['id']}").status_code == 404
  client.cookies.clear()
  assert client.get("/scheduled-cards").status_code == 401
  assert send(ahead(hours=1)).status_code == 401
  client.post("/account/login", json={"email": f"ann@{DOMAIN}", "password": PASSWORD})
  assert client.delete(f"/scheduled-cards/{card['id']}").json() == {"cards": []}
  assert len(files()) == len(before) - 2
  scheduled_cards.send_due(ahead(hours=2))
  assert outbox["emails"] == []


def test_a_failed_send_is_tried_three_times_then_says_why(outbox):
  register("ann")
  send(ahead(hours=1))
  outbox["fails"] = True
  assert scheduled_cards.send_due(ahead(hours=2))["waiting"] == 1
  assert listed()[0]["state"] == "waiting"
  assert scheduled_cards.send_due(ahead(hours=2))["waiting"] == 1
  assert scheduled_cards.send_due(ahead(hours=2))["failed"] == 1
  assert listed()[0]["state"] == "failed" and "could not be sent" in listed()[0]["problem"]
  outbox["fails"] = False
  assert scheduled_cards.send_due(ahead(hours=2)) == {"sent": 0, "failed": 0, "waiting": 0, "already_running": False}


def test_an_interrupted_send_never_goes_again_and_cannot_be_canceled_meanwhile(outbox):
  register("ann")
  send(ahead(hours=1))
  card = listed()[0]
  with connect() as connection:
    connection.execute("UPDATE scheduled_cards SET claimed_at = now(), attempts = 1 WHERE id = %s", (card["id"],))
  assert client.delete(f"/scheduled-cards/{card['id']}").status_code == 409
  scheduled_cards.send_due(ahead(hours=2))
  assert outbox["emails"] == [] and "interrupted" in listed()[0]["problem"]


def test_a_card_more_than_a_day_late_is_not_sent(outbox):
  register("ann")
  send(ahead(hours=1))
  assert scheduled_cards.send_due(ahead(hours=26))["failed"] == 1
  assert outbox["emails"] == [] and "not running" in listed()[0]["problem"]


def test_closed_and_deleted_accounts_send_and_get_nothing(outbox):
  ruth = register("ruth")
  bob = register("bob")
  ann = register("ann")
  send(ahead(hours=1), email=None, recipient_id=ruth["id"])
  send(ahead(hours=1), email=None, recipient_id=bob["id"])
  site_users.delete_user(ruth["id"])
  with connect() as connection:
    connection.execute("UPDATE users SET disabled_at = now() WHERE id = %s", (bob["id"],))
  assert scheduled_cards.send_due(ahead(hours=2))["failed"] == 2
  assert outbox["emails"] == []
  assert {card["problem"] for card in listed()} == {"The person it was for no longer has an account.", "That site user cannot be sent a card."}
  # A sender whose account is closed sends nothing, and deleting it takes its pictures away.
  send(ahead(hours=1))
  with connect() as connection:
    connection.execute("UPDATE users SET disabled_at = now() WHERE id = %s", (ann["id"],))
  assert scheduled_cards.send_due(ahead(hours=2))["failed"] == 1 and outbox["emails"] == []
  site_users.delete_user(ann["id"])
  assert files() == set()


def test_scheduling_counts_toward_the_cards_a_day_and_so_many_can_wait(monkeypatch):
  register("ann")
  monkeypatch.setattr(custom_cards, "SENDS_PER_DAY", 2)
  assert send(ahead(hours=1)).status_code == 200
  assert send(ahead(hours=2)).status_code == 200
  assert send(ahead(hours=3)).status_code == 429
  monkeypatch.setattr(custom_cards, "SENDS_PER_DAY", 20)
  monkeypatch.setattr(scheduled_cards, "MOST_WAITING", 2)
  assert send(ahead(hours=3)).status_code == 409


def test_someone_a_card_cannot_reach_is_refused_when_it_is_scheduled(outbox):
  ruth = register("ruth")
  register("ann")

  def change(columns):
    with connect() as connection:
      connection.execute(f"UPDATE users SET {columns} WHERE id = %s", (ruth["id"],))

  change("email_verified_at = NULL")
  for send_at in (None, ahead(hours=1)):
    answer = send(send_at, email=None, recipient_id=ruth["id"])
    assert answer.status_code == 422 and "cannot reach Ruth Member" in answer.json()["detail"]
    assert "@" not in answer.json()["detail"]
  assert listed() == [] and outbox["emails"] == []
  # Their address typed in works, and so does the account once it is confirmed.
  assert send(ahead(hours=1)).status_code == 200
  change("email_verified_at = now()")
  assert send(ahead(hours=1), email=None, recipient_id=ruth["id"]).status_code == 200


def test_a_scheduled_card_keeps_its_verse_beside_the_message(outbox):
  register("ann")
  send_at = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
  answer = client.post("/day-card/send", json={
    **JOHN_3_16, "message": "<p>Happy birthday!</p>", "message_place": "above", "email": "friend@example.test", "send_at": send_at,
  })
  assert answer.status_code == 200, answer.text
  scheduled_cards.send_due(datetime.now(timezone.utc) + timedelta(hours=3))
  text = outbox["emails"][0].get_body(("plain",)).get_content()
  assert text.startswith("Happy birthday!\n\nFor God so loved") and "John 3:16 (BSB)" in text
