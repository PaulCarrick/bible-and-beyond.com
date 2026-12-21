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
  return _library()


def _library(plan_id: str | None = None, plan_songs: list[tuple] | None = None) -> dict:
  """The library, or with plan_id only the songs of that plan (plan_songs: (song_id, arrangement_id, title) in the plan's
  order), each with only the plan's arrangement when it is known here, and only that plan's files and links."""
  song_filter, plan_filter, parameters, plan_parameters = "", "", [], []
  if plan_id is not None:
    song_filter = "WHERE s.song_id = ANY(%s)"
    parameters = [[song[0] for song in plan_songs or [] if song[0]]]
    plan_filter = "WHERE plan_id = %s"
    plan_parameters = [plan_id]
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT s.id, s.title, s.author, a.id, a.name, i.id, i.kind, i.source, i.file_name, i.content_type, i.key_name,
        s.song_id, a.arrangement_id
      FROM planning_center_songs s
      JOIN planning_center_arrangements a ON a.song_ref = s.id
      LEFT JOIN planning_center_song_items i ON i.arrangement_ref = a.id AND i.attachment_id NOT LIKE '%%-%%'
      {song_filter}
      ORDER BY lower(s.title), s.id, lower(a.name), a.id, i.source DESC, i.key_name, lower(i.file_name), i.id""",
      parameters,
    ).fetchall()
    link_rows = connection.execute(
      """SELECT arrangement_ref, name, link_url, key_name FROM planning_center_arrangement_links
      ORDER BY key_name, lower(name), id"""
    ).fetchall()
    plan_rows = connection.execute(
      f"""SELECT id, source, plan_date, service_type, item_title, file_name, content_type, link_url
      FROM planning_center_plan_files {plan_filter} ORDER BY plan_date NULLS LAST, lower(service_type), lower(item_title),
      lower(file_name), id""",
      plan_parameters,
    ).fetchall()
  songs: list[dict] = []
  by_song: dict[int, dict] = {}
  by_arrangement: dict[int, dict] = {}
  by_song_id: dict[str, dict] = {}
  by_arrangement_id: dict[str, dict] = {}
  kinds = planning_center_songs.KINDS
  for (song_ref, title, author, arrangement_ref, arrangement, item_id, kind, source, file_name, content_type, key_name,
       song_id, arrangement_id) in rows:
    song = by_song.get(song_ref)
    if song is None:
      song = by_song[song_ref] = {"id": song_ref, "title": title, "author": author or "", "arrangements": []}
      songs.append(song)
      by_song_id[song_id] = song
    shown = by_arrangement.get(arrangement_ref)
    if shown is None:
      shown = by_arrangement[arrangement_ref] = {"id": arrangement_ref, "name": arrangement, "items": [], "links": []}
      song["arrangements"].append(shown)
      by_arrangement_id[arrangement_id] = shown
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
  missing: list[str] = []
  if plan_id is not None:
    songs = _in_plan_order(by_song_id, by_arrangement_id, plan_songs or [], missing)
  plan_files, plan_links = [], []
  seen: set[tuple] = set()
  for plan_file_id, source, plan_date, service_type, item_title, file_name, content_type, link_url in plan_rows:
    label = planning_center_songs._plan_label(plan_date, service_type) + f" · {item_title}: {file_name}"
    # Planning Center can hold the same file twice on one item (two uploads with the same name): list it once.
    shown_as = (source, label, link_url if source != "file" else None)
    if shown_as in seen:
      continue
    seen.add(shown_as)
    if source == "file":
      plan_files.append({"id": f"p{plan_file_id}", "label": label, "view": view_of("attachment", content_type, file_name)})
    elif link_url:
      plan_links.append({"label": label, "url": link_url})
  answer = {"songs": songs, "plan_files": plan_files, "plan_links": plan_links}
  if plan_id is not None:
    answer["missing"] = missing
  return answer


def _in_plan_order(by_song_id: dict[str, dict], by_arrangement_id: dict[str, dict], plan_songs: list[tuple],
                   missing: list[str]) -> list[dict]:
  """The plan's songs in its order, each once, with only the arrangement the plan uses when it is here (else all of
  the song's). A song of the plan not in the library here is named in `missing`."""
  ordered, seen = [], set()
  for song_id, arrangement_id, title in plan_songs:
    song = by_song_id.get(song_id) if song_id else None
    if song is None:
      missing.append(title)
      continue
    if song["id"] in seen:
      continue
    seen.add(song["id"])
    chosen = by_arrangement_id.get(arrangement_id) if arrangement_id else None
    if chosen is not None and any(shown is chosen for shown in song["arrangements"]):
      song = {**song, "arrangements": [chosen]}
    ordered.append(song)
  return ordered


# --- the songs of one plan, from My schedule (the owner's request, 2026-12-21) ----------------------------------
# "For a team member that is scheduled on the date ... display the songs (in the exact same way) for the plan on that
# date", "Only if the user is in a group that has the [Can View Songs] flag" and "only for the position in that team
# that they are on": a Songs button on a My schedule item whose team (by its Planning Center team id) is a team with
# Can View Songs, for a member who may view songs; it opens Team songs with only that plan's songs.

