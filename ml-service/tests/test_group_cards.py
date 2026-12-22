"""Tests for the cards of a leader's groups listed on My cards (group_cards.py). Real tables, with their own accounts
and groups, all removed after; temporary folders for the pictures (conftest.py)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import accounts
import card_videos
import group_schedules
import groups
import pii_sql
from main import app
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "group-cards-test.example"
LEADER = {"uid": 990601, "email": f"dan@{DOMAIN}"}
OTHER = {"uid": 990602, "email": f"olive@{DOMAIN}"}
JPEG = b"\xff\xd8\xff"
ON_DATE = (datetime.now(timezone.utc) + timedelta(days=60)).date()
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE owner_uid IN (%s, %s)", (LEADER["uid"], OTHER["uid"]))
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield
  clear()


def register(name):
  client.cookies.clear()
  response = client.post(
    "/account/register",
    json={"email": f"{name}@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": name.title()},
  )
  assert response.status_code == 200, response.text
  return response.json()["user"]


def log_in(name):
  client.cookies.clear()
  assert client.post("/account/login", json={"email": f"{name}@{DOMAIN}", "password": PASSWORD}).status_code == 200


def make_card(**changes):
  body = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16, "background": "plain", **changes}
  response = client.post("/saved-cards", json=body)
  assert response.status_code == 200, response.text
  return response.json()["card"]["id"]


def make_video(user_id):
  key = "a1" * 16
  path = card_videos.folder() / str(user_id) / f"{key}.jpg"
  path.parent.mkdir(parents=True, exist_ok=True)
  path.write_bytes(JPEG)
  path.with_suffix(".mp4").write_bytes(b"a video")
  with connect() as connection:
    return connection.execute(
      "INSERT INTO card_videos (user_id, key, title, song_title, keep_until) VALUES (%s, %s, 'Luke 2:11', 'Silent Night', now() + interval '90 days') RETURNING id",
      (user_id, key),
    ).fetchone()[0]


def make_group(name, owner=LEADER):
  return groups.save_group(None, {"name": name}, owner["uid"], "Leader", owner["email"])["id"]


def schedule(group_id, admin=LEADER, **changes):
  details = {
    "kind": "message", "subject": "Merry Christmas", "html": "<p>Hello.</p>", "repeat": "once", "on_date": ON_DATE.isoformat(),
    "send_time": "09:00", "timezone": "UTC", "admin": admin, **changes,
  }
  return group_schedules.add_schedule(group_id, details, "dan")["id"]


def listed():
  return client.get("/scheduled-cards").json()["group_cards"]


def test_a_leader_sees_the_cards_of_their_groups_with_the_groups_name():
  dan = register("dan")
  deacons, ushers = make_group("Deacons"), make_group("Ushers")
  with_card = schedule(deacons, saved_card=make_card())
  with_video = schedule(ushers, saved_video=make_video(dan["id"]), send_time="10:00")
  schedule(ushers, kind="verse", repeat="weekly", weekday=(ON_DATE.weekday() + 1) % 7, on_date=None, send_time="08:00")
  # No card: words alone, and words on a random picture.
  schedule(deacons)
  schedule(deacons, kind="picture", text="Hello.")

  verse, card, video = listed()
  day = f"{ON_DATE.strftime('%A, %B')} {ON_DATE.day}, {ON_DATE.year}"
  assert card == {
    "id": with_card, "group": "Deacons", "to_one_member": False, "subject": "Merry Christmas", "title": "John 3:16 (BSB)",
    "when": f"{day} at 9:00 AM UTC", "repeats": None, "is_video": False, "thumbnail": card["thumbnail"],
  }
  assert (video["id"], video["group"], video["title"], video["is_video"]) == (with_video, "Ushers", "Luke 2:11", True)
  assert client.get(card["thumbnail"]).content[:3] == JPEG and client.get(video["thumbnail"]).content == JPEG
  # A new verse each time, so there is no picture of it yet.
  assert verse["group"] == "Ushers" and verse["thumbnail"] is None and verse["repeats"].startswith("Every ")
  assert client.get(f"/scheduled-group-cards/{verse['id']}/thumbnail").status_code == 404


def test_nobody_else_sees_them_but_whoever_the_card_belongs_to():
  register("olive")
  card = make_card()
  register("dan")
  mine, others = make_group("Deacons"), make_group("Choir", OTHER)
  schedule(mine, saved_card=make_card())
  # Olive leads the choir only, but the card of this message of Dan's group is Olive's own.
  shared = schedule(mine, OTHER, saved_card=card)
  schedule(others, OTHER, saved_card=card)
  assert [each["group"] for each in listed()] == ["Deacons", "Deacons"]
  picture = listed()[0]["thumbnail"]
  log_in("olive")
  assert [each["group"] for each in listed()] == ["Deacons", "Choir"] and listed()[0]["id"] == shared
  assert client.get(picture).status_code == 404

  member = register("mary")
  groups.add_member(mine, {"email": member["email"]})
  assert listed() == [] and client.get(picture).status_code == 404
  client.cookies.clear()
  assert client.get("/scheduled-cards").status_code == 401 and client.get(picture).status_code == 401


def test_one_that_went_or_lost_its_card_is_no_longer_listed():
  register("dan")
  group_id = make_group("Deacons")
  card = make_card()
  first, second = schedule(group_id, saved_card=card), schedule(group_id, saved_card=card, send_time="10:00")
  with connect() as connection:
    connection.execute("UPDATE group_schedules SET next_run_at = NULL WHERE id = %s", (first,))
  assert [each["id"] for each in listed()] == [second]
  client.delete(f"/saved-cards/{card}")
  assert listed() == []
