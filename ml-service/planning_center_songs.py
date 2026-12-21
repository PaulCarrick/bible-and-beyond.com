"""Planning Center Songs (added 2026-12-19 at the owner's request): the songs of Planning Center Services, their
arrangements, and what each arrangement has, for the Drupal page "Planning Center Songs" (under Contents).

The sync (sync_songs) only reads from Planning Center and only adds: "Unless it is a new song or there is a new
arrangement nothing needs to be done. If it's a new song add it and all its arrangements. If it's an existing song
and there's a new arrangement add it. Don't delete anything on either side." So a song already here is not changed
(even if renamed in Planning Center), an arrangement already here keeps the items it came with, and nothing is ever
taken off. Only names and what is there are kept: the song's title, author and CCLI number, the arrangement's name,
and for each arrangement its items (planning_center_song_items): Planning Center's own lyrics and chord chart text,
and each attached file, sorted into a kind (lyrics, chord_chart, score, audio, video, other) by its name, its attachment
types and its file type.

A file is fetched from Planning Center the first time an administrator downloads it (download) and kept in
CACHE_FOLDER (cached_file); after that it comes from there. A lyrics or chord chart text is kept as a .txt file the
same way. download() puts the chosen items in one zip for the page.

It runs at the end of each finished Planning Center sync (planning_center_sync._import_songs), and with the page's
Sync songs button in a process of its own (start_in_background), its result kept in STATUS_FILE. Lyrics are used for
projection in services under the church's CCLI licence; nothing here is shown on the public site."""

import json
import logging
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import httpx

import planning_center
from search import connect

log = logging.getLogger("planning_center_songs")

KINDS = ("lyrics", "chord_chart", "score", "audio", "video", "other")
KIND_NAMES = {
  "lyrics": "Lyrics", "chord_chart": "Chord charts", "score": "Scores", "audio": "Audio", "video": "Video",
  "other": "Other attachments",
}
# File endings of videos (migration 142: videos have a kind of their own, so Team songs can play them).
VIDEO_ENDINGS = (".mp4", ".m4v", ".mov", ".webm")
ML_DIRECTORY = Path(__file__).resolve().parent
CACHE_FOLDER = Path(os.environ.get("PLANNING_CENTER_SONGS_FOLDER") or ML_DIRECTORY / "data" / "planning-center-songs")
STATUS_FILE = ML_DIRECTORY / "data" / "planning-center-songs-sync.json"
# How often a running Sync songs writes how far it has got (the page shows "song 120 of 734").
PROGRESS_SECONDS = 2
LOG_FILE = ML_DIRECTORY / "data" / "planning-center-songs-sync.log"
# Only one song sync at a time (a Postgres advisory lock number; the other Planning Center jobs use 7281007 to 7281010).
LOCK_NUMBER = 7281011
STARTING_SECONDS = 120
# The most items one download may hold, and the largest file fetched.
MOST_ITEMS = 500
LARGEST_FILE = 300 * 1024 * 1024
DOWNLOAD_SECONDS = 120
# Zips made for a download are deleted once sent; any left behind are deleted after a day.
ZIP_KEEP_SECONDS = 24 * 60 * 60
NAME_LIMIT = 300
# The plans read for files and links on their songs: the last few and the next few of each service type. A plan
# whose date has passed is read once more and then left alone (planning_center_plans_read).
PLANS_BEFORE = 4
PLANS_AHEAD = 8
LINK_LIMIT = 2000

# Words that sort an attachment into a kind, looked for in its file name, display name, attachment types and
# Planning Center's type, in this order (lyrics before chord charts, since "AttachmentChart::Lyrics" names a chart).
KIND_WORDS = (
  ("lyrics", ("lyric", "words")),
  ("chord_chart", ("chord", "chart", "nashville", "number")),
  ("score", ("score", "lead sheet", "leadsheet", "lead-sheet", "vocal", "sheet music", "satb", "choral", "piano",
             "orchestra", "orchestration", "instrument", "part", "musicxml", ".mxl", ".sib", ".mus")),
)


class SongsProblem(Exception):
  pass


def kind_of(attachment: dict) -> str:
  """Which list an attached file goes in."""
  content_type = (attachment.get("content_type") or "").lower()
  filetype = (attachment.get("filetype") or "").lower()
  if content_type.startswith("audio/") or filetype == "audio":
    return "audio"
  name = (attachment.get("filename") or "").lower()
  if content_type.startswith("video/") or filetype == "video" or name.endswith(VIDEO_ENDINGS):
    return "video"
  pco_type = (attachment.get("pco_type") or "").split("::")[-1]
  words = " ".join([
    attachment.get("filename") or "", attachment.get("display_name") or "", " ".join(attachment.get("types") or []),
    pco_type if "::" in (attachment.get("pco_type") or "") else "",
  ]).lower()
  for kind, found in KIND_WORDS:
    if any(word in words for word in found):
      return kind
  return "other"


