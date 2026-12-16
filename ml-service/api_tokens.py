"""API tokens for the external API (added 2026-12-16 at the owner's request; the owner chose tokens over OAuth).

A Drupal user whose role has the "use the api" permission (the administrator and the Website administrator) makes a
token on the Drupal "API tokens" page and gives it to the other application, which sends it with every request as
"Authorization: Bearer <token>". Making it there means the person has already logged in to Drupal, with its two-step
login. The token is shown once; only its SHA-256 is kept (api_tokens, migration 113), with its first characters so a
person can tell their tokens apart.

Every request checks the token (not revoked, not expired) and then asks Drupal, through drush, whether its user is
still active and still has "use the api" (kept 5 minutes, DRUPAL_CHECK_SECONDS), so taking the role away or blocking
the account stops the token within minutes without anyone revoking it.
"""

import hashlib
import json
import logging
import os
import secrets
import shlex
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from formatted_text import FormattedTextProblem, one_line
from search import connect

logger = logging.getLogger(__name__)

PERMISSION = "use the api"
TOKEN_PREFIX = "fsb_"
NAME_LIMIT = 100
MAX_TOKENS_PER_USER = 20
EXPIRY_DAYS = (30, 90, 365, 0)  # 0: never
DRUPAL_CHECK_SECONDS = 300
LAST_USED_SECONDS = 60

COLUMNS = "id, drupal_uid, drupal_name, name, token_start, created_at, expires_at, last_used_at, revoked_at"

# Whether a Drupal user may use the API, read now: {"active", "allowed", "name"}. The uid is passed on the standard
# input, never as part of the code.
DRUPAL_CHECK_PHP = r"""
$uid = (int) trim((string) stream_get_contents(STDIN));
$account = $uid > 0 ? \Drupal\user\Entity\User::load($uid) : NULL;
echo json_encode($account ? [
  'active' => $account->isActive(),
  'allowed' => $account->isActive() && $account->hasPermission('use the api'),
  'name' => $account->getDisplayName(),
] : ['active' => FALSE, 'allowed' => FALSE, 'name' => '']);
"""

_checks: dict[int, tuple[float, dict]] = {}
_checks_lock = threading.Lock()


class TokenProblem(FormattedTextProblem):
  """A token cannot be made or changed; the text says why and is fit to show the administrator."""


class NotAllowed(Exception):
  """The request has no usable token, or its Drupal user may no longer use the API. status: 401 or 403."""

  def __init__(self, status: int, message: str):
    super().__init__(message)
    self.status = status


def _hash(token: str) -> str:
  return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _describe(row) -> dict:
  now = datetime.now(timezone.utc)
  expired = row[6] is not None and row[6] <= now
  return {
    "id": row[0], "drupal_uid": row[1], "drupal_name": row[2], "name": row[3], "token_start": row[4],
    "created_at": row[5].isoformat(), "expires_at": row[6].isoformat() if row[6] else None,
    "last_used_at": row[7].isoformat() if row[7] else None, "revoked_at": row[8].isoformat() if row[8] else None,
    "status": "revoked" if row[8] else "expired" if expired else "active",
  }


def create_token(drupal_uid: int, drupal_name: str, name, expires_in_days: int = 0) -> dict:
  """A new token for a Drupal user. The answer's "token" is the only time the token itself is seen."""
  if not isinstance(drupal_uid, int) or drupal_uid <= 0:
    raise TokenProblem("The token must belong to a Drupal user.")
  try:
    name = one_line(name, "name", NAME_LIMIT)
  except FormattedTextProblem as problem:
    raise TokenProblem(str(problem)) from problem
  if expires_in_days not in EXPIRY_DAYS:
    raise TokenProblem("Choose when the token stops working.")
  token = TOKEN_PREFIX + secrets.token_urlsafe(32)
  expires_at = datetime.now(timezone.utc) + timedelta(days=expires_in_days) if expires_in_days else None
  with connect() as connection:
    count = connection.execute(
      "SELECT count(*) FROM api_tokens WHERE drupal_uid = %s AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())",
      (drupal_uid,),
    ).fetchone()[0]
    if count >= MAX_TOKENS_PER_USER:
      raise TokenProblem(f"You can have up to {MAX_TOKENS_PER_USER} working tokens. Revoke one first.")
    row = connection.execute(
      f"""INSERT INTO api_tokens (drupal_uid, drupal_name, name, token_hash, token_start, expires_at)
      VALUES (%s, %s, %s, %s, %s, %s) RETURNING {COLUMNS}""",
      (drupal_uid, " ".join((drupal_name or "").split())[:NAME_LIMIT], name, _hash(token), token[:len(TOKEN_PREFIX) + 6], expires_at),
    ).fetchone()
  return {**_describe(row), "token": token}


