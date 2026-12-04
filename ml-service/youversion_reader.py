"""Reading YouVersion Bibles in "Read the Bible" (added 2026-12-03 at the owner's request).

The Bibles the app is licensed for on the YouVersion Platform (youversion.py) that this site does not hold itself
are offered in the reader under codes "YV-<YouVersion id>" (YV-111 is the NIV). The reader shows at most two of
their chapters at a time (frontend: useChapterStrip with maximumChapters 2; the owner's rule, 2026-12-03).

Each chapter is fetched once as HTML with its footnotes and headings (shown with the text), read into verses, and kept for every reader in the table youversion_chapters, ENCRYPTED (AES-256-
GCM with PII_ENCRYPTION_KEY, the key of the addresses and phone numbers, so it is unreadable without it), for 30 days; after
that it is fetched again (YouVersion's copy may have been corrected). A Bible that is no longer licensed to the app
disappears from the list, and its kept chapters are deleted at once. The text is never searched, never sent to an AI and never put in the containers' data.

The copyright notice of each Bible (and for some publishers a link to their website, PUBLISHER_LINKS) is sent with every chapter, read fresh from YouVersion's metadata at most an hour old.
"""

import base64
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup, NavigableString, Tag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import pii
import youversion
from search import connect

logger = logging.getLogger(__name__)

CODE_PREFIX = "YV-"
LANGUAGE = "en"
# Not offered in the reader (the owner's choice, 2026-12-03): the Plain English Version (Aboriginal).
EXCLUDED_BIBLE_IDS = {2530}
KEEP_DAYS = 30
LIST_SECONDS = 3600
CONTENTS_SECONDS = 86400
NONCE_BYTES = 12
# Publishers linked to wherever their text shows (found by their name in the copyright notice).
PUBLISHER_LINKS = {"Biblica": ("Biblica", "https://www.biblica.com")}
# Blocks that are headings, not verses: section headings (s1...), chapter labels (cl), Psalm titles (d) and the
# like. A block holding a verse marker is read as text whatever its class.
HEADING_CLASSES = {"yv-h", "s", "s1", "s2", "s3", "s4", "ms", "ms1", "ms2", "mr", "sr", "r", "cl", "d", "sp", "qa", "mt", "mt1", "mt2"}

_lock = threading.Lock()
_memory: dict = {}


class ReaderProblem(Exception):
  """The Bible or chapter cannot be read now; the text is fit for the reader."""


def is_youversion_code(code: str) -> bool:
  return (code or "").upper().startswith(CODE_PREFIX)


def _bible_id(code: str) -> int | None:
  rest = code.upper()[len(CODE_PREFIX):]
  return int(rest) if rest.isdigit() else None


def _remembered(key, seconds, make):
  with _lock:
    kept = _memory.get(key)
    if kept and kept[0] > time.monotonic():
      return kept[1]
  value = make()
  with _lock:
    _memory[key] = (time.monotonic() + seconds, value)
  return value


def forget() -> None:
  """Clears what is kept in memory (the tests)."""
  with _lock:
    _memory.clear()


# --- Which Bibles -------------------------------------------------------------------------------------------------

def _local_bibles() -> list[tuple[str, str]]:
  with connect() as connection:
    return connection.execute("SELECT code, name FROM translations WHERE is_published").fetchall()


def _is_held_here(bible: dict, local: list[tuple[str, str]]) -> bool:
  """Whether the site holds this Bible itself (the ASV, BSB and WEB): by its abbreviation or its name."""
  abbreviation = (bible.get("abbreviation") or "").upper()
  title = (bible.get("title") or "").lower()
  return any(abbreviation == code.upper() or (name and title.startswith(name.lower())) for code, name in local)


def _short_name(abbreviation: str) -> str:
  """YouVersion's abbreviation, with its "eng" language prefix taken off where it has one ("enggnv" is "GNV")."""
  found = re.fullmatch(r"eng([a-z]{2,})", abbreviation)
  return found.group(1).upper() if found else abbreviation