def is_generated_chart(attachment_id: str) -> bool:
  """A chart Planning Center makes itself from the arrangement (an id such as "lyric_chart-36838110", where an
  uploaded file's id is a number). Planning Center lists them but answers 404 when asked to open one (found
  2026-12-20 on all 335 listed), so they are never listed or offered; the arrangement's own lyrics and chord chart
  text are shown instead."""
  return "-" in str(attachment_id or "")


def link_of(attachment: dict) -> dict | None:
  """An arrangement's or plan item's link (a Spotify track, a YouTube video, a web page): its name and http(s)
  address, or None for a file or an address that is not a web address."""
  if _is_file(attachment):
    return None
  address = next((value for value in (
    (attachment.get(field) or "").strip() for field in ("remote_link", "linked_url", "url")
  ) if re.match(r"https?://[^\s]+$", value, re.IGNORECASE)), "")
  if not address or len(address) > LINK_LIMIT:
    return None
  name = (attachment.get("display_name") or attachment.get("filename") or address)[:NAME_LIMIT]
  return {"attachment_id": str(attachment["id"]), "name": name, "link_url": address}


LINK_TYPES = ("link", "youtube", "vimeo", "spotify")


def _is_file(attachment: dict) -> bool:
  """A file that can be downloaded (not a link to a web page or a video site). Decided by Planning Center's type:
  AttachmentLink and AttachmentYoutube are links, AttachmentS3 an uploaded file. Planning Center also sets
  linked_url (the arrangement's own page) and remote_link (a hash) on uploaded files, so those say nothing (found
  2026-12-20: every MP3, video and PDF had been kept as a link to Planning Center)."""
  kind = (attachment.get("pco_type") or "").lower()
  if any(word in kind for word in LINK_TYPES):
    return False
  if not kind and not attachment.get("filename") and (attachment.get("linked_url") or attachment.get("remote_link")):
    return False
  return attachment.get("downloadable") is not False


def _items_of(arrangement: dict, attachments: list[dict]) -> list[dict]:
  items = []
  for kind in ("lyrics", "chord_chart"):
    if (arrangement.get(kind) or "").strip():
      items.append({"kind": kind, "source": "text", "attachment_id": "", "file_name": "", "content_type": "text/plain", "file_size": None})
  for attachment in attachments:
    if not _is_file(attachment) or is_generated_chart(attachment["id"]):
      continue
    items.append({
      "kind": kind_of(attachment), "source": "attachment", "attachment_id": attachment["id"],
      "file_name": (attachment.get("filename") or attachment.get("display_name") or f"file-{attachment['id']}")[:NAME_LIMIT],
      "content_type": (attachment.get("content_type") or "")[:200],
      "file_size": attachment.get("file_size") if isinstance(attachment.get("file_size"), int) else None,
    })
  return items


def _add_arrangement(connection, song_ref: int, song_id: str, arrangement: dict, counts: dict) -> None:
  attachments = planning_center.arrangement_attachments(song_id, arrangement["id"])
  keys = _key_attachments(song_id, arrangement["id"])
  arrangement_ref = connection.execute(
    """INSERT INTO planning_center_arrangements (song_ref, arrangement_id, name, links_read_at, keys_read_at)
    VALUES (%s, %s, %s, now(), now()) ON CONFLICT (arrangement_id) DO NOTHING RETURNING id""",
    (song_ref, arrangement["id"], (arrangement.get("name") or "Arrangement")[:NAME_LIMIT]),
  ).fetchone()
  if not arrangement_ref:
    return
  counts["arrangements_added"] += 1
  _add_items(connection, arrangement_ref[0], _items_of(arrangement, attachments), "", counts)
  _add_links(connection, arrangement_ref[0], attachments, "", counts)
  _add_keys(connection, arrangement_ref[0], keys, counts)


def _key_attachments(song_id: str, arrangement_id: str) -> list[tuple[str, list[dict]]]:
  """Each key of an arrangement (its name) with its own attachments. In Planning Center the files of a song are
  often on its key (Bb) rather than on the arrangement (found 2026-12-20 with Amazing God)."""
  return [
    (key["name"], planning_center.key_attachments(song_id, arrangement_id, key["id"]))
    for key in planning_center.arrangement_keys(song_id, arrangement_id)
  ]


