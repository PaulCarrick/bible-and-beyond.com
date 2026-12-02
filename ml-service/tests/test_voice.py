"""Tests for voice calls (voice.py). Telnyx is faked: nothing is dialled. They use the real voice_calls table and
remove their own rows after."""

import base64
import json
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

import service_settings
import sms
import voice
from main import app
from search import connect
import groups
import pii_sql
import voicemail
from pathlib import Path

client = TestClient(app)
PRIVATE_KEY = Ed25519PrivateKey.generate()
PUBLIC_KEY = base64.b64encode(PRIVATE_KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
SETTINGS = {
  "telnyx_api_key": "KEY", "telnyx_public_key": PUBLIC_KEY,
  "telnyx_voice_number": "+12065550100", "telnyx_voice_app_id": "1234567890",
}
PURPOSE = "voice-test"
# The real sender: the fixture replaces voicemail.notify so a kept test message sends nothing.
REAL_NOTIFY = voicemail.notify


class FakeResponse:
  def __init__(self, status_code=200, body=None):
    self.status_code = status_code
    self._body = body or {}

  def json(self):
    return self._body


@pytest.fixture(autouse=True)
def telnyx(monkeypatch):
  requests = []

  def post(address, headers=None, json=None, timeout=None):
    requests.append((address, json))
    if address == voice.TELNYX_CALLS:
      return FakeResponse(200, {"data": {"call_control_id": "v3:call-1"}})
    return FakeResponse(200)

  monkeypatch.setattr(voice, "get_setting", lambda name: SETTINGS.get(name, ""))
  monkeypatch.setattr(sms, "get_setting", lambda name: SETTINGS.get(name, ""))
  monkeypatch.setattr(voice.httpx, "post", post)
  # No real drush or email from a kept voicemail.
  notified = []
  monkeypatch.setattr(voicemail, "notify", lambda voicemail_id: notified.append(voicemail_id) or 0)

  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM voice_calls WHERE purpose = %s OR purpose LIKE 'admin:voice-test%%'", (PURPOSE,))
      connection.execute("DELETE FROM member_groups WHERE owner_uid = 990077")
      connection.execute("DELETE FROM voicemails WHERE call_session_id = 'voice-test-session' OR call_session_id IS NULL AND duration_seconds IN (1, 41)")
      pii_sql.delete_users(connection, "%@voice-test.example")

  clear()
  yield requests
  clear()


def token_of(call_id):
  with connect() as connection:
    return connection.execute("SELECT token FROM voice_calls WHERE id = %s", (call_id,)).fetchone()[0]


def event(kind, state, **payload):
  return json.dumps({"data": {"event_type": kind, "payload": {
    "call_control_id": "v3:call-1", "client_state": base64.b64encode(state.encode()).decode(), **payload,
  }}}).encode()


def signed_post(body):
  timestamp = str(int(time.time()))
  signature = base64.b64encode(PRIVATE_KEY.sign(f"{timestamp}|".encode() + body)).decode()
  return client.post("/voice/webhook", content=body, headers={
    "telnyx-signature-ed25519": signature, "telnyx-timestamp": timestamp, "content-type": "application/json",
  })


def test_a_call_is_placed_from_the_voice_number_through_the_application(telnyx):
  call_id = voice.place_call("(206) 555-0123", "Your task is on Sunday.", purpose=PURPOSE)
  address, body = telnyx[0]
  assert address == voice.TELNYX_CALLS
  assert body["to"] == "+12065550123"
  assert body["from"] == "+12065550100"
  assert body["connection_id"] == "1234567890"
  assert base64.b64decode(body["client_state"]).decode() == token_of(call_id)
  with connect() as connection:
    stored = connection.execute("SELECT to_number, status FROM voice_calls WHERE id = %s", (call_id,)).fetchone()
  assert stored[0].startswith("pii1:")
  assert stored[1] == "ringing"


def test_calls_are_refused_when_not_set_up_or_to_another_country(monkeypatch):
  with pytest.raises(voice.CallNotPlaced):
    voice.place_call("+44 20 7946 0000", "Hello", purpose=PURPOSE)
  with pytest.raises(voice.CallNotPlaced):
    voice.place_call("(206) 555-0123", "   ", purpose=PURPOSE)
  monkeypatch.setenv("OUTGOING_CALLS", "off")
  with pytest.raises(voice.CallNotPlaced):
    voice.place_call("(206) 555-0123", "Hello", purpose=PURPOSE)


def test_a_refused_call_is_recorded(monkeypatch):
  monkeypatch.setattr(voice.httpx, "post", lambda *arguments, **keywords: FakeResponse(422, {"errors": [{"detail": "No outbound profile"}]}))
  with pytest.raises(voice.CallNotPlaced, match="No outbound profile"):
    voice.place_call("(206) 555-0123", "Hello", purpose=PURPOSE)
  with connect() as connection:
    status, result = connection.execute("SELECT status, result FROM voice_calls WHERE purpose = %s", (PURPOSE,)).fetchone()
  assert status == "failed" and "No outbound profile" in result


def test_the_words_are_read_when_answered_and_again_on_1_then_the_call_ends(telnyx):
  call_id = voice.place_call("(206) 555-0123", "Your task is on Sunday.", purpose=PURPOSE)
  token = token_of(call_id)
  assert signed_post(event("call.answered", token)).json() == {"done": "reading"}
  address, body = telnyx[-1]
  assert address.endswith("/actions/gather_using_speak")
  assert body["payload"].startswith("This is a message from ") and "Your task is on Sunday." in body["payload"] and "press 1" in body["payload"]
  assert signed_post(event("call.gather.ended", token, digits="1")).json() == {"done": "reading again"}
  # The third reading is the last: it says goodbye instead of offering another.
  signed_post(event("call.gather.ended", token, digits="1"))
  address, body = telnyx[-1]
  assert address.endswith("/actions/speak") and body["payload"].endswith("Goodbye.")
  assert signed_post(event("call.speak.ended", "bye:" + token)).json() == {"done": "hung up"}
  assert telnyx[-1][0].endswith("/actions/hangup")
  signed_post(event("call.hangup", "bye:" + token, hangup_cause="normal_clearing"))
  result = voice.call_result(call_id)
  assert result["status"] == "done" and result["plays"] == 3 and "normal_clearing" in result["result"]


def test_an_unanswered_call_is_recorded_as_not_answered():
  call_id = voice.place_call("(206) 555-0123", "Hello", purpose=PURPOSE)
  signed_post(event("call.hangup", token_of(call_id), hangup_cause="timeout"))
  assert voice.call_result(call_id)["status"] == "not answered"


def test_someone_calling_the_number_leaves_a_voicemail_when_no_admin_page_can_ring(telnyx, monkeypatch):
  monkeypatch.setattr(voicemail, "get_setting", lambda name: SETTINGS.get(name, ""))
  downloads = []

  def get(address, headers=None, params=None, timeout=None, follow_redirects=None):
    downloads.append(address)
    if address == voicemail.TELNYX_RECORDINGS:
      return FakeResponse(200, {"data": [{"id": "rec-1"}]})
    response = FakeResponse(200)
    response.content = b"ID3 fake mp3"
    return response

  deleted = []
  monkeypatch.setattr(voicemail.httpx, "get", get)
  monkeypatch.setattr(voicemail.httpx, "delete", lambda address, headers=None, timeout=None: deleted.append(address))
  body = json.dumps({"data": {"event_type": "call.initiated", "payload": {"call_control_id": "v3:in-1", "direction": "incoming", "from": "+12065550177"}}}).encode()
  assert signed_post(body).json() == {"done": "answering"}
  assert telnyx[-1][0].endswith("/actions/answer")
  assert signed_post(event("call.answered", voice.INBOUND_STATE)).json() == {"done": "voicemail"}
  assert "leave a message" in telnyx[-1][1]["payload"]
  assert signed_post(event("call.speak.ended", voice.VOICEMAIL_PROMPT_STATE)).json() == {"done": "recording"}
  address, recording = telnyx[-1]
  assert address.endswith("/actions/record_start") and recording["play_beep"] and recording["format"] == "mp3"
  saved = json.dumps({"data": {"event_type": "call.recording.saved", "payload": {
    "call_control_id": "v3:call-1", "call_session_id": "voice-test-session",
    "client_state": base64.b64encode(voice.RECORDING_STATE.encode()).decode(),
    "recording_urls": {"mp3": "https://recordings.example/one.mp3"},
    "recording_started_at": "2026-12-02T20:00:00Z", "recording_ended_at": "2026-12-02T20:00:41Z",
  }}}).encode()
  # The fake events all carry the call id v3:call-1: the caller's number was kept under v3:in-1, so give it here.
  voice._callers["v3:call-1"] = ("+12065550177", time.time())
  assert signed_post(saved).json() == {"done": "voicemail kept"}
  assert "Your message has been recorded" in telnyx[-1][1]["payload"]
  assert deleted == [f"{voicemail.TELNYX_RECORDINGS}/rec-1"]
  listing = voicemail.list_messages()
  message = next(item for item in listing["messages"] if item["seconds"] == 41)
  assert message["number"] == "+1 (206) 555-0177" and message["heard_at"] is None and listing["new"] >= 1
  assert Path(message["file"]).read_bytes() == b"ID3 fake mp3"
  assert voicemail.mark_heard(message["id"], "pastor")["heard_by"] == "pastor"
  target = voice.call_target(voicemail_id=message["id"])
  assert target["number"] == "+1 (206) 555-0177" and target["reason"] == ""
  voicemail.delete(message["id"])
  assert not Path(message["file"]).exists()
  with pytest.raises(voicemail.VoicemailProblem):
    voicemail.get_message(message["id"])


def test_a_caller_who_hangs_up_at_the_tone_leaves_nothing_and_is_not_thanked(telnyx, monkeypatch):
  monkeypatch.setattr(voicemail, "get_setting", lambda name: "")
  assert signed_post(event("call.hangup", voice.RECORDING_STATE)).json() == {"done": "caller hung up"}
  count = len(telnyx)
  saved = json.dumps({"data": {"event_type": "call.recording.saved", "payload": {
    "call_control_id": "v3:call-1", "client_state": base64.b64encode(voice.RECORDING_STATE.encode()).decode(),
    "recording_urls": {"mp3": "https://recordings.example/two.mp3"},
    "recording_started_at": "2026-12-02T20:00:00Z", "recording_ended_at": "2026-12-02T20:00:01Z",
  }}}).encode()
  assert signed_post(saved).json() == {"done": "voicemail not kept"}
  assert len(telnyx) == count


def test_unsigned_webhooks_are_refused():
  response = client.post("/voice/webhook", content=event("call.answered", "x"), headers={"content-type": "application/json"})
  assert response.status_code == 401


def test_the_voice_settings_are_checked():
  service_settings.save({"telnyx_voice_number": "+12065550100", "telnyx_voice_app_id": "2847-abc"}, [])
  assert service_settings.get_setting("telnyx_voice_app_id") == "2847-abc"
  with pytest.raises(service_settings.ServiceSettingsProblem):
    service_settings.save({"telnyx_voice_number": "206 555 0100"}, [])
  with pytest.raises(service_settings.ServiceSettingsProblem):
    service_settings.save({"telnyx_voice_app_id": "id with spaces"}, [])


def test_an_administrator_calls_a_site_account_at_any_phone_on_it_texts_or_not(telnyx):
  with connect() as connection:
    # No texts chosen: the plain phone on the account is called (the owner's rule: calls are separate from texts).
    ann = pii_sql.insert_user(connection, email="ann@voice-test.example", password_hash="x", first_name="Ann", last_name="Lee", phone="(206) 555-0177")
    bob = pii_sql.insert_user(connection, email="bob@voice-test.example", password_hash="x", first_name="Bob")
    closed = pii_sql.insert_user(connection, email="cy@voice-test.example", password_hash="x", phone="(206) 555-0178", disabled_at=pii_sql.Raw("now()"))
  target = voice.call_target(user_id=ann)
  assert (target["name"], target["number"], target["reason"], target["_number"]) == ("Ann Lee", "+1 (206) 555-0177", "", "+12065550177")
  assert "no US or Canadian phone" in voice.call_target(user_id=bob)["reason"]
  assert "closed" in voice.call_target(user_id=closed)["reason"]
  placed = voice.call_person("Please call me back.", "Pastor Paul", "voice-test", user_id=ann)
  assert placed["name"] == "Ann Lee"
  assert telnyx[-1][1]["to"] == "+12065550177"
  with connect() as connection:
    words = connection.execute("SELECT words FROM voice_calls WHERE id = %s", (placed["call_id"],)).fetchone()[0]
  assert words.startswith("This is a message from Pastor Paul at ") and words.endswith("Please call me back.")
  with pytest.raises(voice.CallNotPlaced, match="cannot be called"):
    voice.call_person("Hello", "Pastor Paul", "voice-test", user_id=bob)


def test_a_group_contact_is_called_at_their_phone_and_only_in_their_group():
  group = groups.save_group(None, {"name": "Voice test group"}, 990077, "Leader", "leader@voice-test.example")
  member = groups.add_member(group["id"], {"email": "dee@voice-test.example", "name": "Dee", "phone": "206 555 0179"})
  assert voice.call_target(group_id=group["id"], member_id=member["id"])["number"] == "+1 (206) 555-0179"
  with pytest.raises(voice.CallNotPlaced, match="not in the group"):
    voice.call_target(group_id=group["id"] + 100000, member_id=member["id"])


def test_a_live_call_token_is_made_on_a_kept_credential(monkeypatch):
  settings = dict(SETTINGS, telnyx_webrtc_connection_id="9990001")
  monkeypatch.setattr(voice, "get_setting", lambda name: settings.get(name, ""))
  requests = []

  class TextResponse(FakeResponse):
    text = " eyJhbGciOi.token.value \n"

  def post(address, headers=None, json=None, timeout=None):
    requests.append((address, json))
    if address == voice.TELNYX_CREDENTIALS:
      return FakeResponse(201, {"data": {"id": "cred-1"}})
    return TextResponse(201)

  monkeypatch.setattr(voice.httpx, "post", post)
  assert voice.webrtc_token() == {"token": "eyJhbGciOi.token.value", "caller_number": "+12065550100"}
  assert requests[0] == (voice.TELNYX_CREDENTIALS, {"connection_id": "9990001", "name": "Site admin live calls"})
  assert requests[1][0] == f"{voice.TELNYX_CREDENTIALS}/cred-1/token"
  # The credential is kept: the next token makes none.
  voice.webrtc_token()
  assert [address for address, _ in requests].count(voice.TELNYX_CREDENTIALS) == 1
  # A new connection gets a new credential.
  settings["telnyx_webrtc_connection_id"] = "9990002"
  voice.webrtc_token()
  assert [address for address, _ in requests].count(voice.TELNYX_CREDENTIALS) == 2


def test_a_credential_telnyx_forgot_is_made_again(monkeypatch):
  settings = dict(SETTINGS, telnyx_webrtc_connection_id="9990001")
  monkeypatch.setattr(voice, "get_setting", lambda name: settings.get(name, ""))
  made = []

  class TextResponse(FakeResponse):
    text = "token-2"

  def post(address, headers=None, json=None, timeout=None):
    if address == voice.TELNYX_CREDENTIALS:
      made.append(1)
      return FakeResponse(201, {"data": {"id": f"cred-{len(made)}"}})
    return FakeResponse(404) if address.endswith("/cred-1/token") else TextResponse(201)

  monkeypatch.setattr(voice.httpx, "post", post)
  assert voice.webrtc_token()["token"] == "token-2"
  assert len(made) == 2


def test_live_calls_need_the_credential_connection(monkeypatch):
  with pytest.raises(voice.CallNotPlaced, match="Live calls are not set up"):
    voice.webrtc_token()
  with connect() as connection:
    ann = pii_sql.insert_user(connection, email="ann@voice-test.example", password_hash="x", phone="(206) 555-0177")
  target = voice.call_target(user_id=ann)
  assert target["can_read"] and not target["can_talk"]


def test_a_call_to_the_number_rings_the_admin_pages_and_falls_back_to_a_message(telnyx, monkeypatch, tmp_path):
  settings = dict(SETTINGS, telnyx_webrtc_connection_id="9990001")
  monkeypatch.setattr(voice, "get_setting", lambda name: settings.get(name, ""))
  (tmp_path / "telnyx-webrtc.json").write_text(json.dumps({"connection_id": "9990001", "credential_id": "cred-1", "sip_username": "gencredabc"}))
  monkeypatch.setenv("WEBRTC_CREDENTIAL_FILE", str(tmp_path / "telnyx-webrtc.json"))
  incoming = json.dumps({"data": {"event_type": "call.initiated", "payload": {"call_control_id": "v3:caller", "direction": "incoming", "from": "+13605550123"}}}).encode()

  def leg(kind, state, call="v3:caller"):
    payload = {"call_control_id": call, "call_session_id": "session-1"}
    if state:
      payload["client_state"] = base64.b64encode(state.encode()).decode()
    return json.dumps({"data": {"event_type": kind, "payload": payload}}).encode()

  assert signed_post(incoming).json() == {"done": "answering"}
  assert signed_post(leg("call.answered", voice.INBOUND_STATE)).json() == {"done": "holding"}
  assert "Please hold" in telnyx[-1][1]["payload"]
  assert signed_post(leg("call.speak.ended", voice.HOLD_STATE)).json() == {"done": "ringing the admin pages"}
  address, body = telnyx[-1]
  assert address.endswith("/v3:caller/actions/transfer") and body["to"] == "sip:gencredabc@sip.telnyx.com"
  assert body["from_display_name"] == "+13605550123"
  assert telnyx[-1][1]["target_leg_client_state"]
  # Nobody answered (the leg to the admin pages came without a state, as Telnyx sends it): the caller hears that no
  # one is available, then the call ends.
  assert signed_post(leg("call.hangup", "", call="v3:admin")).json() == {"done": "nobody answered"}
  address, body = telnyx[-1]
  assert address.endswith("/v3:caller/actions/speak") and "leave a message" in body["payload"]
  assert signed_post(leg("call.speak.ended", voice.VOICEMAIL_PROMPT_STATE)).json() == {"done": "recording"}
  # Answered in an admin page: its end plays nothing, and the caller's own leg ending is only noted.
  signed_post(leg("call.answered", "transfer:v3:caller", call="v3:admin"))
  count = len(telnyx)
  assert signed_post(leg("call.hangup", "transfer:v3:caller", call="v3:admin")).json() == {"done": "ended"}
  assert signed_post(leg("call.hangup", voice.WITH_ADMINS_STATE)).json() == {"done": "caller hung up"}
  assert len(telnyx) == count


def test_an_incoming_caller_is_named_when_they_have_an_account():
  with connect() as connection:
    pii_sql.insert_user(connection, email="eve@voice-test.example", password_hash="x", first_name="Eve", last_name="Ray", phone="(206) 555-0188")
  assert voice.caller_name("+12065550188") == "Eve Ray"
  assert voice.caller_name("+12065550199") == ""


def test_the_chosen_people_are_emailed_about_a_new_voicemail(monkeypatch):
  import contact

  with connect() as connection:
    pii_sql.insert_user(connection, email="flo@voice-test.example", password_hash="x", first_name="Flo", last_name="Day", phone="(206) 555-0166")
    voicemail_id = connection.execute(
      "INSERT INTO voicemails (from_number, from_lookup, file_name, duration_seconds, call_session_id, received_at) "
      "VALUES (%s, %s, 'x.mp3', 75, 'voice-test-session', '2026-12-02T22:13:00Z') RETURNING id",
      (voice.pii.encrypt("+12065550166"), voice.pii.phone_lookup("+12065550166")),
    ).fetchone()[0]
  monkeypatch.setattr(voicemail, "recipients", lambda: {
    "url": "https://cms.example/admin/voicemail", "timezone": "America/Los_Angeles",
    "recipients": [{"name": "Pastor", "email": "pastor@voice-test.example"}, {"name": "Deacon", "email": "deacon@voice-test.example"}],
  })
  sent = []
  monkeypatch.setattr(contact, "send_plain_message", lambda address, subject, text: sent.append((address, subject, text)))
  assert REAL_NOTIFY(voicemail_id) == 2
  assert [address for address, _, _ in sent] == ["pastor@voice-test.example", "deacon@voice-test.example"]
  _, subject, text = sent[0]
  assert subject == "New voicemail from Flo Day (+1 (206) 555-0166) (1:15)"
  assert "Received: Wed Dec 2, 2026 2:13 PM" in text and "https://cms.example/admin/voicemail" in text
  # Nobody chosen: nothing is sent; drush failing: nothing is sent and nothing breaks.
  monkeypatch.setattr(voicemail, "recipients", lambda: {"url": "", "timezone": "UTC", "recipients": []})
  assert REAL_NOTIFY(voicemail_id) == 0

  def broken():
    raise voicemail.VoicemailProblem("drush could not read who to email about voicemail")

  monkeypatch.setattr(voicemail, "recipients", broken)
  assert REAL_NOTIFY(voicemail_id) == 0
  with connect() as connection:
    connection.execute("DELETE FROM voicemails WHERE id = %s", (voicemail_id,))
