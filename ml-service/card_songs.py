"""The songs a member may put with a verse card in a video (card_videos.py; added 2026-12-22 at the owner's request:
"Like the custom image let's add a custom song or let them pick from christian media").

- From Christian media: every published song with a file here (the owner's choice on 2026-12-22, over only songs an
  administrator ticks). A Spotify item has no file, so it is never one of them.
- The member's own: only a logged-in member uploads one, and only that member ever sees or uses it (it is looked for
  in the member's own folder and nowhere else, like their own pictures, card_pictures.py). The page sends the file in
  parts, as nginx takes 1 MB a request. ffmpeg then reads it and writes only its sound as a new AAC file, at most
  MAX_SECONDS long, so nothing else of the uploaded file is kept (no cover, no tags, no other format).
- The files are data/card-songs/<user id>/<random key>.m4a with a <random key>.json holding the title
  (CARD_SONGS_FOLDER overrides the folder), never in a database. The id of a member's own song is "own-<key>".
"""

import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import music

PREFIX = "own-"
MAX_SONGS = 10
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
UPLOAD_PART_BYTES = 1_000_000
MAX_SECONDS = 600
TITLE_LIMIT = 100
CONVERT_TIMEOUT_SECONDS = 30
UPLOAD_KEEP_SECONDS = 24 * 3600
# Neither a song nor a video is made when the server's disk has less than this left.
SPACE_TO_LEAVE_BYTES = 2 * 1024**3
_ID_PATTERN = re.compile(r"own-[0-9a-f]{32}")
_UPLOAD_PATTERN = re.compile(r"[0-9a-f]{32}")
# The ffmpeg reader of each kind of song file kept in the music folder.
READERS = {"audio/mpeg": "mp3", "audio/wav": "wav", "video/mp4": "mov"}
_converting = threading.Lock()


class CardSongProblem(Exception):
  """The song cannot be used; the text says why and is fit to show the member."""

  def __init__(self, message: str, status_code: int = 422):
    super().__init__(message)
    self.status_code = status_code


def folder() -> Path:
  return Path(os.environ.get("CARD_SONGS_FOLDER", Path(__file__).resolve().parent / "data" / "card-songs"))


def _member_folder(user_id: int) -> Path:
  return folder() / str(int(user_id))