def _add_keys(connection, arrangement_ref: int, keys: list[tuple[str, list[dict]]], counts: dict) -> None:
  for key_name, attachments in keys:
    _add_items(connection, arrangement_ref, _items_of({}, attachments), key_name[:NAME_LIMIT], counts)
    _add_links(connection, arrangement_ref, attachments, key_name[:NAME_LIMIT], counts)


def _add_items(connection, arrangement_ref: int, items: list[dict], key_name: str, counts: dict) -> None:
  for item in items:
    added = connection.execute(
      """INSERT INTO planning_center_song_items
      (arrangement_ref, kind, source, attachment_id, file_name, content_type, file_size, key_name)
      VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id""",
      (arrangement_ref, item["kind"], item["source"], item["attachment_id"], item["file_name"], item["content_type"],
       item["file_size"], key_name),
    ).fetchone()
    if added:
      counts["items_added"] += 1


def _add_links(connection, arrangement_ref: int, attachments: list[dict], key_name: str, counts: dict) -> None:
  for attachment in attachments:
    link = link_of(attachment)
    if link and connection.execute(
      """INSERT INTO planning_center_arrangement_links (arrangement_ref, attachment_id, name, link_url, key_name)
      VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING id""",
      (arrangement_ref, link["attachment_id"], link["name"], link["link_url"], key_name),
    ).fetchone():
      counts["links_added"] += 1


def sync_older_arrangements(counts: dict, problems: list, progress=None) -> bool:
  """What was not read when the arrangements already here were added: their own files and links (read again since
  migration 145, as uploaded files had been taken for links) and their keys' files and links (kept since the same day). Each is read once, adding only. Answers False when
  Planning Center refused or limited the reading (401, 403, 429), so the sync stops there. Run by sync_songs, under
  its lock."""
  with connect() as connection:
    waiting = connection.execute(
      """SELECT a.id, a.arrangement_id, s.song_id, s.title, a.links_read_at IS NULL, a.keys_read_at IS NULL
      FROM planning_center_arrangements a JOIN planning_center_songs s ON s.id = a.song_ref
      WHERE a.links_read_at IS NULL OR a.keys_read_at IS NULL ORDER BY a.id"""
    ).fetchall()
  for number, (arrangement_ref, arrangement_id, song_id, title, links_unread, keys_unread) in enumerate(waiting, 1):
    if progress:
      progress("arrangements", number, len(waiting))
    try:
      attachments = planning_center.arrangement_attachments(song_id, arrangement_id) if links_unread else []
      keys = _key_attachments(song_id, arrangement_id) if keys_unread else []
    except planning_center.PlanningCenterProblem as problem:
      if problem.status in (401, 403, 429):
        problems.append({"song": title, "reason": f"stopped: {problem}"})
        return False
      problems.append({"song": title, "reason": str(problem)})
      continue
    with connect() as connection:
      _add_items(connection, arrangement_ref, _items_of({}, attachments), "", counts)
      _add_links(connection, arrangement_ref, attachments, "", counts)
      _add_keys(connection, arrangement_ref, keys, counts)
      connection.execute(
        """UPDATE planning_center_arrangements SET links_read_at = COALESCE(links_read_at, now()),
        keys_read_at = COALESCE(keys_read_at, now()) WHERE id = %s""",
        (arrangement_ref,),
      )
  return True


