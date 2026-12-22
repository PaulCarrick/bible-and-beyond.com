"""Backing up the whole site into zip files, and restoring it from them (the Drupal "Backup and restore" page).

The backups are kept on the administrator's own computer, not on the server: the page builds the zips here,
the browser saves them into a folder the administrator picks and has each one deleted here once it is saved
(one that could not be saved, a network error say, stays here to be saved again, until the next backup is
started); to restore, the browser uploads one or more zips of one backup from that folder (in parts), and the
restore runs here. So a new server or container can carry on from a backup of the old one.

A backup is a few zips with the same name stem, bible-and-beyond-YYYY-MM-DD-HHMMSS-<part>.zip (since
2026-11-21; before, one zip held everything, and such a zip can still be restored). The page's two checkboxes
choose Database (the first two) and Files (the third and the music zips):

  bible-database   database/bible-database.dump     the whole Bible database (pg_dump's custom format): the
                                                    Bibles, commentaries, devotionals and books, the songs'
                                                    details, accounts, notes, daily emails, FAQ notes and
                                                    answers, the site settings
                   database/settings/...            the service keys (Gemini, API.Bible, reCAPTCHA) and the
                                                    API.Bible request count
  drupal-database  database/drupal-database.sql.gz  Drupal's database (drush sql:dump; the cache and log tables
                                                    as structure only): the administrators, their roles and
                                                    Drupal's configuration, the email server included
  files            files/drupal/...                 Drupal's public files (sites/default/files), without the
                                             generated css, js and php
            files/icons/...                  the header emblem and browser-tab icon uploaded on the Site
                                             settings screen (site_icons.py), if any
            files/kindle-covers/...          the pictures of the Kindle books (kindle_books.py), if any
            files/head-shots/...             members' head shots (head_shots.py), if any
            files/saved-cards/...            members' saved verse cards (saved_cards.py), if any
            files/card-pictures/...          members' own pictures for verse cards (card_pictures.py), if any
            files/card-videos/...            members' card videos (card_videos.py), if any
            files/card-songs/...             members' own songs for card videos (card_songs.py), if any
            files/voicemail/...              voicemail messages (voicemail.py), if any
            files/audio-books/...            audio books of the Other books and commentaries (audio_books.py), if any
            files/library-images/...         the pictures of PDF and Word uploads (document_import.py)
            files/editor-images/...          the pictures put in notices and emails (editor_images.py), if any
            files/library-pages/...          the pages of PDFs kept with "Preserve original pages"
            files/maps/...                   the maps as uploaded and the copies the site shows (maps.py)
            files/verse-images/...           the verse a day pictures and their thumbnails (verse_images.py)
            files/api-forms/...              the external API's form templates (api_forms.py), if any
  music-1, -2 ...  files/music/...                  the song files and words files of the music folder, in zips
                                                    of about MUSIC_ZIP_BYTES (4 GB) each (since 2026-12-21;
                                                    before, they were in the files zip, which can still be
                                                    restored)

The music zips are made one at a time, each only once the zips before it have been saved by the browser and
deleted here (continue_backup), so the server never holds more than one of them: cr.orcas.church's backup
failed on 2026-12-21 with "No space left on device", as its 25 GB of lesson videos went into one zip with only
25 GB free. Which music files go in which zip is decided when the backup starts and kept in
data/backup/plan.json with how far it has got, so a backup that stopped part way (the page closed, the
network gone) is carried on from the next music zip when the page is opened again; the last one also takes any
music file added since the backup started.

and in each zip a manifest.json (the backup's name stem, the part, the names of all the zips of the backup,
when it was taken, the note, a few counts). Restoring takes any of the zips of one backup and restores what
they hold; zips of different backups are refused. The zips hold personal data (accounts, password hashes) and
the service keys: keep them private.

The work takes minutes, longer than a web page may wait, so it runs in the background like a library
refresh: start_backup() and start_restore() start scripts/manage_backup.py as a separate process and return;
status() reads its progress from data/backup/status.json. Only one runs at a time. The files in progress live
in data/backup/ (outgoing/ the zips waiting to be saved, incoming/ the uploaded zips, work-* while working).

Restoring the database replaces, in this order:
  1. the Bible database, in one transaction (everything of ours in the public schema is dropped and the
     backup loaded), so if anything fails nothing has changed; then the migrations are applied, so a backup
     from an older version is brought up to date. The extensions (pgvector) are neither dropped nor created:
     this database already has them, and only a superuser may create pgvector;
  2. the service settings, keeping this site's own music folder (a backup may come from another server);
  3. Drupal's database (drush sql:drop, then the backup through drush sql:cli), then drush updatedb and
     cache:rebuild. This logs everyone out of the admin; log in again with an account from the backup.
Restoring the files copies them over the ones here (files that are not in the backup stay).
"""

import gzip
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from psycopg.conninfo import conninfo_to_dict, make_conninfo

import document_import
import editor_images
import maps
import verse_images
import card_pictures
import card_songs
import card_videos
import head_shots
import saved_cards
import voicemail
import api_forms
import audio_books
import kindle_books
import site_icons
from search import connect
from service_settings import get_setting, settings_path

