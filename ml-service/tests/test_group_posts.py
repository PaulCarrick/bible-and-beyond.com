"""Tests for Conversations posts sent to one of the author's groups (conversations.to_group_id): only the author and
the group's members see the post and its replies, the members are told, others (and Get Conversation Posts) are not,
and only groups the author is in can be chosen. Mail is faked; real tables, their own @group-posts-test.example
accounts."""

import pytest
from fastapi.testclient import TestClient

import accounts
import conversations
import direct_posts
import post_moderation
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
DOMAIN = "group-posts-test.example"
client = TestClient(app)
SETTINGS = {"smtp_host": "x", "smtp_port": 25, "from_address": "site@example.test", "to_address": "o@example.test", "subject": "s"}


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
  sent = []
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  for module in (conversations, direct_posts):
    monkeypatch.setattr(module, "load_mail_settings", lambda: SETTINGS)
    monkeypatch.setattr(module, "send_email", lambda settings, email, recipients=None: sent.append(email))
  checked = []
  monkeypatch.setattr(post_moderation, "check", lambda text, title="", board="conversations", what="post": checked.append(text))

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE name LIKE 'Group posts test %'")
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield {"sent": sent, "checked": checked}
  clear()


def sign_up(name, watcher=False):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title(), "last_name": "Test"},
  )
  user_id = response.json()["user"]["id"]
  with connect() as connection:
    connection.execute(
      "UPDATE users SET use_conversations = true, email_verified_at = now(), get_conversation_posts = %s, conversation_posts_token = 'tok-' || id WHERE id = %s",
      (watcher, user_id),
    )
  return user_id


def log_in(name):
  client.cookies.clear()
  assert client.post("/account/login", json={"email": f"{name}@{DOMAIN}", "password": PASSWORD}).status_code == 200


def make_group(name, user_ids, stopped=()):
  with connect() as connection:
    group_id = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name) VALUES (%s, 9999, 'Leader') RETURNING id", (f"Group posts test {name}",)
    ).fetchone()[0]
    for user_id in user_ids:
      connection.execute(
        "INSERT INTO group_members (group_id, user_id, stop_token, stopped_at) VALUES (%s, %s, %s, CASE WHEN %s THEN now() END)",
        (group_id, user_id, f"gp-{group_id}-{user_id}", user_id in stopped),
      )
  return group_id


def titles():
  return [post["title"] for post in client.get("/conversations").json()["posts"]]


def test_a_post_to_a_group_is_seen_and_told_only_to_its_members(mailbox):
  paul = sign_up("paul")
  ruth = sign_up("ruth")
  quiet = sign_up("quiet")
  sign_up("outsider", watcher=True)
  choir = make_group("Choir", [paul, ruth, quiet], stopped=[quiet])
  other = make_group("Ushers", [ruth])
  log_in("paul")
  (mine,) = [group for group in client.get("/my-groups").json()["groups"] if group["id"] == choir]
  assert mine["name"] == "Group posts test Choir" and [member["name"] for member in mine["members"]] == ["Ruth Test"]
  # Only a group the author is in; not to one member and a group at once.
  assert client.post("/conversations", json={"title": "No", "body": "<p>x</p>", "to_group_id": other}).status_code == 422
  assert client.post("/conversations", json={"title": "No", "body": "<p>x</p>", "to_group_id": choir, "recipient_id": ruth}).status_code == 422
  posted = client.post("/conversations", json={"title": "Practice moved", "body": "<p>Thursday at 7</p>", "to_group_id": choir})
  assert posted.status_code == 200, posted.text
  assert posted.json()["post"]["to_group"] == {"id": choir, "name": "Group posts test Choir"}
  assert mailbox["checked"] == []  # private to the group, like a post to one member: not sent to the AI check
  # Ruth is told; the member who stopped the group's messages and the watcher outside are not.
  assert [email["To"] for email in mailbox["sent"]] == [f"ruth@{DOMAIN}"]
  assert "Practice moved" in mailbox["sent"][0]["Subject"] and "Group posts test Choir" in mailbox["sent"][0]["Subject"]
  post_id = posted.json()["post"]["id"]
  # The members see it (even one who stopped its messages) and can reply; anyone else cannot.
  for name in ("ruth", "quiet"):
    log_in(name)
    assert "Practice moved" in titles()
  log_in("ruth")
  assert client.post(f"/conversations/{post_id}/replies", json={"body": "<p>I can come</p>"}).status_code == 200
  log_in("outsider")
  assert "Practice moved" not in titles()
  assert client.post(f"/conversations/{post_id}/replies", json={"body": "<p>Me too</p>"}).status_code == 404
  client.cookies.clear()
  assert "Practice moved" not in titles()


def test_some_members_can_be_left_out_of_the_notice_of_a_group_post(mailbox):
  paul, ruth, silas = sign_up("paul"), sign_up("ruth"), sign_up("silas")
  choir = make_group("Choir", [paul, ruth, silas])
  log_in("paul")
  (mine,) = client.get("/my-groups").json()["groups"]
  chosen = [member["id"] for member in mine["members"] if member["name"] == "Silas Test"]
  answer = client.post("/conversations", json={"title": "Solo", "body": "<p>For Silas</p>", "to_group_id": choir, "member_ids": chosen})
  assert answer.status_code == 200, answer.text
  assert [email["To"] for email in mailbox["sent"]] == [f"silas@{DOMAIN}"]
  # Ruth was not told, but is in the group, so she can still read it.
  log_in("ruth")
  assert "Solo" in titles()