def sync_songs(progress=None) -> dict:
  """Adds the songs and arrangements Planning Center has that the site has not. Answers {counts: {songs,
  songs_added, arrangements_added, items_added}, problems: [{song, reason}]}. Each song is saved as it is done, so
  a run stopped part way keeps what it added. Refused (401/403) or limited (429) stops it; another song's failure
  is listed and the rest go on. progress, when given, is called with (step, done, total) as it goes: "songs"
  (each song looked at), "arrangements" (each older arrangement read again) and "plans" (each service type's
  plans), for the Sync songs page."""
  if not planning_center.is_configured():
    raise SongsProblem("Planning Center is not set up (Site settings, Planning Center).")
  counts = {"songs": 0, "songs_added": 0, "arrangements_added": 0, "items_added": 0, "links_added": 0, "plan_files_added": 0, "plan_links_added": 0}
  problems = []
  stopped = False
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      raise SongsProblem("The songs are being synced already; try again when that has finished.")
    try:
      try:
        songs = planning_center.songs()
      except planning_center.PlanningCenterProblem as problem:
        raise SongsProblem(f"Planning Center's songs could not be read: {problem}") from problem
      counts["songs"] = len(songs)
      with connect() as connection:
        known = {
          row[0]: row[1] for row in connection.execute("SELECT song_id, id FROM planning_center_songs").fetchall()
        }
        known_arrangements = {
          row[0] for row in connection.execute("SELECT arrangement_id FROM planning_center_arrangements").fetchall()
        }
      for number, song in enumerate(songs, 1):
        if progress:
          progress("songs", number, len(songs))
        try:
          arrangements = planning_center.song_arrangements(song["id"])
          new = [each for each in arrangements if each["id"] not in known_arrangements]
          if song["id"] in known and not new:
            continue
          with connect() as connection:
            song_ref = known.get(song["id"])
            if song_ref is None:
              song_ref = connection.execute(
                """INSERT INTO planning_center_songs (song_id, title, author, ccli_number) VALUES (%s, %s, %s, %s)
                ON CONFLICT (song_id) DO UPDATE SET song_id = EXCLUDED.song_id RETURNING id""",
                (song["id"], (song["title"] or "Untitled")[:NAME_LIMIT], song["author"][:NAME_LIMIT], song["ccli_number"][:50]),
              ).fetchone()[0]
              known[song["id"]] = song_ref
              counts["songs_added"] += 1
            for arrangement in new:
              _add_arrangement(connection, song_ref, song["id"], arrangement, counts)
              known_arrangements.add(arrangement["id"])
        except planning_center.PlanningCenterProblem as problem:
          if problem.status in (401, 403, 429):
            problems.append({"song": song["title"], "reason": f"stopped: {problem}"})
            stopped = True
            break
          problems.append({"song": song["title"], "reason": str(problem)})
      if not stopped and sync_older_arrangements(counts, problems, progress):
        sync_plan_files(counts, problems, progress)
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  log.info("Planning Center songs: %s", json.dumps(counts))
  return {"counts": counts, "problems": problems}


def sync_plan_files(counts: dict, problems: list, progress=None) -> None:
  """The files (an MP3, a PDF) and links (a video, a song on another site) attached to the song items of recent and
  coming plans (the owner's request, 2026-12-19: "just list them don't download them unless the admin requests
  it"). Only their names and addresses are kept; nothing is downloaded and nothing is changed or deleted on either
  side. A file already listed as an arrangement's is left out. Run by sync_songs, under its lock."""
  today = datetime.now(timezone.utc).date()
  try:
    service_types = planning_center.service_types()
  except planning_center.PlanningCenterProblem as problem:
    problems.append({"song": "Plans", "reason": f"the service types could not be read: {problem}"})
    return
  with connect() as connection:
    song_files = {
      row[0] for row in connection.execute(
        "SELECT attachment_id FROM planning_center_song_items WHERE attachment_id <> ''"
      ).fetchall()
    }
    read_already = {row[0] for row in connection.execute("SELECT plan_id FROM planning_center_plans_read").fetchall()}
  for number, service_type in enumerate(service_types, 1):
    if progress:
      progress("plans", number, len(service_types))
    try:
      plans = planning_center.recent_plans(service_type["id"], PLANS_BEFORE, PLANS_AHEAD)
    except planning_center.PlanningCenterProblem as problem:
      if problem.status in (401, 403, 429):
        problems.append({"song": "Plans", "reason": f"stopped: {problem}"})
        return
      problems.append({"song": f"Plans of {service_type['name']}", "reason": str(problem)})
      continue
    for plan in plans:
      if plan["id"] in read_already:
        continue
      plan_date = _plan_date(plan.get("sort_date"))
      try:
        found = []
        song_items = planning_center.plan_song_items(service_type["id"], plan["id"])
        for item in song_items:
          for attachment in planning_center.item_attachments(service_type["id"], plan["id"], item["id"]):
            found.append((item, attachment))
      except planning_center.PlanningCenterProblem as problem:
        if problem.status in (401, 403, 429):
          problems.append({"song": "Plans", "reason": f"stopped: {problem}"})
          return
        problems.append({"song": f"Plan {plan.get('dates') or plan['id']}", "reason": str(problem)})
        continue
      with connect() as connection:
        keep_plan_songs(connection, plan["id"], service_type["id"], service_type.get("name") or "", plan_date, song_items)
        for item, attachment in found:
          listed = _plan_file_of(attachment, song_files)
          if not listed:
            continue
          added = connection.execute(
            """INSERT INTO planning_center_plan_files
            (attachment_id, plan_id, plan_date, plan_title, service_type, item_title, song_id, source, file_name,
             content_type, file_size, link_url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (plan_id, attachment_id) DO NOTHING
            RETURNING id""",
            (
              attachment["id"], plan["id"], plan_date, (plan.get("title") or "")[:NAME_LIMIT],
              (service_type.get("name") or "")[:NAME_LIMIT], (item.get("title") or "Song")[:NAME_LIMIT],
              item.get("song_id") or "", listed["source"], listed["file_name"], listed["content_type"],
              listed["file_size"], listed["link_url"],
            ),
          ).fetchone()
          if added:
            counts["plan_files_added" if listed["source"] == "file" else "plan_links_added"] += 1
        if plan_date is not None and plan_date < today:
          connection.execute(
            "INSERT INTO planning_center_plans_read (plan_id) VALUES (%s) ON CONFLICT DO NOTHING", (plan["id"],),
          )


