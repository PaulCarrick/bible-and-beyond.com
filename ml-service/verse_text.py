"""A verse, or a short range of verses in one chapter, in any Bible the site offers (added 2026-12-04 at the owner's
request): the site's own published Bibles (the verses table) and the YouVersion Bibles (youversion_reader.py, codes
YV-<id>). Used where a verse or a few are shown or drawn: the card maker, the verse popups, the Verse of the day and
the verse a day.

The YouVersion Bibles' rules (CLAUDE.md "YouVersion Bibles in the Bible reader"): their text comes through the reader's
kept (encrypted) chapters, is never stored anywhere else in a database and never sent to an AI, and is always shown
with the Bible's copyright notice: "copyright" here is the notice's first line, for a card or an email; the full notice
is "copyright_notice".
"""

import re

import youversion_reader
from search import connect

# The most verses one passage may have (a card has room for a few; the popups are for a short passage).
MOST_VERSES = 12


class PassageProblem(Exception):
  """The passage cannot be given; the text is fit to show the visitor."""

  def __init__(self, message: str, status_code: int = 422):
    super().__init__(message)
    self.status_code = status_code


# YouVersion's abbreviations that carry a year where readers know the Bible without one.
SHORT_ABBREVIATIONS = {"NIV11": "NIV", "NIVUK11": "NIVUK", "TOJB2011": "TOJB"}


def short_copyright(notice: str, limit: int = 200) -> str:
  """The notice's opening lines up to its copyright line ("The Holy Bible, New International Version® NIV®
  Copyright © 1973, 1978, 1984, 2011 by Biblica, Inc.®"), cut at a word to fit; "" for none or public domain."""
  lines = [" ".join(line.split()) for line in (notice or "").splitlines() if line.strip()]
  if not lines or lines[0].lower().startswith("public domain"):
    return ""
  taken = []
  for index, line in enumerate(lines):
    taken.append(line)
    if re.search(r"©|copyright|licen[cs]e", line, re.IGNORECASE):
      # "Copyright © 2015 by" names the holder on the next line.
      if re.search(r"\bby:?$", line, re.IGNORECASE) and index + 1 < len(lines):
        taken.append(lines[index + 1])
      break
  else:
    taken = lines[:1]
  words = " ".join(taken)
  if len(words) > limit:
    words = words[: limit - 1].rsplit(" ", 1)[0] + "…"
  return words


def reference(book_name: str, chapter: int, verse: int, end_verse: int | None) -> str:
  return f"{book_name} {chapter}:{verse}" + (f"–{end_verse}" if end_verse and end_verse != verse else "")


def passage(translation: str, book: int, chapter: int, verse: int, end_verse: int | None = None) -> dict | None:
  """The verse (or verses verse to end_verse) in that Bible: {text, reference, caption, abbreviation, copyright,
  copyright_notice, publisher_link, is_youversion, verses: [{verse, label, text}], verse: {translation, book, chapter,
  verse, end_verse}}; None when the Bible, book, chapter or verse is not there."""
  if end_verse is not None and end_verse <= verse:
    end_verse = None if end_verse == verse else end_verse
    if end_verse is not None:
      raise PassageProblem("The last verse must come after the first.")
  if end_verse is not None and end_verse - verse + 1 > MOST_VERSES:
    raise PassageProblem(f"Choose at most {MOST_VERSES} verses.")
  last = end_verse or verse
  code = (translation or "").strip()
  if youversion_reader.is_youversion_code(code):
    try:
      chapter_found = youversion_reader.get_chapter(code.upper(), book, chapter)
    except youversion_reader.ReaderProblem as problem:
      raise PassageProblem(str(problem), 503) from problem
    if chapter_found is None:
      return None
    chosen = [
      {"verse": each["verse"], "label": each.get("label") or str(each["verse"]), "text": " ".join(each["text"].split())}
      for each in chapter_found["verses"] if verse <= each["verse"] <= last and each["text"].strip()
    ]
    if not chosen:
      return None
    book_name = chapter_found["book_name"]
    abbreviation = chapter_found["translation"]["abbreviation"]
    abbreviation = SHORT_ABBREVIATIONS.get(abbreviation, abbreviation)
    notice = chapter_found.get("copyright") or ""
    publisher_link = chapter_found.get("publisher_link")
    code = chapter_found["translation"]["code"]
  else:
    with connect() as connection:
      rows = connection.execute(
        """
        SELECT verses.verse, verses.text, books.name, translations.code FROM verses
        JOIN translations ON translations.id = verses.translation_id AND translations.is_published
        JOIN books ON books.number = verses.book_number
        WHERE upper(translations.code) = upper(%s) AND verses.book_number = %s AND verses.chapter = %s
          AND verses.verse BETWEEN %s AND %s
        ORDER BY verses.verse
        """,
        (code, book, chapter, verse, last),
      ).fetchall()
    if not rows or rows[0][0] != verse:
      return None
    chosen = [{"verse": row[0], "label": str(row[0]), "text": " ".join(row[1].split())} for row in rows]
    book_name, code = rows[0][2], rows[0][3]
    abbreviation, notice, publisher_link = code, "", None
  if end_verse is not None:
    end_verse = chosen[-1]["verse"] if chosen[-1]["verse"] > verse else None
  text = " ".join(each["text"] for each in chosen)
  where = reference(book_name, chapter, verse, end_verse)
  return {
    "text": re.sub(r"\s+", " ", text).strip(),
    "reference": where,
    "caption": f"{where} ({abbreviation})",
    "abbreviation": abbreviation,
    "copyright": short_copyright(notice),
    "copyright_notice": notice,
    "publisher_link": publisher_link,
    "is_youversion": youversion_reader.is_youversion_code(code),
    "verses": chosen,
    "verse": {"translation": code, "book": book, "chapter": chapter, "verse": verse, "end_verse": end_verse},
  }


