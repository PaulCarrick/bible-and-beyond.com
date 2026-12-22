"""Log in with Planning Center (added 2026-12-05 at the owner's request). Planning Center's OpenID Connect
(https://api.planningcenteronline.com/.well-known/openid-configuration): the member is sent to Planning Center to
sign in (the authorization code flow with PKCE, scope "openid" only, so the site learns who they are and gets no
access to the church's data), comes back with a code, and the site asks Planning Center (with the application's
Client ID and Secret, Site settings, Planning Center) who signed in: "sub" (the person) and "organization_id".

An account is logged in only when it is connected to that person in that organization (users.planning_center_
person_id and planning_center_org_id): connected by the member themselves (Connect on My account, while logged in the
usual way) or by an administrator's Import from Planning Center. Never matched by email address: members can often
edit their own Planning Center profile, so an address there proves nothing. When the Personal Access Token is set
too, a person of another organization is refused outright.

The application (api.planningcenteronline.com/oauth/applications) must list the callback address callback_address()
gives: https://<site>/api/account/planning-center/return."""

import base64
import hashlib
import logging
import secrets

import httpx
import psycopg

import planning_center
import sms
from accounts import AccountProblem, _USER_COLUMNS, _describe_user, _hash_token, open_session
from search import connect
from service_settings import get_setting

log = logging.getLogger(__name__)

AUTHORIZE_ADDRESS = f"{planning_center.API_ADDRESS}/oauth/authorize"
TOKEN_ADDRESS = f"{planning_center.API_ADDRESS}/oauth/token"
USERINFO_ADDRESS = f"{planning_center.API_ADDRESS}/oauth/userinfo"
REVOKE_ADDRESS = f"{planning_center.API_ADDRESS}/oauth/revoke"
TIMEOUT_SECONDS = 20
# How long the trip to Planning Center and back may take.
STATE_MINUTES = 10
PURPOSES = ("login", "connect")


class PlanningCenterLoginProblem(Exception):
  """A sign-in that did not work. `code` names it for the page (the address it goes back to carries it)."""

  def __init__(self, code: str, message: str = ""):
    super().__init__(message or code)
    self.code = code
    # "connect" when it happened while connecting an account (the page to go back to is then My account).
    self.purpose = "login"


def _client() -> tuple[str, str]:
  return (get_setting("planning_center_client_id") or "").strip(), (get_setting("planning_center_client_secret") or "").strip()


def is_configured() -> bool:
  return all(_client())


def callback_address() -> str:
  """Where Planning Center sends the member back: the API's address (PUBLIC_API_URL when set, as in local
  development, else SITE_URL followed by /api) and /account/planning-center/return."""
  import os

  base = os.environ.get("PUBLIC_API_URL") or sms.site_address("/api")
  return base.rstrip("/") + "/account/planning-center/return"


def begin(purpose: str, user_id: int | None = None) -> tuple[str, str]:
  """Starts a sign-in: (the Planning Center address to send the browser to, the state for its cookie). Only the
  state's hash is kept, with the PKCE verifier, for STATE_MINUTES."""
  if purpose not in PURPOSES:
    raise PlanningCenterLoginProblem("failed")
  if not is_configured():
    raise PlanningCenterLoginProblem("not-set-up")
  if purpose == "connect" and not user_id:
    raise PlanningCenterLoginProblem("log-in-first")
  state = secrets.token_urlsafe(32)
  verifier = secrets.token_urlsafe(48)
  challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_logins WHERE created_at < now() - make_interval(mins => %s)", (STATE_MINUTES,))
    connection.execute(
      "INSERT INTO planning_center_logins (state_hash, verifier, purpose, user_id) VALUES (%s, %s, %s, %s)",
      (_hash_token(state), verifier, purpose, user_id if purpose == "connect" else None),
    )
  client_id, _ = _client()
  query = httpx.QueryParams({
    "client_id": client_id, "redirect_uri": callback_address(), "response_type": "code", "scope": "openid",
    "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
  })
  return f"{AUTHORIZE_ADDRESS}?{query}", state


def _take_state(state: str, browser_state: str | None) -> tuple[str, str, int | None]:
  """The waiting sign-in of this state, used up: (verifier, purpose, user_id). The state must be the one this
  browser was given (its cookie), so a sign-in started elsewhere cannot be finished here."""
  if not state or not browser_state or not secrets.compare_digest(state, browser_state):
    raise PlanningCenterLoginProblem("expired")
  with connect() as connection:
    row = connection.execute(
      """
      DELETE FROM planning_center_logins
      WHERE state_hash = %s AND created_at > now() - make_interval(mins => %s)
      RETURNING verifier, purpose, user_id
      """,
      (_hash_token(state), STATE_MINUTES),
    ).fetchone()
  if row is None:
    raise PlanningCenterLoginProblem("expired")
  return row[0], row[1], row[2]


