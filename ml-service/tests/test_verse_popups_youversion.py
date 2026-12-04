"""Tests for the verse popups in YouVersion Bibles (verse_text.py; added 2026-12-04): Show in Context and Full Chapter
in a YouVersion Bible within the verse's chapter with its copyright notice, and Other Translations' YouVersion part.
YouVersion is faked."""

from fastapi.testclient import TestClient

import verse_text
import youversion_reader
from main import app

client = TestClient(app)

CHAPTER = {
  "translation": {"code": "YV-111", "name": "New International Version", "abbreviation": "NIV11"},
  "book_name": "John",
  "verses": [{"verse": number, "label": str(number), "text": f"Verse {number} words."} for number in range(1, 37)],
  "copyright": "The Holy Bible, New International Version® NIV®\nCopyright © 2011 by Biblica, Inc.®",
  "publisher_link": {"text": "Biblica", "url": "https://www.biblica.com"},
}


def test_show_in_context_and_full_chapter_in_a_youversion_bible(monkeypatch):
  monkeypatch.setattr(youversion_reader, "get_chapter", lambda code, book, chapter: CHAPTER if chapter == 3 else None)
  found = client.get("/context", params={"translation": "yv-111", "book": 43, "chapter": 3, "verse": 16}).json()
  assert found["abbreviation"] == "NIV" and found["copyright"].startswith("The Holy Bible")
  numbers = [verse["verse"] for verse in found["verses"]]
  assert 16 in numbers and numbers == sorted(numbers) and [verse["verse"] for verse in found["verses"] if verse["is_target"]] == [16]
  whole = client.get("/chapter", params={"translation": "YV-111", "book": 43, "chapter": 3, "verse": 16}).json()
  assert len(whole["verses"]) == 36 and "verses_before" not in whole
  assert client.get("/context", params={"translation": "YV-111", "book": 43, "chapter": 4, "verse": 1}).status_code == 404


def test_other_translations_youversion_part(monkeypatch):
  monkeypatch.setattr(youversion_reader, "reader_bibles", lambda: [
    {"code": "YV-111", "name": "New International Version", "language": "eng"},
    {"code": "YV-1", "name": "A Bible without John", "language": "eng"},
  ])
  monkeypatch.setattr(youversion_reader, "get_chapter", lambda code, book, chapter: CHAPTER if code == "YV-111" else None)
  found = client.get("/parallel-youversion", params={"book": 43, "chapter": 3, "verse": 16}).json()["translations"]
  assert found == [{
    "code": "YV-111", "name": "New International Version", "language": "eng", "abbreviation": "NIV",
    "text": "Verse 16 words.", "copyright": "The Holy Bible, New International Version® NIV® Copyright © 2011 by Biblica, Inc.®",
  }]
  assert verse_text.short_copyright("") == ""