def _ticked_team_ids(connection) -> list[str]:
  """The Planning Center team ids of the site's teams with Can View Songs (imported from, or linked to, by id)."""
  rows = connection.execute(
    """SELECT planning_center_team_id, linked_planning_center_team_id FROM member_groups
    WHERE kind = 'team' AND can_view_songs"""
  ).fetchall()
  return sorted({str(team_id) for row in rows for team_id in row if team_id})


def song_plans(user_id: int) -> dict[str, dict[int, str]]:
  """The plans whose songs the member may open from My schedule, by item: {"planning_center": {imported item id:
  plan id}, "site": {scheduled task id: plan id}}. Only items of a team with Can View Songs, and nothing for a
  member who may not view songs."""
  found: dict[str, dict[int, str]] = {"planning_center": {}, "site": {}}
  if not may_view(user_id):
    return found
  with connect() as connection:
    team_ids = _ticked_team_ids(connection)
    if not team_ids:
      return found
    for item_id, plan_id in connection.execute(
      """SELECT id, plan_id FROM planning_center_schedule_items
      WHERE user_id = %s AND plan_id <> '' AND planning_center_team_id = ANY(%s)""",
      (user_id, team_ids),
    ).fetchall():
      found["planning_center"][item_id] = str(plan_id)
    for task_id, plan_id in connection.execute(
      """SELECT scheduled_task_id, plan_id FROM planning_center_signups
      WHERE user_id = %s AND state = 'sent' AND scheduled_task_id IS NOT NULL AND coalesce(plan_id, '') <> ''
        AND team_id = ANY(%s)""",
      (user_id, team_ids),
    ).fetchall():
      found["site"][task_id] = str(plan_id)
  return found


def plan_library(user_id: int, plan_id: str) -> dict:
  """Team songs with only one plan's songs, in its order (the same shape as library, with "plan": {id, date,
  service_type} and "missing": the titles of the plan's songs not in the library here). Read again from Planning
  Center when it answers, else as the last songs sync kept it."""
  _check(user_id)
  plan_id = str(plan_id or "")
  if not plan_id.isdigit():
    raise TeamSongsProblem("That plan was not found.", 404)
  allowed = song_plans(user_id)
  if plan_id not in set(allowed["planning_center"].values()) | set(allowed["site"].values()):
    raise TeamSongsProblem("These songs are for the people scheduled on that plan in a team that may view songs.", 403)
  plan = _plan_songs(plan_id)
  answer = _library(plan_id, plan["songs"])
  answer["plan"] = {"id": plan_id, "date": plan["date"], "service_type": plan["service_type"]}
  return answer


def _plan_songs(plan_id: str) -> dict:
  """A plan's songs: {date (ISO or None), service_type, songs: [(song id, arrangement id, title)]}."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT service_type_id, service_type, plan_date, song_id, arrangement_id, item_title
      FROM planning_center_plan_songs WHERE plan_id = %s ORDER BY position""",
      (plan_id,),
    ).fetchall()
    known = connection.execute(
      """SELECT service_type_id, NULL::text, on_date FROM planning_center_signups
      WHERE plan_id = %s AND coalesce(service_type_id, '') <> '' LIMIT 1""",
      (plan_id,),
    ).fetchone()
    imported = connection.execute(
      "SELECT service_type_name, on_date FROM planning_center_schedule_items WHERE plan_id = %s LIMIT 1", (plan_id,),
    ).fetchone()
  service_type_id = (rows[0][0] if rows else "") or (known[0] if known else "")
  service_type = (rows[0][1] if rows else "") or (imported[0] if imported else "")
  plan_date = (rows[0][2] if rows else None) or (known[2] if known else None) or (imported[1] if imported else None)
  songs = [(row[3], row[4], row[5]) for row in rows]
  try:
    if not service_type_id:
      service_type_id, service_type = _find_service_type(plan_id, service_type)
    if service_type_id:
      items = planning_center.plan_song_items(service_type_id, plan_id)
      with connect() as connection:
        planning_center_songs.keep_plan_songs(connection, plan_id, service_type_id, service_type, plan_date, items)
      songs = [(item.get("song_id") or "", item.get("arrangement_id") or "", item.get("title") or "Song") for item in items]
  except planning_center.PlanningCenterProblem:
    pass  # Planning Center did not answer: the songs as the last songs sync kept them.
  return {"date": plan_date.isoformat() if plan_date else None, "service_type": service_type, "songs": songs}


def _find_service_type(plan_id: str, service_type: str) -> tuple[str, str]:
  """The service type a plan belongs to, asked of Planning Center one service type at a time ("", the name given,
  when none has it)."""
  for each in planning_center.service_types():
    try:
      planning_center.get(f"services/v2/service_types/{int(each['id'])}/plans/{int(plan_id)}")
    except planning_center.PlanningCenterProblem as problem:
      if problem.status == 404:
        continue
      raise
    return str(each["id"]), each.get("name") or service_type
  return "", service_type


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