def keep_plan_songs(connection, plan_id: str, service_type_id: str, service_type: str, plan_date, items: list[dict]) -> None:
  """Keep a plan's songs in its order (planning_center_plan_songs; the owner's request, 2026-12-21: a member scheduled
  on a date sees that plan's songs from My schedule). The plan's list here is replaced by the one Planning Center
  gave; nothing is written there."""
  connection.execute("DELETE FROM planning_center_plan_songs WHERE plan_id = %s", (plan_id,))
  for position, item in enumerate(items, 1):
    connection.execute(
      """INSERT INTO planning_center_plan_songs
      (plan_id, service_type_id, service_type, plan_date, position, item_title, song_id, arrangement_id)
      VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
      (
        plan_id, service_type_id or "", (service_type or "")[:NAME_LIMIT], plan_date, position,
        (item.get("title") or "Song")[:NAME_LIMIT], item.get("song_id") or "", item.get("arrangement_id") or "",
      ),
    )


def _plan_date(sort_date):
  """The plan's day: the date part of sort_date (Planning Center writes the church's clock time marked Z)."""
  try:
    return datetime.strptime(str(sort_date or "")[:10], "%Y-%m-%d").date()
  except ValueError:
    return None


def _plan_file_of(attachment: dict, song_files: set) -> dict | None:
  """What is kept of a plan item's attachment: a file, or a link to an http(s) address; None for anything else or
  a file already listed with its arrangement."""
  name = (attachment.get("display_name") or attachment.get("filename") or f"file-{attachment['id']}")[:NAME_LIMIT]
  if not _is_file(attachment):
    link = link_of(attachment)
    if not link:
      return None
    return {"source": "link", "file_name": name, "content_type": "", "file_size": None, "link_url": link["link_url"]}
  if attachment["id"] in song_files:
    return None
  return {
    "source": "file",
    "file_name": (attachment.get("filename") or name)[:NAME_LIMIT],
    "content_type": (attachment.get("content_type") or "")[:200],
    "file_size": attachment.get("file_size") if isinstance(attachment.get("file_size"), int) else None,
    "link_url": "",
  }


def summary(result: dict) -> str:
  counts = result.get("counts") or {}
  words = (
    f"{counts.get('songs', 0)} songs in Planning Center: {counts.get('songs_added', 0)} new songs, "
    f"{counts.get('arrangements_added', 0)} new arrangements, {counts.get('items_added', 0)} new items and "
    f"{counts.get('links_added', 0)} new links added; "
    f"{counts.get('plan_files_added', 0)} new files and {counts.get('plan_links_added', 0)} new links from plans."
  )
  if result.get("problems"):
    words += f" {len(result['problems'])} songs could not be read."
  return words


def choices() -> dict:
  """For the page: {lists: {kind: {name, items: [{id, label, cached}]}}, songs, arrangements}. Each list holds the
  items of that kind, by song, arrangement and file name."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT i.id, i.kind, i.source, i.file_name, i.cached_file IS NOT NULL, s.title, a.name, i.key_name
      FROM planning_center_song_items i
      JOIN planning_center_arrangements a ON a.id = i.arrangement_ref
      JOIN planning_center_songs s ON s.id = a.song_ref
      WHERE i.attachment_id NOT LIKE '%-%'
      ORDER BY lower(s.title), s.id, lower(a.name), a.id, i.source DESC, i.key_name, lower(i.file_name), i.id"""
    ).fetchall()
    link_rows = connection.execute(
      """SELECT s.title, a.name, l.name, l.link_url, l.key_name FROM planning_center_arrangement_links l
      JOIN planning_center_arrangements a ON a.id = l.arrangement_ref
      JOIN planning_center_songs s ON s.id = a.song_ref
      ORDER BY lower(s.title), s.id, lower(a.name), a.id, l.key_name, lower(l.name), l.id"""
    ).fetchall()
    plan_rows = connection.execute(
      """SELECT id, source, plan_date, service_type, item_title, file_name, link_url, cached_file IS NOT NULL
      FROM planning_center_plan_files ORDER BY plan_date NULLS LAST, lower(service_type), lower(item_title),
      lower(file_name), id"""
    ).fetchall()
    songs = connection.execute("SELECT count(*) FROM planning_center_songs").fetchone()[0]
    arrangements = connection.execute("SELECT count(*) FROM planning_center_arrangements").fetchone()[0]
  lists = {kind: {"name": KIND_NAMES[kind], "items": []} for kind in KINDS}
  for item_id, kind, source, file_name, cached, title, arrangement, key_name in rows:
    label = f"{title} – {arrangement}"
    label += " (Planning Center's text)" if source == "text" else f": {with_key(file_name, key_name)}"
    lists[kind]["items"].append({"id": item_id, "label": label, "cached": bool(cached)})
  plan_files, plan_links = [], []
  for plan_file_id, source, plan_date, service_type, item_title, file_name, link_url, cached in plan_rows:
    label = _plan_label(plan_date, service_type) + f" · {item_title}: {file_name}"
    if source == "file":
      plan_files.append({"id": f"p{plan_file_id}", "label": label, "cached": bool(cached)})
    else:
      plan_links.append({"label": label, "url": link_url})
  song_links = [
    {"label": f"{title} – {arrangement}: {with_key(name, key_name)}", "url": link_url}
    for title, arrangement, name, link_url, key_name in link_rows
  ]
  return {
    "lists": lists, "songs": songs, "arrangements": arrangements, "plan_files": plan_files, "plan_links": plan_links,
    "song_links": song_links,
  }


def with_key(name: str, key_name: str) -> str:
  """A file's or link's name with the key it is attached to, "Amazing God.mp3 (key of Bb)", so the files of one
  arrangement's keys can be told apart; the arrangement's own keep their name."""
  return f"{name} (key of {key_name})" if key_name else name


def _plan_label(plan_date, service_type: str) -> str:
  """"Sun, Dec 21, 2026 · Sunday Service"."""
  day = f"{plan_date:%a, %b} {plan_date.day}, {plan_date.year}" if plan_date else "No date"
  return f"{day} · {service_type}" if service_type else day


def _safe(name: str, fallback: str = "file") -> str:
  name = re.sub(r"[\x00-\x1f/\\:*?\"<>|]+", " ", name or "").strip().strip(".")
  return re.sub(r"\s+", " ", name)[:150] or fallback


def _fetch(item: dict) -> Path:
  """The item's file in the cache, fetched from Planning Center when it is not there yet."""
  if item["cached_file"]:
    kept = CACHE_FOLDER / item["cached_file"]
    if kept.is_file():
      return kept
  CACHE_FOLDER.mkdir(parents=True, exist_ok=True)
  if item["source"] == "text":
    arrangement = planning_center.arrangement(item["song_id"], item["arrangement_id"])
    content = (arrangement.get(item["kind"]) or "").strip()
    if not content:
      raise SongsProblem("Planning Center no longer has that text.")
    name = f"{item['id']}-{item['kind']}.txt"
    waiting = CACHE_FOLDER / (name + ".part")
    waiting.write_text(content + "\n", encoding="utf-8")
  else:
    address = planning_center.attachment_address(item["attachment_id"])
    name = f"{item['key']}-{_safe(item['file_name'])}"
    waiting = CACHE_FOLDER / (name + ".part")
    size = 0
    try:
      with httpx.stream("GET", address, timeout=DOWNLOAD_SECONDS, follow_redirects=True) as response:
        if response.status_code != 200:
          raise SongsProblem(f"The file could not be downloaded (answer {response.status_code}).")
        with open(waiting, "wb") as file:
          for piece in response.iter_bytes():
            size += len(piece)
            if size > LARGEST_FILE:
              raise SongsProblem("The file is larger than the site downloads.")
            file.write(piece)
    except httpx.HTTPError as error:
      waiting.unlink(missing_ok=True)
      raise SongsProblem(f"The file could not be downloaded ({type(error).__name__}).") from error
    except SongsProblem:
      waiting.unlink(missing_ok=True)
      raise
  final = CACHE_FOLDER / name
  os.replace(waiting, final)
  table = "planning_center_plan_files" if item["table"] == "plan" else "planning_center_song_items"
  with connect() as connection:
    connection.execute(f"UPDATE {table} SET cached_file = %s, cached_at = now() WHERE id = %s", (name, item["id"]))
  return final


