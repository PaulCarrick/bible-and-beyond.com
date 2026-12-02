"""Voice calls through Telnyx (added 2026-12-02 at the owner's request): the site rings a number and reads words
aloud with Telnyx's computer voice.

How a call goes (Telnyx Call Control, API v2):
1. place_call() keeps a row in voice_calls (what to say, the number encrypted) and asks Telnyx to ring the number
   from the voice number on the Site settings screen, through the voice application there (its connection id).
   The row's random token goes with the call as its client_state.
2. Telnyx posts each event of the call to POST /voice/webhook (signed with the same public key as the texts;
   handle_webhook). When the call is answered the words are read, followed by "Press 1 to hear this again" (a
   gather: at most MAXIMUM_PLAYS readings). Any other key, or none, ends the call politely.
3. When the call ends its result is kept on the row (answered, no answer, busy ...).

Someone calling the voice number hears "please hold" while the admin pages listening for calls ring (Answer calls);
if none answers, or none is listening, they are asked to leave a message after the tone, which is kept as a
voicemail (voicemail.py).

Calls are placed from the Drupal admin only (the owner's request, 2026-12-02): a Call action beside a person on
Site users, Scheduled tasks and a group's members, where the administrator types the words (call_target, call_person,
scripts/manage_calls.py). A person is called at any phone on their account, whether or not they chose texts (the
owner's rule: texts and calls are separate). scripts/place_test_call.py places a test call.

Live calls (added the same day): the Call box also has Talk now, where the administrator talks to the person from
the browser (Telnyx's WebRTC kit, js/vendor in the Drupal module). The browser logs in to Telnyx with a short-lived
token (webrtc_token) made for a telephony credential the site keeps on the Credential connection named on the Site
settings screen; the connection's user name and password never reach the browser.

The voice number and application id are on the Drupal Site settings screen (service_settings.py), with the
Telnyx API key and public key of the texts; with any of them missing, no call is placed. OUTGOING_CALLS=off in
.env stops every call (for a test copy).
"""

import base64
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx

import pii
from search import connect
from service_settings import get_setting
from site_settings import get_public_settings
from sms import texting_number
import voicemail

logger = logging.getLogger("voice")

TELNYX_CALLS = "https://api.telnyx.com/v2/calls"
TIMEOUT_SECONDS = 15
# How long the phone rings before Telnyx gives up.
RING_SECONDS = 30
# How many times the words may be read (the first time and up to two "press 1" repeats).
MAXIMUM_PLAYS = 3
# Longest words a call reads; longer ones are cut.
WORDS_LIMIT = 2000
KEEP_DAYS = 30
# Telnyx speaks with Amazon Polly's neural Salli voice (the owner's choice, 2026-12-02; was Telnyx's basic "female").
VOICE = "AWS.Polly.Salli-Neural"
LANGUAGE = "en-US"
# client_state of an inbound call (someone ringing the voice number): answered, then holding while the admin
# pages that listen for calls ring, the leg to them ("transfer:<the caller's call id>"), and the closing message.
INBOUND_STATE = "inbound"
HOLD_STATE = "hold"
TRANSFER_PREFIX = "transfer:"
CLOSING_STATE = "inbound-bye"
# How long the admin pages ring before the caller hears that no one is available.
RING_ADMINS_SECONDS = 25
# Callers whose call an admin page answered (the caller's call id -> when), so its end plays no message.
_answered_in_browser: dict[str, float] = {}
# Calls being transferred to the admin pages: the call's session id -> the caller's call id. The leg to the admin
# pages may come without its client_state, so its events are matched by session (found 2026-12-02).
_transfers: dict[str, str] = {}
# The number of each caller while their call lasts (the caller's call id -> (their number, when)), for the admin
# pages and for a voicemail they leave.
_callers: dict[str, tuple[str, float]] = {}
# Voicemail (voicemail.py, 2026-12-02): the prompt, then the recording; callers who hung up while recording.
VOICEMAIL_PROMPT_STATE = "voicemail-prompt"
RECORDING_STATE = "recording"
_hung_up: dict[str, float] = {}
WITH_ADMINS_STATE = "with-admins"


class CallNotPlaced(Exception):
  """A call could not be placed; the text says why and is fit to show an administrator."""


def is_configured() -> bool:
  return (
    bool(get_setting("telnyx_api_key") and get_setting("telnyx_voice_number") and get_setting("telnyx_voice_app_id"))
    and os.environ.get("OUTGOING_CALLS", "on") != "off"
  )


