"""Messages from the administrators to one member (member_messages.py): kept, shown once (marked read as they are
handed over), all of them on My messages, levels, the tool. Real database; only its own @member-messages-test.example
accounts."""

import json
import subprocess
import sys
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

import member_messages
from main import app
from search import connect
from site_users import create_user
import pii_sql

DOMAIN = "member-messages-test.example"
PASSWORD = "a long enough password"
TOOL = Path(__file__).resolve().parent.parent / "scripts" / "manage_member_messages.py"


@pytest.fixture(autouse=True)
def clean():
  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  yield
  clear()


def member(name):
  return create_user(f"{name}@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, first_name=name.title())


def logged_in(name):
  client = TestClient(app)
  assert client.post("/account/login", json={"email": f"{name}@{DOMAIN}", "password": PASSWORD}).status_code == 200
  return client


def test_a_message_is_shown_once_then_kept_on_my_messages():
  ruth = member("ruth")
  other = member("other")
  first = member_messages.send(ruth["id"], {"html": "<p>Welcome <strong>Ruth</strong><script>x</script></p>"}, "Paul")
  assert first["html"] == "<p>Welcome <strong>Ruth</strong></p>" and first["level"] == "notification" and first["read_at"] is None
  member_messages.send(ruth["id"], {"text": "The hall is closed on Sunday."}, "Paul", "important")
  member_messages.send(other["id"], {"text": "Not for Ruth."}, "Paul")
  client = logged_in("ruth")
  unread = client.get("/messages/unread").json()["messages"]
  # Newest first, both, with their levels; then none (shown once).
  assert [message["level"] for message in unread] == ["important", "notification"]
  assert "Sunday" in unread[0]["html"] and unread[0]["sent_by"] == "Paul"
  assert client.get("/messages/unread").json() == {"messages": []}
  everything = client.get("/messages").json()["messages"]
  assert len(everything) == 2 and all(message["read_at"] for message in everything)
  # Another member's messages are their own.
  assert [message["html"] for message in logged_in("other").get("/messages/unread").json()["messages"]] == ["<p>Not for Ruth.</p>"]


def test_refusals_and_logged_out():
  ruth = member("ruth")
  with pytest.raises(member_messages.MessageProblem, match="Notification, Warning or Important"):
    member_messages.send(ruth["id"], {"text": "Hello"}, "Paul", "urgent")
  with pytest.raises(member_messages.MessageProblem):
    member_messages.send(ruth["id"], {"html": "<p> </p>"}, "Paul")
  with pytest.raises(member_messages.MessageProblem, match="no such account"):
    member_messages.send(-1, {"text": "Hello"}, "Paul")
  client = TestClient(app)
  assert client.get("/messages/unread").status_code == 401 and client.get("/messages").status_code == 401


def test_the_tool_sends_with_a_level():
  ruth = member("ruth")
  done = subprocess.run(
    [sys.executable, str(TOOL), "send", f"--user={ruth['id']}", "--by=Deacon James", "--level=warning"],
    input=json.dumps({"html": "<p>Bring a coat</p>"}), capture_output=True, text=True, check=True,
  )
  sent = json.loads(done.stdout)["message"]
  assert (sent["level"], sent["sent_by"]) == ("warning", "Deacon James")
  listed = json.loads(subprocess.run([sys.executable, str(TOOL), "list", f"--user={ruth['id']}"], capture_output=True, text=True, check=True).stdout)
  assert [message["id"] for message in listed["messages"]] == [sent["id"]]


CHICAGO = ZoneInfo("America/Chicago")


def day(offset):
  return (datetime.now(CHICAGO).date() + timedelta(days=offset)).isoformat()


def when(effective_on="", expires_on=""):
  return member_messages.dates({"effective_on": effective_on, "expires_on": expires_on, "timezone": "America/Chicago"})


def move_days(user, days):
  """As if that many days had gone by."""
  with connect() as connection:
    connection.execute(
      """
      UPDATE member_messages SET created_at = created_at - %(gone)s, effective_at = effective_at - %(gone)s,
        expires_at = expires_at - %(gone)s, read_at = read_at - %(gone)s WHERE user_id = %(user)s
      """,
      {"gone": timedelta(days=days), "user": user["id"]},
    )


def words(messages):
  return [message["html"] for message in messages]


def test_the_dates_are_whole_days_in_the_sites_time_zone():
  assert when() == {"effective_at": None, "expires_at": None}
  # Today, or a day gone by, is now; the last day is shown to its end.
  assert when(day(0), day(0))["effective_at"] is None and when(day(-3))["effective_at"] is None
  assert when(day(0), day(0))["expires_at"] == datetime.combine(datetime.now(CHICAGO).date() + timedelta(days=1), time.min, CHICAGO)
  assert when(day(2))["effective_at"].isoformat().startswith(f"{day(2)}T00:00")
  with pytest.raises(member_messages.MessageProblem, match="before Effective on"):
    when(day(5), day(4))
  with pytest.raises(member_messages.MessageProblem, match="already passed"):
    when("", day(-1))
  with pytest.raises(member_messages.MessageProblem, match="as a date"):
    when("soon")


def test_a_message_shows_nowhere_before_its_effective_day():
  ruth = member("ruth")
  member_messages.send(ruth["id"], {"text": "Later"}, "Paul", when=when(day(2)))
  assert member_messages.all_messages(ruth["id"]) == [] and member_messages.take_unread(ruth["id"]) == []
  move_days(ruth, 3)
  assert words(member_messages.take_unread(ruth["id"])) == ["<p>Later</p>"]


def test_an_expired_message_is_not_shown_unless_it_was_seen():
  ruth = member("ruth")
  member_messages.send(ruth["id"], {"text": "Seen"}, "Paul", when=when("", day(1)))
  assert words(member_messages.take_unread(ruth["id"])) == ["<p>Seen</p>"]
  member_messages.send(ruth["id"], {"text": "Never seen"}, "Paul", when=when("", day(1)))
  assert len(member_messages.all_messages(ruth["id"])) == 2
  move_days(ruth, 3)
  assert member_messages.take_unread(ruth["id"]) == []
  assert words(member_messages.all_messages(ruth["id"])) == ["<p>Seen</p>"]


def test_a_message_to_all_users_goes_to_every_open_account():
  ruth, ben, closed = member("ruth"), member("ben"), member("closed")
  with connect() as connection:
    connection.execute("UPDATE users SET disabled_at = now() WHERE id = %s", (closed["id"],))
  note = f"Everyone {uuid.uuid4()}"
  try:
    count = json.loads(subprocess.run([sys.executable, str(TOOL), "count-all"], capture_output=True, text=True, check=True).stdout)["count"]
    done = subprocess.run(
      [sys.executable, str(TOOL), "send-all", "--by=Paul", "--level=important"],
      input=json.dumps({"text": note, "effective_on": day(0), "expires_on": day(1), "timezone": "America/Chicago"}),
      capture_output=True, text=True, check=True,
    )
    assert json.loads(done.stdout) == {"ok": True, "sent": count}
    assert words(member_messages.take_unread(ruth["id"])) == words(member_messages.take_unread(ben["id"])) == [f"<p>{note}</p>"]
    assert member_messages.all_messages(closed["id"]) == []
  finally:
    # It went to every account of the database the tests use, not only to these.
    with connect() as connection:
      connection.execute("DELETE FROM member_messages WHERE text = %s", (note,))