def ffmpeg_program() -> str:
  """The server's own ffmpeg when it has one, else the one the imageio-ffmpeg package brings (requirements.txt)."""
  installed = shutil.which("ffmpeg")
  if installed:
    return installed
  import imageio_ffmpeg

  return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(arguments: list[str], timeout_seconds: int) -> None:
  """Runs ffmpeg at the lowest priority, so the site stays quick. Raises subprocess.SubprocessError on a failure."""
  subprocess.run(
    ["nice", "-n", "19", ffmpeg_program(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *arguments],
    check=True, capture_output=True, timeout=timeout_seconds,
  )


def song_input(path: Path, reader: str) -> list[str]:
  """The arguments that read a song: as that one kind of file and from this disk only, so a file made to look like a
  song cannot have ffmpeg open other files or addresses."""
  return ["-protocol_whitelist", "file", "-f", reader, "-i", str(path)]


def check_space(target: Path) -> None:
  target.mkdir(parents=True, exist_ok=True)
  if shutil.disk_usage(target).free < SPACE_TO_LEAVE_BYTES:
    raise CardSongProblem("The site has too little room left for this right now. Please tell us on the Contact page.", 503)


def list_songs(user_id: int) -> dict:
  """The songs this member may choose: {"own": [...], "site": [...]}, each {"id", "title", "author"}."""
  own = []
  for path in sorted(_member_folder(user_id).glob("*.m4a"), key=lambda file: file.stat().st_mtime, reverse=True):
    own.append({"id": PREFIX + path.stem, "title": _title(path), "author": ""})
  site = [
    {"id": song["id"], "title": song["title"], "author": song["author"]}
    for song in music.list_songs()
    if song["kind"] != music.SPOTIFY
  ]
  return {"own": own, "site": site}


def _title(path: Path) -> str:
  try:
    return str(json.loads(path.with_suffix(".json").read_text())["title"])
  except (OSError, ValueError, KeyError):
    return "My song"


def find(user_id: int, song_id: str) -> dict:
  """A song this member may use: {"path", "reader", "title", "author", "is_own"}. Raises CardSongProblem otherwise."""
  if _ID_PATTERN.fullmatch(song_id):
    path = _member_folder(user_id) / f"{song_id.removeprefix(PREFIX)}.m4a"
    if path.is_file():
      return {"path": path, "reader": "mov", "title": _title(path), "author": "", "is_own": True}
  else:
    song = music.get_song(song_id)
    file = music.song_file(song_id) if song else None
    if file:
      return {"path": file[0], "reader": READERS[file[1]], "title": song["title"], "author": song["author"], "is_own": False}
  raise CardSongProblem("That song is not available for card videos. Please choose another.", 404)


# --- a member's own songs -------------------------------------------------------------------------------


def _pending_path(user_id: int, upload: str) -> Path:
  if not _UPLOAD_PATTERN.fullmatch(upload):
    raise CardSongProblem("That file upload was not found. Please choose the file again.", 404)
  return folder() / "pending" / f"{int(user_id)}-{upload}"


def upload_part(user_id: int, upload: str, part: int, data: bytes) -> dict:
  """Takes one part of a song being uploaded (part 0 starts it and makes its key). Answers {"upload", "size"}."""
  if len(data) > UPLOAD_PART_BYTES:
    raise CardSongProblem("That part of the file is too large.", 413)
  if part == 0:
    _check_count(user_id)
    check_space(folder() / "pending")
    _remove_old_uploads(user_id)
    upload = secrets.token_hex(16)
    path = _pending_path(user_id, upload)
    path.write_bytes(data)
  else:
    path = _pending_path(user_id, upload)
    if not path.is_file():
      raise CardSongProblem("That file upload was not found. Please choose the file again.", 404)
    if path.stat().st_size + len(data) > MAX_UPLOAD_BYTES:
      path.unlink(missing_ok=True)
      raise CardSongProblem(f"The song can be at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", 413)
    with path.open("ab") as file:
      file.write(data)
  return {"upload": upload, "size": path.stat().st_size}


def _remove_old_uploads(user_id: int) -> None:
  """Forgets uploads never finished: this member's earlier ones, and anyone's after a day."""
  for path in (folder() / "pending").iterdir():
    if path.name.startswith(f"{int(user_id)}-") or time.time() - path.stat().st_mtime > UPLOAD_KEEP_SECONDS:
      path.unlink(missing_ok=True)


def _check_count(user_id: int) -> None:
  if len(list(_member_folder(user_id).glob("*.m4a"))) >= MAX_SONGS:
    raise CardSongProblem(f"You already have {MAX_SONGS} songs here. Remove one first.", 409)


def _reader_of(path: Path) -> str:
  """Which kind of song an uploaded file is, by its first bytes (its name is not trusted)."""
  with path.open("rb") as file:
    start = file.read(12)
  if start[:3] == b"ID3" or (len(start) >= 2 and start[0] == 0xFF and start[1] & 0xE0 == 0xE0):
    return "mp3"
  if start[:4] == b"RIFF" and start[8:12] == b"WAVE":
    return "wav"
  if start[4:8] == b"ftyp":
    return "mov"
  raise CardSongProblem("The song must be an MP3, M4A, WAV or MP4 file.")


def save(user_id: int, upload: str, file_name: str) -> dict:
  """Keeps an uploaded song as the member's own; its title is the file's name. Answers it as list_songs does."""
  pending = _pending_path(user_id, upload)
  if not pending.is_file():
    raise CardSongProblem("That file upload was not found. Please choose the file again.", 404)
  try:
    _check_count(user_id)
    reader = _reader_of(pending)
    title = " ".join(re.sub(r"[\x00-\x1f\x7f_]", " ", Path(file_name).stem).split())[:TITLE_LIMIT] or "My song"
    key = secrets.token_hex(16)
    target = _member_folder(user_id)
    check_space(target)
    unfinished = target / f"{key}.tmp"
    if not _converting.acquire(timeout=5):
      raise CardSongProblem("The site is busy with another song. Please try again in a moment.", 503)
    try:
      run_ffmpeg(
        [*song_input(pending, reader), "-map", "0:a:0", "-map_metadata", "-1", "-t", str(MAX_SECONDS), "-ac", "2",
         "-ar", "44100", "-c:a", "aac", "-b:a", "160k", "-f", "ipod", str(unfinished)],
        CONVERT_TIMEOUT_SECONDS,
      )
      (target / f"{key}.json").write_text(json.dumps({"title": title}))
      unfinished.rename(target / f"{key}.m4a")
    except subprocess.TimeoutExpired:
      raise CardSongProblem("That song took too long to read. Please try a shorter one, or an MP3.")
    except subprocess.CalledProcessError:
      raise CardSongProblem("No sound could be read from that file. Please try another one, such as an MP3.")
    finally:
      _converting.release()
      unfinished.unlink(missing_ok=True)
  finally:
    pending.unlink(missing_ok=True)
  return {"id": PREFIX + key, "title": title, "author": ""}


def remove(user_id: int, song_id: str) -> None:
  """Deletes one of the member's own songs; videos already made with it stay as they are."""
  song = find(user_id, song_id) if _ID_PATTERN.fullmatch(song_id) else None
  if song is None:
    raise CardSongProblem("That song is not one of yours.", 404)
  song["path"].unlink(missing_ok=True)
  song["path"].with_suffix(".json").unlink(missing_ok=True)


def remove_all(user_id: int) -> None:
  """Deletes every song of an account that is being deleted."""
  shutil.rmtree(_member_folder(user_id), ignore_errors=True)