def _headers() -> dict:
  return {"Authorization": f"Bearer {get_setting('telnyx_api_key')}"}


def _state(value: str) -> str:
  return base64.b64encode(value.encode()).decode()


def _read_state(value: str | None) -> str:
  try:
    return base64.b64decode(value or "").decode()
  except (ValueError, UnicodeDecodeError):
    return ""


def _command(call_control_id: str, action: str, body: dict | None = None) -> bool:
  """One Call Control command (answer, speak, gather_using_speak, hangup). True when Telnyx took it."""
  try:
    response = httpx.post(
      f"{TELNYX_CALLS}/{call_control_id}/actions/{action}", headers=_headers(), json=body or {}, timeout=TIMEOUT_SECONDS,
    )
  except httpx.HTTPError as problem:
    logger.error("Call command %s failed: %s", action, type(problem).__name__)
    return False
  if response.status_code >= 300:
    logger.error("Call command %s refused: Telnyx answered %s", action, response.status_code)
    return False
  return True


def _closed(number: str) -> bool:
  """Whether the number belongs only to closed accounts (never called, as never texted)."""
  with connect() as connection:
    return bool(connection.execute(
      "SELECT bool_and(disabled_at IS NOT NULL) FROM users WHERE sms_number_lookup = %s OR phone_lookup = %s OR login_phone_lookup = %s",
      (pii.phone_lookup(number),) * 3,
    ).fetchone()[0])


def place_call(phone: str, words: str, purpose: str = "", user_id: int | None = None, caller: str = "") -> int:
  """Rings a US or Canadian number and reads the words when it is answered, after "This is a message from <caller>
  at <site>" (or from the site). Returns the call's row id; raises CallNotPlaced when it cannot be placed."""
  if not is_configured():
    raise CallNotPlaced("Voice calls are not set up on this site (the voice number, the application id or the Telnyx API key is missing, or OUTGOING_CALLS is off).")
  number = texting_number(phone)
  if number is None:
    raise CallNotPlaced("Calls can only go to a US or Canadian number with its area code.")
  if _closed(number):
    raise CallNotPlaced("That number belongs to a closed account.")
  words = " ".join((words or "").split())
  if not words:
    raise CallNotPlaced("There is nothing to say.")
  if len(words) > WORDS_LIMIT:
    words = words[: WORDS_LIMIT - 1].rstrip() + "…"
  title = get_public_settings()["title"]
  caller = " ".join((caller or "").split())[:100]
  words = (f"This is a message from {caller} at {title}. " if caller else f"This is a message from {title}. ") + words
  token = secrets.token_urlsafe(24)
  with connect() as connection:
    connection.execute("DELETE FROM voice_calls WHERE created_at < %s", (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS),))
    call_id = connection.execute(
      """
      INSERT INTO voice_calls (token, user_id, to_number, to_lookup, words, purpose)
      VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
      """,
      (token, user_id, pii.encrypt(number), pii.phone_lookup(number), words, purpose[:100]),
    ).fetchone()[0]
  call = {
    "connection_id": get_setting("telnyx_voice_app_id"),
    "to": number,
    "from": get_setting("telnyx_voice_number"),
    "client_state": _state(token),
    "timeout_secs": RING_SECONDS,
  }
  try:
    response = httpx.post(TELNYX_CALLS, headers=_headers(), json=call, timeout=TIMEOUT_SECONDS)
  except httpx.HTTPError as problem:
    _finish(token, "failed", f"Telnyx could not be reached ({type(problem).__name__}).")
    raise CallNotPlaced("Telnyx could not be reached.") from problem
  if response.status_code >= 300:
    try:
      details = "; ".join(str(error.get("detail") or error.get("title")) for error in response.json().get("errors", []))
    except ValueError:
      details = ""
    _finish(token, "failed", f"Telnyx answered {response.status_code}: {details}"[:500])
    logger.error("Call not placed: Telnyx answered %s", response.status_code)
    raise CallNotPlaced(f"Telnyx refused the call ({response.status_code}{': ' + details if details else ''}).")
  call_control_id = ((response.json() or {}).get("data") or {}).get("call_control_id")
  with connect() as connection:
    connection.execute("UPDATE voice_calls SET call_control_id = %s, status = 'ringing' WHERE token = %s", (call_control_id, token))
  return call_id