def _items_for(item_ids: list) -> list[dict]:
  """The song items (ids) and plan files ("p" and their id) asked for, as dicts for _fetch, in the order the page
  lists them."""
  wanted, wanted_plan = [], []
  for value in item_ids or []:
    text = str(value).strip()
    matched = re.fullmatch(r"(p?)([0-9]{1,9})", text)
    if matched:
      (wanted_plan if matched.group(1) else wanted).append(int(matched.group(2)))
  wanted = list(dict.fromkeys(wanted))
  wanted_plan = list(dict.fromkeys(wanted_plan))
  if not wanted and not wanted_plan:
    raise SongsProblem("Choose at least one item to download.")
  if len(wanted) + len(wanted_plan) > MOST_ITEMS:
    raise SongsProblem(f"Choose at most {MOST_ITEMS} items at once.")
  names = ("id", "kind", "source", "attachment_id", "file_name", "cached_file", "content_type", "title", "song_id",
           "arrangement", "arrangement_id")
  items = []
  with connect() as connection:
    if wanted:
      for row in connection.execute(
        """SELECT i.id, i.kind, i.source, i.attachment_id, i.file_name, i.cached_file, i.content_type, s.title,
          s.song_id, a.name, a.arrangement_id
        FROM planning_center_song_items i
        JOIN planning_center_arrangements a ON a.id = i.arrangement_ref
        JOIN planning_center_songs s ON s.id = a.song_ref
        WHERE i.id = ANY(%s) AND i.attachment_id NOT LIKE '%%-%%' ORDER BY lower(s.title), lower(a.name), i.id""",
        (wanted,),
      ).fetchall():
        item = dict(zip(names, row))
        items.append({**item, "table": "song", "key": str(item["id"])})
    if wanted_plan:
      for row in connection.execute(
        """SELECT id, attachment_id, file_name, cached_file, content_type, item_title, song_id, plan_date, service_type
        FROM planning_center_plan_files WHERE source = 'file' AND id = ANY(%s)
        ORDER BY plan_date NULLS LAST, lower(item_title), id""",
        (wanted_plan,),
      ).fetchall():
        plan_file_id, attachment_id, file_name, cached_file, content_type, item_title, song_id, plan_date, service_type = row
        items.append({
          "id": plan_file_id, "kind": "other", "source": "attachment", "attachment_id": attachment_id,
          "file_name": file_name, "cached_file": cached_file, "content_type": content_type, "title": item_title,
          "song_id": song_id, "arrangement": _plan_label(plan_date, service_type).replace(" · ", " "),
          "arrangement_id": "", "table": "plan", "key": f"p{plan_file_id}",
        })
  return items