def reader_bibles() -> list[dict]:
  """The YouVersion Bibles offered on the site: those the app is licensed for (all_reader_bibles) less the ones the
  administrators hid on the Bibles admin page (outside_bibles.py)."""
  import outside_bibles

  hidden = outside_bibles.hidden_codes()
  return [bible for bible in all_reader_bibles() if bible["code"].upper() not in hidden]


def all_reader_bibles() -> list[dict]:
  """Every YouVersion Bible the app is licensed for: {code, name, abbreviation, language, source}. Empty when no App
  Key is set or YouVersion cannot be reached. The kept chapters of a Bible no longer licensed are deleted."""
  if not youversion.is_configured():
    return []

  def make():
    try:
      bibles = youversion.list_bibles(LANGUAGE)
    except youversion.YouVersionProblem as problem:
      logger.warning("YouVersion Bibles could not be listed: %s", problem)
      return None
    local = _local_bibles()
    offered = [
      {
        "code": f"{CODE_PREFIX}{bible['id']}",
        "name": bible["title"],
        "abbreviation": _short_name(bible["abbreviation"] or ""),
        "language": LANGUAGE,
        "source": "youversion",
      }
      for bible in bibles
      if bible["id"] not in EXCLUDED_BIBLE_IDS and not _is_held_here(bible, local)
    ]
    _delete_unlicensed({bible["id"] for bible in bibles})
    return sorted(offered, key=lambda bible: bible["name"].lower())

  found = _remembered("bibles", LIST_SECONDS, make)
  if found is None:
    # Not kept: asked again at the next request.
    with _lock:
      _memory.pop("bibles", None)
    return []
  return found


def _delete_unlicensed(licensed_ids: set[int]) -> None:
  """Deletes the kept chapters of every Bible the app is no longer licensed for."""
  if not licensed_ids:
    return
  with connect() as connection:
    deleted = connection.execute(
      "DELETE FROM youversion_chapters WHERE NOT (bible_id = ANY(%s))", (sorted(licensed_ids),)
    ).rowcount
  if deleted:
    logger.info("Deleted %s kept YouVersion chapters of Bibles no longer licensed.", deleted)


def _offered(code: str) -> dict:
  bible = next((entry for entry in reader_bibles() if entry["code"] == code.upper()), None)
  if bible is None:
    raise ReaderProblem("That Bible is not available.")
  return bible


def _notice(bible_id: int) -> dict:
  """The copyright notice to show with the text, and the publisher's link when PUBLISHER_LINKS has one."""
  def make():
    metadata = youversion.get(f"bibles/{bible_id}")
    words = (metadata.get("copyright") or metadata.get("promotional_content") or "").strip()
    link = next(({"text": text, "url": url} for name, (text, url) in PUBLISHER_LINKS.items() if name in words), None)
    return {"copyright": words, "publisher_link": link}

  return _remembered(("notice", bible_id), LIST_SECONDS, make)


# --- Books and chapters ---------------------------------------------------------------------------------------------

def _book_numbers() -> dict[str, tuple[int, str]]:
  """USFM code -> (our book number, our book name)."""
  def make():
    with connect() as connection:
      return {code: (number, name) for number, code, name in connection.execute("SELECT number, code, name FROM books")}

  return _remembered("books", CONTENTS_SECONDS, make)


def get_contents(code: str) -> dict:
  """The books and chapters of a YouVersion Bible, as bible_reader.get_contents gives them."""
  bible = _offered(code)
  bible_id = _bible_id(code)

  def make():
    numbers = _book_numbers()
    books = []
    params: dict = {}
    while True:
      answer = youversion.get(f"bibles/{bible_id}/books", params or None)
      for book in answer.get("data", []):
        found = numbers.get(book.get("id"))
        if found is None:
          continue
        chapters = sorted(int(entry["id"]) for entry in book.get("chapters", []) if str(entry.get("id", "")).isdigit())
        if chapters:
          books.append({"number": found[0], "name": found[1], "chapters": chapters})
      token = answer.get("next_page_token")
      if not token:
        break
      params = {"page_token": token}
    return sorted(books, key=lambda book: book["number"])

  try:
    books = _remembered(("contents", bible_id), CONTENTS_SECONDS, make)
  except youversion.YouVersionProblem as problem:
    with _lock:
      _memory.pop(("contents", bible_id), None)
    raise ReaderProblem(f"{bible['name']} could not be opened just now: {problem}") from problem
  return {"translation": _describe(bible), "books": books}