def _finish(token: str, status: str, result: str) -> None:
  with connect() as connection:
    connection.execute(
      "UPDATE voice_calls SET status = %s, result = %s, ended_at = now() WHERE token = %s AND ended_at IS NULL",
      (status, result, token),
    )


def _call_for(token: str):
  with connect() as connection:
    return connection.execute("SELECT id, words, plays FROM voice_calls WHERE token = %s", (token,)).fetchone()


def _read_words(call_control_id: str, token: str) -> bool:
  """Reads the call's words, then asks for 1 to hear them again (unless that was the last reading)."""
  row = _call_for(token)
  if row is None:
    return _command(call_control_id, "hangup")
  _, words, plays = row
  with connect() as connection:
    connection.execute("UPDATE voice_calls SET plays = plays + 1, status = 'answered' WHERE token = %s", (token,))
  opening = ""
  if plays + 1 >= MAXIMUM_PLAYS:
    return _command(call_control_id, "speak", {
      "payload": f"{opening}{words} Goodbye.", "voice": VOICE, "language": LANGUAGE, "client_state": _state(f"bye:{token}"),
    })
  return _command(call_control_id, "gather_using_speak", {
    "payload": f"{opening}{words} To hear this again, press 1. Otherwise you may hang up.",
    "voice": VOICE, "language": LANGUAGE, "valid_digits": "0123456789*#",
    "minimum_digits": 1, "maximum_digits": 1, "timeout_millis": 8000, "client_state": _state(token),
  })


def handle_webhook(body: bytes) -> str:
  """Acts on one event of a call. Returns what was done (for the tests)."""
  try:
    event = json.loads(body)["data"]
  except (ValueError, KeyError, TypeError):
    return "ignored"
  kind = event.get("event_type") or ""
  payload = event.get("payload") or {}
  call_control_id = payload.get("call_control_id") or ""
  state = _read_state(payload.get("client_state"))
  if not call_control_id:
    return "ignored"

  # Someone ringing the voice number (2026-12-02): answer; when admin pages can take calls, ask them to hold and ring
  # every admin page listening for calls (Answer calls, js/incoming-calls.js), else say the number only places calls.
  if kind == "call.initiated" and payload.get("direction") == "incoming":
    if payload.get("from"):
      _callers[call_control_id] = (str(payload["from"])[:20], time.time())
    _command(call_control_id, "answer", {"client_state": _state(INBOUND_STATE)})
    return "answering"
  title = get_public_settings()["title"]
  if state == INBOUND_STATE and kind == "call.answered":
    if _browser_address() is not None:
      _say(call_control_id, f"Thank you for calling {title}. Please hold while we connect you.", HOLD_STATE)
      return "holding"
    _ask_for_message(call_control_id, f"Thank you for calling {title}. ")
    return "voicemail"
  if state == HOLD_STATE and kind == "call.speak.ended":
    address = _browser_address()
    if payload.get("call_session_id"):
      _transfers[payload["call_session_id"]] = call_control_id
    # The admin pages see the site's number as the caller, so the caller's own number goes as the display name.
    caller_number = re.sub(r"[^0-9+]", "", _callers.get(call_control_id, ("", 0))[0])
    if address and _command(call_control_id, "transfer", {
      "to": address, "timeout_secs": RING_ADMINS_SECONDS, **({"from_display_name": caller_number} if caller_number else {}),
      "client_state": _state(WITH_ADMINS_STATE), "target_leg_client_state": _state(TRANSFER_PREFIX + call_control_id),
    }):
      return "ringing the admin pages"
    _ask_for_message(call_control_id)
    return "nobody to ring"
  # The leg ringing the admin pages: by its own state, else by its session when it came without one.
  session_caller = _transfers.get(payload.get("call_session_id") or "")
  if not state.startswith(TRANSFER_PREFIX) and not state and session_caller and session_caller != call_control_id:
    state = TRANSFER_PREFIX + session_caller
  if state == WITH_ADMINS_STATE or (state.startswith(TRANSFER_PREFIX) and state[len(TRANSFER_PREFIX):] == call_control_id):
    # The caller's own leg while (or after) the admin pages ring: only its end matters.
    if kind == "call.hangup":
      _answered_in_browser.pop(call_control_id, None)
      _transfers.pop(payload.get("call_session_id") or "", None)
      return "caller hung up"
    return "ignored"
  if state.startswith(TRANSFER_PREFIX):
    caller_call = state[len(TRANSFER_PREFIX):]
    if kind == "call.answered":
      _answered_in_browser[caller_call] = time.time()
      return "answered in a browser"
    if kind == "call.hangup":
      if _answered_in_browser.pop(caller_call, None) is not None:
        return "ended"
      # Nobody answered (or no admin page was listening): the caller is still on the line and may leave a message.
      _ask_for_message(caller_call)
      return "nobody answered"
    return "ignored"
  # Voicemail: after the prompt, record (with a tone); when the recording is saved, keep it, and thank a caller who
  # is still on the line (the recording stopped at its length).
  if state == VOICEMAIL_PROMPT_STATE and kind == "call.speak.ended":
    _command(call_control_id, "record_start", {
      "format": "mp3", "channels": "single", "play_beep": True,
      "max_length": voicemail.MAXIMUM_SECONDS, "timeout_secs": 0, "client_state": _state(RECORDING_STATE),
    })
    return "recording"
  if state == RECORDING_STATE:
    if kind == "call.hangup":
      _hung_up[call_control_id] = time.time()
      return "caller hung up"
    if kind == "call.recording.saved":
      number = _callers.pop(call_control_id, ("", 0))[0]
      kept = voicemail.save_recording(payload, number)
      if _hung_up.pop(call_control_id, None) is None:
        _say(call_control_id, "Thank you. Your message has been recorded. Goodbye.", CLOSING_STATE)
      return "voicemail kept" if kept else "voicemail not kept"
    return "ignored"
  if state in (INBOUND_STATE, CLOSING_STATE, VOICEMAIL_PROMPT_STATE):
    if kind == "call.speak.ended":
      _command(call_control_id, "hangup")
      return "hung up"
    if kind == "call.hangup":
      _answered_in_browser.pop(call_control_id, None)
      _callers.pop(call_control_id, None)
    return "ignored"

  token = state.removeprefix("bye:")
  if not token:
    return "ignored"
  if kind == "call.answered":
    _read_words(call_control_id, token)
    return "reading"
  if kind == "call.gather.ended":
    if (payload.get("digits") or "") == "1":
      _read_words(call_control_id, token)
      return "reading again"
    _command(call_control_id, "speak", {"payload": "Goodbye.", "voice": VOICE, "language": LANGUAGE, "client_state": _state(f"bye:{token}")})
    return "goodbye"
  if kind == "call.speak.ended" and state.startswith("bye:"):
    _command(call_control_id, "hangup")
    return "hung up"
  if kind == "call.hangup":
    cause = payload.get("hangup_cause") or "unknown"
    row = _call_for(token)
    answered = row is not None and row[2] > 0
    _finish(token, "done" if answered else "not answered", f"Ended: {cause}")
    return "ended"
  return "ignored"