def download(item_ids: list) -> dict:
  """The chosen items, each from the cache or fetched (and then kept). One item is given as its own file (path in
  the cache, so it must not be deleted after sending: keep true); several as a zip made for this download. Answers
  {path, name, content_type, keep, items, cached, fetched, problems: [{label, reason}]}; refused when nothing could
  be downloaded."""
  items = _items_for(item_ids)
  if not items:
    raise SongsProblem("Those items are not on this site.")
  found, problems = [], []
  cached = fetched = 0
  for item in items:
    label = f"{item['title']} – {item['arrangement']}"
    was_cached = bool(item["cached_file"]) and (CACHE_FOLDER / item["cached_file"]).is_file()
    try:
      path = _fetch(item)
    except (SongsProblem, planning_center.PlanningCenterProblem) as problem:
      problems.append({"label": label, "reason": str(problem)})
      continue
    except Exception as error:  # One item that fails in an unforeseen way must not stop the others.
      log.exception("Planning Center song item %s could not be downloaded", item["key"])
      problems.append({"label": label, "reason": f"it could not be downloaded ({type(error).__name__})"})
      continue
    if was_cached:
      cached += 1
    else:
      fetched += 1
    found.append((item, path))
  if not found:
    reasons = "; ".join(f"{each['label']}: {each['reason']}" for each in problems[:5])
    raise SongsProblem(f"Nothing could be downloaded. {reasons}")
  if len(found) == 1:
    item, path = found[0]
    return {
      "path": str(path), "name": _single_name(item), "content_type": _content_type(item), "keep": True,
      "items": 1, "cached": cached, "fetched": fetched, "problems": problems,
    }
  _remove_old_zips()
  zips = CACHE_FOLDER / "zips"
  zips.mkdir(parents=True, exist_ok=True)
  zip_path = zips / f"{secrets.token_hex(12)}.zip"
  used = set()
  with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
    for item, path in found:
      shown = (
        f"{_safe(item['arrangement'])} - {KIND_NAMES[item['kind']]}.txt" if item["source"] == "text"
        else f"{_safe(item['arrangement'])} - {_safe(item['file_name'])}"
      )
      inside = f"{_safe(item['title'], 'Song')}/{shown}"
      stem, dot, ending = inside.rpartition(".")
      number = 2
      while inside.lower() in used:
        inside = f"{stem} ({number}).{ending}" if dot else f"{ending} ({number})"
        number += 1
      used.add(inside.lower())
      archive.write(path, inside)
  stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
  return {
    "path": str(zip_path), "name": f"planning-center-songs-{stamp}.zip", "content_type": "application/zip",
    "keep": False, "items": len(found), "cached": cached, "fetched": fetched, "problems": problems,
  }


