"""Voicemail (added 2026-12-02 at the owner's request): someone who calls the site's voice number when no admin page
answers (or none is listening) is asked to leave a message after the tone (voice.py records it with Telnyx). The
recording is downloaded from Telnyx as soon as it is saved, kept as an MP3 in the voicemail folder (data/voicemail,
VOICEMAIL_FOLDER; never in a database; in the backup's Files part), and Telnyx's copy is deleted.

The Drupal "Voicemail" page lists the messages (newest first, with the caller's name when the number is on a site
account), plays them (Drupal reads the file itself), marks them heard, deletes them, and offers Call back
(scripts/manage_voicemail.py; voice.call_target(voicemail_id=...)).
"""

import logging
import os
import re
import secrets
from datetime import datetime
from pathlib import Path

import httpx

import pii
from search import connect
from service_settings import get_setting

logger = logging.getLogger("voicemail")

TELNYX_RECORDINGS = "https://api.telnyx.com/v2/recordings"
# The most a recording can be (Telnyx stops recording then); the voice prompt says three minutes.
MAXIMUM_SECONDS = 180
# A message shorter than this is someone hanging up at the tone: not kept.
SHORTEST_SECONDS = 2
DOWNLOAD_BYTES = 20 * 1024 * 1024
FILE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}\.mp3$")


class VoicemailProblem(Exception):
  """A message cannot be found or changed; the text says why and is fit to show an administrator."""


def folder() -> Path:
  return Path(os.environ.get("VOICEMAIL_FOLDER", Path(__file__).parent / "data" / "voicemail"))


def _seconds(started: str | None, ended: str | None) -> int:
  try:
    begin = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
    end = datetime.fromisoformat(str(ended).replace("Z", "+00:00"))
  except (TypeError, ValueError):
    return 0
  return max(0, round((end - begin).total_seconds()))


def save_recording(payload: dict, caller_number: str) -> int | None:
  """Keeps the recording of a call.recording.saved webhook as a voicemail. Returns its id, or None when there was
  nothing worth keeping (too short, no address, a failed download)."""
  urls = payload.get("recording_urls") or payload.get("public_recording_urls") or {}
  address = urls.get("mp3") if isinstance(urls, dict) else None
  seconds = _seconds(payload.get("recording_started_at"), payload.get("recording_ended_at"))
  if not address:
    logger.error("A voicemail came with no recording address.")
    return None
  if 0 < seconds < SHORTEST_SECONDS:
    _delete_from_telnyx(payload.get("call_session_id"))
    return None
  try:
    response = httpx.get(address, timeout=60, follow_redirects=True)
  except httpx.HTTPError as problem:
    logger.error("Voicemail not downloaded: %s", type(problem).__name__)
    return None
  if response.status_code >= 300 or not response.content or len(response.content) > DOWNLOAD_BYTES:
    logger.error("Voicemail not downloaded: Telnyx answered %s", response.status_code)
    return None
  name = secrets.token_urlsafe(18) + ".mp3"
  path = folder()
  path.mkdir(parents=True, exist_ok=True)
  file_path = path / name
  descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
  with os.fdopen(descriptor, "wb") as file:
    file.write(response.content)
  number = caller_number or str(payload.get("from") or "")
  with connect() as connection:
    voicemail_id = connection.execute(
      """
      INSERT INTO voicemails (from_number, from_lookup, call_session_id, file_name, duration_seconds)
      VALUES (%s, %s, %s, %s, %s) RETURNING id
      """,
      (pii.encrypt(number), pii.phone_lookup(number), payload.get("call_session_id"), name, seconds),
    ).fetchone()[0]
  _delete_from_telnyx(payload.get("call_session_id"))
  logger.info("Voicemail %s kept (%s seconds).", voicemail_id, seconds)
  return voicemail_id


