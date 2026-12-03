"""YouVersion Bibles in the reader (youversion_reader.py): reading YouVersion's chapter HTML, the encrypted cache,
which Bibles are offered, and the API. YouVersion is faked; the real books and translations tables are used, and
only kept chapters of the made-up Bible ids 990001 to 990003 are touched."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import youversion
import youversion_reader
from main import app
from search import connect

NIV = 990001
GENEVA = 990002
ABORIGINAL = 2530
NIV_COPYRIGHT = "The Holy Bible, New International Version® NIV®\nCopyright © 1973, 1978, 1984, 2011 by Biblica, Inc.®"

JOHN_1 = (
  '<div><div class="s1 yv-h">The Word Became Flesh</div><div class="p"><span class="yv-v" v="1"></span>'
  '<span class="yv-vlbl">1</span>In the beginning was the Word. <span class="yv-v" v="2"></span>'
  '<span class="yv-vlbl">2</span>He was with God in the beginning.</div><div class="p"><span class="yv-v" v="3"></span>'
  '<span class="yv-vlbl">3</span>The light shines in the darkness, and the darkness has not overcome'
  '<span class="yv-n f"><span class="fr">1:5 </span><span class="ft">Or </span><span class="fqa">understood</span></span>'
  ' it.</div></div>'
)
PSALM_3 = (
  '<div><div class="cl yv-h">Psalm 3<span class="yv-n f"><span class="ft">In Hebrew texts 3:1-8 is numbered 3:2-9.</span>'
  '</span></div><div class="d">A psalm of David.</div><div class="q1"><span class="yv-v" v="1"></span>'
  '<span class="yv-vlbl">1</span> <span class="nd">Lord</span>, how many are my foes!</div>'
  '<div class="q2">How many rise up against me!</div><div class="q1"><span class="yv-v" v="2-3"></span>'
  '<span class="yv-vlbl">2-3</span>Many are saying of me,</div></div>'
)


def test_a_chapter_is_read_into_verses_with_footnotes_and_headings():
  verses = youversion_reader.read_chapter_html(JOHN_1)
  assert [verse["verse"] for verse in verses] == [1, 2, 3]
  assert verses[0]["headings"] == [{"text": "The Word Became Flesh", "kind": "heading", "notes": []}]
  assert verses[0]["text"] == "In the beginning was the Word."
  # The footnote stays where it is in the verse, without its "1:5" reference; the words alone leave it out.
  assert verses[2]["segments"] == [
    {"text": "The light shines in the darkness, and the darkness has not overcome"},
    {"note": "Or understood"},
    {"text": " it."},
  ]
  assert verses[2]["text"] == "The light shines in the darkness, and the darkness has not overcome it."

  psalm = youversion_reader.read_chapter_html(PSALM_3)
  # The chapter label keeps only its footnote; the Psalm's title is a title; poetry keeps its lines.
  assert psalm[0]["headings"] == [
    {"text": "", "kind": "heading", "notes": ["In Hebrew texts 3:1-8 is numbered 3:2-9."]},
    {"text": "A psalm of David.", "kind": "title", "notes": []},
  ]
  assert psalm[0]["text"] == "Lord, how many are my foes!\nHow many rise up against me!"
  assert (psalm[1]["verse"], psalm[1]["label"]) == (2, "2-3")


def test_kept_chapters_are_encrypted_with_their_place():
  verses = youversion_reader.read_chapter_html(JOHN_1)
  sealed = youversion_reader.seal(verses, NIV, 43, 1)
  assert "beginning" not in sealed
  assert youversion_reader.unseal(sealed, NIV, 43, 1) == verses
  with pytest.raises(Exception):
    youversion_reader.unseal(sealed, NIV, 43, 2)


@pytest.fixture
def faked(monkeypatch):
  """A YouVersion with the NIV, a Geneva Bible, the BSB and ASV (held here) and the Aboriginal version."""
  calls = []
  monkeypatch.setenv("YOUVERSION_APP_KEY", "test-app-key")
  youversion._cache.clear()
  youversion_reader.forget()
  monkeypatch.setattr(youversion, "list_bibles", lambda language="en": [
    {"id": NIV, "abbreviation": "NIV11", "title": "New International Version 2011", "copyright": NIV_COPYRIGHT},
    {"id": GENEVA, "abbreviation": "enggnv", "title": "Geneva Bible", "copyright": ""},
    {"id": 3034, "abbreviation": "BSB", "title": "Berean Standard Bible", "copyright": ""},
    {"id": 990003, "abbreviation": "engWEBUS", "title": "World English Bible, American English Edition", "copyright": ""},
    {"id": ABORIGINAL, "abbreviation": "PEV", "title": "Plain English Version (Aboriginal)", "copyright": ""},
  ])

  def fake_get(path, params=None):
    calls.append(path)
    if path.endswith("/books"):
      return {"data": [
        {"id": "PSA", "chapters": [{"id": "INTRO"}, {"id": "3"}]},
        {"id": "JHN", "chapters": [{"id": "1"}, {"id": "2"}]},
      ]}
    if "/passages/" in path:
      return {"content": PSALM_3 if "PSA" in path else JOHN_1}
    return {"copyright": NIV_COPYRIGHT if str(NIV) in path else ""}

  monkeypatch.setattr(youversion, "get", fake_get)

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM youversion_chapters WHERE bible_id BETWEEN 990001 AND 990003")

  clear()
  yield calls
  clear()
  youversion_reader.forget()


def test_only_bibles_not_held_here_are_offered_and_not_the_aboriginal_version(faked):
  with connect() as connection:
    held = {code for (code,) in connection.execute("SELECT code FROM translations WHERE is_published")}
  offered = {bible["code"] for bible in youversion_reader.reader_bibles()}
  assert f"YV-{NIV}" in offered and f"YV-{ABORIGINAL}" not in offered and "YV-3034" not in offered
  if "WEB" in held:
    assert "YV-990003" not in offered


def test_a_chapter_is_fetched_once_kept_encrypted_and_fetched_again_after_30_days(faked):
  code = f"YV-{NIV}"
  contents = youversion_reader.get_contents(code)
  assert [(book["number"], book["chapters"]) for book in contents["books"]] == [(19, [3]), (43, [1, 2])]
  chapter = youversion_reader.get_chapter(code, 43, 1)
  assert chapter["verses"][0]["text"] == "In the beginning was the Word."
  assert (chapter["previous"]["book_number"], chapter["previous"]["chapter"]) == (19, 3)
  assert (chapter["next"]["book_number"], chapter["next"]["chapter"]) == (43, 2)
  # Biblica's notice comes with the text, with a link to Biblica.
  assert chapter["copyright"] == NIV_COPYRIGHT and chapter["publisher_link"]["text"] == "Biblica"
  with connect() as connection:
    sealed = connection.execute(
      "SELECT sealed FROM youversion_chapters WHERE bible_id = %s AND book_number = 43 AND chapter = 1", (NIV,)
    ).fetchone()[0]
  assert "beginning" not in sealed
  fetched = len([call for call in faked if "/passages/" in call])
  youversion_reader.get_chapter(code, 43, 1)
  assert len([call for call in faked if "/passages/" in call]) == fetched
  with connect() as connection:
    connection.execute(
      "UPDATE youversion_chapters SET fetched_at = now() - %s WHERE bible_id = %s", (timedelta(days=31), NIV)
    )
  youversion_reader.get_chapter(code, 43, 1)
  assert len([call for call in faked if "/passages/" in call]) == fetched + 1
  assert youversion_reader.get_chapter(code, 43, 9) is None


def test_the_kept_chapters_of_a_bible_no_longer_licensed_are_deleted(faked, monkeypatch):
  youversion_reader.get_chapter(f"YV-{GENEVA}", 43, 1)
  youversion_reader.forget()
  monkeypatch.setattr(youversion, "list_bibles", lambda language="en": [
    {"id": NIV, "abbreviation": "NIV11", "title": "New International Version 2011", "copyright": NIV_COPYRIGHT},
  ])
  assert [bible["code"] for bible in youversion_reader.reader_bibles()] == [f"YV-{NIV}"]
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM youversion_chapters WHERE bible_id = %s", (GENEVA,)).fetchone()[0] == 0
  with pytest.raises(youversion_reader.ReaderProblem):
    youversion_reader.get_chapter(f"YV-{GENEVA}", 43, 1)


def test_the_api_reads_youversion_bibles(faked):
  client = TestClient(app)
  assert f"YV-{NIV}" in [bible["code"] for bible in client.get("/youversion-bibles").json()["bibles"]]
  answer = client.get("/bible-chapter", params={"translation": f"yv-{NIV}", "book": 19, "chapter": 3})
  assert answer.status_code == 200 and answer.json()["verses"][1]["label"] == "2-3"
  assert client.get("/bible-contents", params={"translation": "YV-990099"}).status_code == 503


def test_no_key_offers_no_youversion_bibles(monkeypatch):
  monkeypatch.setenv("YOUVERSION_APP_KEY", "")
  youversion_reader.forget()
  assert youversion_reader.reader_bibles() == []
  assert TestClient(app).get("/youversion-bibles").json() == {"bibles": []}
