"""Tests for hiding, showing, deleting and uploading commentaries and devotionals (the admin's Commentaries and
Devotionals pages). They use the real database and remove only their own items (ids starting test-upload-)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import library_admin
from commentaries import get_chapter_notes, get_commentaries, get_contents, list_commentaries, search_commentaries
import devotionals
from devotionals import get_unit, list_devotionals
from library_upload import UploadProblem, check_details, import_file, preview, read_commentary_file
from main import app
from search import connect
from site_users import create_user
from subscriptions import SubscriptionProblem, save_subscription
import pii_sql

client = TestClient(app)
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "manage_library.py"
COMMENTARY = {"id": "test-upload-poole", "name": "Matthew Poole's Commentary", "short_name": "Matthew Poole", "source_name": "A test source", "source_url": "https://example.org/poole"}
DEVOTIONAL = {"id": "test-upload-daily", "name": "Test Daily Readings", "author": "A. Writer", "kind": "daily", "source_name": "A test source"}
CHAPTERS = {"id": "test-upload-chapters", "name": "Test Chapters", "author": "B. Writer", "kind": "chapters", "source_name": "A test source"}

COMMENTARY_FILE = (
  "book\tchapter\tverse\tend_verse\ttext\n"
  "John\t3\t16\t\tGod so loved the world: the zebrafinch word.\\n\\nA second paragraph.\n"
  "JHN\t3\t17\t21\tThe Son was sent to save.\n"
  "43\t3\t22\tend\tAfter these things.\n"
  "John\t0\t\t\tAn introduction to John.\n"
  "John\t3\t\t\tAn introduction to chapter 3.\n"
)


@pytest.fixture(autouse=True)
def clean():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM commentaries WHERE id LIKE 'test-upload-%'")
      connection.execute("DELETE FROM devotional_subscriptions WHERE devotional_id LIKE 'test-upload-%'")
      connection.execute("DELETE FROM devotionals WHERE id LIKE 'test-upload-%'")
      pii_sql.delete_users(connection, "%@library-test.example")

  clear()
  yield
  clear()


def write(tmp_path, text, name="upload.txt"):
  path = tmp_path / name
  path.write_text(text, encoding="utf-8")
  return path


def test_a_commentary_file_is_read_with_ranges_introductions_and_paragraphs(tmp_path):
  entries, introductions, result, _ = read_commentary_file(write(tmp_path, COMMENTARY_FILE))

  assert result.problems == [] and result.warnings == []
  assert entries[0] == (43, 3, 16, 16, "God so loved the world: the zebrafinch word.\n\nA second paragraph.")
  assert entries[1][:4] == (43, 3, 17, 21) and entries[2][:4] == (43, 3, 22, None)
  assert sorted(introductions) == [(43, 0, "An introduction to John."), (43, 3, "An introduction to chapter 3.")]


def test_mistakes_in_a_commentary_file_are_reported_by_line(tmp_path):
  text = (
    "book\tchapter\tverse\tend_verse\ttext\n"
    "Hezekiah\t1\t1\t\tNo such book.\n"
    "John\t3\t16\t\tFine.\n"
    "John\t3\t16\t\tTwice.\n"
    "John\t3\t17\t2\tEnds before it starts.\n"
    "John\t3\t18\n"
    "John\t99\t1\t\tA chapter John does not have.\n"
  )
  _, _, result, _ = read_commentary_file(write(tmp_path, text))

  assert any("Line 2" in problem and "Hezekiah" in problem for problem in result.problems)
  assert any("Line 4" in problem and "already has a note" in problem for problem in result.problems)
  assert any("Line 5" in problem and "end_verse" in problem for problem in result.problems)
  assert any("Line 6" in problem and "columns" in problem for problem in result.problems)
  assert any("Line 7" in problem and "never be shown" in warning for warning in result.warnings for problem in [warning])


def test_the_header_and_the_details_are_checked(tmp_path):
  with pytest.raises(UploadProblem, match="first row"):
    preview("commentary", write(tmp_path, "book,chapter,verse\nJohn,3,16\n"), COMMENTARY)
  with pytest.raises(UploadProblem, match="Refresh"):
    check_details("commentary", {**COMMENTARY, "id": "matthew-henry"})
  with pytest.raises(UploadProblem, match="lowercase"):
    check_details("commentary", {**COMMENTARY, "id": "Bad Id"})
  with pytest.raises(UploadProblem, match="daily or by chapter"):
    check_details("devotional", {**DEVOTIONAL, "kind": "weekly"})


def test_an_uploaded_commentary_is_hidden_until_published_and_then_everywhere(tmp_path):
  path = write(tmp_path, COMMENTARY_FILE)
  shown = preview("commentary", path, COMMENTARY)
  assert shown["can_import"] and shown["summary"]["notes"] == 3 and shown["summary"]["books"] == ["John"] and shown["existing"] is None

  result = import_file("commentary", path, COMMENTARY)
  assert result == {"id": "test-upload-poole", "name": "Matthew Poole's Commentary", "count": 3, "is_published": False}
  assert all(entry["id"] != "test-upload-poole" for entry in list_commentaries())
  assert get_contents("test-upload-poole") is None and get_chapter_notes("test-upload-poole", 43, 3) is None
  assert all(entry["id"] != "test-upload-poole" for entry in get_commentaries(43, 3, 16)["commentaries"])
  assert search_commentaries("zebrafinch", "all", None, 1, 66, None, 1, 25, "rank", "asc")["total"] == 0

  library_admin.set_published("commentary", "test-upload-poole", True)
  listed = next(entry for entry in list_commentaries() if entry["id"] == "test-upload-poole")
  assert listed["source_name"] == "A test source" and listed["license_url"].endswith("publicdomain/mark/1.0/")
  assert get_contents("test-upload-poole")["books"] == [{"number": 43, "name": "John", "chapters": [3]}]
  assert get_chapter_notes("test-upload-poole", 43, 3)["chapter_introduction"] == "An introduction to chapter 3."
  assert search_commentaries("zebrafinch", "all", None, 1, 66, None, 1, 25, "rank", "asc")["total"] == 1

  # Uploading it again replaces the text and keeps it published.
  import_file("commentary", write(tmp_path, COMMENTARY_FILE.replace("zebrafinch", "zorbleplank"), "again.txt"), COMMENTARY)
  assert search_commentaries("zorbleplank", "all", None, 1, 66, None, 1, 25, "rank", "asc")["total"] == 1
  assert preview("commentary", path, COMMENTARY)["existing"] == {"is_published": True, "count": 3}

  library_admin.set_published("commentary", "test-upload-poole", False)
  assert search_commentaries("zorbleplank", "all", None, 1, 66, None, 1, 25, "rank", "asc")["total"] == 0
  assert library_admin.delete("commentary", "test-upload-poole")["deleted_count"] == 3
  assert all(item["id"] != "test-upload-poole" for item in library_admin.list_items("commentary"))


def daily_file():
  lines = ["section\tsection_title\tunit\tunit_title\theading\ttext"]
  lines.append("1\t\t1\t\tMorning\tA new year begins.")
  lines.append("1\t\t1\t\tEvening\tThe first evening.")
  lines.append("2\t\t29\t\tMorning\tA leap day.")
  return "\n".join(lines) + "\n"


def test_a_daily_devotional_fills_in_month_and_day_titles_and_keeps_parts(tmp_path):
  shown = preview("devotional", write(tmp_path, daily_file()), DEVOTIONAL)

  assert shown["can_import"] and shown["summary"]["units"] == 2 and shown["summary"]["readings"] == 3
  assert shown["summary"]["sections"] == ["January", "February"]
  assert shown["summary"]["samples"][0]["place"] == "January 1 (Morning)"
  assert any("364 of the 366 days" in warning for warning in shown["warnings"])

  bad = daily_file() + "2\t\t30\t\tMorning\tNo such day.\n"
  assert any("not a date" in problem for problem in preview("devotional", write(tmp_path, bad, "bad.txt"), DEVOTIONAL)["problems"])


def test_a_chapter_devotional_needs_its_titles(tmp_path):
  text = (
    "section\tsection_title\tunit\tunit_title\theading\ttext\n"
    "1\tThe First Book\t1\tOf Beginnings\t\tChapter one.\n"
    "1\t\t2\tOf Going On\t\tChapter two.\n"
    "2\t\t1\tOf Ending\t\tNo section title.\n"
  )
  shown = preview("devotional", write(tmp_path, text), CHAPTERS)
  assert any("Line 4" in problem and "section_title" in problem for problem in shown["problems"])
  assert shown["can_import"] is False


def test_a_hidden_devotional_disappears_stops_new_subscriptions_and_deleting_removes_them(tmp_path):
  import_file("devotional", write(tmp_path, daily_file()), DEVOTIONAL)
  assert all(entry["id"] != "test-upload-daily" for entry in list_devotionals())
  assert get_unit("test-upload-daily", 1, 1) is None

  user = create_user("reader@library-test.example", "a long enough password", True, False)
  with pytest.raises(SubscriptionProblem, match="not found"):
    save_subscription(user["id"], "test-upload-daily", "07:00", "UTC")

  library_admin.set_published("devotional", "test-upload-daily", True)
  assert [entry["heading"] for entry in get_unit("test-upload-daily", 1, 1)["entries"]] == ["Morning", "Evening"]
  save_subscription(user["id"], "test-upload-daily", "07:00", "UTC")

  library_admin.set_published("devotional", "test-upload-daily", False)
  # Still listed for the visitor, so they can see and stop it.
  assert client.get("/devotionals").json() == [entry for entry in client.get("/devotionals").json() if entry["id"] != "test-upload-daily"]

  removed = library_admin.delete("devotional", "test-upload-daily")
  assert removed["deleted_count"] == 3 and removed["deleted_subscriptions"] == 1


def test_only_the_known_ones_can_be_refreshed():
  with pytest.raises(library_admin.LibraryProblem, match="upload its file again"):
    library_admin.refresh("commentary", "test-upload-poole")
  assert any(item["id"] == "matthew-henry" and item["refreshable"] for item in library_admin.list_items("commentary"))


def test_the_tool_answers_in_json(tmp_path):
  path = write(tmp_path, COMMENTARY_FILE)
  arguments = [f"--kind=commentary", f"--id={COMMENTARY['id']}", f"--name={COMMENTARY['name']}", f"--short-name={COMMENTARY['short_name']}", f"--source-name={COMMENTARY['source_name']}"]
  completed = subprocess.run([sys.executable, str(SCRIPT), "import", str(path), *arguments], capture_output=True, text=True, check=False)
  assert completed.returncode == 0 and json.loads(completed.stdout)["is_published"] is False

  completed = subprocess.run([sys.executable, str(SCRIPT), "publish", "--kind=commentary", "--id=test-upload-poole"], capture_output=True, text=True, check=False)
  assert json.loads(completed.stdout) == {"ok": True, "id": "test-upload-poole", "is_published": True}

  completed = subprocess.run([sys.executable, str(SCRIPT), "delete", "--kind=devotional", "--id=test-upload-none"], capture_output=True, text=True, check=False)
  assert completed.returncode == 1 and "There is no devotional" in json.loads(completed.stdout)["error"]


BOOK = {"id": "test-upload-book", "name": "Test Book", "author": "C. Writer", "source_name": "A test source"}
BOOK_FILE = (
  "section\tsection_title\tunit\tunit_title\theading\ttext\n"
  "0\tPreface\t1\tPreface\t\tA preface.\n"
  "1\tThe Book\t1\tThe First Chapter\t\tChapter one.\n"
  "1\t\t2\tThe Second Chapter\t\tChapter two.\n"
)


def test_an_other_book_is_kept_apart_from_the_devotionals_and_has_no_emails(tmp_path):
  from devotionals import list_books

  result = import_file("book", write(tmp_path, BOOK_FILE), BOOK)
  assert result["is_published"] is False and result["count"] == 3
  assert all(item["id"] != "test-upload-book" for item in library_admin.list_items("devotional"))
  assert any(item["id"] == "test-upload-book" for item in library_admin.list_items("book"))

  library_admin.set_published("book", "test-upload-book", True)
  assert any(entry["id"] == "test-upload-book" for entry in list_books())
  assert all(entry["id"] != "test-upload-book" for entry in list_devotionals())
  assert any(entry["id"] == "test-upload-book" for entry in client.get("/other-books").json())
  assert get_unit("test-upload-book", 1, 2)["entries"][0]["text"] == "Chapter two."
  # The book can be searched, word forms included, and only books are searched.
  found = client.get("/search-other-books", params={"query": "chapters", "book": "test-upload-book", "sort_by": "order"}).json()
  assert found["total"] == 2 and [(entry["unit"], entry["unit_title"]) for entry in found["results"]] == [
    (1, "The First Chapter"), (2, "The Second Chapter"),
  ]
  phrase = client.get("/search-other-books", params={"query": "chapter two", "match_mode": "phrase", "book": "test-upload-book"}).json()
  assert phrase["total"] == 1 and "\u0001two\u0002" in phrase["results"][0]["text"]
  assert any(entry["book"] == "test-upload-book" for entry in phrase["book_counts"])
  assert client.get("/search-other-books", params={"query": "chapter", "book": "nobody"}).status_code == 422
  assert client.get("/search-other-books", params={"query": "  "}).status_code == 422

  # A preface is section 0, and the reader can open it.
  preface = client.get("/devotional-unit", params={"devotional": "test-upload-book", "section": 0, "unit": 1})
  assert preface.status_code == 200 and preface.json()["entries"][0]["text"] == "A preface."

  user = create_user("book-reader@library-test.example", "a long enough password", True, False)
  with pytest.raises(SubscriptionProblem, match="not found"):
    save_subscription(user["id"], "test-upload-book", "07:00", "UTC")

  # A book is not a devotional to the devotionals' page, and its id cannot be taken by a devotional.
  with pytest.raises(library_admin.LibraryProblem, match="no devotional"):
    library_admin.set_published("devotional", "test-upload-book", False)
  with pytest.raises(UploadProblem, match="already an Other book"):
    check_details("devotional", {**CHAPTERS, "id": "test-upload-book"})
  assert library_admin.delete("book", "test-upload-book")["deleted_count"] == 3


def test_a_book_is_made_one_chapter_keeping_its_text_its_pages_and_the_notes_on_it(tmp_path, monkeypatch):
  import json
  from notes import create_note, list_notes

  started = []
  monkeypatch.setattr("embed_later.start", lambda kind, item_id: started.append((kind, item_id)) or True)
  import_file("book", write(tmp_path, BOOK_FILE), BOOK)
  library_admin.set_published("book", "test-upload-book", True)
  with connect() as connection:
    # As a PDF kept with its original pages leaves it: each chapter with the pages it came from, some formatted.
    for section, unit, first, last in ((0, 1, 1, 2), (1, 1, 3, 5), (1, 2, 6, 9)):
      connection.execute(
        "UPDATE devotional_entries SET original_pages = %s WHERE devotional_id = 'test-upload-book' AND section = %s AND unit = %s",
        (json.dumps({"document": "0123456789abcdef0123", "first": first, "last": last}), section, unit),
      )
    connection.execute(
      "UPDATE devotional_entries SET html = '<p><strong>Chapter</strong> one.</p>' WHERE devotional_id = 'test-upload-book' AND section = 1 AND unit = 1"
    )
  user = create_user("whole@library-test.example", "a long enough password", True, False)
  create_note(user["id"], "devotional", "test-upload-book", None, None, None, 1, 2, "<p>On chapter two.</p>")

  result = library_admin.make_whole("book", "test-upload-book")

  assert result["chapters_before"] == 3 and result["moved_notes"] == 1 and result["original_pages"] is True
  assert started == [("book", "test-upload-book")]
  unit = get_unit("test-upload-book", 1, 1)
  assert unit["title"] == "Test Book" and len(unit["entries"]) == 1
  entry = unit["entries"][0]
  assert entry["text"] == "A preface.\n\nChapter one.\n\nChapter two."
  assert entry["html"] == "<p>A preface.</p><p><strong>Chapter</strong> one.</p><p>Chapter two.</p>"
  assert entry["original_pages"] == {"document": "0123456789abcdef0123", "first": 1, "last": 9}
  with connect() as connection:
    assert connection.execute("SELECT number, title FROM devotional_sections WHERE devotional_id = 'test-upload-book'").fetchall() == [(1, "Test Book")]
  assert [(note["section"], note["unit"]) for note in list_notes(user["id"])["notes"]] == [(1, 1)]
  # A daily devotional, a commentary or an unknown id cannot be.
  with pytest.raises(library_admin.LibraryProblem):
    library_admin.make_whole("commentary", "test-upload-book")
  with pytest.raises(library_admin.LibraryProblem):
    library_admin.make_whole("book", "test-upload-nothing")


def test_the_known_books_can_be_loaded_from_the_admin():
  items = {item["id"]: item for item in library_admin.list_items("book")}
  assert {"orthodoxy", "confessions-of-augustine", "summa-theologica-part-1"} <= set(items)
  assert all(item["refreshable"] for item in items.values() if item["id"] in ("orthodoxy", "pursuit-of-god"))


def test_a_book_can_link_statements_to_verses_and_have_its_own_credit(tmp_path):
  creed = (
    "section\tsection_title\tunit\tunit_title\theading\ttext\n"
    "1\tA Creed\t1\tA Creed\t\t{{I believe in God,|1 Corinthians 8:6}} {{creator of heaven and earth.|Genesis 1:1}}"
    " See John 3:16. {{Not a verse.|Nowhere 9:9}} Amen.\n"
  )
  details = {**CHAPTERS, "id": "test-upload-creed"}
  import_file("book", write(tmp_path, creed), details)
  library_admin.set_published("book", "test-upload-creed", True)

  entry = get_unit("test-upload-creed", 1, 1)["entries"][0]
  assert entry["text"] == "I believe in God, creator of heaven and earth. See John 3:16. Not a verse. Amen."
  shown = [(entry["text"][start:end], code, *label) for start, end, code, *label in entry["references"]]
  assert shown == [
    ("I believe in God,", "46:8:6", "1 Corinthians 8:6"),
    ("creator of heaven and earth.", "1:1:1", "Genesis 1:1"),
    ("John 3:16", "43:3:16"),
  ]

  # The markup never shows in a search excerpt, even where the excerpt cuts a link in two.
  result = client.get("/search-other-books", params={"query": "creator", "book": "test-upload-creed"}).json()
  assert "{{" not in result["results"][0]["text"] and "|" not in result["results"][0]["text"]
  assert devotionals.STATEMENT_LINK_PIECES.sub("", "earth.|Gen…1:1}} {{I believe and was buried;|Luke") == "earth.… I believe and was buried;"

  assert get_unit("test-upload-creed", 1, 1)["devotional"]["credit"] is None
  library_admin.set_credit("book", "test-upload-creed", "  A modern   wording. ")
  assert get_unit("test-upload-creed", 1, 1)["devotional"]["credit"] == "A modern wording."
  library_admin.set_credit("book", "test-upload-creed", "")
  assert get_unit("test-upload-creed", 1, 1)["devotional"]["credit"] is None
  with pytest.raises(library_admin.LibraryProblem):
    library_admin.set_credit("commentary", "test-upload-creed", "x")


def test_a_plain_text_of_one_chapter_can_be_uploaded_with_its_credit_and_links(tmp_path):
  plain = "  A Test Creed  \n\n{{I believe in God,|1 Corinthians 8:6}} {{Not a verse|Nowhere 9:9}}\n\nAmen. {{oops\n"
  details = {**CHAPTERS, "id": "test-upload-plain", "credit": "  A modern   wording. "}
  checked = preview("book", write(tmp_path, plain), details)
  assert checked["problems"] == [] and checked["summary"]["units"] == 1 and checked["summary"]["statement_links"] == 1
  assert checked["details"]["credit"] == "A modern wording."
  assert any("Nowhere 9:9" in warning for warning in checked["warnings"])
  assert any("do not make a link" in warning for warning in checked["warnings"])

  import_file("book", write(tmp_path, plain), details)
  library_admin.set_published("book", "test-upload-plain", True)
  unit = get_unit("test-upload-plain", 1, 1)
  assert unit["title"] == "A Test Creed" and unit["section_title"] == "A Test Creed"
  assert unit["entries"][0]["text"] == "I believe in God, Not a verse\n\nAmen. {{oops"
  assert unit["devotional"]["credit"] == "A modern wording."

  # Left out, the credit is kept; empty, the usual line comes back.
  import_file("book", write(tmp_path, plain), {**details, "credit": None})
  assert get_unit("test-upload-plain", 1, 1)["devotional"]["credit"] == "A modern wording."
  import_file("book", write(tmp_path, plain), {**details, "credit": ""})
  assert get_unit("test-upload-plain", 1, 1)["devotional"]["credit"] is None

  with pytest.raises(UploadProblem, match="daily"):
    preview("devotional", write(tmp_path, plain), {**DEVOTIONAL, "id": "test-upload-plain-daily"})
  assert preview("book", write(tmp_path, "Only a title\n"), details)["problems"]


def test_the_details_can_be_edited_without_touching_the_text(tmp_path):
  import_file("commentary", write(tmp_path, COMMENTARY_FILE), COMMENTARY)
  library_admin.set_published("commentary", "test-upload-poole", True)
  details = library_admin.get_details("commentary", "test-upload-poole")
  assert details["short_name"] == "Matthew Poole" and details["is_published"] and not details["refreshable"]

  changed = library_admin.update_details("commentary", "test-upload-poole", {
    "name": "  Poole's   Annotations ", "short_name": "Poole", "source_name": "Another source", "source_url": "", "license_url": "",
  })
  assert changed["name"] == "Poole's Annotations" and changed["short_name"] == "Poole" and changed["source_url"] == ""
  assert changed["license_url"].endswith("publicdomain/mark/1.0/") and changed["is_published"]
  listed = next(entry for entry in list_commentaries() if entry["id"] == "test-upload-poole")
  assert listed["name"] == "Poole's Annotations"
  assert search_commentaries("zebrafinch", "all", None, 1, 66, None, 1, 25, "rank", "asc")["total"] == 1

  with pytest.raises(library_admin.LibraryProblem, match="short name"):
    library_admin.update_details("commentary", "test-upload-poole", {**changed, "short_name": ""})
  with pytest.raises(library_admin.LibraryProblem, match="https://"):
    library_admin.update_details("commentary", "test-upload-poole", {**changed, "source_url": "javascript:alert(1)"})
  with pytest.raises(library_admin.LibraryProblem, match="There is no book"):
    library_admin.get_details("book", "test-upload-poole")

  import_file("book", write(tmp_path, BOOK_FILE, "book.txt"), BOOK)
  changed = library_admin.update_details("book", "test-upload-book", {
    "name": "Test Book, Revised", "author": "C. Writer", "translator": "D. Translator", "source_name": "A test source",
    "source_url": "https://example.org/book", "credit": "Used by permission.",
  })
  assert changed["translator"] == "D. Translator" and changed["credit"] == "Used by permission."
  assert next(item for item in library_admin.list_items("book") if item["id"] == "test-upload-book")["count"] == 3
  cleared = library_admin.update_details("book", "test-upload-book", {**changed, "translator": "", "credit": ""})
  assert cleared["translator"] == "" and cleared["credit"] == ""
  with connect() as connection:
    assert connection.execute("SELECT translator, credit FROM devotionals WHERE id = 'test-upload-book'").fetchone() == (None, None)


def test_the_tool_reads_and_changes_details(tmp_path):
  import_file("book", write(tmp_path, BOOK_FILE, "book.txt"), BOOK)
  completed = subprocess.run([sys.executable, str(SCRIPT), "get", "--kind=book", "--id=test-upload-book"], capture_output=True, text=True, check=False)
  item = json.loads(completed.stdout)["item"]
  assert completed.returncode == 0 and item["author"] == "C. Writer"

  completed = subprocess.run(
    [sys.executable, str(SCRIPT), "update", "--kind=book", "--id=test-upload-book"],
    input=json.dumps({**item, "author": "Écrivain"}), capture_output=True, text=True, check=False,
  )
  assert completed.returncode == 0 and json.loads(completed.stdout)["item"]["author"] == "Écrivain"

  completed = subprocess.run(
    [sys.executable, str(SCRIPT), "update", "--kind=book", "--id=test-upload-book"], input="not json", capture_output=True, text=True, check=False,
  )
  assert completed.returncode == 1 and json.loads(completed.stdout)["error"] == "The details could not be read."


def test_keywords_of_a_book_are_found_kept_on_upload_and_changed_on_edit(tmp_path):
  import_file("book", write(tmp_path, BOOK_FILE), {**BOOK, "keywords": "recovery, step four"})
  library_admin.set_published("book", "test-upload-book", True)
  assert library_admin.get_details("book", "test-upload-book")["keywords"] == "recovery, step four"

  # A keyword that is not in the text lists the book by its first passage (the preface).
  found = client.get("/search-other-books", params={"query": "recovery"}).json()
  ours = [entry for entry in found["results"] if entry["book"] == "test-upload-book"]
  assert [(entry["section"], entry["unit"]) for entry in ours] == [(0, 1)]
  assert found["results"][0]["book"] == "test-upload-book"
  # Words in both the keywords and the text: the first passage is listed once, not twice.
  both = client.get("/search-other-books", params={"query": "preface recovery", "match_mode": "any", "book": "test-upload-book"}).json()
  assert [(entry["section"], entry["unit"]) for entry in both["results"]] == [(0, 1)]

  # Uploading again with no keywords keeps them; the Edit page changes or clears them.
  import_file("book", write(tmp_path, BOOK_FILE, "again.txt"), BOOK)
  assert library_admin.get_details("book", "test-upload-book")["keywords"] == "recovery, step four"
  details = library_admin.get_details("book", "test-upload-book")
  library_admin.update_details("book", "test-upload-book", {**details, "keywords": ""})
  assert library_admin.get_details("book", "test-upload-book")["keywords"] == ""
  assert all(entry["book"] != "test-upload-book" for entry in client.get("/search-other-books", params={"query": "recovery"}).json()["results"])


def test_the_devotionals_can_be_searched_and_only_published_devotionals(tmp_path):
  text = (
    "section\tsection_title\tunit\tunit_title\theading\ttext\n"
    "1\tThe First Book\t1\tOf Quiet Waters\t\tHe leads me beside the still waters.\n"
    "1\t\t2\tOf Green Pastures\t\tHe makes me lie down in green pastures.\n"
  )
  import_file("devotional", write(tmp_path, text), CHAPTERS)
  devotional_id = CHAPTERS["id"]
  # Hidden: not found.
  assert client.get("/search-devotionals", params={"query": "waters", "devotional": devotional_id}).status_code == 422
  library_admin.set_published("devotional", devotional_id, True)
  try:
    found = client.get("/search-devotionals", params={"query": "pasture", "devotional": devotional_id}).json()
    assert found["total"] == 1 and found["results"][0]["unit_title"] == "Of Green Pastures"
    assert "\u0001pastures\u0002" in found["results"][0]["text"]
    # Other resources are not devotionals, and the other way round.
    import_file("book", write(tmp_path, BOOK_FILE, "book.txt"), BOOK)
    library_admin.set_published("book", "test-upload-book", True)
    assert client.get("/search-devotionals", params={"query": "chapter", "devotional": "test-upload-book"}).status_code == 422
    assert client.get("/search-other-books", params={"query": "waters", "book": devotional_id}).status_code == 422
  finally:
    library_admin.delete("devotional", devotional_id)
    library_admin.delete("book", "test-upload-book")


def test_the_other_books_are_put_in_a_new_order_and_the_devotionals_keep_theirs():
  import library_admin
  from library_admin import LibraryProblem

  def loaded(kind):
    return [item["id"] for item in library_admin.list_items(kind) if item["loaded"]]

  books, devotionals = loaded("book"), loaded("devotional")
  if len(books) < 2:
    pytest.skip("needs two Other books loaded")
  with connect() as connection:
    saved = connection.execute("SELECT id, position FROM devotionals").fetchall()
  try:
    shown = library_admin.reorder("book", list(reversed(books)))
    assert [item["id"] for item in shown if item["loaded"]] == list(reversed(books))
    assert loaded("devotional") == devotionals
    for bad in (books[:-1], books + [books[0]], books[:-1] + ["no-such-book"], "a,b"):
      with pytest.raises(LibraryProblem):
        library_admin.reorder("book", bad)
  finally:
    with connect() as connection:
      for item_id, position in saved:
        connection.execute("UPDATE devotionals SET position = %s WHERE id = %s", (position, item_id))


def test_the_commentaries_are_put_in_a_new_order():
  import library_admin

  commentaries = [item["id"] for item in library_admin.list_items("commentary") if item["loaded"]]
  if len(commentaries) < 2:
    pytest.skip("needs two commentaries loaded")
  with connect() as connection:
    saved = connection.execute("SELECT id, position FROM commentaries").fetchall()
  try:
    shown = library_admin.reorder("commentary", list(reversed(commentaries)))
    assert [item["id"] for item in shown if item["loaded"]] == list(reversed(commentaries))
  finally:
    with connect() as connection:
      for item_id, position in saved:
        connection.execute("UPDATE commentaries SET position = %s WHERE id = %s", (position, item_id))


def test_an_uploaded_file_is_recorded_and_a_new_one_replaces_the_text_keeping_the_details(tmp_path):
  import_file("book", write(tmp_path, BOOK_FILE, "book.txt"), {**BOOK, "file_name": "My Book.txt"})
  library_admin.set_published("book", "test-upload-book", True)
  details = library_admin.get_details("book", "test-upload-book")
  assert details["uploaded_file"]["name"] == "My Book.txt" and details["uploaded_file"]["size"] > 0
  assert details["uploaded_file"]["uploaded_at"] and details["devotional_kind"] == "chapters"

  # The Edit page sends the item's own details with the new file: the text is replaced, the state kept.
  plain = "A New Text\n\nOnly one paragraph now.\n"
  import_file("book", write(tmp_path, plain, "upload.txt"), {
    "id": "test-upload-book", "name": details["name"], "author": details["author"], "kind": details["devotional_kind"],
    "source_name": details["source_name"], "credit": details["credit"], "file_name": "New Text.txt",
  })
  replaced = library_admin.get_details("book", "test-upload-book")
  assert replaced["uploaded_file"]["name"] == "New Text.txt" and replaced["is_published"]
  assert replaced["name"] == details["name"] and replaced["chapters"] == 1
  assert get_unit("test-upload-book", 1, 1)["entries"][0]["text"] == "Only one paragraph now."