def _describe(bible: dict) -> dict:
  return {key: bible[key] for key in ("code", "name", "abbreviation", "language", "source")}


def get_chapter(code: str, book_number: int, chapter: int) -> dict | None:
  """One chapter, as bible_reader.get_chapter gives it, with the copyright notice; None when it is not there."""
  bible = _offered(code)
  bible_id = _bible_id(code)
  contents = get_contents(code)
  places = [(book["number"], book["name"], number) for book in contents["books"] for number in book["chapters"]]
  position = next((index for index, place in enumerate(places) if place[:1] == (book_number,) and place[2] == chapter), None)
  if position is None:
    return None
  usfm = next(usfm for usfm, (number, _) in _book_numbers().items() if number == book_number)
  verses = _kept_or_fetched(bible_id, book_number, usfm, chapter)

  def neighbour(index):
    if 0 <= index < len(places):
      number, name, chapter_number = places[index]
      return {"book_number": number, "book_name": name, "chapter": chapter_number}
    return None

  return {
    "translation": _describe(bible),
    "book_number": book_number,
    "book_name": places[position][1],
    "chapter": chapter,
    "verses": verses,
    "previous": neighbour(position - 1),
    "next": neighbour(position + 1),
    **_notice(bible_id),
  }


# --- The kept chapters, encrypted -----------------------------------------------------------------------------------

def _key() -> bytes:
  """The PII encryption key (pii.py; the owner's choice, 2026-12-03): the kept Bible text is unreadable without the
  server's keys, like the addresses and phone numbers."""
  return pii._keys()[0]


def _place(bible_id: int, book_number: int, chapter: int) -> bytes:
  # Ties each sealed chapter to its row, so one cannot be passed off as another.
  return f"youversion:{bible_id}:{book_number}:{chapter}".encode()


def seal(verses: list, bible_id: int, book_number: int, chapter: int) -> str:
  nonce = os.urandom(NONCE_BYTES)
  data = json.dumps(verses, ensure_ascii=False).encode()
  return base64.b64encode(nonce + AESGCM(_key()).encrypt(nonce, data, _place(bible_id, book_number, chapter))).decode()


def unseal(sealed: str, bible_id: int, book_number: int, chapter: int) -> list:
  raw = base64.b64decode(sealed)
  data = AESGCM(_key()).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], _place(bible_id, book_number, chapter))
  return json.loads(data)


def _kept_or_fetched(bible_id: int, book_number: int, usfm: str, chapter: int) -> list:
  with connect() as connection:
    row = connection.execute(
      "SELECT sealed, fetched_at FROM youversion_chapters WHERE bible_id = %s AND book_number = %s AND chapter = %s",
      (bible_id, book_number, chapter),
    ).fetchone()
  kept = None
  if row is not None:
    try:
      kept = unseal(row[0], bible_id, book_number, chapter)
    except Exception as problem:
      logger.error("A kept YouVersion chapter could not be read (%s); fetching it again.", type(problem).__name__)
    if kept is not None and row[1] > datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS):
      return kept
  try:
    answer = youversion.get(
      f"bibles/{bible_id}/passages/{usfm}.{chapter}",
      {"format": "html", "include_notes": "true", "include_headings": "true"},
    )
  except youversion.YouVersionProblem as problem:
    if kept is not None:
      # Older than 30 days, but better than nothing while YouVersion does not answer.
      return kept
    raise ReaderProblem(f"This chapter could not be fetched just now: {problem}") from problem
  verses = read_chapter_html(answer.get("content", ""))
  with connect() as connection:
    connection.execute(
      """
      INSERT INTO youversion_chapters (bible_id, book_number, chapter, sealed, fetched_at) VALUES (%s, %s, %s, %s, now())
      ON CONFLICT (bible_id, book_number, chapter) DO UPDATE SET sealed = EXCLUDED.sealed, fetched_at = now()
      """,
      (bible_id, book_number, chapter, seal(verses, bible_id, book_number, chapter)),
    )
  return verses