def _delete_from_telnyx(call_session_id: str | None) -> None:
  """Deletes Telnyx's copies of a call's recordings, so a message is kept only here."""
  if not call_session_id or not get_setting("telnyx_api_key"):
    return
  headers = {"Authorization": f"Bearer {get_setting('telnyx_api_key')}"}
  try:
    listing = httpx.get(TELNYX_RECORDINGS, headers=headers, params={"filter[call_session_id]": call_session_id}, timeout=15)
    for recording in (listing.json().get("data") or []) if listing.status_code < 300 else []:
      httpx.delete(f"{TELNYX_RECORDINGS}/{recording['id']}", headers=headers, timeout=15)
  except (httpx.HTTPError, ValueError, KeyError, TypeError) as problem:
    logger.warning("Telnyx's copy of a voicemail was not deleted: %s", type(problem).__name__)


def _caller(connection, number: str) -> str:
  """The name on an open site account with this phone ("" if none)."""
  lookup = pii.phone_lookup(number)
  row = connection.execute(
    """
    SELECT first_name, last_name FROM users
    WHERE disabled_at IS NULL AND (sms_number_lookup = %s OR login_phone_lookup = %s OR phone_lookup = %s)
    ORDER BY id LIMIT 1
    """,
    (lookup, lookup, lookup),
  ).fetchone()
  return " ".join(part for part in (row or ()) if part)


def _formatted(number: str) -> str:
  digits = re.sub(r"\D", "", number or "")
  if len(digits) == 11 and digits.startswith("1"):
    digits = digits[1:]
  return f"+1 ({digits[:3]}) {digits[3:6]}-{digits[6:]}" if len(digits) == 10 else (number or "unknown")


def _describe(connection, row) -> dict:
  voicemail_id, from_number, file_name, seconds, received_at, heard_at, heard_by = row
  number = pii.decrypt(from_number) or ""
  return {
    "id": voicemail_id,
    "number": _formatted(number),
    "name": _caller(connection, number) if number else "",
    "seconds": seconds,
    "received_at": received_at.isoformat(),
    "heard_at": heard_at.isoformat() if heard_at else None,
    "heard_by": heard_by,
    "file": str(folder() / file_name),
    "file_exists": (folder() / file_name).is_file(),
  }


COLUMNS = "id, from_number, file_name, duration_seconds, received_at, heard_at, heard_by"


def list_messages() -> dict:
  with connect() as connection:
    rows = connection.execute(f"SELECT {COLUMNS} FROM voicemails ORDER BY received_at DESC, id DESC LIMIT 500").fetchall()
    messages = [_describe(connection, row) for row in rows]
  return {"messages": messages, "new": sum(1 for message in messages if not message["heard_at"])}


def get_message(voicemail_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {COLUMNS} FROM voicemails WHERE id = %s", (voicemail_id,)).fetchone()
    if row is None:
      raise VoicemailProblem("That message no longer exists.")
    return _describe(connection, row)


def mark_heard(voicemail_id: int, heard_by: str) -> dict:
  with connect() as connection:
    connection.execute(
      "UPDATE voicemails SET heard_at = now(), heard_by = %s WHERE id = %s AND heard_at IS NULL",
      (heard_by[:100], voicemail_id),
    )
  return get_message(voicemail_id)


def delete(voicemail_id: int) -> dict:
  message = get_message(voicemail_id)
  with connect() as connection:
    connection.execute("DELETE FROM voicemails WHERE id = %s", (voicemail_id,))
  try:
    Path(message["file"]).unlink()
  except FileNotFoundError:
    pass
  return message


def number_of(voicemail_id: int) -> str:
  """The caller's number (+15551234567 form when it is one), for Call back."""
  with connect() as connection:
    row = connection.execute("SELECT from_number FROM voicemails WHERE id = %s", (voicemail_id,)).fetchone()
  if row is None:
    raise VoicemailProblem("That message no longer exists.")
  return pii.decrypt(row[0]) or ""
