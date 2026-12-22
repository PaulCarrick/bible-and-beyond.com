"""Tests for a verse card with a song as an MP4 (card_songs.py, card_videos.py). ffmpeg is really run, on short made-up
sounds. They use the real tables with their own accounts and songs, temporary folders (conftest.py), and remove their
rows after."""

import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import accounts
import card_songs
import card_videos
import custom_cards
import group_schedules
import groups
import member_messages
import music
import pii_sql
import saved_cards
import scheduled_cards
import site_users
import sms
from main import app
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "card-videos-test.example"
SITE_SONG = "card-videos-test-song"
HIDDEN_SONG = "card-videos-test-hidden"
TOOL = Path(__file__).resolve().parent.parent / "scripts" / "manage_member_messages.py"
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text: None)
  monkeypatch.setattr(music, "music_folder", lambda: tmp_path / "music")
  (tmp_path / "music").mkdir()
  card_videos._videos.clear()
  card_videos._made_today.clear()

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM music_tracks WHERE id LIKE 'card-videos-test-%'")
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


def sound(path, *arguments, seconds=3):
  subprocess.run(
    [card_songs.ffmpeg_program(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
     *arguments, str(path)],
    check=True,
  )
  return path


def about(path) -> str:
  """What ffmpeg says a file holds."""
  return subprocess.run([card_songs.ffmpeg_program(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr


def upload(data: bytes, name: str):
  """Sends a song as the page does, in parts, and answers the last response."""
  key = ""
  for part, start in enumerate(range(0, len(data), 900_000)):
    response = client.post(f"/card-song-uploads?part={part}&upload={key}", content=data[start:start + 900_000])
    if response.status_code != 200:
      return response
    key = response.json()["upload"]
  return client.post("/card-songs", json={"upload": key, "name": name})


def saved_card(**choices) -> dict:
  body = {"translation": "BSB", "book": 43, "chapter": 3, "verse": 16, "background": "plain", **choices}
  response = client.post("/saved-cards", json=body)
  assert response.status_code == 200, response.text
  return response.json()["card"]


def make(card_id, song_id, seconds=30) -> dict:
  """Asks for a video and waits for it."""
  response = client.post("/card-videos", json={"card_id": card_id, "song_id": song_id, "seconds": seconds})
  assert response.status_code == 200, response.text
  video = response.json()
  for _ in range(300):
    if video["state"] != "making":
      break
    time.sleep(0.1)
    video = client.get(f"/card-videos/{video['id']}").json()
  return video


def site_song(tmp_path, song_id, is_published):
  details = {"title": "Amazing Grace", "author": "John Newton"}
  music.upload(sound(tmp_path / f"{song_id}.mp3"), f"{song_id}.mp3", song_id, details)
  if is_published:
    music.set_published(song_id, True)


def test_everything_needs_a_login():
  assert client.get("/card-songs").status_code == 401
  assert client.post("/card-song-uploads", content=b"x").status_code == 401
  assert client.post("/card-songs", json={"upload": "x", "name": "x"}).status_code == 401
  assert client.delete("/card-songs/own-x").status_code == 401
  assert client.post("/card-videos", json={"card_id": 1, "song_id": "x", "seconds": 30}).status_code == 401
  assert client.get("/card-videos/x").status_code == 401
  assert client.get("/card-videos/x/file").status_code == 401


def test_a_member_uploads_a_song_and_only_its_sound_is_kept_for_them_alone(tmp_path):
  register("ann")
  # A WAV of 14 seconds is more than one part.
  data = sound(tmp_path / "long.wav", "-metadata", "title=Secret", seconds=14).read_bytes()
  assert len(data) > 900_000
  song = upload(data, "My_first song.wav").json()["song"]
  assert song["title"] == "My first song"
  assert client.get("/card-songs").json()["own"] == [song]
  [kept] = card_songs.folder().glob("*/*.m4a")
  assert "Audio: aac" in about(kept) and "Secret" not in about(kept)
  assert list((card_songs.folder() / "pending").iterdir()) == []

  register("ben")
  assert client.get("/card-songs").json()["own"] == []
  assert client.delete(f"/card-songs/{song['id']}").status_code == 404
  assert client.post("/card-videos", json={"card_id": saved_card()["id"], "song_id": song["id"], "seconds": 30}).status_code == 404


@pytest.mark.parametrize("name, arguments", [
  ("song.mp3", []), ("song.m4a", ["-c:a", "aac"]), ("song.mp4", ["-c:a", "aac"]),
])
def test_the_kinds_of_song_file_are_read(tmp_path, name, arguments):
  register("ann")
  response = upload(sound(tmp_path / name, *arguments).read_bytes(), name)
  assert response.status_code == 200, response.text


def test_what_is_not_a_song_is_refused_and_nothing_is_left(tmp_path, monkeypatch):
  register("ann")
  playlist = b"#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n"
  for data in (b"just words", playlist, b"ID3" + playlist, b"\x00\x00\x00\x18ftypisom" + b"\x00" * 50):
    assert upload(data, "song.mp3").status_code == 422
  assert client.post("/card-songs", json={"upload": "../../etc", "name": "x"}).status_code == 404
  assert [path for path in card_songs.folder().rglob("*") if path.is_file()] == []

  monkeypatch.setattr(card_songs, "MAX_UPLOAD_BYTES", 1_000_000)
  assert upload(b"ID3" + b"\x00" * 1_800_000, "song.mp3").status_code == 413

  good = sound(tmp_path / "good.mp3").read_bytes()
  monkeypatch.setattr(card_songs, "MAX_SONGS", 1)
  song = upload(good, "good.mp3").json()["song"]
  assert upload(good, "again.mp3").status_code == 409
  assert client.delete(f"/card-songs/{song['id']}").json()["own"] == []
  assert upload(good, "again.mp3").status_code == 200


def test_every_published_song_of_the_site_is_offered_and_a_video_is_made_with_it(tmp_path):
  site_song(tmp_path, SITE_SONG, True)
  site_song(tmp_path, HIDDEN_SONG, False)
  music.add_spotify("card-videos-test-spotify", "https://open.spotify.com/track/" + "a" * 22, {"title": "Elsewhere"})
  music.set_published("card-videos-test-spotify", True)
  register("ann")
  offered = {song["id"]: song for song in client.get("/card-songs").json()["site"]}
  assert offered[SITE_SONG] == {"id": SITE_SONG, "title": "Amazing Grace", "author": "John Newton"}
  assert HIDDEN_SONG not in offered and "card-videos-test-spotify" not in offered
  card = saved_card()
  for refused in (HIDDEN_SONG, "card-videos-test-spotify"):
    assert client.post("/card-videos", json={"card_id": card["id"], "song_id": refused, "seconds": 30}).status_code == 404

  video = make(card["id"], SITE_SONG)
  assert video["state"] == "ready", video
  response = client.get(f"/card-videos/{video['id']}/file")
  assert response.headers["content-type"] == "video/mp4" and "private" in response.headers["cache-control"]
  # Its index comes before the picture and sound, so it starts playing while it loads.
  assert response.content.index(b"moov") < response.content.index(b"mdat")
  path = tmp_path / "video.mp4"
  path.write_bytes(response.content)
  words = about(path)
  assert re.search(r"Video: h264.*yuv420p.*1080x1350", words) and "Audio: aac" in words
  assert re.search(r"Duration: 00:00:0[23]\.", words), "the video ends with the song"
  assert sorted(file.suffix for file in card_videos.folder().glob("*/*")) == [".jpg", ".mp4"]

  register("ben")
  assert client.get(f"/card-videos/{video['id']}").status_code == 404
  assert client.get(f"/card-videos/{video['id']}/file").status_code == 404
  assert client.post("/card-videos", json={"card_id": card["id"], "song_id": SITE_SONG, "seconds": 30}).status_code == 404


def test_a_song_is_cut_to_the_length_chosen_and_the_whole_song_is_not(tmp_path):
  register("ann")
  song = upload(sound(tmp_path / "long.mp3", seconds=70).read_bytes(), "long.mp3").json()["song"]
  card = saved_card(orientation="landscape")
  for seconds, expected in ((30, "00:00:30"), (600, "00:01:10")):
    video = make(card["id"], song["id"], seconds)
    path = tmp_path / "video.mp4"
    path.write_bytes(client.get(f"/card-videos/{video['id']}/file").content)
    assert f"Duration: {expected}" in about(path) and "1350x1080" in about(path)
  assert client.post("/card-videos", json={"card_id": card["id"], "song_id": song["id"], "seconds": 45}).status_code == 422


def test_a_card_with_an_odd_side_is_made_even(tmp_path):
  from PIL import Image

  path = tmp_path / "card.jpg"
  Image.new("RGB", (1080, 1621), "blue").save(path)
  assert card_videos._picture(path, {"is_own": True}).size == (1080, 1620)


def test_one_video_at_a_time_and_a_daily_limit(tmp_path, monkeypatch):
  user = register("ann")
  song = upload(sound(tmp_path / "song.mp3").read_bytes(), "song.mp3").json()["song"]
  body = {"card_id": saved_card()["id"], "song_id": song["id"], "seconds": 30}
  card_videos._videos["waiting"] = {"user_id": user["id"], "state": "making", "problem": ""}
  assert client.post("/card-videos", json=body).status_code == 409
  card_videos._videos["waiting"]["user_id"] = 0
  monkeypatch.setattr(card_videos, "MAX_WAITING", 1)
  assert client.post("/card-videos", json=body).status_code == 503
  card_videos._videos.clear()
  monkeypatch.setattr(card_videos, "VIDEOS_PER_DAY", 1)
  assert make(body["card_id"], song["id"])["state"] == "ready"
  assert client.post("/card-videos", json=body).status_code == 429


def test_a_failure_is_told_and_leaves_nothing(tmp_path, monkeypatch):
  register("ann")
  song = upload(sound(tmp_path / "song.mp3").read_bytes(), "song.mp3").json()["song"]
  next(card_songs.folder().glob("*/*.m4a")).write_bytes(b"broken")
  video = make(saved_card()["id"], song["id"])
  assert video["state"] == "failed" and "could not be made" in video["problem"]
  assert list(card_videos.folder().glob("*/*")) == []


def test_a_deleted_account_takes_its_songs_and_videos(tmp_path):
  user = register("ann")
  make_one(tmp_path)
  site_users.delete_user(user["id"])
  assert not (card_songs.folder() / str(user["id"])).exists() and not (card_videos.folder() / str(user["id"])).exists()


def make_one(tmp_path, name="song") -> dict:
  """A video of the member logged in, as My cards lists it."""
  song = upload(sound(tmp_path / f"{name}.mp3").read_bytes(), f"{name}.mp3").json()["song"]
  video = make(saved_card()["id"], song["id"])
  assert video["state"] == "ready", video
  return client.get("/card-videos").json()["videos"][0]


def pass_months(video, months):
  with connect() as connection:
    connection.execute("UPDATE card_videos SET keep_until = keep_until - %s * interval '1 month' WHERE key = %s", (months, video["id"]))


def is_kept(video) -> bool:
  card_videos.remove_old()
  return client.get(f"/card-video/{video['id']}").status_code == 200


def test_a_video_is_kept_a_month_on_my_cards(tmp_path, monkeypatch):
  register("ann")
  video = make_one(tmp_path)
  assert "John 3:16" in video["title"] and video["song"] == "song"
  assert is_kept(video)
  assert client.delete(f"/card-videos/{'0' * 32}").status_code == 404
  register("ben")
  assert client.get("/card-videos").json()["videos"] == []
  assert client.delete(f"/card-videos/{video['id']}").status_code == 404
  assert is_kept(video)
  pass_months(video, 2)
  assert not is_kept(video)
  assert list(card_videos.folder().glob("*/*")) == []

  second = make_one(tmp_path, "second")
  monkeypatch.setattr(card_videos, "MAX_VIDEOS", 1)
  song = client.get("/card-songs").json()["own"][0]
  body = {"card_id": saved_card(verse=17)["id"], "song_id": song["id"], "seconds": 30}
  assert client.post("/card-videos", json=body).status_code == 409
  assert client.delete(f"/card-videos/{second['id']}").json()["videos"] == []
  assert list(card_videos.folder().glob("*/*")) == []


def test_a_new_video_of_a_card_replaces_its_old_one_once_it_is_ready(tmp_path, monkeypatch):
  user = register("ann")
  first = make_one(tmp_path)
  link = f"/card-video/{first['id']}/file"
  old_file, old_picture = client.get(link).content, client.get(f"/card-video/{first['id']}/picture").content
  member_messages.send(user["id"], {"text": "Watch."}, "Dave", video_id=first["number"])
  card = saved_card()
  second_song = upload(sound(tmp_path / "second.mp3", seconds=5).read_bytes(), "second.mp3").json()["song"]

  # While it is being made, and when it fails, the old one stays.
  run_ffmpeg = card_songs.run_ffmpeg
  seen = []

  def fail(arguments, timeout_seconds):
    seen.append((client.get(f"/card-videos/{first['id']}").json()["state"], client.get(link).content == old_file))
    raise subprocess.SubprocessError()

  monkeypatch.setattr(card_songs, "run_ffmpeg", fail)
  assert make(card["id"], second_song["id"])["state"] == "failed"
  assert seen == [("making", True)]
  assert client.get(link).content == old_file and client.get(f"/card-video/{first['id']}/picture").content == old_picture

  monkeypatch.setattr(card_songs, "run_ffmpeg", run_ffmpeg)
  monkeypatch.setattr(card_videos, "MAX_VIDEOS", 1)
  assert make(card["id"], second_song["id"])["state"] == "ready"
  [video] = client.get("/card-videos").json()["videos"]
  assert (video["id"], video["number"], video["song"]) == (first["id"], first["number"], "second")
  assert client.get(link).content != old_file, "links already sent play the new one"
  assert client.get("/messages").json()["messages"][0]["video"] == first["id"]
  assert sorted(file.suffix for file in card_videos.folder().glob("*/*")) == [".jpg", ".mp4"]

  # Another card's video is another one, and a video that names no card stays.
  monkeypatch.setattr(card_videos, "MAX_VIDEOS", 30)
  make(saved_card(verse=17)["id"], second_song["id"])
  assert len(client.get("/card-videos").json()["videos"]) == 2
  with connect() as connection:
    connection.execute("UPDATE card_videos SET card_id = NULL WHERE key = %s", (first["id"],))
  make(card["id"], second_song["id"])
  assert len(client.get("/card-videos").json()["videos"]) == 3


def test_a_video_made_before_they_were_kept_is_listed(tmp_path):
  register("ann")
  video = make_one(tmp_path)
  with connect() as connection:
    connection.execute("DELETE FROM card_videos WHERE key = %s", (video["id"],))
  for picture in card_videos.folder().glob("*/*.jpg"):
    picture.unlink()
  [listed] = client.get("/card-videos").json()["videos"]
  assert listed["id"] == video["id"] and listed["title"] == "Verse card"
  assert client.get(f"/card-video/{video['id']}/picture").content[:3] == b"\xff\xd8\xff"


def test_anyone_with_the_link_plays_a_video_even_when_login_is_required(tmp_path, monkeypatch):
  register("ann")
  video = make_one(tmp_path)
  client.cookies.clear()
  monkeypatch.setattr("main.login_is_required", lambda: True)
  page = client.get(f"/card-video/{video['id']}")
  assert page.status_code == 200 and f"/card-video/{video['id']}/file" in page.text and "noindex" in page.text
  part = client.get(f"/card-video/{video['id']}/file", headers={"Range": "bytes=0-99"})
  assert part.status_code == 206 and len(part.content) == 100, "phones ask for a video in parts"
  assert client.get(f"/card-video/{'0' * 32}").status_code == 404
  assert client.get(f"/card-video/{video['id']}/other").status_code == 422
  assert client.get("/card-videos").status_code == 401


# --- in emails and notices -----------------------------------------------------------------------------------

ADMIN = {"uid": 7777, "email": f"dave@{DOMAIN}"}


@pytest.fixture
def emails(monkeypatch):
  sent = []
  monkeypatch.setenv("SITE_URL", "https://site.example")
  monkeypatch.setattr(groups, "load_mail_settings", lambda: {"from_address": "site@site.example"})
  monkeypatch.setattr(groups, "send_email", lambda settings, email, recipients=None: sent.append(email))
  return sent


@pytest.fixture
def group(tmp_path):
  """Dave's group with one contact, and Dave's video in .video (its number for the admin forms in "number")."""
  register("dave")
  video = make_one(tmp_path)
  made = groups.save_group(None, {"name": "Card videos test group"}, 7777, "Dave", ADMIN["email"])
  groups.add_member(made["id"], {"email": f"contact@{DOMAIN}", "name": "Carl"})
  yield {"id": made["id"], "video": video, "member": groups.get_group(made["id"])["members"][0]["id"]}
  groups.delete_group(made["id"])


def check_email(email, video):
  link = f"https://site.example/api/card-video/{video['id']}"
  html = email.get_body(("html",)).get_content()
  assert re.search(f'<a href="{link}"><img src="cid:', html) and f"Watch the video: {link}" in email.get_body(("plain",)).get_content()
  assert not list(email.iter_attachments()), "the picture opens the video, so nothing is attached"


def test_a_video_goes_in_a_group_message_and_an_email_to_one_member(emails, group):
  assert [each["id"] for each in saved_cards.admin_cards(7777, ADMIN["email"])["videos"]] == [group["video"]["number"]]
  details = {"subject": "Hi", "saved_video": group["video"]["number"], "admin": ADMIN}
  pass_months(group["video"], 2)
  for words in ({"text": "Hello."}, {"html": "<p>Hello <strong>all</strong>.</p>"}):
    emails.clear()
    assert groups.send(group["id"], "message", {**details, **words}, "dave", pause=0)["emailed"] == 1
    for email in emails:
      check_email(email, group["video"])
  assert is_kept(group["video"]), "the month starts again when it goes out"
  emails.clear()
  groups.email_member(group["id"], group["member"], "Hello.", "dave", card=groups._saved_card(details))
  check_email(emails[0], group["video"])
  with pytest.raises(groups.GroupProblem):
    groups.send(group["id"], "message", {**details, "text": "Hello.", "admin": {"uid": 1, "email": "nobody@example.test"}}, "x", pause=0)


def test_a_scheduled_email_keeps_its_video_until_it_has_gone(emails, group):
  now = datetime.now(timezone.utc)
  details = {
    "kind": "message", "subject": "Later", "html": "<p>Hello.</p>", "repeat": "once", "on_date": (now + timedelta(days=90)).date().isoformat(),
    "send_time": "09:00", "timezone": "UTC", "saved_video": group["video"]["number"], "admin": ADMIN,
  }
  schedule = group_schedules.add_schedule(group["id"], details, "dave")
  assert schedule["saved_video_id"] == group["video"]["number"] and schedule["saved_card_id"] is None
  pass_months(group["video"], 3)
  assert is_kept(group["video"]), "it waits for its email"
  # Someone else may change the words and keep the video.
  changed = group_schedules.update_schedule(group["id"], schedule["id"], {**details, "admin": {"uid": 1, "email": ""}, "subject": "Changed"})
  assert changed["saved_video_id"] == group["video"]["number"]
  due = datetime.combine((now + timedelta(days=90)).date(), datetime.min.time(), timezone.utc) + timedelta(hours=9, minutes=5)
  assert group_schedules.send_due(due, pause=0)["sent"] == 1
  check_email(emails[0], group["video"])
  assert is_kept(group["video"]), "and stays a month after it went"
  pass_months(group["video"], 2)
  assert not is_kept(group["video"])
  assert group_schedules.get_schedule(group["id"], schedule["id"])["saved_video_id"] is None


def tool(*arguments, details):
  run = subprocess.run([sys.executable, str(TOOL), *arguments], input=json.dumps(details), capture_output=True, text=True)
  return json.loads(run.stdout)


def test_a_notice_plays_its_video_until_it_is_deleted(group):
  ann = register("ann")
  number, key = group["video"]["number"], group["video"]["id"]
  words = {"text": "Watch this.", "saved_video": number}
  assert not tool("send", f"--user={ann['id']}", details={**words, "admin": {"uid": 1, "email": ""}})["ok"]
  assert tool("send", f"--user={ann['id']}", "--by=Dave", details={**words, "admin": ADMIN})["message"]["video"] == key
  [message] = client.get("/messages/unread").json()["messages"]
  assert message["video"] == key
  [notice] = member_messages.list_notices("user", ann["id"])
  assert notice["saved_video_id"] == number
  # Another administrator changes the words and keeps the video, then takes it off.
  change = {"text": "New words.", "level": "notification", "effective_on": "", "expires_on": "", "saved_video": number}
  assert member_messages.update_notice(notice["id"], "user", ann["id"], change)["saved_video_id"] == number
  assert member_messages.update_notice(notice["id"], "user", ann["id"], {**change, "saved_video": None})["saved_video_id"] is None
  assert client.get("/messages").json()["messages"][0]["video"] is None

  # A notice to a group for a later day keeps the video a month from that day.
  groups.add_member(group["id"], {"email": f"ann@{DOMAIN}"})
  later = (datetime.now(timezone.utc) + timedelta(days=70)).date().isoformat()
  groups.send_notice(group["id"], {"text": "Later."}, "notification", "Dave", {"effective_on": later, "saved_video": number, "admin": ADMIN})
  pass_months(group["video"], 2)
  assert is_kept(group["video"])
  card_videos.delete(saved_cards.account_for_admin(7777, ADMIN["email"])["id"], key)
  [waiting] = member_messages.list_notices("group", group["id"])
  assert waiting["saved_video_id"] is None


def test_a_cards_video_is_sent_now_or_later_in_place_of_its_picture(tmp_path, monkeypatch):
  emails, texts = [], []
  monkeypatch.setattr(custom_cards, "load_mail_settings", lambda: {"from_address": "site@example.test"})
  monkeypatch.setattr(custom_cards, "send_email", lambda settings, email, recipients=None: emails.append(email))
  monkeypatch.setenv("SITE_URL", "https://site.example")
  custom_cards._sends.clear()
  ann = register("ann")
  site_song(tmp_path, SITE_SONG, True)
  card, other = saved_card(), saved_card(verse=17)
  body = {"saved_card_id": card["id"], "email": "friend@example.test", "send_video": True}

  # A card with no video, and one that is not on My cards, are refused.
  assert "no video yet" in client.post("/day-card/send", json=body).json()["detail"]
  key = make(card["id"], SITE_SONG)["id"]
  assert client.post("/day-card/send", json={**body, "saved_card_id": other["id"]}).status_code == 422
  assert client.get("/card-videos").json()["videos"][0]["card_id"] == card["id"]
  link = f"https://site.example/api/card-video/{key}"

  def check(email):
    text = email.get_body(("plain",)).get_content()
    html = email.get_body(("html",)).get_content()
    assert f"Watch the video: {link}" in text
    assert f'<a href="{link}"><img src="cid:' in html
    assert "read=BSB" in html.split("</p>")[1]
    assert list(email.iter_attachments()) == []

  assert client.post("/day-card/send", json=body).status_code == 200
  check(emails.pop())

  # Later: listed as the video, kept while it waits and for a month after it goes.
  send_at = datetime.now(timezone.utc) + timedelta(days=60)
  assert client.post("/day-card/send", json={**body, "send_at": send_at.isoformat()}).status_code == 200
  assert client.get("/scheduled-cards").json()["cards"][0]["is_video"]
  with connect() as connection:
    assert connection.execute("SELECT keep_until FROM card_videos WHERE key = %s", (key,)).fetchone()[0] > send_at + timedelta(days=27)
    connection.execute("UPDATE card_videos SET keep_until = now() - interval '1 day' WHERE key = %s", (key,))
  card_videos.remove_old()
  assert scheduled_cards.send_due(send_at)["sent"] == 1
  check(emails.pop())

  # Deleted while a card waits for it: the picture goes, with its verse link as before.
  assert client.post("/day-card/send", json={**body, "send_at": send_at.isoformat()}).status_code == 200
  card_videos.delete(ann["id"], key)
  assert scheduled_cards.send_due(send_at)["sent"] == 1
  assert "Watch the video" not in emails[0].get_body(("plain",)).get_content()

  # A text carries the video's link and its picture.
  make(card["id"], SITE_SONG)
  key = client.get("/card-videos").json()["videos"][0]["id"]
  monkeypatch.setattr(custom_cards, "recipient_name", lambda sender, recipient: "Ben")
  monkeypatch.setattr(sms, "can_reach", lambda recipient: True)
  monkeypatch.setattr(sms, "deliver", lambda *arguments: texts.append(arguments) or {"text": True})
  assert client.post("/day-card/send", json={"saved_card_id": card["id"], "recipient_id": ann["id"], "send_video": True}).status_code == 200
  assert texts[0][3] == texts[0][4].link == f"https://site.example/api/card-video/{key}"