def clear(bible_id: int | None = None) -> int:
  """Deletes the kept chapters (of one Bible, or all). Returns how many."""
  with connect() as connection:
    if bible_id is None:
      return connection.execute("DELETE FROM youversion_chapters").rowcount
    return connection.execute("DELETE FROM youversion_chapters WHERE bible_id = %s", (bible_id,)).rowcount


# --- Reading YouVersion's chapter HTML ------------------------------------------------------------------------------

def _classes(element: Tag) -> set[str]:
  return set(element.get("class") or [])


def _note_text(note: Tag) -> str:
  """A footnote's words without its "1:5" reference."""
  return _squeeze("".join(
    piece for piece in note.find_all(string=True) if not any("fr" in _classes(parent) for parent in piece.parents if isinstance(parent, Tag))
  ))


def _squeeze(text: str) -> str:
  return re.sub(r"[ \t\r\f\v ]+", " ", text).strip()


def read_chapter_html(html: str) -> list[dict]:
  """The verses of one chapter: {verse, label, text, segments, headings}. segments are the verse's words and
  footnotes in order ({"text": ...} or {"note": ...}); text is its words alone. headings are the headings and
  titles before it ({"text", "kind": "heading"|"title", "notes"}; a chapter label keeps only its notes)."""
  soup = BeautifulSoup(html, "html.parser")
  root = soup.find("div") or soup
  verses: list[dict] = []
  pending: list[dict] = []
  state = {"verse": None, "new_line": False}

  def add_text(text: str) -> None:
    verse = state["verse"]
    if verse is None or text == "":
      return
    if state["new_line"]:
      if verse["segments"]:
        text = "\n" + text.lstrip()
      state["new_line"] = False
    segments = verse["segments"]
    if segments and "text" in segments[-1]:
      segments[-1]["text"] += text
    else:
      segments.append({"text": text})

  def walk(element: Tag) -> None:
    for child in element.children:
      if isinstance(child, NavigableString):
        add_text(str(child))
        continue
      if not isinstance(child, Tag):
        continue
      classes = _classes(child)
      if "yv-v" in classes:
        label = str(child.get("v", "")).strip()
        number = re.match(r"\d+", label)
        if number is None:
          continue
        state["verse"] = {"verse": int(number.group()), "label": label, "segments": [], "headings": pending.copy()}
        pending.clear()
        state["new_line"] = False
        verses.append(state["verse"])
      elif "yv-vlbl" in classes:
        continue
      elif "yv-n" in classes:
        note = _note_text(child)
        if note and state["verse"] is not None:
          state["verse"]["segments"].append({"note": note})
        elif note:
          pending.append({"text": "", "kind": "heading", "notes": [note]})
      elif child.name == "br":
        add_text("\n")
      else:
        walk(child)

  for block in root.children:
    if isinstance(block, NavigableString):
      add_text(str(block))
      continue
    if not isinstance(block, Tag):
      continue
    classes = _classes(block)
    if classes & HEADING_CLASSES and block.find(class_="yv-v") is None:
      notes = [_note_text(note) for note in block.find_all(class_="yv-n")]
      for note in block.find_all(class_="yv-n"):
        note.decompose()
      words = "" if "cl" in classes else _squeeze(block.get_text())
      if words or notes:
        pending.append({"text": words, "kind": "title" if "d" in classes else "heading", "notes": [note for note in notes if note]})
      continue
    # A paragraph or a line of poetry: it starts on a line of its own within the verse it continues.
    state["new_line"] = True
    walk(block)

  for verse in verses:
    segments = []
    for segment in verse["segments"]:
      if "text" in segment:
        text = re.sub(r"[ \t\r\f\v ]+", " ", segment["text"])
        text = re.sub(r" *\n *", "\n", text)
        if text:
          segments.append({"text": text})
      else:
        segments.append(segment)
    if segments and "text" in segments[0]:
      segments[0]["text"] = segments[0]["text"].lstrip()
    if segments and "text" in segments[-1]:
      segments[-1]["text"] = segments[-1]["text"].rstrip()
    verse["segments"] = [segment for segment in segments if segment.get("text", True) != ""]
    verse["text"] = "".join(segment.get("text", "") for segment in verse["segments"]).strip()
  return verses
