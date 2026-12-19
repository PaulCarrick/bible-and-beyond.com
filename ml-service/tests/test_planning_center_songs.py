"""Planning Center Songs (planning_center_songs.py): the sync only adds new songs and new arrangements, the page's
lists by kind, and downloads kept in a cache. Planning Center and its file addresses are faked; the database is real,
with song and arrangement ids from 993000001."""

import zipfile
from contextlib import contextmanager

import pytest

import planning_center
import planning_center_songs
from search import connect

PREFIX = "993000"


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_songs WHERE song_id LIKE %s", (f"{PREFIX}%",))


def song(number, title):
  return {"id": f"{PREFIX}{number:03d}", "title": title, "author": "Someone", "ccli_number": "1234"}


def arrangement(number, name, lyrics="", chord_chart=""):
  return {"id": f"{PREFIX}{number:03d}", "name": name, "lyrics": lyrics, "chord_chart": chord_chart}


def attachment(number, filename, content_type="application/pdf", types=(), **more):
  return {
    "id": f"{PREFIX}{number:03d}", "filename": filename, "display_name": filename, "content_type": content_type,
    "filetype": "", "file_size": 100, "pco_type": "AttachmentS3", "linked_url": "", "downloadable": True,
    "types": list(types), **more,
  }


@pytest.fixture(autouse=True)
def faked(monkeypatch, tmp_path):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_songs, "CACHE_FOLDER", tmp_path / "songs")
  fake = {"songs": [], "arrangements": {}, "attachments": {}, "opened": [], "fetched": []}
  monkeypatch.setattr(planning_center, "songs", lambda most=20000: fake["songs"])
  monkeypatch.setattr(planning_center, "song_arrangements", lambda song_id: fake["arrangements"].get(song_id, []))
  monkeypatch.setattr(
    planning_center, "arrangement_attachments", lambda song_id, arrangement_id: fake["attachments"].get(arrangement_id, []),
  )
  monkeypatch.setattr(
    planning_center, "arrangement",
    lambda song_id, arrangement_id: next(each for each in fake["arrangements"][song_id] if each["id"] == arrangement_id),
  )

  def address(attachment_id):
    fake["opened"].append(attachment_id)
    return f"https://files.example/{attachment_id}"
  monkeypatch.setattr(planning_center, "attachment_address", address)

  class Answer:
    status_code = 200

    def __init__(self, url):
      self.url = url

    def iter_bytes(self):
      yield f"file {self.url}".encode()

  @contextmanager
  def stream(method, url, **options):
    fake["fetched"].append(url)
    yield Answer(url)
  monkeypatch.setattr(planning_center_songs.httpx, "stream", stream)
  _clean()
  yield fake
  _clean()


def test_attachments_are_sorted_into_kinds():
  assert planning_center_songs.kind_of(attachment(1, "Amazing Grace - Lyrics.pdf")) == "lyrics"
  assert planning_center_songs.kind_of(attachment(1, "Grace.pdf", types=["Chord Chart"])) == "chord_chart"
  assert planning_center_songs.kind_of(attachment(1, "Grace Lead Sheet.pdf")) == "score"
  assert planning_center_songs.kind_of(attachment(1, "Grace.mp3", content_type="audio/mpeg")) == "audio"
  assert planning_center_songs.kind_of(attachment(1, "Grace notes.docx")) == "other"


def _sync(fake):
  return planning_center_songs.sync_songs()


def test_the_sync_adds_new_songs_and_arrangements_only_and_never_deletes(faked):
  faked["songs"] = [song(1, "Amazing Grace")]
  faked["arrangements"] = {f"{PREFIX}001": [arrangement(11, "Default", lyrics="Amazing grace", chord_chart="[G]Amazing")]}
  faked["attachments"] = {f"{PREFIX}011": [
    attachment(21, "Grace Lead Sheet.pdf"), attachment(22, "Grace.mp3", content_type="audio/mpeg"),
    attachment(23, "YouTube", linked_url="https://youtube.example/x", pco_type="AttachmentLink"),
  ]}

  first = _sync(faked)

  assert first["counts"]["songs_added"] == 1
  assert first["counts"]["arrangements_added"] == 1
  assert first["counts"]["items_added"] == 4  # lyrics and chord chart text, the lead sheet, the audio; not the link
  lists = planning_center_songs.choices()["lists"]
  assert [each["label"] for each in lists["lyrics"]["items"] if "Amazing Grace" in each["label"]] == [
    "Amazing Grace – Default (Planning Center's text)",
  ]
  assert any("Grace Lead Sheet.pdf" in each["label"] for each in lists["score"]["items"])

  # Nothing new: nothing done, even though Planning Center renamed the song and added an attachment.
  faked["songs"] = [song(1, "Amazing Grace (renamed)")]
  faked["attachments"][f"{PREFIX}011"].append(attachment(24, "Grace Vocal.pdf"))
  again = _sync(faked)
  assert again["counts"] == {"songs": 1, "songs_added": 0, "arrangements_added": 0, "items_added": 0}

  # A new arrangement of the song is added; a song gone from Planning Center stays.
  faked["arrangements"][f"{PREFIX}001"].append(arrangement(12, "Key of D"))
  faked["attachments"][f"{PREFIX}012"] = [attachment(25, "Grace D Chords.pdf")]
  faked["songs"] = [song(1, "Amazing Grace"), song(2, "Be Thou My Vision")]
  faked["arrangements"][f"{PREFIX}002"] = [arrangement(13, "Default", lyrics="Be thou my vision")]
  third = _sync(faked)
  assert third["counts"]["songs_added"] == 1
  assert third["counts"]["arrangements_added"] == 2
  faked["songs"] = []
  _sync(faked)
  with connect() as connection:
    titles = [row[0] for row in connection.execute(
      "SELECT title FROM planning_center_songs WHERE song_id LIKE %s ORDER BY title", (f"{PREFIX}%",),
    ).fetchall()]
  assert titles == ["Amazing Grace", "Be Thou My Vision"]


def test_a_download_is_kept_in_the_cache_and_taken_from_it_next_time(faked):
  faked["songs"] = [song(1, "Amazing Grace")]
  faked["arrangements"] = {f"{PREFIX}001": [arrangement(11, "Default", lyrics="Amazing grace, how sweet the sound")]}
  faked["attachments"] = {f"{PREFIX}011": [attachment(21, "Grace Lead Sheet.pdf")]}
  _sync(faked)
  lists = planning_center_songs.choices()["lists"]
  chosen = [each["id"] for kind in ("lyrics", "score") for each in lists[kind]["items"] if "Amazing Grace" in each["label"]]

  first = planning_center_songs.download(chosen)

  assert (first["items"], first["fetched"], first["cached"]) == (2, 2, 0)
  with zipfile.ZipFile(first["path"]) as archive:
    names = sorted(archive.namelist())
    assert names == ["Amazing Grace/Default - Grace Lead Sheet.pdf", "Amazing Grace/Default - Lyrics.txt"]
    assert archive.read("Amazing Grace/Default - Lyrics.txt").decode().startswith("Amazing grace, how sweet")
  assert faked["opened"] == [f"{PREFIX}021"]

  second = planning_center_songs.download(chosen)
  assert (second["fetched"], second["cached"]) == (0, 2)
  assert faked["opened"] == [f"{PREFIX}021"]
  assert all(each["cached"] for kind in ("lyrics", "score") for each in planning_center_songs.choices()["lists"][kind]["items"] if "Amazing Grace" in each["label"])


def test_a_download_needs_items():
  with pytest.raises(planning_center_songs.SongsProblem):
    planning_center_songs.download([])
