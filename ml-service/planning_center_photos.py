"""A member's picture from Planning Center (added 2026-12-18 at the owner's request: "on a user import, add the icon
if there isn't one set already").

When an account is imported from Planning Center (Site users' Import, and the sync when it makes an account or
connects one, or meets one connected before this was added), the person's People photo becomes the account's head
shot (head_shots.py), **only when the account has none**. Each account's photo is looked at once
(users.planning_center_picture_checked_at, migration 131), so a member who changes or removes their picture on My
account keeps their choice: it is never put back.

People gives each person an `avatar` address. Someone without a photo has one of Planning Center's stand-in pictures
(an outline or initials, at /static/ or named no_photo...), which are left alone. Only https addresses on
planningcenteronline.com are fetched (a redirect may go on to where Planning Center keeps the file). The picture is
squared and made WebP by head_shots.save, so nothing of the original file is kept. Anything that goes wrong is
logged by account number only and never stops the import.
"""

import logging
from urllib.parse import urlparse

import httpx

import head_shots
import planning_center
from search import connect

log = logging.getLogger(__name__)

MAX_BYTES = 8_000_000
TIMEOUT_SECONDS = 20
PLANNING_CENTER_HOST = "planningcenteronline.com"


def is_photo(address) -> bool:
  """Whether `avatar` is a real photo on Planning Center (not one of its stand-ins for people without one)."""
  if not isinstance(address, str) or not address.strip():
    return False
  parts = urlparse(address.strip())
  host = (parts.hostname or "").lower()
  if parts.scheme != "https" or not (host == PLANNING_CENTER_HOST or host.endswith("." + PLANNING_CENTER_HOST)):
    return False
  path = parts.path.lower()
  if "/static/" in path or "no_photo" in path or "no-photo" in path or path.endswith(".svg"):
    return False
  return True


def _state(user_id: int) -> tuple[bool, bool]:
  """(has a head shot, its People photo was looked at already)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT head_shot_version, planning_center_picture_checked_at FROM users WHERE id = %s", (user_id,),
    ).fetchone()
  return (bool(row and row[0]), bool(row and row[1])) if row else (True, True)


def _checked(user_id: int) -> None:
  with connect() as connection:
    connection.execute("UPDATE users SET planning_center_picture_checked_at = now() WHERE id = %s", (user_id,))


def _download(address: str) -> bytes:
  with httpx.stream(
    "GET", address.strip(), follow_redirects=True, timeout=TIMEOUT_SECONDS,
    headers={"User-Agent": planning_center.USER_AGENT},
  ) as response:
    if response.status_code != 200:
      raise ValueError(f"Planning Center answered {response.status_code}")
    if response.url.scheme != "https":
      raise ValueError("the picture was not sent over https")
    data = bytearray()
    for piece in response.iter_bytes():
      data += piece
      if len(data) > MAX_BYTES:
        raise ValueError("the picture is too large")
  return bytes(data)


def add_if_none(user_id: int, address) -> bool:
  """Makes the Planning Center photo at `address` the account's head shot when it has none and its photo was never
  looked at before. True when it did. The account is marked as looked at (planning_center_picture_checked_at)
  unless the picture could not be fetched, which is tried again next time."""
  if not user_id:
    return False
  try:
    has_picture, looked_at = _state(user_id)
    if looked_at:
      return False
    if has_picture or not is_photo(address):
      _checked(user_id)
      return False
    head_shots.save(user_id, _download(address), max_bytes=MAX_BYTES)
    _checked(user_id)
  except head_shots.HeadShotProblem as problem:
    # Not a picture the site can use: not asked again.
    log.warning("The Planning Center picture of account %s was not used (%s).", user_id, problem)
    _checked(user_id)
    return False
  except Exception as problem:  # noqa: BLE001 (a picture must never stop an import)
    log.warning("The Planning Center picture of account %s was not added (%s).", user_id, type(problem).__name__)
    return False
  return True


def add_for_person(user_id: int, person_id: str) -> bool:
  """add_if_none with the photo of the person in People (asked of Planning Center)."""
  if not user_id or not str(person_id or "").strip().isdigit():
    return False
  try:
    has_picture, looked_at = _state(user_id)
    if looked_at:
      return False
    if has_picture:
      _checked(user_id)
      return False
    answer = planning_center.get(f"people/v2/people/{int(str(person_id).strip())}")
  except Exception as problem:  # noqa: BLE001
    log.warning("The Planning Center picture of account %s was not looked up (%s).", user_id, type(problem).__name__)
    return False
  return add_if_none(user_id, ((answer.get("data") or {}).get("attributes") or {}).get("avatar"))
