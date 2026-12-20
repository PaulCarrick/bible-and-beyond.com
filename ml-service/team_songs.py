"""Team songs (added 2026-12-20 at the owner's request): members of a team whose "Can View Songs" box is ticked
(member_groups.can_view_songs, on Change the team; unticked to start, never synced with Planning Center) may view the
Planning Center songs on the site, from Team songs in the account menu: each song's arrangements with their lyrics,
chord charts and attachments, and the files and links on the songs of the last few and next few plans.

"It works similar to the admin page except they can't download, only view": the items are those of the Drupal page
Planning Center Songs (planning_center_songs.py), each shown in the page (text, PDF through PDF.js, pictures) or played
(audio and video, with the players' download hidden). Files a browser cannot show (Word, Finale and the like) are
listed as not viewable here and never served. A file is fetched from Planning Center the first time anyone opens it
and kept, as the admin page's downloads are (Planning Center records an "opened" activity; nothing else is written
there). Nothing of it shows while Planning Center is not set up."""

import mimetypes
from pathlib import Path

import planning_center
import planning_center_songs
from search import connect

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
IMAGE_ENDINGS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
AUDIO_ENDINGS = {
  ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav", ".ogg": "audio/ogg",
  ".oga": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
}
VIDEO_ENDINGS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
# Plain text, and ChordPro chord charts (plain text with chords in brackets).
TEXT_ENDINGS = (".txt", ".pro", ".cho", ".chopro", ".chordpro", ".crd")


class TeamSongsProblem(Exception):
  def __init__(self, message: str, status: int = 422):
    super().__init__(message)
    self.status = status


def may_view(user_id: int) -> bool:
  """Whether the account is in a team that may view songs (and Planning Center is set up)."""
  if not planning_center.is_configured():
    return False
  with connect() as connection:
    return bool(connection.execute(
      """SELECT EXISTS (SELECT 1 FROM group_members m JOIN member_groups g ON g.id = m.group_id
      JOIN users u ON u.id = m.user_id
      WHERE m.user_id = %s AND g.kind = 'team' AND g.can_view_songs AND u.disabled_at IS NULL)""",
      (user_id,),
    ).fetchone()[0])


def view_of(source: str, content_type: str, file_name: str) -> str | None:
  """How an item is shown: 'text', 'pdf', 'image', 'audio', 'video', or None when a browser cannot show it."""
  if source == "text":
    return "text"
  given = (content_type or "").lower().split(";")[0].strip()
  ending = Path((file_name or "").lower()).suffix
  if given == "application/pdf" or ending == ".pdf":
    return "pdf"
  if given in IMAGE_TYPES or ending in IMAGE_ENDINGS:
    return "image"
  if given.startswith("audio/") or ending in AUDIO_ENDINGS:
    return "audio"
  if given.startswith("video/") or ending in VIDEO_ENDINGS:
    return "video"
  if given == "text/plain" or ending in TEXT_ENDINGS:
    return "text"
  return None


def media_type_of(view: str, content_type: str, file_name: str) -> str:
  """The type an item is served as: only kinds a browser shows, never what Planning Center says unchecked."""
  given = (content_type or "").lower().split(";")[0].strip()
  ending = Path((file_name or "").lower()).suffix
  if view == "text":
    return "text/plain; charset=utf-8"
  if view == "pdf":
    return "application/pdf"
  if view == "image":
    return given if given in IMAGE_TYPES else IMAGE_ENDINGS.get(ending, "image/png")
  if view == "audio":
    return AUDIO_ENDINGS.get(ending) or (given if given.startswith("audio/") else "audio/mpeg")
  if view == "video":
    return VIDEO_ENDINGS.get(ending) or (given if given.startswith("video/") else "video/mp4")
  return mimetypes.guess_type(file_name or "")[0] or "application/octet-stream"


def _check(user_id: int) -> None:
  if not may_view(user_id):
    raise TeamSongsProblem("The songs are for members of teams that may view them.", 403)


