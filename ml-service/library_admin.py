"""Managing the commentaries and devotionals (the Drupal Commentaries and Devotionals pages).

List them, publish or hide one, delete one, or refresh one of the known ones (KNOWN_COMMENTARIES, DEVOTIONALS, BOOKS)
from its source. A refresh downloads for several minutes, longer than a web page may wait, so it runs in
the background: refresh() starts scripts/manage_library.py run-refresh as a separate process and returns at
once, and list_items() reports its progress from a small status file.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import commentaries
import devotionals
from search import connect

KINDS = {
  "commentary": {
    "table": "commentaries",
    "entries": "commentary_entries",
    "key": "commentary_id",
    "known": commentaries.KNOWN_COMMENTARIES,
  },
  "devotional": {
    "table": "devotionals",
    "entries": "devotional_entries",
    "key": "devotional_id",
    "known": devotionals.DEVOTIONALS,
    "collection": "devotionals",
  },
  # The Other books share the devotionals' tables, marked collection "books" (migration 017).
  "book": {
    "table": "devotionals",
    "entries": "devotional_entries",
    "key": "devotional_id",
    "known": devotionals.BOOKS,
    "collection": "books",
  },
}
DATA_DIRECTORY = Path(__file__).resolve().parent / "data"
# A refresh that has said nothing for this long is taken to have died (the server restarted, say).
REFRESH_STALE_SECONDS = 2 * 60 * 60


class LibraryProblem(ValueError):
  """The change cannot be made; the message is written for the administrator."""


def _kind(kind: str) -> dict:
  if kind not in KINDS:
    raise LibraryProblem("The kind must be commentary, devotional or book.")
  return KINDS[kind]


def _status_path(kind: str, item_id: str) -> Path:
  return DATA_DIRECTORY / "refresh" / f"{kind}-{item_id}.json"


def _write_status(kind: str, item_id: str, state: str, message: str):
  path = _status_path(kind, item_id)
  path.parent.mkdir(parents=True, exist_ok=True)
  previous = _read_status(kind, item_id) or {}
  status = {
    "state": state,
    "message": message,
    "started_at": previous.get("started_at") if state != "starting" else datetime.now(timezone.utc).isoformat(),
    "updated_at": datetime.now(timezone.utc).isoformat(),
  }
  temporary = path.with_name(path.name + ".new")
  temporary.write_text(json.dumps(status))
  temporary.replace(path)


def _read_status(kind: str, item_id: str):
  try:
    status = json.loads(_status_path(kind, item_id).read_text())
  except (OSError, ValueError):
    return None
  if status.get("state") in ("starting", "running"):
    updated = datetime.fromisoformat(status["updated_at"])
    if (datetime.now(timezone.utc) - updated).total_seconds() > REFRESH_STALE_SECONDS:
      status = {**status, "state": "failed", "message": "It stopped without finishing (the server may have restarted)."}
  return status


def list_items(kind: str) -> list[dict]:
  """Every commentary or devotional in the database, then the known ones not loaded, with any refresh state."""
  definition = _kind(kind)
  name_column = "short_name" if kind == "commentary" else "author"
  collection = definition.get("collection")
  # Only the devotionals' table has a collection (devotionals or books); the commentaries' has none.
  where, parameters = ("WHERE t.collection = %s", (collection,)) if collection else ("", ())
  with connect() as connection:
    rows = connection.execute(
      f"""
      SELECT t.id, t.name, t.{name_column}, t.source_name, t.is_published,
             (SELECT count(*) FROM {definition['entries']} e WHERE e.{definition['key']} = t.id),
             t.audio_file_name IS NOT NULL
      FROM {definition['table']} t
      {where}
      ORDER BY t.position
      """,
      parameters,
    ).fetchall()
  items = [
    {
      "id": item_id, "name": name, "detail": detail, "source_name": source_name, "is_published": is_published,
      "count": count, "loaded": True, "refreshable": item_id in definition["known"],
      "refresh": _read_status(kind, item_id),
      # Whether it has an audio book (audio_books.py; Other books and commentaries).
      "has_audio": has_audio,
    }
    for item_id, name, detail, source_name, is_published, count, has_audio in rows
  ]
  loaded = {item["id"] for item in items}
  for item_id, known in definition["known"].items():
    if item_id not in loaded:
      name = known["name"]
      detail = known["short_name"] if kind == "commentary" else known["author"]
      source_name = known["source_name"]
      items.append({
        "id": item_id, "name": name, "detail": detail, "source_name": source_name, "is_published": False,
        "count": 0, "loaded": False, "refreshable": True, "refresh": _read_status(kind, item_id),
      })
  return items


def _existing_id(connection, kind: str, item_id: str) -> str:
  definition = _kind(kind)
  collection = definition.get("collection")
  if collection:
    row = connection.execute(
      f"SELECT id FROM {definition['table']} WHERE id = %s AND collection = %s", (item_id, collection)
    ).fetchone()
  else:
    row = connection.execute(f"SELECT id FROM {definition['table']} WHERE id = %s", (item_id,)).fetchone()
  if row is None:
    raise LibraryProblem(f"There is no {kind} {item_id}.")
  return row[0]


def set_published(kind: str, item_id: str, published: bool) -> dict:
  definition = _kind(kind)
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    connection.execute(f"UPDATE {definition['table']} SET is_published = %s WHERE id = %s", (published, item_id))
  return {"id": item_id, "is_published": published}


def set_credit(kind: str, item_id: str, credit: str) -> dict:
  """A devotional's or Other book's own credit line, shown instead of "... is in the public domain" (for a
  text that is not an old public-domain edition); an empty one goes back to that usual line."""
  if kind not in ("devotional", "book"):
    raise LibraryProblem("Only a devotional or an Other book has its own credit line.")
  credit = " ".join(credit.split())
  if len(credit) > 500:
    raise LibraryProblem("The credit line can be at most 500 characters.")
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    connection.execute("UPDATE devotionals SET credit = %s WHERE id = %s", (credit or None, item_id))
  return {"id": item_id, "credit": credit}


# The details an administrator may change on the Edit page, by kind (not the id, which is in addresses and
# notes, and not whether a devotional is daily or by chapter, which its readings are laid out for).
EDITABLE = {
  "commentary": ("name", "short_name", "source_name", "source_url", "license_url"),
  "devotional": ("name", "author", "translator", "source_name", "source_url", "credit", "keywords"),
  "book": ("name", "author", "translator", "source_name", "source_url", "credit", "keywords"),
}


def get_details(kind: str, item_id: str) -> dict:
  """The details of one commentary, devotional or Other book, for its Edit page."""
  definition = _kind(kind)
  columns = EDITABLE[kind]
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    row = connection.execute(
      f"SELECT {', '.join(columns)}, is_published FROM {definition['table']} WHERE id = %s", (item_id,)
    ).fetchone()
    # How many chapters an Other book or a devotional by chapter has, for the Edit page's "Make it one chapter".
    chapters = None
    if kind in ("devotional", "book"):
      chapters = connection.execute(
        "SELECT CASE WHEN d.kind = 'chapters' THEN (SELECT count(*) FROM (SELECT DISTINCT section, unit "
        "FROM devotional_entries WHERE devotional_id = d.id) AS units) END FROM devotionals d WHERE d.id = %s",
        (item_id,),
      ).fetchone()[0]
    # The file it was last uploaded from (migration 110), shown on the Edit page beside "Replace the text with".
    uploaded = connection.execute(
      f"SELECT uploaded_file_name, uploaded_file_size, uploaded_at FROM {definition['table']} WHERE id = %s", (item_id,)
    ).fetchone()
    # Daily or by chapter, so a new file uploaded on the Edit page is read the same way.
    devotional_kind = None
    if kind in ("devotional", "book"):
      devotional_kind = connection.execute("SELECT kind FROM devotionals WHERE id = %s", (item_id,)).fetchone()[0]
  details = {column: value or "" for column, value in zip(columns, row)}
  uploaded_file = (
    {"name": uploaded[0], "size": uploaded[1], "uploaded_at": uploaded[2].isoformat() if uploaded[2] else None}
    if uploaded and uploaded[0] else None
  )
  return {
    "id": item_id, **details, "is_published": row[-1], "refreshable": item_id in definition["known"], "chapters": chapters,
    "uploaded_file": uploaded_file, "devotional_kind": devotional_kind,
  }


def update_details(kind: str, item_id: str, details: dict) -> dict:
  """Changes the name, author or short name, translator, source, credit line and keywords of one item; its text and
  its published state stay as they are. Checked as on the Upload form."""
  from library_upload import PUBLIC_DOMAIN_MARK, URL_PATTERN

  definition = _kind(kind)
  columns = EDITABLE[kind]
  cleaned = {column: " ".join(str(details.get(column) or "").split()) for column in columns}
  required = ("name", "short_name", "source_name") if kind == "commentary" else ("name", "author", "source_name")
  for column in required:
    if not cleaned[column]:
      raise LibraryProblem(f"Fill in the {column.replace('_', ' ')}.")
  for column in ("name", "author", "translator", "source_name", "short_name"):
    if column in cleaned and len(cleaned[column]) > 200:
      raise LibraryProblem(f"The {column.replace('_', ' ')} can be at most 200 characters.")
  if kind == "commentary" and len(cleaned["short_name"]) > 40:
    raise LibraryProblem("The short name can be at most 40 characters (it is used on the tabs).")
  for column in ("source_url", "license_url"):
    if cleaned.get(column) and (len(cleaned[column]) > 500 or not URL_PATTERN.match(cleaned[column])):
      raise LibraryProblem(f"The {column.replace('_', ' ')} must start with https:// or http://.")
  if kind == "commentary":
    cleaned["license_url"] = cleaned["license_url"] or PUBLIC_DOMAIN_MARK
  else:
    if len(cleaned["credit"]) > 500:
      raise LibraryProblem("The credit line can be at most 500 characters.")
    # Keywords: words the searches also find it by (migration 032); empty for none (the column is never NULL).
    if len(cleaned["keywords"]) > 500:
      raise LibraryProblem("The keywords can be at most 500 characters.")
    # Empty: no translator named, and the usual "... is in the public domain" line.
    cleaned["translator"] = cleaned["translator"] or None
    cleaned["credit"] = cleaned["credit"] or None
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    connection.execute(
      f"UPDATE {definition['table']} SET {', '.join(f'{column} = %s' for column in columns)} WHERE id = %s",
      (*(cleaned[column] for column in columns), item_id),
    )
  return get_details(kind, item_id)


def delete(kind: str, item_id: str) -> dict:
  """Deletes the text (its notes or readings go with it). Visitors' notes on it stay; a devotional's email
  subscriptions are removed, since there is nothing left to send."""
  definition = _kind(kind)
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    count = connection.execute(
      f"SELECT count(*) FROM {definition['entries']} WHERE {definition['key']} = %s", (item_id,)
    ).fetchone()[0]
    subscriptions = 0
    if kind in ("devotional", "book"):
      subscriptions = connection.execute(
        "DELETE FROM devotional_subscriptions WHERE devotional_id = %s", (item_id,)
      ).rowcount
    connection.execute(f"DELETE FROM {definition['table']} WHERE id = %s", (item_id,))
  # Its audio book's file (audio_books.py).
  if kind in ("book", "commentary"):
    import audio_books

    audio_books.delete_files(kind, item_id)
  return {"id": item_id, "deleted_count": count, "deleted_subscriptions": subscriptions}


def make_whole(kind: str, item_id: str) -> dict:
  """Makes an Other book or a devotional by chapter one chapter named after it, its chapters joined in order
  (2026-12-05, the "Make it one chapter" button of the Edit page: PDFs imported without "Keep as one chapter"
  had chapter names made of misread headings). The text, the formatting and the original pages are kept: the
  pages run from the first chapter's first to the last one's last. Visitors' notes on its chapters, and a daily
  email's place in it, move to the one chapter. The AI search's pieces are made again (embed_later)."""
  import json
  from html import escape

  if kind not in ("devotional", "book"):
    raise LibraryProblem("Only an Other resource or a devotional by chapter can be made one chapter.")
  with connect() as connection:
    _existing_id(connection, kind, item_id)
    name, devotional_kind = connection.execute(
      "SELECT name, kind FROM devotionals WHERE id = %s", (item_id,)
    ).fetchone()
    if devotional_kind != "chapters":
      raise LibraryProblem(f"{name} has a reading for each day, so it cannot be one chapter.")
    rows = connection.execute(
      "SELECT heading, text, html, original_pages FROM devotional_entries WHERE devotional_id = %s "
      "ORDER BY section, unit, part",
      (item_id,),
    ).fetchall()
    if not rows:
      raise LibraryProblem(f"{name} has no text.")
    chapters = connection.execute(
      "SELECT count(*) FROM (SELECT DISTINCT section, unit FROM devotional_entries WHERE devotional_id = %s) AS units",
      (item_id,),
    ).fetchone()[0]
    texts = [text for _heading, text, _html, _pages in rows if text.strip()]
    text = "\n\n".join(texts)
    # Formatting is kept when any part has it; a plain part becomes paragraphs of its own.
    html = None
    if any(part_html for _heading, _text, part_html, _pages in rows):
      html = "".join(
        part_html or "".join(f"<p>{escape(paragraph)}</p>" for paragraph in part_text.split("\n\n") if paragraph.strip())
        for _heading, part_text, part_html, _pages in rows
      )
    # The original pages, when every part with pages came from the same PDF.
    pages = [found for *_rest, found in rows if found]
    documents = {found["document"] for found in pages}
    original_pages = None
    if len(documents) == 1:
      original_pages = json.dumps({
        "document": documents.pop(),
        "first": min(found["first"] for found in pages),
        "last": max(found["last"] for found in pages),
      })
    title = name[:200]
    connection.execute("DELETE FROM devotional_entries WHERE devotional_id = %s", (item_id,))
    connection.execute("DELETE FROM devotional_sections WHERE devotional_id = %s", (item_id,))
    connection.execute(
      "INSERT INTO devotional_sections (devotional_id, number, title) VALUES (%s, 1, %s)", (item_id, title)
    )
    connection.execute(
      "INSERT INTO devotional_entries (devotional_id, section, unit, part, unit_title, heading, text, html, original_pages) "
      "VALUES (%s, 1, 1, 1, %s, '', %s, %s, %s)",
      (item_id, title, text, html, original_pages),
    )
    moved_notes = connection.execute(
      "UPDATE notes SET section = 1, unit = 1 WHERE item_type = 'devotional' AND source_code = %s "
      "AND (section, unit) IS DISTINCT FROM (1, 1)",
      (item_id,),
    ).rowcount
    connection.execute(
      "UPDATE devotional_subscriptions SET next_section = 1, next_unit = 1 WHERE devotional_id = %s", (item_id,)
    )
  import embed_later

  embed_later.start(kind, item_id)
  return {"id": item_id, "name": name, "chapters_before": chapters, "moved_notes": moved_notes,
          "original_pages": original_pages is not None}


def refresh(kind: str, item_id: str) -> dict:
  """Starts reloading a known commentary or devotional from its source, in the background."""
  definition = _kind(kind)
  if item_id not in definition["known"]:
    raise LibraryProblem(f"{item_id} was uploaded, not loaded from a known source: upload its file again instead.")
  status = _read_status(kind, item_id)
  if status and status["state"] in ("starting", "running"):
    raise LibraryProblem(f"{item_id} is being refreshed already.")
  _write_status(kind, item_id, "starting", "Starting ...")
  script = Path(__file__).resolve().parent / "scripts" / "manage_library.py"
  log = open(_status_path(kind, item_id).with_suffix(".log"), "w")
  subprocess.Popen(
    [sys.executable, str(script), "run-refresh", f"--kind={kind}", f"--id={item_id}"],
    cwd=Path(__file__).resolve().parent, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
  )
  return {"id": item_id, "state": "starting"}


def run_refresh(kind: str, item_id: str):
  """The background part of refresh(): download, load, tidy up, and record how it went."""
  folder = DATA_DIRECTORY / "refresh" / f"{kind}-{item_id}-download"
  started = time.monotonic()
  try:
    shutil.rmtree(folder, ignore_errors=True)
    if kind == "commentary":
      _write_status(kind, item_id, "running", "Downloading (a few minutes) ...")
      commentaries.download(folder, [item_id], report=lambda message: None)
      _write_status(kind, item_id, "running", "Loading ...")
      entries, introductions = commentaries.read_commentary(folder, item_id, commentaries.book_numbers_by_code())
      count = commentaries.replace_commentary(item_id, entries, introductions)
      message = f"Loaded {count:,} notes"
    else:  # a devotional or a book
      _write_status(kind, item_id, "running", "Downloading ...")
      devotionals.download(folder, [item_id], report=lambda message: None)
      _write_status(kind, item_id, "running", "Loading ...")
      count = devotionals.replace_devotional(item_id, devotionals.read_devotional(folder, item_id))
      message = f"Loaded {count:,} readings"
    seconds = time.monotonic() - started
    took = f"{round(seconds)} seconds" if seconds < 90 else f"{round(seconds / 60, 1)} minutes"
    _write_status(kind, item_id, "done", f"{message} in {took}.")
    # The AI search's embeddings of the new text (embed_later.py), in the background.
    import embed_later

    embed_later.start(kind, item_id)
  except Exception as error:  # Anything that went wrong is shown on the page; the details go to the log.
    _write_status(kind, item_id, "failed", f"{type(error).__name__}: {error}"[:500])
    raise
  finally:
    shutil.rmtree(folder, ignore_errors=True)


def clear_refresh_status(kind: str, item_id: str):
  for path in (_status_path(kind, item_id), _status_path(kind, item_id).with_suffix(".log")):
    try:
      os.remove(path)
    except OSError:
      pass


def reorder(kind: str, ids) -> list[dict]:
  """Puts the loaded commentaries, devotionals or Other books in the order given (the admin page's drag and drop,
  2026-12-04): ids must name every loaded one of that kind once. They take the positions they already had between
  them, so the other collection sharing the devotionals' table keeps its places."""
  definition = _kind(kind)
  if not isinstance(ids, list) or not all(isinstance(item_id, str) for item_id in ids):
    raise LibraryProblem("The new order could not be read.")
  collection = definition.get("collection")
  where, parameters = ("WHERE collection = %s", (collection,)) if collection else ("", ())
  with connect() as connection:
    rows = connection.execute(f"SELECT id, position FROM {definition['table']} {where} ORDER BY position, id", parameters).fetchall()
    if len(ids) != len(set(ids)) or set(ids) != {row[0] for row in rows}:
      raise LibraryProblem("The list changed while you were ordering it. Please reload the page and try again.")
    positions = sorted(row[1] for row in rows)
    # Distinct positions are needed for an order (older rows may share one): number them afresh from the lowest.
    if len(set(positions)) != len(positions):
      positions = [positions[0] + index for index in range(len(positions))]
    for item_id, position in zip(ids, positions):
      connection.execute(f"UPDATE {definition['table']} SET position = %s WHERE id = %s", (position, item_id))
  return list_items(kind)