def _single_name(item: dict) -> str:
  """The name a file downloaded alone is saved as: "Title - Arrangement - file.pdf" (or "- Lyrics.txt")."""
  start = f"{_safe(item['title'], 'Song')} - {_safe(item['arrangement'], 'Arrangement')}"
  if item["source"] == "text":
    return f"{start} - {KIND_NAMES[item['kind']]}.txt"
  return f"{start} - {_safe(item['file_name'])}"


def _content_type(item: dict) -> str:
  if item["source"] == "text":
    return "text/plain; charset=utf-8"
  given = (item.get("content_type") or "").strip()
  if re.fullmatch(r"[\w.+-]+/[\w.+-]+", given):
    return given
  return mimetypes.guess_type(item.get("file_name") or "")[0] or "application/octet-stream"


def _remove_old_zips() -> None:
  folder = CACHE_FOLDER / "zips"
  if not folder.is_dir():
    return
  limit = datetime.now(timezone.utc).timestamp() - ZIP_KEEP_SECONDS
  for path in folder.glob("*.zip"):
    try:
      if path.stat().st_mtime < limit:
        path.unlink()
    except OSError:
      pass


# The Sync songs button: in the background, its progress and result kept in STATUS_FILE.

def _write_status(status: dict) -> None:
  STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
  waiting = STATUS_FILE.with_suffix(".tmp")
  waiting.write_text(json.dumps(status))
  os.replace(waiting, STATUS_FILE)


def _read_status() -> dict:
  try:
    return json.loads(STATUS_FILE.read_text())
  except (OSError, ValueError):
    return {}


def is_running() -> bool:
  with connect() as connection:
    free = connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]
    if free:
      connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return not free


def status() -> dict:
  """{state: none|running|finished|failed, started_at, finished_at, started_by, summary, problems, error}, and while
  running progress: {step: songs|arrangements|plans, done, total}."""
  found = _read_status()
  if not found:
    return {"state": "none"}
  if found.get("state") == "running" and not is_running():
    try:
      age = (datetime.now(timezone.utc) - datetime.fromisoformat(found.get("started_at") or "")).total_seconds()
    except ValueError:
      age = STARTING_SECONDS + 1
    if age > STARTING_SECONDS:
      found = {**found, "state": "failed", "error": "The sync stopped before it finished; press Sync songs again."}
  return found


def start_in_background(started_by: str) -> dict:
  if not planning_center.is_configured():
    raise SongsProblem("Planning Center is not set up (Site settings, Planning Center).")
  if is_running():
    raise SongsProblem("The songs are being synced already.")
  _write_status({"state": "running", "started_at": datetime.now(timezone.utc).isoformat(), "started_by": started_by})
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log_file:
    process = subprocess.Popen(
      [sys.executable, str(ML_DIRECTORY / "scripts" / "manage_planning_center_songs.py"), "run-sync"],
      cwd=str(ML_DIRECTORY), stdin=subprocess.PIPE, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
    )
  process.stdin.write(json.dumps({"started_by": started_by}).encode())
  process.stdin.close()
  return status()


def run_in_background(started_by: str) -> None:
  started = _read_status()
  base = {"started_at": started.get("started_at") or datetime.now(timezone.utc).isoformat(), "started_by": started_by}
  # Within Planning Center's request limit (shared with the site's pages), as the sync does.
  planning_center.set_pace(40, 20)
  written = {"at": 0.0}

  def progress(step: str, done: int, total: int) -> None:
    # Kept in the status for the page, at most every 2 seconds (and at each step's first and last).
    now = time.monotonic()
    if done not in (1, total) and now - written["at"] < PROGRESS_SECONDS:
      return
    written["at"] = now
    _write_status({**base, "state": "running", "progress": {"step": step, "done": done, "total": total}})

  try:
    result = sync_songs(progress)
  except SongsProblem as problem:
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": str(problem)})
    return
  except Exception:
    log.exception("The Planning Center songs sync failed.")
    _write_status({**base, "state": "failed", "finished_at": datetime.now(timezone.utc).isoformat(), "error": "Something went wrong; it is in the server's log."})
    return
  _write_status({
    **base, "state": "finished", "finished_at": datetime.now(timezone.utc).isoformat(), "counts": result["counts"],
    "problems": result["problems"][:50], "summary": summary(result),
  })