FORMAT = 4
# Format 2: the one zip of everything made before 2026-11-21, still restorable. Format 3: the files zip held the
# music too (before 2026-12-21).
FORMATS = {2, 3, 4}
ML_DIRECTORY = Path(__file__).resolve().parent
DRUPAL_DIRECTORY = ML_DIRECTORY.parent / "drupal"
DATA_DIRECTORY = ML_DIRECTORY / "data"
WORK_DIRECTORY = DATA_DIRECTORY / "backup"
# The parts of a backup, each its own zip, in the order they are made and saved: the files last, as they are
# usually the largest and the likeliest to fail on the way (the owner's request, 2026-11-21). A restore goes
# in its own order (_restore_parts): Drupal's database last, because restoring it logs the administrator out.
PART_NAMES = ("bible-database", "drupal-database", "files")
PART_WORDS = {"bible-database": "the Bible database", "drupal-database": "Drupal's database", "files": "the files"}
MUSIC_PART = re.compile(r"^music-([1-9]\d{0,2})$")
NAME_PATTERN = re.compile(r"^(bible-and-beyond-\d{4}-\d{2}-\d{2}-\d{6})(?:-(bible-database|drupal-database|files|music-[1-9]\d{0,2}))?\.zip$")
# The most zips one restore takes: those of a backup, the music zips included (site_backup's BackupController::MOST_FILES).
MOST_UPLOADS = 50
# About how big a music zip gets (a file larger than this has a zip of its own); BACKUP_MUSIC_ZIP_BYTES changes it.
MUSIC_ZIP_BYTES = 4 * 1024 ** 3
BIBLE_DUMP = "database/bible-database.dump"
DRUPAL_DUMP = "database/drupal-database.sql.gz"
SETTINGS = "database/settings/"
MUSIC = "files/music/"
DRUPAL_FILES = "files/drupal/"
ICONS = "files/icons/"
KINDLE_COVERS = "files/kindle-covers/"
HEAD_SHOTS = "files/head-shots/"
SAVED_CARDS = "files/saved-cards/"
CARD_PICTURES = "files/card-pictures/"
CARD_SONGS = "files/card-songs/"
CARD_VIDEOS = "files/card-videos/"
VOICEMAIL = "files/voicemail/"
AUDIO_BOOKS = "files/audio-books/"
LIBRARY_IMAGES = "files/library-images/"
EDITOR_IMAGES = "files/editor-images/"
LIBRARY_PAGES = "files/library-pages/"
MAPS = "files/maps/"
VERSE_IMAGES = "files/verse-images/"
API_FORMS = "files/api-forms/"
# Small files of ml-service/data that are part of the site (the service settings file itself can live
# elsewhere, see settings_path()).
DATA_FILES = ["api_bible_usage.json"]
# Drupal's generated files, rebuilt by Drupal on demand.
DRUPAL_GENERATED = {"css", "js", "php"}
# Drupal tables saved as structure only (caches and the log).
DRUPAL_STRUCTURE_ONLY = "cache,cache_*,watchdog"
# Kinds of file that are compressed already: stored in the zip as they are.
STORED_SUFFIXES = {".dump", ".gz", ".zip", ".mp3", ".wav", ".mp4", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
# A job that has said nothing for this long is taken to have died (the server restarted, say).
STALE_SECONDS = 6 * 60 * 60
COUNTED_TABLES = {
  "Bibles": "translations",
  "Commentaries": "commentaries",
  "Devotionals and books": "devotionals",
  "Site users": "users",
  "Notes": "notes",
  "Daily emails": "devotional_subscriptions",
  "Songs": "music_tracks",
  "Maps": "maps",
  "Verse a day pictures": "verse_images",
  "FAQ notes": "faq_notes",
}


class BackupProblem(Exception):
  """The backup or restore cannot be done; the text says why and is fit to show the administrator."""


def outgoing_directory() -> Path:
  return WORK_DIRECTORY / "outgoing"


def incoming_directory() -> Path:
  """Where the page's uploads of the zips to restore are put together (by Drupal, a part at a time), as
  upload-0.zip, upload-1.zip ..."""
  return WORK_DIRECTORY / "incoming"


def incoming_paths() -> list[Path]:
  folder = incoming_directory()
  if not folder.is_dir():
    return []
  found = [path for path in folder.glob("upload-*.zip") if re.fullmatch(r"upload-\d{1,2}\.zip", path.name)]
  return sorted(found, key=lambda path: int(path.stem.split("-")[1]))


def _part_order(part: str) -> tuple:
  """Where a part comes in a backup: the three of PART_NAMES, then the music zips by number."""
  if part in PART_NAMES:
    return (PART_NAMES.index(part), 0)
  found = MUSIC_PART.match(part)
  return (len(PART_NAMES), int(found.group(1))) if found else (-1, 0)


def _part_words(part: str) -> str:
  found = MUSIC_PART.match(part)
  return f"music zip {found.group(1)}" if found else PART_WORDS[part]


def _parts(database: bool, files: bool) -> dict:
  if not database and not files:
    raise BackupProblem("Choose Database, Files or both.")
  return {"database": database, "files": files}


# ---------------------------------------------------------------------------------------------- the status

def _status_path() -> Path:
  return WORK_DIRECTORY / "status.json"


def status():
  """The last or current backup or restore started from the page, or None."""
  try:
    current = json.loads(_status_path().read_text())
  except (OSError, ValueError):
    return None
  if current.get("state") in ("starting", "running"):
    updated = datetime.fromisoformat(current["updated_at"])
    if (datetime.now(timezone.utc) - updated).total_seconds() > STALE_SECONDS:
      current = {**current, "state": "failed", "message": "It stopped without finishing (the server may have restarted)."}
  return current


def _write_status(action: str, state: str, message: str, **extra):
  WORK_DIRECTORY.mkdir(parents=True, exist_ok=True)
  previous = status() or {}
  now = datetime.now(timezone.utc).isoformat()
  current = {
    "action": action,
    "state": state,
    "message": message,
    "started_at": now if state == "starting" else previous.get("started_at", now),
    "updated_at": now,
    **extra,
  }
  temporary = _status_path().with_name("status.json.new")
  temporary.write_text(json.dumps(current))
  temporary.replace(_status_path())


def _refuse_while_running():
  current = status()
  if current and current["state"] in ("starting", "running"):
    raise BackupProblem(f"A {current['action']} is running already; wait for it to finish.")


def waiting_files() -> list[dict]:
  """The zips waiting on the server to be saved by the browser, in the order they are made."""
  folder = outgoing_directory()
  found = []
  if folder.is_dir():
    for path in folder.glob("*.zip"):
      matched = NAME_PATTERN.match(path.name)
      if matched:
        part = matched.group(2) or "everything"
        found.append((matched.group(1), _part_order(part), {"name": path.name, "size": path.stat().st_size, "part": part}))
  return [entry for _, _, entry in sorted(found, key=lambda item: (item[0], item[1]))]


def describe() -> dict:
  """The last job, the zips waiting to be saved by the browser (a list, empty when none), and the music zips
  still to be made (plan: backup, made, total; None when there are none)."""
  return {"status": status(), "waiting": waiting_files(), "plan": plan_left()}


# ------------------------------------------------------------------------------------- the music zips to come

def _plan_path() -> Path:
  return WORK_DIRECTORY / "plan.json"


def _read_plan():
  try:
    plan = json.loads(_plan_path().read_text())
  except (OSError, ValueError):
    return None
  return plan if isinstance(plan, dict) and isinstance(plan.get("music"), list) else None


def _write_plan(plan: dict):
  WORK_DIRECTORY.mkdir(parents=True, exist_ok=True)
  temporary = _plan_path().with_name("plan.json.new")
  temporary.write_text(json.dumps(plan))
  temporary.replace(_plan_path())


def forget_plan():
  _plan_path().unlink(missing_ok=True)


def plan_left():
  """The music zips of the backup still to be made, or None."""
  plan = _read_plan()
  if not plan or plan["made"] >= len(plan["music"]):
    return None
  return {"backup": plan["backup"], "made": plan["made"], "total": len(plan["music"])}


def _music_zip_bytes() -> int:
  configured = os.environ.get("BACKUP_MUSIC_ZIP_BYTES", "").strip()
  return int(configured) if configured.isdigit() and int(configured) > 0 else MUSIC_ZIP_BYTES


def _music_files() -> list[tuple[str, int]]:
  """The files of the music folder (their names in it, and sizes), as _add_folder would add them."""
  folder = _music_directory()
  found = []
  if folder.is_dir():
    for top in sorted(folder.iterdir()):
      if top.name.startswith("."):
        continue
      for path in sorted([top, *top.rglob("*")] if top.is_dir() else [top]):
        if path.is_file() and not path.is_symlink():
          found.append((path.relative_to(folder).as_posix(), path.stat().st_size))
  return found


def _music_groups() -> list[list[str]]:
  """The music files split into groups of about _music_zip_bytes() each, in order."""
  limit = _music_zip_bytes()
  groups, current, total = [], [], 0
  for name, size in _music_files():
    if current and total + size > limit:
      groups.append(current)
      current, total = [], 0
    current.append(name)
    total += size
  if current:
    groups.append(current)
  return groups


def clear_status():
  for path in (_status_path(), WORK_DIRECTORY / "job.log"):
    try:
      os.remove(path)
    except OSError:
      pass


def discard_backup(name: str = "") -> dict:
  """Deletes one zip waiting to be saved (once the browser has saved it), or, with no name, all of them and
  the music zips still to be made (to give up on the backup, and before a new one). Returns the zips still
  waiting and the plan."""
  if name:
    if not NAME_PATTERN.match(name):
      raise BackupProblem("That is not the name of a backup zip.")
    (outgoing_directory() / name).unlink(missing_ok=True)
  else:
    shutil.rmtree(outgoing_directory(), ignore_errors=True)
    forget_plan()
  return {"discarded": True, "waiting": waiting_files(), "plan": plan_left()}


def discard_upload():
  shutil.rmtree(incoming_directory(), ignore_errors=True)
  return {"discarded": True}


# ---------------------------------------------------------------------------------- starting in background

def _start(arguments: list[str], action: str):
  _refuse_while_running()
  _write_status(action, "starting", "Starting ...")
  log = open(WORK_DIRECTORY / "job.log", "w")
  subprocess.Popen(
    [sys.executable, str(ML_DIRECTORY / "scripts" / "manage_backup.py"), *arguments],
    cwd=ML_DIRECTORY, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
  )


def _part_arguments(parts: dict) -> list[str]:
  return [*(["--database"] if parts["database"] else []), *(["--files"] if parts["files"] else [])]


def start_backup(database: bool, files: bool, note: str = "") -> dict:
  parts = _parts(database, files)
  _refuse_while_running()
  # A new backup replaces any zips of an older one still waiting to be saved.
  discard_backup()
  _start(["run-backup", *_part_arguments(parts), f"--note={note[:200]}"], "backup")
  return {"state": "starting"}


def continue_backup() -> dict:
  """Starts making the next music zip of the backup, once every zip before it has been saved and deleted."""
  _refuse_while_running()
  if not plan_left():
    raise BackupProblem("There is no backup to carry on with; start a new one.")
  if waiting_files():
    raise BackupProblem("Save the zips waiting on the server first (or delete them), then carry on.")
  _start(["run-music"], "backup")
  return {"state": "starting"}


def start_restore() -> dict:
  _refuse_while_running()
  if not incoming_paths():
    raise BackupProblem("No backup has been uploaded to restore.")
  _start(["run-restore"], "restore")
  return {"state": "starting"}


def run_backup_job(database: bool, files: bool, note: str):
  started = time.monotonic()
  try:
    paths = take_backup(_parts(database, files), note, report=lambda message: _write_status("backup", "running", message))
    words = "The backup is ready" if len(paths) == 1 else f"The backup is ready, in {len(paths)} zips"
    left = plan_left()
    if left:
      words += f", and {left['total']} music zips are made after these are saved"
    _write_status("backup", "done", f"{words} ({_took(started)}).", files=[{"name": path.name, "size": path.stat().st_size} for path in paths])
  except Exception as error:  # Anything that went wrong is shown on the page; the details go to the log.
    discard_backup()
    _write_status("backup", "failed", _describe_error(error))
    raise


def run_music_job():
  started = time.monotonic()
  try:
    path = take_music_zip(report=lambda message: _write_status("backup", "running", message))
    left = plan_left()
    words = f"Music zip {left['made'] if left else ''} is ready" if left else "The last music zip is ready"
    _write_status("backup", "done", f"{words} ({_took(started)}).", files=[{"name": path.name, "size": path.stat().st_size}])
  except Exception as error:  # The plan is kept, so the page can carry on from this zip.
    _write_status("backup", "failed", _describe_error(error))
    raise


def run_restore_job():
  started = time.monotonic()
  try:
    restored = restore_backup(incoming_paths(), report=lambda message: _write_status("restore", "running", message))
    discard_upload()
    _write_status("restore", "done", f"Restored {restored} in {_took(started)}.")
  except Exception as error:
    discard_upload()
    _write_status("restore", "failed", _describe_error(error))
    raise


def _describe_error(error: Exception) -> str:
  text = str(error) if isinstance(error, BackupProblem) else f"{type(error).__name__}: {error}"
  return text[:500]


def _took(started: float) -> str:
  seconds = time.monotonic() - started
  return f"{round(seconds)} seconds" if seconds < 90 else f"{round(seconds / 60, 1)} minutes"


# ------------------------------------------------------------------------------------------------ the tools

def _postgres_tool(name: str) -> str:
  directory = os.environ.get("POSTGRES_BIN_DIRECTORY", "").strip()
  return str(Path(directory) / name) if directory else name


def _postgres_connection() -> tuple[str, dict]:
  """The connection string without its password, and an environment that carries the password, so it never
  shows in the server's process list."""
  parts = conninfo_to_dict(os.environ["DATABASE_URL"])
  password = parts.pop("password", None)
  environment = dict(os.environ)
  if password:
    environment["PGPASSWORD"] = password
  return make_conninfo(**parts), environment


def _drush() -> list[str]:
  return shlex.split(os.environ.get("DRUSH_COMMAND", "")) or [str(DRUPAL_DIRECTORY / "vendor" / "bin" / "drush")]


def _run(command: list[str], what: str, **options):
  try:
    completed = subprocess.run(command, capture_output=True, **options)
  except OSError as error:
    raise BackupProblem(f"{what}: {Path(command[0]).name} could not be run ({error.strerror}).") from error
  if completed.returncode != 0:
    detail = [line for line in completed.stderr.decode("utf-8", "replace").strip().splitlines() if line.strip()]
    raise BackupProblem(f"{what} failed: {detail[-1] if detail else 'exit status ' + str(completed.returncode)}")
  return completed


def _drupal_files_directory() -> Path:
  configured = os.environ.get("DRUPAL_FILES_DIRECTORY", "").strip()
  return Path(configured) if configured else DRUPAL_DIRECTORY / "web" / "sites" / "default" / "files"


def _music_directory() -> Path:
  return Path(get_setting("music_folder"))


def _scratch() -> tempfile.TemporaryDirectory:
  WORK_DIRECTORY.mkdir(parents=True, exist_ok=True)
  return tempfile.TemporaryDirectory(dir=WORK_DIRECTORY, prefix="work-")


def _add(archive: zipfile.ZipFile, source: Path, name: str):
  method = zipfile.ZIP_STORED if source.suffix.lower() in STORED_SUFFIXES else zipfile.ZIP_DEFLATED
  archive.write(source, name, compress_type=method)


def _add_folder(archive: zipfile.ZipFile, folder: Path, prefix: str, skip=frozenset()) -> int:
  count = 0
  if not folder.is_dir():
    return count
  for top in sorted(folder.iterdir()):
    if top.name in skip or top.name.startswith("."):
      continue
    for path in sorted([top, *top.rglob("*")] if top.is_dir() else [top]):
      if path.is_file() and not path.is_symlink():
        _add(archive, path, prefix + path.relative_to(folder).as_posix())
        count += 1
  return count


# ------------------------------------------------------------------------------------------------- backing up

def take_backup(parts: dict, note: str = "", report=lambda message: None) -> list[Path]:
  """Builds the zips of a backup in the outgoing folder (the Bible database and Drupal's database for the
  Database part, the files for Files) and returns their paths, in PART_NAMES order."""
  folder = outgoing_directory()
  folder.mkdir(parents=True, exist_ok=True, mode=0o700)
  now = datetime.now(timezone.utc)
  stem = "bible-and-beyond-" + now.strftime("%Y-%m-%d-%H%M%S")
  wanted = [part for part in PART_NAMES if parts["files" if part == "files" else "database"]]
  names = {part: f"{stem}-{part}.zip" for part in wanted}
  music = _music_groups() if parts["files"] else []
  music_names = [f"{stem}-music-{number}.zip" for number in range(1, len(music) + 1)]
  builders = {"bible-database": _build_bible_part, "drupal-database": _build_drupal_part, "files": _build_files_part}
  # Each is written under a hidden name, and they are all renamed at the end, so a backup that failed half-way
  # is never offered.
  partials = {part: folder / f".{names[part]}.partial" for part in wanted}
  try:
    with _scratch() as scratch:
      for part in wanted:
        manifest = {
          "format": FORMAT,
          "backup": stem,
          "part": part,
          "name": names[part],
          "set": [names[other] for other in wanted] + music_names,
          "created_at": now.isoformat(timespec="seconds"),
          "note": note,
          "counts": {},
        }
        with zipfile.ZipFile(partials[part], "w", allowZip64=True) as archive:
          os.chmod(partials[part], 0o600)
          builders[part](archive, Path(scratch), manifest["counts"], report)
          archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    for part in wanted:
      partials[part].rename(folder / names[part])
    forget_plan()
    if music:
      _write_plan({"backup": stem, "created_at": now.isoformat(timespec="seconds"), "note": note, "made": 0,
                   "set": [names[other] for other in wanted] + music_names, "music": music})
  except BaseException:
    for part in wanted:
      partials[part].unlink(missing_ok=True)
      (folder / names[part]).unlink(missing_ok=True)
    raise
  return [folder / names[part] for part in wanted]


def take_music_zip(report=lambda message: None) -> Path:
  """Makes the next music zip of the backup in the outgoing folder and returns its path. The files are those
  chosen when the backup started (one deleted since is left out); the last zip also takes any added since."""
  plan = _read_plan()
  if not plan or plan["made"] >= len(plan["music"]):
    raise BackupProblem("There is no backup to carry on with; start a new one.")
  number = plan["made"] + 1
  total = len(plan["music"])
  folder = outgoing_directory()
  folder.mkdir(parents=True, exist_ok=True, mode=0o700)
  name = f"{plan['backup']}-music-{number}.zip"
  partial = folder / f".{name}.partial"
  music = _music_directory()
  wanted = list(plan["music"][number - 1])
  if number == total:
    planned = {file for group in plan["music"] for file in group}
    wanted += [file for file, _ in _music_files() if file not in planned]
  manifest = {
    "format": FORMAT, "backup": plan["backup"], "part": f"music-{number}", "name": name, "set": plan["set"],
    "created_at": plan["created_at"], "note": plan.get("note", ""), "counts": {},
  }
  report(f"Making music zip {number} of {total} ...")
  try:
    with zipfile.ZipFile(partial, "w", allowZip64=True) as archive:
      os.chmod(partial, 0o600)
      count = 0
      for file in wanted:
        source = music / file
        if ".." in PurePosixPath(file).parts or not source.is_file() or source.is_symlink():
          continue
        _add(archive, source, MUSIC + file)
        count += 1
      manifest["counts"] = {"Music files": count}
      archive.writestr("manifest.json", json.dumps(manifest, indent=2))
    partial.rename(folder / name)
  except BaseException:
    partial.unlink(missing_ok=True)
    raise
  plan["made"] = number
  if number == total:
    forget_plan()
  else:
    _write_plan(plan)
  return folder / name


def _build_bible_part(archive: zipfile.ZipFile, scratch: Path, counts: dict, report):
  report("Saving the Bible database ...")
  connection, environment = _postgres_connection()
  _run(
    [_postgres_tool("pg_dump"), "--format=custom", "--compress=6", "--no-owner", "--no-privileges",
     f"--file={scratch / 'bible.dump'}", f"--dbname={connection}"],
    "Saving the Bible database", env=environment,
  )
  _add(archive, scratch / "bible.dump", BIBLE_DUMP)
  for path in [settings_path(), *(DATA_DIRECTORY / file_name for file_name in DATA_FILES)]:
    if path.is_file():
      _add(archive, path, SETTINGS + path.name)
  counts.update(_counts())


def _build_drupal_part(archive: zipfile.ZipFile, scratch: Path, counts: dict, report):
  report("Saving Drupal's database ...")
  _dump_drupal(scratch / "drupal.sql.gz")
  _add(archive, scratch / "drupal.sql.gz", DRUPAL_DUMP)


def _build_files_part(archive: zipfile.ZipFile, scratch: Path, counts: dict, report):
  # The music goes in zips of its own (take_music_zip).
  report("Adding Drupal's files ...")
  counts["Drupal files"] = _add_folder(archive, _drupal_files_directory(), DRUPAL_FILES, DRUPAL_GENERATED)
  counts["Site icons"] = _add_folder(archive, site_icons.icons_folder(), ICONS)
  counts["Kindle book pictures"] = _add_folder(archive, kindle_books.covers_folder(), KINDLE_COVERS)
  counts["Head shots"] = _add_folder(archive, head_shots.folder(), HEAD_SHOTS)
  counts["Saved cards"] = _add_folder(archive, saved_cards.folder(), SAVED_CARDS)
  counts["Card pictures"] = _add_folder(archive, card_pictures.folder(), CARD_PICTURES)
  counts["Card songs"] = _add_folder(archive, card_songs.folder(), CARD_SONGS)
  counts["Card videos"] = _add_folder(archive, card_videos.folder(), CARD_VIDEOS)
  counts["Voicemail messages"] = _add_folder(archive, voicemail.folder(), VOICEMAIL)
  counts["Audio books"] = _add_folder(archive, audio_books.folder(), AUDIO_BOOKS)
  counts["Pictures of uploaded documents"] = _add_folder(archive, document_import.images_folder(), LIBRARY_IMAGES)
  counts["Pictures in notices and emails"] = _add_folder(archive, editor_images.folder(), EDITOR_IMAGES)
  counts["Original pages of PDFs"] = _add_folder(archive, document_import.pages_folder(), LIBRARY_PAGES)
  counts["Map files"] = _add_folder(archive, maps.maps_folder(), MAPS)
  counts["Verse a day picture files"] = _add_folder(archive, verse_images.images_folder(), VERSE_IMAGES)
  counts["API form templates"] = _add_folder(archive, api_forms.folder(), API_FORMS)


def _dump_drupal(target: Path):
  command = [*_drush(), "sql:dump", f"--structure-tables-list={DRUPAL_STRUCTURE_ONLY}"]
  with open(target, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=6) as compressed:
    try:
      process = subprocess.Popen(command, cwd=DRUPAL_DIRECTORY, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    except OSError as error:
      raise BackupProblem(f"Saving Drupal's database: drush could not be run ({error.strerror}).") from error
    written = 0
    for block in iter(lambda: process.stdout.read(1024 * 1024), b""):
      compressed.write(block)
      written += len(block)
    errors = process.stderr.read().decode("utf-8", "replace")
    if process.wait() != 0:
      lines = [line for line in errors.strip().splitlines() if line.strip()]
      raise BackupProblem(f"Saving Drupal's database failed: {lines[-1] if lines else 'drush stopped'}")
  if written < 1000:
    raise BackupProblem("Saving Drupal's database gave almost nothing; is Drupal installed here?")


def _counts() -> dict:
  counts = {}
  with connect() as connection:
    for label, table in COUNTED_TABLES.items():
      try:
        counts[label] = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
      except Exception:
        connection.rollback()
  return counts


# ------------------------------------------------------------------------------------------------- restoring

# Drops everything of ours in the public schema (not the extensions' own objects), inside the restore's
# transaction, so the backup loads into an empty schema.
DROP_EVERYTHING_SQL = """
DO $drop$
DECLARE
  statement text;
BEGIN
  FOR statement IN
    SELECT format('DROP %s IF EXISTS %I.%I CASCADE',
      CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'S' THEN 'SEQUENCE'
        WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END, n.nspname, c.relname)
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') AND NOT c.relispartition
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
    UNION ALL
    SELECT format('DROP ROUTINE IF EXISTS %s CASCADE', p.oid::regprocedure)
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
    UNION ALL
    SELECT format('DROP TYPE IF EXISTS %I.%I CASCADE', n.nspname, t.typname)
    FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
    WHERE n.nspname = 'public' AND t.typtype IN ('e', 'd', 'r', 'c')
      AND (t.typtype <> 'c' OR (SELECT relkind FROM pg_class WHERE oid = t.typrelid) = 'c')
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e')
    UNION ALL
    SELECT format('DROP TEXT SEARCH CONFIGURATION IF EXISTS %I.%I CASCADE', n.nspname, c.cfgname)
    FROM pg_ts_config c JOIN pg_namespace n ON n.oid = c.cfgnamespace
    WHERE n.nspname = 'public'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_ts_config'::regclass AND d.objid = c.oid AND d.deptype = 'e')
    UNION ALL
    SELECT format('DROP TEXT SEARCH DICTIONARY IF EXISTS %I.%I CASCADE', n.nspname, c.dictname)
    FROM pg_ts_dict c JOIN pg_namespace n ON n.oid = c.dictnamespace
    WHERE n.nspname = 'public'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_ts_dict'::regclass AND d.objid = c.oid AND d.deptype = 'e')
  LOOP
    EXECUTE statement;
  END LOOP;
END
$drop$;
"""

# Entries of pg_restore's list that are left out: the extensions (kept as they are here) and the public
# schema itself (it exists already).
SKIPPED_ENTRY = re.compile(r"^\d+; \d+ \d+ (EXTENSION - |COMMENT - EXTENSION |SCHEMA - public\b|COMMENT - SCHEMA public\b)")
EXTENSION_ENTRY = re.compile(r"^\d+; \d+ \d+ EXTENSION - (\S+)")


def read_backup(path: Path) -> tuple[zipfile.ZipFile, dict]:
  """Opens a backup zip and reads its manifest, after checking every file in it against its checksum."""
  try:
    archive = zipfile.ZipFile(path)
  except (OSError, zipfile.BadZipFile) as error:
    raise BackupProblem("That file is not a backup zip of this site (or it was damaged on the way).") from error
  try:
    manifest = json.loads(archive.read("manifest.json"))
  except (KeyError, ValueError) as error:
    archive.close()
    raise BackupProblem("That zip has no manifest.json, so it is not a backup of this site.") from error
  if manifest.get("format") not in FORMATS:
    archive.close()
    raise BackupProblem("That backup was made by another version of the site and cannot be restored here.")
  for name in archive.namelist():
    if name.startswith("/") or ".." in PurePosixPath(name).parts or "\\" in name:
      archive.close()
      raise BackupProblem(f"The backup holds a file with an unsafe name ({name[:100]}); nothing was restored.")
  damaged = archive.testzip()
  if damaged is not None:
    archive.close()
    raise BackupProblem(f"The backup's file {damaged} is damaged; nothing was restored.")
  return archive, manifest


def _parts_held(archive: zipfile.ZipFile, manifest: dict, path: Path) -> list[str]:
  """The parts (PART_NAMES, or music-N) a backup zip holds."""
  names = set(archive.namelist())
  if manifest["format"] == 2:
    has = manifest.get("parts", {})
    held = (["bible-database", "drupal-database"] if has.get("database") else []) + (["files"] if has.get("files") else [])
  else:
    part = manifest.get("part") or ""
    held = [part] if part in PART_NAMES or (manifest["format"] >= 4 and MUSIC_PART.match(part)) else []
  if ("bible-database" in held and BIBLE_DUMP not in names) or ("drupal-database" in held and DRUPAL_DUMP not in names) or not held:
    raise BackupProblem(f"{manifest.get('name', path.name)} is missing its database files; nothing was restored.")
  return held


def restore_backup(paths: list[Path], report=lambda message: None) -> str:
  """Restores what the zips hold: one or more zips of one backup (or one zip made before backups were split).
  Every zip is checked before anything is changed. Returns what was restored, in words."""
  if not paths:
    raise BackupProblem("No backup has been uploaded to restore.")
  if len(paths) > MOST_UPLOADS:
    raise BackupProblem(f"Choose at most {MOST_UPLOADS} zips, those of one backup.")
  report("Checking the backup ...")
  opened = []
  try:
    for path in paths:
      opened.append(read_backup(path))
    sources, stems = {}, set()
    for archive, manifest in opened:
      if manifest["format"] == 2 and len(opened) > 1:
        raise BackupProblem(f"{manifest.get('name', 'An older backup')} holds a whole backup by itself; restore it alone.")
      stems.add(manifest.get("backup") or manifest.get("name", ""))
      for part in _parts_held(archive, manifest, Path(archive.filename or "")):
        if part in sources:
          raise BackupProblem(f"Two of the zips hold {_part_words(part)}; choose each part once.")
        sources[part] = archive
    if len(stems) > 1:
      raise BackupProblem("Those zips come from different backups (" + ", ".join(sorted(stems)) + "); choose zips of one backup.")
    stem = stems.pop()
    expected = set(opened[0][1].get("set", []))
    missing = sorted(expected - {manifest.get("name") for _, manifest in opened})
    with _scratch() as scratch:
      _restore_parts(sources, Path(scratch), report)
  finally:
    for archive, _ in opened:
      archive.close()
  restored = [PART_WORDS[part] for part in PART_NAMES if part in sources]
  music = sum(1 for part in sources if MUSIC_PART.match(part))
  if music:
    restored.append("the music" if music == 1 else f"the music ({music} zips)")
  words = ", ".join(restored[:-1]) + " and " + restored[-1] if len(restored) > 1 else restored[0]
  return f"{words} from {stem}" + (f" (not restored, as not chosen: {', '.join(missing)})" if missing else "")


def _restore_parts(sources: dict, scratch: Path, report):
  if "bible-database" in sources:
    archive = sources["bible-database"]
    report("Restoring the Bible database (a few minutes) ...")
    archive.extract(BIBLE_DUMP, scratch)
    _restore_bible_database(scratch / BIBLE_DUMP)
    report("Bringing the Bible database up to date ...")
    _apply_migrations()
    report("Restoring the service settings ...")
    _restore_settings(archive)

  if "files" in sources:
    archive = sources["files"]
    report("Restoring the music files ...")
    _extract_folder(archive, MUSIC, _music_directory())
    report("Restoring Drupal's files ...")
    _extract_folder(archive, DRUPAL_FILES, _drupal_files_directory())
    # The icons as they were in the backup: none in it means the site's own icons.
    # The site addresses' own icons (site_brands.py) are in its brands/ folder, put back from the backup too.
    for kind in site_icons.KINDS:
      site_icons.remove(kind)
    shutil.rmtree(site_icons.icons_folder() / "brands", ignore_errors=True)
    _extract_folder(archive, ICONS, site_icons.icons_folder())
    # The Kindle books' pictures, named by book id like the rows the database part brings back (older backups have none).
    _extract_folder(archive, KINDLE_COVERS, kindle_books.covers_folder())
    # Members' head shots, named by account number like the rows the database part brings back.
    _extract_folder(archive, HEAD_SHOTS, head_shots.folder())
    # Members' saved verse cards (older backups have none).
    _extract_folder(archive, SAVED_CARDS, saved_cards.folder())
    # Members' own pictures for verse cards (older backups have none).
    _extract_folder(archive, CARD_PICTURES, card_pictures.folder())
    _extract_folder(archive, CARD_SONGS, card_songs.folder())
    _extract_folder(archive, CARD_VIDEOS, card_videos.folder())
    # Voicemail messages, named as their rows in the database part say (older backups have none).
    _extract_folder(archive, VOICEMAIL, voicemail.folder())
    # Audio books, named as their rows in the database part say (older backups have none).
    _extract_folder(archive, AUDIO_BOOKS, audio_books.folder())
    # Pictures are named by their contents, so those of the backup are added to any already here.
    _extract_folder(archive, LIBRARY_IMAGES, document_import.images_folder())
    # Likewise the pictures put in notices and emails (older backups have none).
    _extract_folder(archive, EDITOR_IMAGES, editor_images.folder())
    # Likewise the kept pages (each PDF's folder is named by its contents).
    _extract_folder(archive, LIBRARY_PAGES, document_import.pages_folder())
    # The maps as uploaded and the copies made from them (older backups have none).
    _extract_folder(archive, MAPS, maps.maps_folder())
    # The verse a day pictures (older backups have none).
    _extract_folder(archive, VERSE_IMAGES, verse_images.images_folder())
    # The external API's form templates, named as their rows in the database part say (older backups have none).
    _extract_folder(archive, API_FORMS, api_forms.folder())

  music = sorted((part for part in sources if MUSIC_PART.match(part)), key=_part_order)
  for number, part in enumerate(music, 1):
    archive = sources[part]
    report(f"Restoring the music ({number} of {len(music)}) ...")
    _extract_folder(archive, MUSIC, _music_directory())
    # Each uploaded zip goes once restored, so a restore needs less room as it goes.
    archive.close()
    if archive.filename:
      Path(archive.filename).unlink(missing_ok=True)

  if "drupal-database" in sources:
    archive = sources["drupal-database"]
    report("Restoring Drupal's database ...")
    archive.extract(DRUPAL_DUMP, scratch)
    drush = _drush()
    _run([*drush, "sql:drop", "--yes"], "Emptying Drupal's database", cwd=DRUPAL_DIRECTORY, stdin=subprocess.DEVNULL)
    _load_drupal(scratch / DRUPAL_DUMP)
    report("Bringing Drupal up to date ...")
    _run([*drush, "updatedb", "--yes"], "Drupal's database updates", cwd=DRUPAL_DIRECTORY, stdin=subprocess.DEVNULL)
    _run([*drush, "cache:rebuild"], "Rebuilding Drupal's caches", cwd=DRUPAL_DIRECTORY, stdin=subprocess.DEVNULL)


def _apply_migrations():
  _run([sys.executable, str(ML_DIRECTORY / "scripts" / "apply_migrations.py")], "Applying the migrations", cwd=ML_DIRECTORY)
  # A backup from before the encryption of addresses and phones (pii.py) is encrypted now; one taken since needs
  # this site's keys to be the same as the site it came from (the check fails and says so otherwise).
  _run([sys.executable, str(ML_DIRECTORY / "scripts" / "encrypt_pii.py")], "Encrypting email addresses and phone numbers", cwd=ML_DIRECTORY)


def _restore_bible_database(dump: Path):
  connection, environment = _postgres_connection()
  listing = _run([_postgres_tool("pg_restore"), "--list", str(dump)], "Reading the Bible database backup").stdout.decode("utf-8", "replace")
  kept, extensions = [], []
  for line in listing.splitlines():
    found = EXTENSION_ENTRY.match(line)
    if found:
      extensions.append(found.group(1))
    if not SKIPPED_ENTRY.match(line):
      kept.append(line)
  list_path = dump.with_name("restore.list")
  list_path.write_text("\n".join(kept) + "\n")
  errors_path = dump.with_name("psql.errors")
  with open(errors_path, "wb") as errors:
    try:
      psql = subprocess.Popen(
        [_postgres_tool("psql"), "--no-psqlrc", "--quiet", "--set=ON_ERROR_STOP=1", f"--dbname={connection}"],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors, env=environment,
      )
      script = subprocess.Popen(
        [_postgres_tool("pg_restore"), "--no-owner", "--no-privileges", f"--use-list={list_path}", "--file=-", str(dump)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
      )
    except OSError as error:
      raise BackupProblem(f"Restoring the Bible database: a PostgreSQL tool could not be run ({error.strerror}).") from error
    # Every extension the backup used must be here already (it is not created, see the module's notes).
    checks = "".join(
      f"DO $check$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = '{extension}') THEN "
      f"RAISE EXCEPTION 'The database here lacks the {extension} extension'; END IF; END $check$;\n"
      for extension in extensions if re.match(r"^[a-z0-9_]+$", extension)
    )
    try:
      psql.stdin.write(("BEGIN;\n" + checks + DROP_EVERYTHING_SQL).encode())
      shutil.copyfileobj(script.stdout, psql.stdin, 1024 * 1024)
      psql.stdin.write(b"\nCOMMIT;\n")
      psql.stdin.close()
    except BrokenPipeError:
      pass  # psql stopped at an error; it is reported below
    script_errors = script.stderr.read().decode("utf-8", "replace")
    script_status = script.wait()
    psql_status = psql.wait()
  if psql_status != 0 or script_status != 0:
    lines = [line for line in (errors_path.read_text(errors="replace") + "\n" + script_errors).splitlines() if line.strip()]
    detail = next((line for line in lines if "ERROR" in line or "error" in line), lines[-1] if lines else "")
    raise BackupProblem(f"Restoring the Bible database failed, so it was left as it was: {detail[:300]}")


def _restore_settings(archive: zipfile.ZipFile):
  name = SETTINGS + settings_path().name
  if name in archive.namelist():
    try:
      values = json.loads(archive.read(name))
    except ValueError as error:
      raise BackupProblem("The backup's service settings cannot be read.") from error
    if isinstance(values, dict):
      # The music folder is a path on this server; a backup may come from another one.
      values["music_folder"] = get_setting("music_folder")
      path = settings_path()
      path.parent.mkdir(parents=True, exist_ok=True)
      temporary = path.with_name(path.name + ".new")
      descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
      with os.fdopen(descriptor, "w") as file:
        json.dump(values, file, indent=2)
      os.replace(temporary, path)
  for file_name in DATA_FILES:
    if SETTINGS + file_name in archive.namelist():
      (DATA_DIRECTORY / file_name).write_bytes(archive.read(SETTINGS + file_name))


def _extract_folder(archive: zipfile.ZipFile, prefix: str, target: Path):
  target.mkdir(parents=True, exist_ok=True)
  for info in archive.infolist():
    if not info.filename.startswith(prefix) or info.is_dir():
      continue
    destination = target / info.filename[len(prefix):]
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.restoring")
    with archive.open(info) as source, open(temporary, "wb") as output:
      shutil.copyfileobj(source, output, 1024 * 1024)
    temporary.replace(destination)


def _load_drupal(dump: Path):
  try:
    process = subprocess.Popen(
      [*_drush(), "sql:cli"], cwd=DRUPAL_DIRECTORY, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
  except OSError as error:
    raise BackupProblem(f"Restoring Drupal's database: drush could not be run ({error.strerror}).") from error
  try:
    with gzip.open(dump, "rb") as source:
      shutil.copyfileobj(source, process.stdin, 1024 * 1024)
    process.stdin.close()
  except BrokenPipeError:
    pass
  errors = process.stderr.read().decode("utf-8", "replace")
  if process.wait() != 0:
    lines = [line for line in errors.strip().splitlines() if line.strip() and "slow to pass" not in line]
    raise BackupProblem(
      f"Restoring Drupal's database failed: {lines[-1][:300] if lines else 'drush stopped'}. "
      "Drupal's database may be incomplete: restore the backup again."
    )
