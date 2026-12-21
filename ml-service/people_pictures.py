"""Site users' pictures in the admin's lists (added 2026-12-21 at the owner's request: "Wherever any item in a list
... references a site user ... put the icon at the start of the line. If the user clicks the icon open the full image
(not the head shot) in an overlay. The image should be downloaded on demand and cached.").

Two things, both for the Drupal admin only (scripts/manage_pictures.py):

- small(user_ids): a small picture of each account's head shot (head_shots.py), SMALL_SIZE pixels square, as a data:
  address the admin page puts inline, so a list of people costs no extra requests. Each is made once from the head
  shot and kept in data/head-shots/small/<user id>-<version>.webp. Also whether a larger picture can be shown.
- photo(user_id): the file of the larger picture. For an account connected to Planning Center (while it is set up),
  the person's People photo as Planning Center serves it (up to 1,000 pixels on its longer side, a JPEG), fetched
  the first time it is asked for and kept in data/planning-center-photos/<user id>.jpg; it is looked up again after
  KEEP_DAYS, and fetched again only when Planning Center's address for it changed. Otherwise, or when Planning Center
  has no photo of them, the account's head shot (400 pixels; the file the member uploaded is never kept). None of it
  is in the backups: it is fetched again when needed.
"""

import base64
import io
import json
import logging
import os
import time
from pathlib import Path

import head_shots
import planning_center
import planning_center_photos
from search import connect

log = logging.getLogger(__name__)

SMALL_SIZE = 64
KEEP_DAYS = 7
MOST_USERS = 2000


class PictureProblem(Exception):
  """No picture can be shown; the text says why."""


def photos_folder() -> Path:
  return Path(os.environ.get(
    "PLANNING_CENTER_PHOTOS_FOLDER", Path(__file__).resolve().parent / "data" / "planning-center-photos",
  ))


def _small_path(user_id: int, version: int) -> Path:
  return head_shots.folder() / "small" / f"{int(user_id)}-{int(version)}.webp"


def _make_small(user_id: int, version: int) -> bytes | None:
  target = _small_path(user_id, version)
  if target.is_file():
    return target.read_bytes()
  source = head_shots.path_for(user_id)
  if not source.is_file():
    return None
  from PIL import Image

  with Image.open(source) as picture:
    picture = picture.convert("RGB")
    picture.thumbnail((SMALL_SIZE, SMALL_SIZE), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    picture.save(output, "WEBP", quality=80)
  data = output.getvalue()
  try:
    target.parent.mkdir(parents=True, exist_ok=True)
    for older in target.parent.glob(f"{int(user_id)}-*.webp"):
      older.unlink(missing_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
  except OSError:
    pass
  return data


def small(user_ids) -> dict:
  """{user id (as text): {"picture": data: address or None, "photo": whether a larger picture may be shown}} for
  each account of `user_ids` (unknown ids are left out)."""
  ids = sorted({int(each) for each in user_ids if str(each).strip().isdigit() and int(each) > 0})[:MOST_USERS]
  if not ids:
    return {}
  with connect() as connection:
    rows = connection.execute(
      "SELECT id, head_shot_version, planning_center_person_id IS NOT NULL FROM users WHERE id = ANY(%s)", (ids,),
    ).fetchall()
  pictures = {}
  planning_center_set_up = planning_center.is_configured()
  for user_id, version, connected in rows:
    picture = None
    if version:
      try:
        data = _make_small(user_id, version)
      except Exception as problem:  # noqa: BLE001 (a picture must never stop a list)
        log.warning("The small picture of account %s could not be made (%s).", user_id, type(problem).__name__)
        data = None
      if data:
        picture = "data:image/webp;base64," + base64.b64encode(data).decode("ascii")
    pictures[str(user_id)] = {
      "picture": picture,
      "photo": bool(picture) or bool(connected and planning_center_set_up),
    }
  return pictures


def _record_path(user_id: int) -> Path:
  return photos_folder() / f"{int(user_id)}.json"


def _photo_path(user_id: int) -> Path:
  return photos_folder() / f"{int(user_id)}.jpg"


def _kept(user_id: int) -> dict:
  try:
    return json.loads(_record_path(user_id).read_text())
  except (OSError, ValueError):
    return {}


def _keep(user_id: int, avatar: str, data: bytes | None) -> None:
  folder = photos_folder()
  folder.mkdir(parents=True, exist_ok=True)
  if data is not None:
    temporary = _photo_path(user_id).with_suffix(".tmp")
    temporary.write_bytes(data)
    temporary.replace(_photo_path(user_id))
  elif not avatar:
    _photo_path(user_id).unlink(missing_ok=True)
  _record_path(user_id).write_text(json.dumps({"avatar": avatar, "checked_at": time.time()}))


def _media_type(data: bytes) -> str | None:
  if data.startswith(b"\xff\xd8\xff"):
    return "image/jpeg"
  if data.startswith(b"\x89PNG\r\n\x1a\n"):
    return "image/png"
  if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
    return "image/webp"
  if data[:6] in (b"GIF87a", b"GIF89a"):
    return "image/gif"
  return None


def _planning_center_photo(user_id: int, person_id: str) -> Path | None:
  """The kept Planning Center photo of the account, fetched or looked up again when needed; None when Planning
  Center has none."""
  kept = _kept(user_id)
  photo = _photo_path(user_id)
  fresh = kept and time.time() - float(kept.get("checked_at") or 0) < KEEP_DAYS * 86400
  if fresh:
    return photo if kept.get("avatar") and photo.is_file() else None
  try:
    answer = planning_center.get(f"people/v2/people/{int(person_id)}")
    avatar = ((answer.get("data") or {}).get("attributes") or {}).get("avatar") or ""
    if not planning_center_photos.is_photo(avatar):
      _keep(user_id, "", None)
      return None
    avatar = avatar.strip()
    if avatar == kept.get("avatar") and photo.is_file():
      _keep(user_id, avatar, None)
      return photo
    data = planning_center_photos._download(avatar)
    if _media_type(data) is None:
      raise ValueError("Planning Center did not send a picture")
    _keep(user_id, avatar, data)
    return photo
  except Exception as problem:  # noqa: BLE001 (fall back to what is kept, else the head shot)
    log.warning("The Planning Center photo of account %s was not fetched (%s).", user_id, type(problem).__name__)
    return photo if kept.get("avatar") and photo.is_file() else None


def photo(user_id: int) -> dict:
  """{"path", "media_type"} of the larger picture of the account (see the module's notes)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT planning_center_person_id, head_shot_version FROM users WHERE id = %s", (int(user_id),),
    ).fetchone()
  if row is None:
    raise PictureProblem("That account was not found.")
  person_id, version = row
  if person_id and str(person_id).strip().isdigit() and planning_center.is_configured():
    path = _planning_center_photo(int(user_id), str(person_id).strip())
    if path is not None:
      media_type = _media_type(path.read_bytes()[:16])
      if media_type:
        return {"path": str(path), "media_type": media_type}
  if version and head_shots.path_for(user_id).is_file():
    return {"path": str(head_shots.path_for(user_id)), "media_type": "image/webp"}
  raise PictureProblem("There is no picture of this person.")


def remove(user_id: int) -> None:
  """Deletes what is kept of the account's pictures here (when the account is deleted)."""
  _photo_path(user_id).unlink(missing_ok=True)
  _record_path(user_id).unlink(missing_ok=True)
  small_folder = head_shots.folder() / "small"
  if small_folder.is_dir():
    for each in small_folder.glob(f"{int(user_id)}-*.webp"):
      each.unlink(missing_ok=True)