def list_tokens(drupal_uid: int | None = None) -> list[dict]:
  """One Drupal user's tokens, or everyone's when drupal_uid is None; newest first."""
  with connect() as connection:
    if drupal_uid is None:
      rows = connection.execute(f"SELECT {COLUMNS} FROM api_tokens ORDER BY created_at DESC, id DESC").fetchall()
    else:
      rows = connection.execute(
        f"SELECT {COLUMNS} FROM api_tokens WHERE drupal_uid = %s ORDER BY created_at DESC, id DESC", (drupal_uid,),
      ).fetchall()
  return [_describe(row) for row in rows]


def revoke_token(token_id: int, drupal_uid: int | None = None) -> dict:
  """Stops a token at once. drupal_uid: only that user's token (None: anyone's, for those who manage every token)."""
  with connect() as connection:
    row = connection.execute(
      f"""UPDATE api_tokens SET revoked_at = coalesce(revoked_at, now())
      WHERE id = %s AND (%s::integer IS NULL OR drupal_uid = %s) RETURNING {COLUMNS}""",
      (token_id, drupal_uid, drupal_uid),
    ).fetchone()
  if row is None:
    raise TokenProblem("That token was not found.")
  return _describe(row)


def drupal_check(drupal_uid: int) -> dict:
  """{"active", "allowed", "name"} for a Drupal user, read through drush now."""
  import contact

  drush = shlex.split(os.environ.get("DRUSH_COMMAND", "")) or [str(contact.DRUPAL_DIRECTORY / "vendor" / "bin" / "drush")]
  completed = subprocess.run(
    [*drush, "php:eval", DRUPAL_CHECK_PHP], cwd=contact.DRUPAL_DIRECTORY, input=str(int(drupal_uid)),
    capture_output=True, text=True, timeout=60,
  )
  if completed.returncode != 0:
    raise RuntimeError("drush could not say whether the user may use the API")
  return json.loads(completed.stdout.strip().splitlines()[-1])


def _drupal_allows(drupal_uid: int) -> dict:
  now = time.monotonic()
  with _checks_lock:
    kept = _checks.get(drupal_uid)
    if kept and now - kept[0] < DRUPAL_CHECK_SECONDS:
      return kept[1]
  answer = drupal_check(drupal_uid)
  with _checks_lock:
    _checks[drupal_uid] = (now, answer)
  return answer


def forget_checks() -> None:
  with _checks_lock:
    _checks.clear()


def user_for_request(authorization: str | None) -> dict:
  """The token's owner for an "Authorization: Bearer <token>" header: {"token_id", "drupal_uid", "name"}.
  Raises NotAllowed (401 for a missing, unknown, revoked or expired token; 403 when its Drupal user may no longer
  use the API; 503 when Drupal could not be asked)."""
  scheme, _, token = (authorization or "").partition(" ")
  token = token.strip()
  if scheme.lower() != "bearer" or not token:
    raise NotAllowed(401, "Send your API token as: Authorization: Bearer <token>.")
  with connect() as connection:
    row = connection.execute(
      "SELECT id, drupal_uid, drupal_name, expires_at, revoked_at, last_used_at FROM api_tokens WHERE token_hash = %s",
      (_hash(token),),
    ).fetchone()
    if row is None or row[4] is not None:
      raise NotAllowed(401, "That API token is not valid.")
    if row[3] is not None and row[3] <= datetime.now(timezone.utc):
      raise NotAllowed(401, "That API token has expired. Make a new one on the API tokens page.")
    if row[5] is None or row[5] < datetime.now(timezone.utc) - timedelta(seconds=LAST_USED_SECONDS):
      connection.execute("UPDATE api_tokens SET last_used_at = now() WHERE id = %s", (row[0],))
  try:
    answer = _drupal_allows(row[1])
  except Exception:
    logger.exception("Could not ask Drupal whether API token %s may be used", row[0])
    raise NotAllowed(503, "The API could not check your account just now. Please try again.")
  if not answer.get("allowed"):
    raise NotAllowed(403, "The account this token belongs to may no longer use the API.")
  return {"token_id": row[0], "drupal_uid": row[1], "name": str(answer.get("name") or row[2])}