def library(user_id: int) -> dict:
  """The songs for Team songs: {songs: [{id, title, author, arrangements: [{id, name, items: [{id, kind, kind_name,
  name, view}], links: [{label, url}]}]}], plan_files: [{id, label, view}], plan_links: [{label, url}]}."""
  _check(user_id)
  with connect() as connection:
    rows = connection.execute(
      """SELECT s.id, s.title, s.author, a.id, a.name, i.id, i.kind, i.source, i.file_name, i.content_type, i.key_name
      FROM planning_center_songs s
      JOIN planning_center_arrangements a ON a.song_ref = s.id
      LEFT JOIN planning_center_song_items i ON i.arrangement_ref = a.id AND i.attachment_id NOT LIKE '%-%'
      ORDER BY lower(s.title), s.id, lower(a.name), a.id, i.source DESC, i.key_name, lower(i.file_name), i.id"""
    ).fetchall()
    link_rows = connection.execute(
      """SELECT arrangement_ref, name, link_url, key_name FROM planning_center_arrangement_links
      ORDER BY key_name, lower(name), id"""
    ).fetchall()
    plan_rows = connection.execute(
      """SELECT id, source, plan_date, service_type, item_title, file_name, content_type, link_url
      FROM planning_center_plan_files ORDER BY plan_date NULLS LAST, lower(service_type), lower(item_title),
      lower(file_name), id"""
    ).fetchall()
  songs: list[dict] = []
  by_song: dict[int, dict] = {}
  by_arrangement: dict[int, dict] = {}
  kinds = planning_center_songs.KINDS
  for song_ref, title, author, arrangement_ref, arrangement, item_id, kind, source, file_name, content_type, key_name in rows:
    song = by_song.get(song_ref)
    if song is None:
      song = by_song[song_ref] = {"id": song_ref, "title": title, "author": author or "", "arrangements": []}
      songs.append(song)
    shown = by_arrangement.get(arrangement_ref)
    if shown is None:
      shown = by_arrangement[arrangement_ref] = {"id": arrangement_ref, "name": arrangement, "items": [], "links": []}
      song["arrangements"].append(shown)
    if item_id is not None:
      shown["items"].append({
        "id": str(item_id), "kind": kind, "kind_name": planning_center_songs.KIND_NAMES[kind],
        "name": planning_center_songs.KIND_NAMES[kind] if source == "text" else planning_center_songs.with_key(file_name, key_name),
        "view": view_of(source, content_type, file_name),
      })
  for arrangement_ref, name, link_url, key_name in link_rows:
    if arrangement_ref in by_arrangement:
      by_arrangement[arrangement_ref]["links"].append({"label": planning_center_songs.with_key(name, key_name), "url": link_url})
  for arrangement in by_arrangement.values():
    arrangement["items"].sort(key=lambda item: kinds.index(item["kind"]))
  plan_files, plan_links = [], []
  for plan_file_id, source, plan_date, service_type, item_title, file_name, content_type, link_url in plan_rows:
    label = planning_center_songs._plan_label(plan_date, service_type) + f" · {item_title}: {file_name}"
    if source == "file":
      plan_files.append({"id": f"p{plan_file_id}", "label": label, "view": view_of("attachment", content_type, file_name)})
    elif link_url:
      plan_links.append({"label": label, "url": link_url})
  return {"songs": songs, "plan_files": plan_files, "plan_links": plan_links}


def open_item(user_id: int, key: str) -> tuple[Path, str]:
  """The file of one item to show (the path in the cache, fetched from Planning Center the first time) and the type
  it is served as. Items a browser cannot show are never served."""
  _check(user_id)
  try:
    items = planning_center_songs._items_for([key])
  except planning_center_songs.SongsProblem as problem:
    raise TeamSongsProblem("That item is not on this site.", 404) from problem
  if not items:
    raise TeamSongsProblem("That item is not on this site.", 404)
  item = items[0]
  view = view_of(item["source"], item["content_type"], item["file_name"])
  if view is None:
    raise TeamSongsProblem("That file cannot be viewed here.", 404)
  try:
    path = planning_center_songs._fetch(item)
  except (planning_center_songs.SongsProblem, planning_center.PlanningCenterProblem) as problem:
    raise TeamSongsProblem(f"It could not be opened: {problem}", 502) from problem
  return path, media_type_of(view, item["content_type"], item["file_name"])