def call_result(call_id: int) -> dict | None:
  """How a call went (for the test script)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT status, result, plays, created_at, ended_at FROM voice_calls WHERE id = %s", (call_id,)
    ).fetchone()
  if row is None:
    return None
  status, result, plays, created_at, ended_at = row
  return {"status": status, "result": result, "plays": plays, "created_at": created_at.isoformat(), "ended_at": ended_at.isoformat() if ended_at else None}


# --- calls from the Drupal admin ------------------------------------------------------------------------


def _account_number(connection, user_id: int) -> tuple[str, str | None, str]:
  """(name, the number to call, why not) for a site account: its texting number, else the phone it logs in with,
  else the phone on the account."""
  row = connection.execute(
    "SELECT first_name, last_name, sms_number, login_phone, phone, disabled_at FROM users WHERE id = %s", (user_id,)
  ).fetchone()
  if row is None:
    raise CallNotPlaced("That site account no longer exists.")
  first, last, *phones, disabled_at = row
  name = " ".join(part for part in (first, last) if part) or "this member"
  if disabled_at is not None:
    return name, None, "Their account is closed."
  for phone in phones:
    number = texting_number(pii.decrypt(phone) or "")
    if number:
      return name, number, ""
  return name, None, "Their account has no US or Canadian phone number."


def call_target(user_id: int | None = None, group_id: int | None = None, member_id: int | None = None, voicemail_id: int | None = None) -> dict:
  """Who a Call goes to: a site account, or a member of a group (an account, or a contact with a phone).
  {name, number (written +1 (555) 123-4567, or ""), reason (why they cannot be called, or "")}."""
  with connect() as connection:
    if voicemail_id is not None:
      # Call back someone who left a voicemail: their number, and their name when it is on a site account.
      try:
        number = texting_number(voicemail.number_of(voicemail_id))
      except voicemail.VoicemailProblem as problem:
        raise CallNotPlaced(str(problem)) from problem
      name = caller_name(number or "") or "the caller"
      reason = "" if number else "Their number is not a US or Canadian number."
    elif member_id is not None:
      row = connection.execute(
        "SELECT user_id, name, phone FROM group_members WHERE id = %s AND group_id = %s", (member_id, group_id)
      ).fetchone()
      if row is None:
        raise CallNotPlaced("That member is not in the group (they may have been removed).")
      member_user, member_name, member_phone = row
      if member_user is not None:
        name, number, reason = _account_number(connection, member_user)
        user_id = member_user
      else:
        name = member_name or "this contact"
        number = texting_number(pii.decrypt(member_phone) or "")
        reason = "" if number else "They have no US or Canadian phone number."
    elif user_id is not None:
      name, number, reason = _account_number(connection, user_id)
    else:
      raise CallNotPlaced("No one to call.")
  if not reason and not is_configured() and not webrtc_is_configured():
    reason = "Voice calls are not set up on this site (Site settings, Telnyx voice calls)."
  return {
    "name": name, "number": _formatted(number), "reason": reason, "user_id": user_id, "_number": number,
    # Which ways the call can be made: the computer voice reading words, or the administrator talking (WebRTC).
    "can_read": is_configured(), "can_talk": webrtc_is_configured(),
  }


def _formatted(number: str | None) -> str:
  return f"+1 ({number[2:5]}) {number[5:8]}-{number[8:]}" if number else ""


def call_person(words: str, caller: str, sent_by: str, user_id: int | None = None, group_id: int | None = None, member_id: int | None = None, voicemail_id: int | None = None) -> dict:
  """Places an administrator's call to a site account, a group member or someone who left a voicemail. Returns
  {call_id, name, number}."""
  target = call_target(user_id=user_id, group_id=group_id, member_id=member_id, voicemail_id=voicemail_id)
  if target["reason"]:
    raise CallNotPlaced(f"{target['name']} cannot be called: {target['reason']}")
  call_id = place_call(target["_number"], words, purpose=f"admin:{sent_by}"[:100], user_id=target["user_id"], caller=caller)
  return {"call_id": call_id, "name": target["name"], "number": target["number"]}


# --- live calls from the browser (WebRTC) -----------------------------------------------------------------

TELNYX_CREDENTIALS = "https://api.telnyx.com/v2/telephony_credentials"
_credential_lock = threading.Lock()


def _credential_file() -> Path:
  return Path(os.environ.get("WEBRTC_CREDENTIAL_FILE", Path(__file__).parent / "data" / "telnyx-webrtc.json"))


def webrtc_is_configured() -> bool:
  return (
    bool(get_setting("telnyx_api_key") and get_setting("telnyx_voice_number") and get_setting("telnyx_webrtc_connection_id"))
    and os.environ.get("OUTGOING_CALLS", "on") != "off"
  )


def _kept_credential(connection_id: str) -> str | None:
  try:
    kept = json.loads(_credential_file().read_text())
  except (OSError, ValueError):
    return None
  return kept.get("credential_id") if kept.get("connection_id") == connection_id else None


def _new_credential(connection_id: str) -> str:
  try:
    response = httpx.post(
      TELNYX_CREDENTIALS, headers=_headers(),
      json={"connection_id": connection_id, "name": "Site admin live calls"}, timeout=TIMEOUT_SECONDS,
    )
  except httpx.HTTPError as problem:
    raise CallNotPlaced("Telnyx could not be reached.") from problem
  if response.status_code >= 300:
    logger.error("Telephony credential not made: Telnyx answered %s", response.status_code)
    raise CallNotPlaced(f"Telnyx refused to make a login for live calls ({response.status_code}). Check the Credential connection id on Site settings.")
  data = response.json()["data"]
  _keep_credential(connection_id, data["id"], data.get("sip_username") or "")
  return data["id"]


def _keep_credential(connection_id: str, credential_id: str, sip_user_name: str) -> None:
  path = _credential_file()
  path.parent.mkdir(parents=True, exist_ok=True)
  descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
  with os.fdopen(descriptor, "w") as file:
    json.dump({"connection_id": connection_id, "credential_id": credential_id, "sip_username": sip_user_name}, file)


def _sip_user_name(connection_id: str) -> str:
  """The SIP user name of the site's telephony credential (made if needed; asked of Telnyx when not kept)."""
  credential_id = _kept_credential(connection_id) or _new_credential(connection_id)
  try:
    kept = json.loads(_credential_file().read_text())
  except (OSError, ValueError):
    kept = {}
  if kept.get("sip_username"):
    return kept["sip_username"]
  try:
    response = httpx.get(f"{TELNYX_CREDENTIALS}/{credential_id}", headers=_headers(), timeout=TIMEOUT_SECONDS)
  except httpx.HTTPError as problem:
    raise CallNotPlaced("Telnyx could not be reached.") from problem
  if response.status_code >= 300:
    raise CallNotPlaced(f"Telnyx did not give the credential's SIP user name ({response.status_code}).")
  user_name = response.json()["data"].get("sip_username") or ""
  if not user_name:
    raise CallNotPlaced("Telnyx's credential has no SIP user name.")
  _keep_credential(connection_id, credential_id, user_name)
  return user_name