# --- The verse popups (stage 2, 2026-12-04): Show in Context, Full Chapter and Other Translations ----------


def youversion_context(code: str, book: int, chapter: int, verse: int, before: int, after: int, whole_chapter: bool) -> dict | None:
  """Show in Context (or Full Chapter) in a YouVersion Bible, in the shape context.get_context gives, with the Bible's
  copyright notice. Within the verse's chapter only (a chapter is what YouVersion gives at a time)."""
  try:
    found = youversion_reader.get_chapter(code.upper(), book, chapter)
  except youversion_reader.ReaderProblem as problem:
    raise PassageProblem(str(problem), 503) from problem
  if found is None or not any(each["verse"] == verse for each in found["verses"]):
    return None
  numbers = [each["verse"] for each in found["verses"]]
  position = numbers.index(verse)
  chosen = found["verses"] if whole_chapter else found["verses"][max(0, position - before): position + after + 1]
  abbreviation = found["translation"]["abbreviation"]
  return {
    "translation": found["translation"]["code"],
    "translation_name": found["translation"]["name"],
    "abbreviation": SHORT_ABBREVIATIONS.get(abbreviation, abbreviation),
    "book_number": book,
    "book_name": found["book_name"],
    "chapter": chapter,
    "verse": verse,
    **({} if whole_chapter else {"verses_before": before, "verses_after": after}),
    "verses": [
      {"chapter": chapter, "verse": each["verse"], "label": each.get("label") or str(each["verse"]),
       "text": " ".join(each["text"].split()), "is_target": each["verse"] == verse}
      for each in chosen
    ],
    "copyright": found.get("copyright") or "",
    "publisher_link": found.get("publisher_link"),
  }


def youversion_parallel(book: int, chapter: int, verse: int) -> list[dict]:
  """The verse in each YouVersion Bible offered (Other Translations' second part): {code, name, language, text,
  copyright} each, leaving out a Bible that lacks it or cannot be reached. Fetched a few at a time; each chapter is kept
  (encrypted) by the reader afterwards, so a second look is quick."""
  from concurrent.futures import ThreadPoolExecutor

  try:
    bibles = youversion_reader.reader_bibles()
  except Exception:
    return []

  def one(bible: dict) -> dict | None:
    try:
      found = passage(bible["code"], book, chapter, verse)
    except PassageProblem:
      return None
    if found is None:
      return None
    return {"code": bible["code"], "name": bible["name"], "language": bible.get("language", "eng"),
            "abbreviation": found["abbreviation"], "text": found["text"], "copyright": found["copyright"]}

  with ThreadPoolExecutor(max_workers=4) as pool:
    answers = list(pool.map(one, bibles))
  return [answer for answer in answers if answer]
