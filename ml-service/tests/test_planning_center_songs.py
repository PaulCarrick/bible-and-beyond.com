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
REAL_ATTACHMENT_ADDRESS = planning_center.attachment_address


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_songs WHERE song_id LIKE %s", (f"{PREFIX}%",))
    connection.execute("DELETE FROM planning_center_plan_files WHERE plan_id LIKE %s", (f"{PREFIX}%",))
    connection.execute("DELETE FROM planning_center_plans_read WHERE plan_id LIKE %s", (f"{PREFIX}%",))
    connection.execute("DELETE FROM planning_center_plan_songs WHERE plan_id LIKE %s", (f"{PREFIX}%",))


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
  fake = {
    "songs": [], "arrangements": {}, "attachments": {}, "keys": {}, "key_attachments": {}, "opened": [], "fetched": [],
    "service_types": [], "plans": {}, "plan_items": {}, "item_attachments": {}, "plans_read": [],
  }
  monkeypatch.setattr(planning_center, "service_types", lambda: fake["service_types"])
  monkeypatch.setattr(
    planning_center, "recent_plans", lambda service_type_id, past=8, coming=26: fake["plans"].get(service_type_id, []),
  )

  def plan_items(service_type_id, plan_id):
    fake["plans_read"].append(plan_id)
    return fake["plan_items"].get(plan_id, [])
  monkeypatch.setattr(planning_center, "plan_song_items", plan_items)
  monkeypatch.setattr(
    planning_center, "item_attachments",
    lambda service_type_id, plan_id, item_id: fake["item_attachments"].get(item_id, []),
  )
  monkeypatch.setattr(planning_center, "songs", lambda most=20000: fake["songs"])
  monkeypatch.setattr(planning_center, "song_arrangements", lambda song_id: fake["arrangements"].get(song_id, []))
  monkeypatch.setattr(
    planning_center, "arrangement_attachments", lambda song_id, arrangement_id: fake["attachments"].get(arrangement_id, []),
  )
  monkeypatch.setattr(planning_center, "arrangement_keys", lambda song_id, arrangement_id: fake["keys"].get(arrangement_id, []))
  monkeypatch.setattr(
    planning_center, "key_attachments",
    lambda song_id, arrangement_id, key_id: fake["key_attachments"].get(key_id, []),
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
  assert again["counts"] == {"songs": 1, "songs_added": 0, "arrangements_added": 0, "items_added": 0, "links_added": 0, "plan_files_added": 0, "plan_links_added": 0}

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


def test_the_sync_says_how_far_it_has_got(faked):
  faked["songs"] = [song(1, "Amazing Grace"), song(2, "Be Thou My Vision")]
  faked["arrangements"] = {f"{PREFIX}001": [arrangement(11, "Default")], f"{PREFIX}002": [arrangement(12, "Default")]}
  steps = []

  planning_center_songs.sync_songs(lambda step, done, total: steps.append((step, done, total)))

  assert [each for each in steps if each[0] == "songs"] == [("songs", 1, 2), ("songs", 2, 2)]


def test_links_are_kept_and_charts_planning_center_makes_are_never_listed(faked):
  faked["songs"] = [song(3, "Amazing God")]
  faked["arrangements"] = {f"{PREFIX}003": [arrangement(31, "Default Arrangement", lyrics="Amazing God")]}
  faked["attachments"] = {f"{PREFIX}031": [
    {**attachment(41, "Amazing God - lyrics.pdf"), "id": "lyric_chart-36838110"},
    attachment(42, "Amazing God on Spotify", linked_url="https://open.spotify.com/track/0FG2", pco_type="AttachmentLink"),
    attachment(43, "Amazing God - YouTube", remote_link="https://youtu.be/oC5W", pco_type="AttachmentYoutube", downloadable=None),
  ]}

  result = _sync(faked)

  assert result["counts"]["items_added"] == 1  # the lyrics text only, not the generated chart
  assert result["counts"]["links_added"] == 2
  links = [each for each in planning_center_songs.choices()["song_links"] if each["label"].startswith("Amazing God")]
  assert links == [
    {"label": "Amazing God – Default Arrangement: Amazing God on Spotify", "url": "https://open.spotify.com/track/0FG2"},
    {"label": "Amazing God – Default Arrangement: Amazing God - YouTube", "url": "https://youtu.be/oC5W"},
  ]

  # An arrangement kept before links were kept (its links never read, and a generated chart listed then) gets its
  # links at the next sync, once; the old chart is no longer listed or offered.
  with connect() as connection:
    arrangement_ref = connection.execute(
      "SELECT id FROM planning_center_arrangements WHERE arrangement_id = %s", (f"{PREFIX}031",),
    ).fetchone()[0]
    connection.execute("DELETE FROM planning_center_arrangement_links WHERE arrangement_ref = %s", (arrangement_ref,))
    connection.execute("UPDATE planning_center_arrangements SET links_read_at = NULL WHERE id = %s", (arrangement_ref,))
    chart = connection.execute(
      """INSERT INTO planning_center_song_items (arrangement_ref, kind, source, attachment_id, file_name)
      VALUES (%s, 'lyrics', 'attachment', 'lyric_chart-36838110', 'Amazing God - lyrics.pdf') RETURNING id""",
      (arrangement_ref,),
    ).fetchone()[0]
  again = _sync(faked)
  assert again["counts"]["links_added"] == 2
  assert _sync(faked)["counts"]["links_added"] == 0
  labels = [each["label"] for each in planning_center_songs.choices()["lists"]["lyrics"]["items"]]
  assert not any("lyrics.pdf" in label for label in labels)
  assert planning_center_songs._items_for([chart]) == []


def test_the_files_and_links_on_an_arrangements_keys_are_listed_with_the_key(faked):
  # Amazing God, as Planning Center has it (2026-12-20): its MP3, video and PDFs are on the arrangement's key, Bb.
  faked["songs"] = [song(4, "Amazing God")]
  faked["arrangements"] = {f"{PREFIX}004": [arrangement(32, "Default Arrangement")]}
  faked["keys"] = {f"{PREFIX}032": [{"id": "59151100", "name": "Bb"}]}
  faked["key_attachments"] = {"59151100": [
    {**attachment(51, "Amazing God - Bb.pdf", types=["Chord Chart"]), "id": "chord_chart-59151100--"},
    attachment(52, "Amazing God - Score.pdf"),
    attachment(53, "Amazing God.mp3", content_type="audio/mpeg"),
    attachment(54, "Amazing God.mp4", content_type="application/mp4"),
    attachment(55, "Amazing God on Spotify", linked_url="https://open.spotify.com/track/0FG2", pco_type="AttachmentLink"),
  ]}

  result = _sync(faked)

  assert result["counts"]["items_added"] == 3  # not the chart Planning Center makes
  assert result["counts"]["links_added"] == 1
  choices = planning_center_songs.choices()
  assert [each["label"] for each in choices["lists"]["audio"]["items"] if "Amazing God" in each["label"]] == [
    "Amazing God – Default Arrangement: Amazing God.mp3 (key of Bb)",
  ]
  assert [each["label"] for each in choices["lists"]["video"]["items"] if "Amazing God" in each["label"]] == [
    "Amazing God – Default Arrangement: Amazing God.mp4 (key of Bb)",
  ]
  assert {"label": "Amazing God – Default Arrangement: Amazing God on Spotify (key of Bb)",
          "url": "https://open.spotify.com/track/0FG2"} in choices["song_links"]

  # An arrangement kept before keys were read has them read at the next sync, once.
  with connect() as connection:
    arrangement_ref = connection.execute(
      "SELECT id FROM planning_center_arrangements WHERE arrangement_id = %s", (f"{PREFIX}032",),
    ).fetchone()[0]
    connection.execute("DELETE FROM planning_center_song_items WHERE arrangement_ref = %s", (arrangement_ref,))
    connection.execute("DELETE FROM planning_center_arrangement_links WHERE arrangement_ref = %s", (arrangement_ref,))
    connection.execute("UPDATE planning_center_arrangements SET keys_read_at = NULL WHERE id = %s", (arrangement_ref,))
  again = _sync(faked)
  assert (again["counts"]["items_added"], again["counts"]["links_added"]) == (3, 1)
  assert _sync(faked)["counts"]["items_added"] == 0

  audio = next(each for each in planning_center_songs.choices()["lists"]["audio"]["items"] if "Amazing God" in each["label"])
  planning_center_songs.download([audio["id"]])
  assert faked["opened"] == [f"{PREFIX}053"]


def test_uploaded_files_are_files_even_with_planning_centers_page_and_links_get_their_own_address(faked):
  # As Planning Center sends them (2026-12-20): every attachment has linked_url set to the arrangement's page, an
  # uploaded file has a hash in remote_link, and a link's own address is in remote_link.
  page = "https://services.planningcenteronline.com/songs/31372970/arrangements/36838110"
  faked["songs"] = [song(6, "Amazing God")]
  faked["arrangements"] = {f"{PREFIX}006": [arrangement(36, "Default Arrangement")]}
  faked["attachments"] = {f"{PREFIX}036": [
    attachment(61, "Amazing God on Spotify", content_type="", pco_type="AttachmentLink", linked_url=page,
               remote_link="https://open.spotify.com/track/0FG2tANGkJgKNcmy7wfkW4"),
    attachment(62, "Amazing God - YouTube", content_type="", pco_type="AttachmentYoutube", linked_url=page,
               remote_link="https://youtu.be/oC5WQ44yqho", downloadable=False),
  ]}
  faked["keys"] = {f"{PREFIX}036": [{"id": "59151101", "name": "Bb"}]}
  faked["key_attachments"] = {"59151101": [
    attachment(63, "Amazing God.mp4", content_type="application/mp4", filetype="video", linked_url=page,
               remote_link="72255ba5f553bffb0ab679acdf8a354a"),
    attachment(64, "Amazing God - Score.pdf", linked_url=page, remote_link="0123456789abcdef0123456789abcdef"),
  ]}

  result = _sync(faked)

  assert (result["counts"]["items_added"], result["counts"]["links_added"]) == (2, 2)
  choices = planning_center_songs.choices()
  assert [each["label"] for each in choices["lists"]["video"]["items"] if "Amazing God" in each["label"]] == [
    "Amazing God – Default Arrangement: Amazing God.mp4 (key of Bb)",
  ]
  links = {each["url"] for each in choices["song_links"] if "Amazing God" in each["label"]}
  assert links == {"https://open.spotify.com/track/0FG2tANGkJgKNcmy7wfkW4", "https://youtu.be/oC5WQ44yqho"}

  # An arrangement read again (as migration 145 does) also gets the files on the arrangement itself.
  faked["attachments"][f"{PREFIX}036"].append(attachment(65, "Amazing God.pdf", linked_url=page))
  with connect() as connection:
    connection.execute(
      "UPDATE planning_center_arrangements SET links_read_at = NULL, keys_read_at = NULL WHERE arrangement_id = %s",
      (f"{PREFIX}036",),
    )
  again = _sync(faked)
  assert (again["counts"]["items_added"], again["counts"]["links_added"]) == (1, 0)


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


def test_one_item_is_downloaded_as_its_own_file_and_kept_in_the_cache(faked):
  faked["songs"] = [song(2, "Be Thou My Vision")]
  faked["arrangements"] = {f"{PREFIX}002": [arrangement(12, "Hymn", lyrics="Be Thou my vision")]}
  faked["attachments"] = {f"{PREFIX}012": [attachment(22, "Vision - lyrics.pdf", content_type="application/pdf")]}
  _sync(faked)
  lists = planning_center_songs.choices()["lists"]
  text = next(each["id"] for each in lists["lyrics"]["items"] if "Planning Center's text" in each["label"])
  chart = next(each["id"] for each in lists["lyrics"]["items"] if "Vision - lyrics.pdf" in each["label"])

  alone = planning_center_songs.download([text])
  assert (alone["name"], alone["content_type"], alone["keep"]) == ("Be Thou My Vision - Hymn - Lyrics.txt", "text/plain; charset=utf-8", True)
  assert open(alone["path"], encoding="utf-8").read().startswith("Be Thou my vision")
  assert alone["path"].startswith(str(planning_center_songs.CACHE_FOLDER))

  file = planning_center_songs.download([chart])
  assert (file["name"], file["content_type"], file["keep"]) == ("Be Thou My Vision - Hymn - Vision - lyrics.pdf", "application/pdf", True)
  assert faked["opened"] == [f"{PREFIX}022"]


def test_an_item_that_fails_unexpectedly_is_reported_and_the_others_still_come(faked, monkeypatch):
  faked["songs"] = [song(3, "Abide With Me")]
  faked["arrangements"] = {f"{PREFIX}003": [arrangement(13, "Default", lyrics="Abide with me", chord_chart="C F G")]}
  _sync(faked)
  lists = planning_center_songs.choices()["lists"]
  chosen = [each["id"] for kind in ("lyrics", "chord_chart") for each in lists[kind]["items"] if "Abide" in each["label"]]
  real_fetch = planning_center_songs._fetch

  def fetch(item):
    if item["kind"] == "chord_chart":
      raise ValueError("unforeseen")
    return real_fetch(item)
  monkeypatch.setattr(planning_center_songs, "_fetch", fetch)

  answer = planning_center_songs.download(chosen)
  assert answer["items"] == 1 and answer["keep"]
  assert answer["problems"] == [{"label": "Abide With Me – Default", "reason": "it could not be downloaded (ValueError)"}]


def test_an_attachment_id_that_is_not_planning_centers_is_refused_before_asking():
  for wrong in ("../people/v2", "", "lyric_chart-12/x"):
    with pytest.raises(planning_center.PlanningCenterProblem):
      REAL_ATTACHMENT_ADDRESS(wrong)


def test_files_and_links_on_the_songs_of_plans_are_listed_and_a_file_is_fetched_only_when_downloaded(faked):
  faked["songs"] = [song(1, "Amazing Grace")]
  faked["arrangements"] = {f"{PREFIX}001": [arrangement(11, "Default")]}
  faked["attachments"] = {f"{PREFIX}011": [attachment(21, "Grace Lead Sheet.pdf")]}
  faked["service_types"] = [{"id": "1", "name": "Sunday Service"}]
  faked["plans"] = {"1": [
    {"id": f"{PREFIX}501", "title": "", "dates": "December 7, 2025", "sort_date": "2025-12-07T10:00:00Z"},
    {"id": f"{PREFIX}502", "title": "Christmas", "dates": "December 27, 2099", "sort_date": "2099-12-27T10:00:00Z"},
  ]}
  faked["plan_items"] = {
    f"{PREFIX}501": [{"id": f"{PREFIX}601", "title": "Amazing Grace", "song_id": f"{PREFIX}001", "arrangement_id": ""}],
    f"{PREFIX}502": [{"id": f"{PREFIX}602", "title": "O Holy Night", "song_id": "", "arrangement_id": ""}],
  }
  faked["item_attachments"] = {
    f"{PREFIX}601": [
      attachment(21, "Grace Lead Sheet.pdf"),  # the arrangement's own file: listed there already
      attachment(31, "Grace rehearsal.mp3", content_type="audio/mpeg"),
    ],
    f"{PREFIX}602": [
      attachment(32, "", display_name="O Holy Night on YouTube", pco_type="AttachmentLink",
                 linked_url="https://www.youtube.com/watch?v=abc", downloadable=False),
      attachment(33, "", display_name="Bad link", pco_type="AttachmentLink", linked_url="javascript:alert(1)",
                 downloadable=False),
    ],
  }
  result = planning_center_songs.sync_songs()
  assert result["counts"]["plan_files_added"] == 1
  assert result["counts"]["plan_links_added"] == 1
  assert faked["opened"] == [] and faked["fetched"] == []
  assert "1 new files and 1 new links from plans" in planning_center_songs.summary(result)

  shown = planning_center_songs.choices()
  files = [each for each in shown["plan_files"] if "Grace rehearsal" in each["label"]]
  assert len(files) == 1 and files[0]["id"].startswith("p") and not files[0]["cached"]
  assert "Sun, Dec 7, 2025 · Sunday Service · Amazing Grace: Grace rehearsal.mp3" == files[0]["label"]
  links = [each for each in shown["plan_links"] if "O Holy Night" in each["label"]]
  assert links == [{"label": "Sun, Dec 27, 2099 · Sunday Service · O Holy Night: O Holy Night on YouTube",
                    "url": "https://www.youtube.com/watch?v=abc"}]
  assert not any("Bad link" in each["label"] for each in shown["plan_links"])

  # The past plan is read once; the coming one again at the next sync, adding nothing twice.
  faked["plans_read"].clear()
  again = planning_center_songs.sync_songs()
  assert faked["plans_read"] == [f"{PREFIX}502"]
  assert again["counts"]["plan_files_added"] == 0 and again["counts"]["plan_links_added"] == 0

  got = planning_center_songs.download([files[0]["id"]])
  assert got["keep"] and got["items"] == 1 and got["fetched"] == 1
  assert got["name"] == "Amazing Grace - Sun, Dec 7, 2025 Sunday Service - Grace rehearsal.mp3"
  assert got["content_type"] == "audio/mpeg"
  assert faked["opened"] == [f"{PREFIX}031"]
  assert any(each["cached"] for each in planning_center_songs.choices()["plan_files"] if each["id"] == files[0]["id"])
  # Mixed with a song item, both come in one zip; the plan file now from the cache.
  song_item = next(each for each in shown["lists"]["score"]["items"] if "Grace Lead Sheet" in each["label"])
  both = planning_center_songs.download([files[0]["id"], str(song_item["id"])])
  assert both["items"] == 2 and both["cached"] == 1 and both["fetched"] == 1
  with zipfile.ZipFile(both["path"]) as archive:
    assert sorted(archive.namelist()) == [
      "Amazing Grace/Default - Grace Lead Sheet.pdf",
      "Amazing Grace/Sun, Dec 7, 2025 Sunday Service - Grace rehearsal.mp3",
    ]