def webrtc_token() -> dict:
  """A short-lived login for the browser's WebRTC kit, and the number its calls show: {token, caller_number}.
  The telephony credential is made once on the Credential connection and kept (data/telnyx-webrtc.json, mode
  600); a new one is made when the connection changes or Telnyx no longer knows it."""
  if not webrtc_is_configured():
    raise CallNotPlaced("Live calls are not set up on this site (Site settings, Telnyx voice calls: the voice number and the Credential connection id).")
  connection_id = get_setting("telnyx_webrtc_connection_id")
  with _credential_lock:
    credential_id = _kept_credential(connection_id) or _new_credential(connection_id)
    for attempt in (1, 2):
      try:
        response = httpx.post(f"{TELNYX_CREDENTIALS}/{credential_id}/token", headers=_headers(), timeout=TIMEOUT_SECONDS)
      except httpx.HTTPError as problem:
        raise CallNotPlaced("Telnyx could not be reached.") from problem
      if response.status_code == 404 and attempt == 1:
        credential_id = _new_credential(connection_id)
        continue
      break
  if response.status_code >= 300:
    logger.error("Live call token refused: Telnyx answered %s", response.status_code)
    raise CallNotPlaced(f"Telnyx refused the login for live calls ({response.status_code}).")
  return {"token": response.text.strip(), "caller_number": get_setting("telnyx_voice_number")}


