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

MIGRATION = Path(__file__).resolve().parent.parent / "database" / "migrations" / "152_add_member_notices.sql"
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
    connection.execute(
      """
      UPDATE member_notices SET created_at = created_at - %(gone)s, effective_at = effective_at - %(gone)s,
        expires_at = expires_at - %(gone)s WHERE id IN (SELECT notice_id FROM member_messages WHERE user_id = %(user)s)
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
      connection.execute("DELETE FROM member_notices WHERE text = %s", (note,))


def tool(*arguments, details=None):
  done = subprocess.run(
    [sys.executable, str(TOOL), *arguments, "--timezone=America/Chicago"] if details is None else [sys.executable, str(TOOL), *arguments],
    input=json.dumps((details or {}) | {"timezone": "America/Chicago"}), capture_output=True, text=True,
  )
  return json.loads(done.stdout)


def test_a_notice_is_changed_after_it_was_sent():
  ruth = member("ruth")
  whose = ("user", ruth["id"])
  member_messages.send(ruth["id"], {"html": "<p>Meting on <strong>Monday</strong></p>"}, "Paul", when=when("", day(1)))
  [notice] = member_messages.list_notices(*whose, "America/Chicago")
  assert (notice["state"], notice["seen"], notice["recipients"], notice["expires_on"], notice["edited_on"]) == ("showing", 0, 1, day(1), "")
  changes = {"html": "<p>Meeting on <em>Tuesday</em></p>", "level": "important", "effective_on": day(2), "expires_on": day(4), "timezone": "America/Chicago"}
  changed = member_messages.update_notice(notice["id"], *whose, changes)
  assert (changed["html"], changed["level"], changed["effective_on"], changed["expires_on"]) == (changes["html"], "important", day(2), day(4))
  assert (changed["state"], changed["sent_by"], changed["edited_on"]) == ("waiting", "Paul", day(0))
  assert member_messages.take_unread(ruth["id"]) == []
  # Back to now, never expiring: shown with the new words.
  member_messages.update_notice(notice["id"], *whose, changes | {"effective_on": "", "expires_on": ""})
  [shown] = member_messages.take_unread(ruth["id"])
  assert (shown["html"], shown["level"]) == (changes["html"], "important")
  # Seen: a later change is on My messages, not in the banner again.
  member_messages.update_notice(notice["id"], *whose, changes | {"text": "Cancelled", "html": "<p>Cancelled</p>", "effective_on": "", "expires_on": ""})
  assert member_messages.take_unread(ruth["id"]) == []
  assert words(member_messages.all_messages(ruth["id"])) == ["<p>Cancelled</p>"]
  assert member_messages.get_notice(notice["id"], *whose)["seen"] == 1


def test_what_a_change_refuses():
  ruth, ben = member("ruth"), member("ben")
  member_messages.send(ruth["id"], {"text": "Hello"}, "Paul", when=when("", day(1)))
  [notice] = member_messages.list_notices("user", ruth["id"])
  fields = {"text": "Hello", "level": "warning", "timezone": "America/Chicago"}
  for wrong in ({"text": " "}, {"level": "urgent"}, {"expires_on": day(-1)}, {"effective_on": day(3), "expires_on": day(2)}):
    with pytest.raises(member_messages.MessageProblem):
      member_messages.update_notice(notice["id"], "user", ruth["id"], fields | wrong)
  # Not through another account, a group or all users.
  for audience in (("user", ben["id"]), ("group", 1), ("all", None)):
    with pytest.raises(member_messages.MessageProblem, match="no such notice"):
      member_messages.update_notice(notice["id"], *audience, fields)
    with pytest.raises(member_messages.MessageProblem, match="no such notice"):
      member_messages.delete_notice(notice["id"], *audience)
  assert words(member_messages.all_messages(ruth["id"])) == ["<p>Hello</p>"]
  # An expired one may keep the day it had, or be given a new one.
  move_days(ruth, 5)
  expired = member_messages.get_notice(notice["id"], "user", ruth["id"], "America/Chicago")
  assert (expired["state"], expired["expires_on"]) == ("expired", day(-4))
  kept = member_messages.update_notice(notice["id"], "user", ruth["id"], fields | {"text": "Fixed", "expires_on": day(-4)})
  assert (kept["state"], kept["html"], kept["expires_on"]) == ("expired", "<p>Fixed</p>", day(-4))
  assert member_messages.update_notice(notice["id"], "user", ruth["id"], fields | {"expires_on": day(3)})["state"] == "showing"


def test_a_notice_to_all_users_is_changed_and_deleted_for_everyone():
  ruth, ben = member("ruth"), member("ben")
  note = f"Everyone {uuid.uuid4()}"
  try:
    member_messages.send_to_all({"text": note}, "Paul")
    assert words(member_messages.take_unread(ruth["id"])) == [f"<p>{note}</p>"]
    [notice] = [item for item in tool("notices")["notices"] if item["subject"].startswith(note[:40])]
    assert (notice["seen"], notice["sent_by"]) == (1, "Paul") and notice["recipients"] >= 2
    assert tool("get-notice", f"--id={notice['id']}")["notice"]["html"] == f"<p>{note}</p>"
    changed = tool("update-notice", f"--id={notice['id']}", details={"text": note + " changed", "level": "warning"})
    assert changed["ok"] and changed["notice"]["level"] == "warning"
    assert member_messages.take_unread(ruth["id"]) == []
    assert words(member_messages.all_messages(ruth["id"])) == words(member_messages.take_unread(ben["id"])) == [f"<p>{note} changed</p>"]
    assert tool("delete-notice", f"--id={notice['id']}")["ok"]
    assert member_messages.all_messages(ruth["id"]) == member_messages.all_messages(ben["id"]) == []
    assert tool("get-notice", f"--id={notice['id']}") == {"ok": False, "error": "There is no such notice here. It may have been deleted."}
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM member_messages WHERE text LIKE %s", (note + "%",))
      connection.execute("DELETE FROM member_notices WHERE text LIKE %s", (note + "%",))


def test_notices_from_before_are_matched_only_when_it_is_certain():
  """Migration 152 on messages kept as they were before it, in a transaction that is taken back."""
  import groups

  people = [member(name) for name in ("ruth", "ben", "anna")]
  group = groups.save_group(None, {"name": "Notices group", "description": ""}, 990077, "Dave", "dave@example.org")
  try:
    with connect() as connection:
      def keep(user, text, sent_by, seconds):
        connection.execute(
          "INSERT INTO member_messages (user_id, html, text, sent_by, level, created_at) VALUES (%s, %s, %s, %s, 'warning', now() - interval '1 day' + make_interval(secs => %s))",
          (user["id"], f"<p>{text}</p>", text, sent_by, seconds),
        )

      def sent_line(text, count, seconds):
        connection.execute(
          "INSERT INTO group_messages (group_id, kind, subject, text, sent_by, emailed, skipped, sent_at) VALUES (%s, 'notice', %s, %s, 'dave', %s, 0, now() - interval '1 day' + make_interval(secs => %s))",
          (group["id"], text, text, count, seconds),
        )

      connection.execute("UPDATE member_messages SET notice_id = NULL")
      connection.execute("DROP TABLE member_notices CASCADE")
      connection.execute("ALTER TABLE member_messages DROP COLUMN notice_id")
      for person in people:
        keep(person, "To all", "Paul", 0)
      for second, person in enumerate(people):
        keep(person, "To the group", "dave (Notices group)", 10 + second * 0.01)
      sent_line("To the group", 3, 11)
      # One copy is gone (a deleted account), so it is not certain.
      for second, person in enumerate(people[:2]):
        keep(person, "Doubtful", "dave (Notices group)", 20 + second * 0.01)
      sent_line("Doubtful", 3, 21)
      # The same words to two accounts at different times are two messages, or one: not certain.
      keep(people[0], "Twice", "Paul", 30)
      keep(people[1], "Twice", "Paul", 90)
      keep(people[0], "Just Ruth", "Paul", 40)
      for _ in range(2):  # Every migration runs again at each deploy.
        connection.execute(MIGRATION.read_text(encoding="utf-8"))
      found = connection.execute(
        """
        SELECT m.text, n.audience, count(DISTINCT n.id), count(*), bool_and(n.group_id = %(group)s AND n.group_message_id IS NOT NULL)
        FROM member_messages m LEFT JOIN member_notices n ON n.id = m.notice_id
        WHERE m.user_id = ANY (%(people)s) GROUP BY m.text, n.audience ORDER BY m.text
        """,
        {"group": group["id"], "people": [person["id"] for person in people]},
      ).fetchall()
      connection.rollback()
    assert [row[:4] for row in found] == [
      ("Doubtful", None, 0, 2), ("Just Ruth", "user", 1, 1), ("To all", "all", 1, 3), ("To the group", "group", 1, 3), ("Twice", None, 0, 2),
    ]
    assert found[3][4] is True
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE owner_uid = 990077")


def shown(client):
  return [message["html"] for message in client.get("/messages/unread").json()["messages"]]


def test_the_same_message_twice_is_shown_once_and_both_are_read():
  ruth = member("ruth")
  client = logged_in("ruth")
  member_messages.send(ruth["id"], {"html": "<p>Merry Christmas!</p>"}, "Paul (Hospitality)")
  member_messages.send(ruth["id"], {"html": "<p><strong>merry  christmas</strong></p>"}, "Paul", "important")
  assert shown(client) == ["<p><strong>merry  christmas</strong></p>"]
  assert shown(client) == []
  everything = client.get("/messages").json()["messages"]
  assert [message["sent_by"] for message in everything] == ["Paul"]
  # A copy that comes after it was seen is not shown either, but both copies are kept, read.
  member_messages.send(ruth["id"], {"text": "Merry Christmas"}, "Paul")
  assert shown(client) == []
  with connect() as connection:
    counts = connection.execute(
      "SELECT count(*), count(read_at) FROM member_messages WHERE user_id = %s", (ruth["id"],)
    ).fetchone()
  assert counts == (3, 3)


def test_messages_that_differ_or_are_repeated_a_week_later_both_show():
  ruth = member("ruth")
  client = logged_in("ruth")
  member_messages.send(ruth["id"], {"html": '<p><a href="https://example.test/a">Sign up</a></p>'}, "Paul")
  member_messages.send(ruth["id"], {"html": '<p><a href="https://example.test/b">Sign up</a></p>'}, "Paul")
  member_messages.send(ruth["id"], {"text": "!!!"}, "Paul")
  member_messages.send(ruth["id"], {"text": "???"}, "Paul")
  assert len(shown(client)) == 4
  member_messages.send(ruth["id"], {"text": "Meeting tonight"}, "Paul")
  assert len(shown(client)) == 1
  with connect() as connection:
    connection.execute(
      "UPDATE member_messages SET created_at = created_at - interval '7 days', effective_at = effective_at - interval '7 days' WHERE user_id = %s",
      (ruth["id"],),
    )
  member_messages.send(ruth["id"], {"text": "Meeting tonight"}, "Paul")
  assert shown(client) == ["<p>Meeting tonight</p>"]
  assert len(client.get("/messages").json()["messages"]) == 6