def _who_signed_in(code: str, verifier: str) -> dict:
  """Trades the code for a token, asks Planning Center who signed in, and gives the token back (revoked)."""
  client_id, client_secret = _client()
  try:
    answer = httpx.post(
      TOKEN_ADDRESS,
      data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": callback_address(),
        "client_id": client_id, "client_secret": client_secret, "code_verifier": verifier,
      },
      headers={"User-Agent": planning_center.USER_AGENT}, timeout=TIMEOUT_SECONDS,
    )
    if answer.status_code != 200:
      log.warning("Planning Center refused the sign-in code (%s).", answer.status_code)
      raise PlanningCenterLoginProblem("failed")
    token = answer.json().get("access_token") or ""
    info = httpx.get(
      USERINFO_ADDRESS, headers={"Authorization": f"Bearer {token}", "User-Agent": planning_center.USER_AGENT},
      timeout=TIMEOUT_SECONDS,
    )
    try:
      httpx.post(
        REVOKE_ADDRESS, data={"token": token, "client_id": client_id, "client_secret": client_secret},
        headers={"User-Agent": planning_center.USER_AGENT}, timeout=TIMEOUT_SECONDS,
      )
    except httpx.HTTPError:
      pass
  except httpx.HTTPError as error:
    log.warning("Planning Center could not be reached for a sign-in (%s).", type(error).__name__)
    raise PlanningCenterLoginProblem("failed") from error
  if info.status_code != 200:
    log.warning("Planning Center would not say who signed in (%s).", info.status_code)
    raise PlanningCenterLoginProblem("failed")
  claims = info.json()
  person_id, org_id = str(claims.get("sub") or "").strip(), str(claims.get("organization_id") or "").strip()
  if not person_id or not org_id:
    # The names of what came, never the values (personal information), to see what Planning Center sends.
    log.warning("Planning Center's answer had no person or organization (it had: %s).", sorted(claims))
    raise PlanningCenterLoginProblem("failed")
  church = _church_id()
  if church and org_id != church:
    raise PlanningCenterLoginProblem("wrong-church")
  return {"person_id": person_id, "org_id": org_id}


def _church_id() -> str | None:
  """The church's own organization in Planning Center, when the Personal Access Token is set (else None)."""
  if not planning_center.is_configured():
    return None
  try:
    return str(planning_center.organization().get("id") or "") or None
  except planning_center.PlanningCenterProblem:
    return None


def finish(state: str, browser_state: str | None, code: str, device_token: str | None = None) -> dict:
  """Finishes a sign-in that came back from Planning Center. For "login": {"purpose": "login", "user", "token"}
  (a new session), or raises two_step.TwoStepNeeded for an account with two-step login. For "connect":
  {"purpose": "connect", "user"}. PlanningCenterLoginProblem otherwise."""
  verifier, purpose, user_id = _take_state(state, browser_state)
  try:
    return _finish(purpose, user_id, code, verifier, device_token)
  except PlanningCenterLoginProblem as problem:
    problem.purpose = purpose
    raise


def _finish(purpose: str, user_id: int | None, code: str, verifier: str, device_token: str | None) -> dict:
  import two_step

  if not code:
    raise PlanningCenterLoginProblem("cancelled")
  who = _who_signed_in(code, verifier)
  if purpose == "connect":
    return {"purpose": "connect", "user": connect_account(user_id, who["person_id"], who["org_id"])}
  waiting = None
  with connect() as connection:
    row = connection.execute(
      f"""
      SELECT users.disabled_at IS NOT NULL, users.login, {_USER_COLUMNS} FROM users
      WHERE planning_center_person_id = %s AND planning_center_org_id = %s
      """,
      (who["person_id"], who["org_id"]),
    ).fetchone()
    if row is None:
      raise PlanningCenterLoginProblem("not-connected")
    if row[0]:
      raise PlanningCenterLoginProblem("closed")
    if not row[1]:
      raise PlanningCenterLoginProblem("no-login")
    user = _describe_user(row[2:])
    if user["two_step"] and not two_step.is_trusted(connection, user["id"], device_token):
      try:
        waiting = two_step.start(connection, user["id"])
      except AccountProblem as problem:
        raise PlanningCenterLoginProblem("two-step-impossible", str(problem)) from problem
    else:
      token = open_session(connection, user["id"])
  if waiting is not None:
    raise waiting
  return {"purpose": "login", "user": user, "token": token}


def connect_account(user_id: int, person_id: str, org_id: str) -> dict:
  """Connects the account to this person in Planning Center (refused when another account has them)."""
  try:
    with connect() as connection:
      row = connection.execute(
        f"""
        UPDATE users SET planning_center_person_id = %s, planning_center_org_id = %s,
          planning_center_created_at = CASE WHEN planning_center_person_id = %s THEN planning_center_created_at END
        WHERE id = %s AND disabled_at IS NULL RETURNING {_USER_COLUMNS}
        """,
        (person_id, org_id, person_id, user_id),
      ).fetchone()
  except psycopg.errors.UniqueViolation as error:
    raise PlanningCenterLoginProblem("taken") from error
  if row is None:
    raise PlanningCenterLoginProblem("log-in-first")
  return _describe_user(row)


def disconnect_account(user_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(
      f"""
      UPDATE users SET planning_center_person_id = NULL, planning_center_org_id = NULL,
        planning_center_created_at = NULL
      WHERE id = %s RETURNING {_USER_COLUMNS}
      """,
      (user_id,),
    ).fetchone()
  if row is None:
    raise AccountProblem("Please log in.", 401)
  return _describe_user(row)


def connect_imported(user_id: int, person_id: str) -> bool:
  """An account added by Import from Planning Center: connected to the person it was imported from, in the
  church's organization (from the Personal Access Token). False when that cannot be done (left unconnected; the
  member can still connect on My account)."""
  church = _church_id()
  if not church or not str(person_id or "").strip().isdigit():
    return False
  try:
    connect_account(user_id, str(person_id).strip(), church)
  except PlanningCenterLoginProblem:
    return False
  return True