# --- calls to the voice number, answered in the admin pages ----------------------------------------------


def _say(call_control_id: str, words: str, state: str) -> bool:
  return _command(call_control_id, "speak", {"payload": words, "voice": VOICE, "language": LANGUAGE, "client_state": _state(state)})


def _ask_for_message(call_control_id: str, opening: str = "") -> bool:
  """Asks the caller to leave a message; the recording starts when the words end (VOICEMAIL_PROMPT_STATE)."""
  return _say(
    call_control_id,
    f"{opening}No one is available to take your call right now. Please leave a message with your name and number "
    "after the tone. You have up to three minutes. Hang up when you are done.",
    VOICEMAIL_PROMPT_STATE,
  )


def _browser_address() -> str | None:
  """The SIP address that rings every admin page listening for calls (they log in with the site's telephony
  credential), or None when live calls are not set up. Old answered calls are forgotten here too."""
  cutoff = time.time() - 6 * 3600
  for remembered in (_answered_in_browser, _hung_up):
    for caller_call, at in list(remembered.items()):
      if at < cutoff:
        remembered.pop(caller_call, None)
  for caller_call, (_, at) in list(_callers.items()):
    if at < cutoff:
      _callers.pop(caller_call, None)
  if not webrtc_is_configured():
    return None
  try:
    with _credential_lock:
      user_name = _sip_user_name(get_setting("telnyx_webrtc_connection_id"))
  except CallNotPlaced as problem:
    logger.error("Incoming call not sent to the admin pages: %s", problem)
    return None
  return f"sip:{user_name}@sip.telnyx.com"


def caller_name(number: str) -> str:
  """The name on an open site account with this phone, for the admin page's "Incoming call from ..."; "" if none."""
  number = texting_number(number or "")
  if not number:
    return ""
  lookup = pii.phone_lookup(number)
  with connect() as connection:
    row = connection.execute(
      """
      SELECT first_name, last_name FROM users
      WHERE disabled_at IS NULL AND (sms_number_lookup = %s OR login_phone_lookup = %s OR phone_lookup = %s)
      ORDER BY id LIMIT 1
      """,
      (lookup, lookup, lookup),
    ).fetchone()
  return " ".join(part for part in (row or ()) if part)
