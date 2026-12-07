"""Manage the commentaries and devotionals. Used by the Drupal Commentaries and Devotionals pages.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the administrator, and the exit status is not 0.

    manage_library.py list --kind=commentary|devotional
    manage_library.py publish|unpublish|delete --kind=... --id=matthew-henry
    manage_library.py refresh --kind=... --id=matthew-henry     (starts reloading from the source, in the background)
    manage_library.py set-credit --kind=book --id=apostles-creed --credit="..."   (its own credit line; empty for the usual one)
    manage_library.py get --kind=... --id=...                   (its details, for the Edit page)
    manage_library.py update --kind=... --id=... < details.json (changes its details: name, author or short name,
        translator, source name and address, license address or credit line; the text is not touched)
    manage_library.py preview|import FILE --kind=commentary --id=... --name=... --short-name=... \\
        --source-name=... [--source-url=...] [--license-url=...]
    manage_library.py preview|import FILE --kind=devotional --id=... --name=... --author=... \\
        --devotional-kind=daily|chapters --source-name=... [--source-url=...] [--translator=...] [--whole]
    (--whole: a PDF or Word document is one chapter, not cut at its headings)

The file formats are described in library_upload.py. An upload that is new stays hidden until published.
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from library_admin import (  # noqa: E402
  LibraryProblem, delete, get_details, list_items, make_whole, refresh, reorder, run_refresh, set_credit, set_published,
  update_details,
)
from library_upload import UploadProblem, import_file, preview  # noqa: E402
import embed_later  # noqa: E402
import audio_books  # noqa: E402


def parse_arguments():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  for name in ("list", "get", "update", "publish", "unpublish", "delete", "refresh", "run-refresh", "whole"):
    command = commands.add_parser(name)
    command.add_argument("--kind", required=True, choices=["commentary", "devotional", "book"])
    if name != "list":
      command.add_argument("--id", required=True)
  # 2026-12-04: a new order from the admin page's drag and drop, as {"ids": [...]} on the standard input.
  commands.add_parser("reorder").add_argument("--kind", required=True, choices=["commentary", "devotional", "book"])
  # 2026-12-03: an audio book (MP3 or WAV) for an Other book or a commentary (audio_books.py).
  audio = commands.add_parser("set-audio")
  audio.add_argument("--kind", required=True, choices=["commentary", "book"])
  audio.add_argument("--id", required=True)
  audio.add_argument("--file", required=True)
  audio.add_argument("--name", required=True)
  remove = commands.add_parser("remove-audio")
  remove.add_argument("--kind", required=True, choices=["commentary", "book"])
  remove.add_argument("--id", required=True)
  credit = commands.add_parser("set-credit")
  credit.add_argument("--kind", required=True, choices=["devotional", "book"])
  credit.add_argument("--id", required=True)
  credit.add_argument("--credit", required=True)
  for name in ("preview", "import"):
    command = commands.add_parser(name)
    command.add_argument("file")
    command.add_argument("--kind", required=True, choices=["commentary", "devotional", "book"])
    command.add_argument("--id", required=True)
    command.add_argument("--name", required=True)
    command.add_argument("--short-name", default="")
    command.add_argument("--author", default="")
    command.add_argument("--devotional-kind", default="")
    command.add_argument("--source-name", default="")
    command.add_argument("--source-url", default="")
    command.add_argument("--license-url", default="")
    command.add_argument("--translator", default="")
    # A commentary from a PDF or Word document with no headings naming passages: the passage it is about.
    command.add_argument("--passage", default="")
    # Its own credit line (devotionals and books); left out, it keeps the one it has; empty, the usual line.
    command.add_argument("--credit", default=None)
    # Words the searches also find it by (devotionals and books); left out or empty, it keeps the ones it has.
    command.add_argument("--keywords", default=None)
    # A PDF or Word document kept whole as one chapter, its headings inside it (a book or a devotional by chapter).
    command.add_argument("--whole", action="store_true")
    # A PDF's pages kept as pictures and shown by the reader; its text is still read for search.
    command.add_argument("--original-pages", action="store_true")
    # The uploaded file's own name (the server keeps it under another), shown on the Edit page.
    command.add_argument("--file-name", default="")
    # An audio book to keep with it (import only; books and commentaries): the file and its original name.
    command.add_argument("--audio", default="")
    command.add_argument("--audio-name", default="")
  return parser.parse_args()


def details(arguments) -> dict:
  return {
    "id": arguments.id, "name": arguments.name, "short_name": arguments.short_name, "author": arguments.author,
    "kind": arguments.devotional_kind, "source_name": arguments.source_name, "source_url": arguments.source_url,
    "license_url": arguments.license_url, "translator": arguments.translator, "credit": arguments.credit,
    "keywords": arguments.keywords, "passage": arguments.passage, "whole": arguments.whole,
    "original_pages": arguments.original_pages, "file_name": arguments.file_name,
  }


def run(arguments) -> dict:
  command, kind = arguments.command, arguments.kind
  if command == "list":
    return {"ok": True, "items": list_items(kind)}
  if command == "reorder":
    try:
      ids = json.loads(sys.stdin.read() or "{}").get("ids")
    except (ValueError, AttributeError):
      raise LibraryProblem("The new order could not be read.")
    return {"ok": True, "items": reorder(kind, ids)}
  if command in ("publish", "unpublish"):
    return {"ok": True, **set_published(kind, arguments.id, command == "publish")}
  if command == "delete":
    return {"ok": True, **delete(kind, arguments.id)}
  # 2026-12-05: its chapters joined into one named after it (the Edit page's "Make it one chapter").
  if command == "whole":
    return {"ok": True, **make_whole(kind, arguments.id)}
  if command == "get":
    item = get_details(kind, arguments.id)
    if kind in ("book", "commentary"):
      item["audio"] = audio_books.details(kind, arguments.id)
    return {"ok": True, "item": item}
  if command == "set-audio":
    path = Path(arguments.file)
    if not path.is_file():
      raise UploadProblem("The uploaded audio book was not found.")
    return {"ok": True, "audio": audio_books.set_audio(kind, arguments.id, path, arguments.name)}
  if command == "remove-audio":
    audio_books.remove_audio(kind, arguments.id)
    return {"ok": True}
  if command == "update":
    # The details are in the label of each piece the AI search embeds, so it is embedded again (embed_later.py).
    # The details come as JSON on the standard input (the Drupal form sends them so).
    try:
      changes = json.loads(sys.stdin.read() or "{}")
    except ValueError:
      raise LibraryProblem("The details could not be read.")
    if not isinstance(changes, dict):
      raise LibraryProblem("The details could not be read.")
    item = update_details(kind, arguments.id, changes)
    embed_later.start(kind, arguments.id)
    return {"ok": True, "item": item}
  if command == "set-credit":
    return {"ok": True, **set_credit(kind, arguments.id, arguments.credit)}
  if command == "refresh":
    return {"ok": True, **refresh(kind, arguments.id)}
  path = Path(arguments.file)
  if not path.is_file():
    raise UploadProblem("The uploaded file was not found.")
  if command == "preview":
    return {"ok": True, **preview(kind, path, details(arguments))}
  # An audio book chosen with the text is checked first, so a wrong file stops the import before anything changes.
  if arguments.audio and kind not in ("book", "commentary"):
    raise UploadProblem("Only Other books and commentaries can have an audio book.")
  if arguments.audio:
    audio_books.check_audio(Path(arguments.audio), arguments.audio_name or Path(arguments.audio).name)
  imported = import_file(kind, path, details(arguments))
  if arguments.audio:
    imported["audio"] = audio_books.set_audio(kind, imported["id"], Path(arguments.audio), arguments.audio_name or Path(arguments.audio).name)
  # The AI search's embeddings of the new text, made in the background (embed_later.py).
  embed_later.start(kind, imported["id"])
  return {"ok": True, **imported}


def main():
  arguments = parse_arguments()
  if arguments.command == "run-refresh":
    # The background part of "refresh": it records its progress itself (library_admin.run_refresh).
    run_refresh(arguments.kind, arguments.id)
    return
  try:
    result = run(arguments)
  except (LibraryProblem, UploadProblem, audio_books.AudioBookProblem) as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
