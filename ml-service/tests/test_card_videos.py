"""Tests for a verse card with a song as an MP4 (card_songs.py, card_videos.py). ffmpeg is really run, on short made-up
sounds. They use the real tables with their own accounts and songs, temporary folders (conftest.py), and remove their
rows after."""

import re
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

import accounts
import card_songs
import card_videos
import music
import pii_sql
import site_users
from main import app
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "card-videos-test.example"
SITE_SONG = "card-videos-test-song"
HIDDEN_SONG = "card-videos-test-hidden"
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
  assert [file.suffix for file in card_videos.folder().glob("*/*")] == [".mp4"]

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


def test_old_videos_go_and_a_deleted_account_takes_its_songs_and_videos(tmp_path, monkeypatch):
  user = register("ann")
  song = upload(sound(tmp_path / "song.mp3").read_bytes(), "song.mp3").json()["song"]
  card = saved_card()
  first = make(card["id"], song["id"])
  monkeypatch.setattr(card_videos, "KEEP_SECONDS", -1)
  card_videos.remove_old()
  assert client.get(f"/card-videos/{first['id']}").status_code == 404
  monkeypatch.setattr(card_videos, "KEEP_SECONDS", 60)
  make(card["id"], song["id"])
  site_users.delete_user(user["id"])
  assert not (card_songs.folder() / str(user["id"])).exists() and not (card_videos.folder() / str(user["id"])).exists()
