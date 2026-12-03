"""Audio books of the Other books and the commentaries (added 2026-12-03 at the owner's request).

An MP3 or WAV, chosen on the Drupal Upload form of Other books or Commentaries (with the text) or later on the item's
Edit page, is kept in the audio books folder (data/audio-books, or AUDIO_BOOKS_FOLDER) as book-<id>.mp3,
commentary-<id>.wav and so on, never in a database; the row keeps its name, type, size and a version (migration 091).
The site shows "Play audio book" with a player beside the item's Read button; GET /audio-book/<kind>/<id> serves the
file of a published item (the player asks for parts of it, so it can seek). Deleting the item deletes its file.
"""

import os
import shutil
from pathlib import Path

from music import MusicProblem, check_file
from search import connect

# The item kinds with audio books, the table each is kept in, and what else its row must be.
KINDS = {
  "book": ("devotionals", "collection = 'books'"),
  "commentary": ("commentaries", "TRUE"),
}
EXTENSIONS = {"audio/mpeg": ".mp3", "audio/wav": ".wav"}


class AudioBookProblem(Exception):
  """An audio book cannot be saved; the text says why and is fit for the administrator."""


def folder() -> Path:
  return Path(os.environ.get("AUDIO_BOOKS_FOLDER", Path(__file__).resolve().parent / "data" / "audio-books"))


def _table(kind: str) -> tuple[str, str]:
  if kind not in KINDS:
    raise AudioBookProblem("Only Other books and commentaries can have an audio book.")
  return KINDS[kind]


def address(kind: str, item_id: str, version: int) -> str:
  """Where the site plays it from (the API's path; the page puts its API address in front)."""
  return f"/audio-book/{kind}/{item_id}?v={version}"


def check_audio(path: Path, original_name: str) -> str:
  """The media type of an uploaded audio book, after checking it is a real MP3 or WAV of a size the site takes."""
  if Path(original_name).suffix.lower() not in EXTENSIONS.values():
    raise AudioBookProblem("The audio book must be an MP3 (.mp3) or a WAV (.wav).")
  try:
    return check_file(path, original_name)
  except MusicProblem as problem:
    raise AudioBookProblem(str(problem)) from problem


def set_audio(kind: str, item_id: str, path: Path, original_name: str) -> dict:
  """Keeps an uploaded MP3 or WAV as the item's audio book, replacing any it had. Returns {name, size, address}."""
  table, condition = _table(kind)
  media_type = check_audio(path, original_name)
  with connect() as connection:
    if connection.execute(f"SELECT 1 FROM {table} WHERE id = %s AND {condition}", (item_id,)).fetchone() is None:
      raise AudioBookProblem("That item was not found. It may have been deleted.")
  file_name = f"{kind}-{item_id}{EXTENSIONS[media_type]}"
  try:
    folder().mkdir(parents=True, exist_ok=True)
    temporary = folder() / f".{file_name}.new"
    shutil.copyfile(path, temporary)
    os.chmod(temporary, 0o644)
    os.replace(temporary, folder() / file_name)
  except OSError as error:
    raise AudioBookProblem(f"The audio book could not be saved ({error.strerror}).") from error
  # The other kind of file it may have had before (an MP3 replaced by a WAV).
  for other in EXTENSIONS.values():
    if other != EXTENSIONS[media_type]:
      (folder() / f"{kind}-{item_id}{other}").unlink(missing_ok=True)
  size = path.stat().st_size
  with connect() as connection:
    version = connection.execute(
      f"UPDATE {table} SET audio_file_name = %s, audio_media_type = %s, audio_file_size = %s, audio_version = audio_version + 1 "
      "WHERE id = %s RETURNING audio_version",
      (file_name, media_type, size, item_id),
    ).fetchone()[0]
  return {"name": file_name, "size": size, "address": address(kind, item_id, version)}


def remove_audio(kind: str, item_id: str) -> None:
  """Takes away the item's audio book (its file too). Nothing happens if it has none."""
  table, _ = _table(kind)
  with connect() as connection:
    connection.execute(
      f"UPDATE {table} SET audio_file_name = NULL, audio_media_type = NULL, audio_file_size = NULL WHERE id = %s", (item_id,)
    )
  delete_files(kind, item_id)


def delete_files(kind: str, item_id: str) -> None:
  for extension in EXTENSIONS.values():
    (folder() / f"{kind}-{item_id}{extension}").unlink(missing_ok=True)


def audio_file(kind: str, item_id: str) -> tuple[Path, str] | None:
  """The file and type of a published item's audio book, or None."""
  if kind not in KINDS:
    return None
  table, condition = KINDS[kind]
  with connect() as connection:
    row = connection.execute(
      f"SELECT audio_file_name, audio_media_type FROM {table} WHERE id = %s AND is_published AND {condition} AND audio_file_name IS NOT NULL",
      (item_id,),
    ).fetchone()
  if row is None:
    return None
  path = folder() / row[0]
  return (path, row[1]) if path.is_file() else None


def details(kind: str, item_id: str) -> dict | None:
  """The item's audio book for the admin pages ({name, size, media_type}), or None."""
  table, _ = _table(kind)
  with connect() as connection:
    row = connection.execute(
      f"SELECT audio_file_name, audio_file_size, audio_media_type FROM {table} WHERE id = %s AND audio_file_name IS NOT NULL", (item_id,)
    ).fetchone()
  return {"name": row[0], "size": row[1], "media_type": row[2]} if row else None
