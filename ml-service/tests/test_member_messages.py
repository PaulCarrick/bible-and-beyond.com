"""Messages from the administrators to one member (member_messages.py): kept, shown once (marked read as they are
handed over), all of them on My messages, levels, the tool. Real database; only its own @member-messages-test.example
accounts."""

import json
import subprocess
import sys
from pathlib import Path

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
