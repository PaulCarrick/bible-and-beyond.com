"""Two-step login for the main site (added 2026-12-01 at the owner's request).

Off for every account to start; a member turns it on with the "Two-step login" checkbox on My account
(users.two_step). The owner dislikes two-step login and wants nothing that nags about it: the checkbox is the only
place it is mentioned.

With it on, a right password does not log the member in at once (accounts.log_in raises TwoStepNeeded, unless the
browser was remembered). The waiting browser holds a random token in a cookie; the member chooses email or text
(only the ways we have for them: a confirmed address, a number that can be texted), and a link is sent. Opening the
link on any device shows a "Yes, log me in" button (a button, so a mail scanner that follows links confirms
nothing); once pressed, the waiting browser, which asks every few seconds, is logged in. With "Remember this
device" ticked that browser also gets a year-long cookie and is not asked again until it expires, the password is
changed or reset, or two-step login is turned off.

Only SHA-256 hashes of the tokens are kept (migration 081).
"""

import logging
import secrets
from datetime import datetime, timedelta, timezone

import pii
import sms
from accounts import AccountProblem, _USER_COLUMNS, _describe_user, _hash_token, open_session, send_account_email, site_link
from search import connect
from site_settings import get_public_settings

logger = logging.getLogger("two_step")

# How long a waiting login lasts, and the link sent for it.
WAIT_MINUTES = 15
# A link is sent again no sooner than this, and at most this many times for one login.
RESEND_SECONDS = 30
MOST_SENDS = 5
REMEMBER_DAYS = 365


class TwoStepNeeded(Exception):
  """The password was right, but the member uses two-step login: wait_token goes in the waiting browser's cookie."""

  def __init__(self, wait_token: str, ways: list[dict]):
    super().__init__("Two-step login")
    self.wait_token = wait_token
    self.ways = ways


def _mask_email(address: str) -> str:
  name, _, domain = address.partition("@")
  return f"{name[:1]}•••@{domain}"


def _mask_number(number: str) -> str:
  return f"(•••) •••-{number[-4:]}"


def _number(connection, user_id: int) -> str | None:
  """The number a login link may be texted to: the confirmed number an account logs in with, else its cell number,
  never one that replied STOP; None when texting is not set up here."""
  if not sms.is_configured():
    return None
  row = connection.execute(
    """
    SELECT CASE WHEN login_phone IS NOT NULL AND phone_verified_at IS NOT NULL THEN login_phone ELSE sms_number END
    FROM users WHERE id = %s AND sms_stopped_at IS NULL
    """,
    (user_id,),
  ).fetchone()
  return pii.decrypt(row[0]) if row and row[0] else None


def _address(connection, user_id: int) -> str | None:
  row = connection.execute(
    "SELECT email FROM users WHERE id = %s AND email IS NOT NULL AND email_verified_at IS NOT NULL", (user_id,)
  ).fetchone()
  return pii.decrypt(row[0]) if row else None


def ways_for(connection, user_id: int) -> list[dict]:
  """[{"way": "email"|"sms", "to": masked}] the member can get a login link by, email first."""
  ways = []
  address = _address(connection, user_id)
  if address:
    ways.append({"way": "email", "to": _mask_email(address)})
  number = _number(connection, user_id)
  if number:
    ways.append({"way": "sms", "to": _mask_number(number)})
  return ways


def set_enabled(user_id: int, enabled: bool) -> dict:
  """Turns two-step login on or off for the logged-in member (My account). On needs a way to get the link.
  Turning it off forgets every remembered browser, so turning it on again asks everywhere."""
  with connect() as connection:
    if enabled and not ways_for(connection, user_id):
      raise AccountProblem(
        "Two-step login needs a confirmed email address, or a cell phone number we can text, to send you the link."
      )
    if not enabled:
      connection.execute("DELETE FROM trusted_devices WHERE user_id = %s", (user_id,))
      connection.execute("DELETE FROM two_step_logins WHERE user_id = %s", (user_id,))
    row = connection.execute(
      f"UPDATE users SET two_step = %s WHERE id = %s RETURNING {_USER_COLUMNS}", (enabled, user_id)
    ).fetchone()
  return _describe_user(row)


def is_trusted(connection, user_id: int, device_token: str | None) -> bool:
  if not device_token:
    return False
  return connection.execute(
    "SELECT 1 FROM trusted_devices WHERE token_hash = %s AND user_id = %s AND expires_at > now()",
    (_hash_token(device_token), user_id),
  ).fetchone() is not None


def start(connection, user_id: int) -> TwoStepNeeded:
  """A login waiting for its link (called by accounts.log_in once the password is right)."""
  ways = ways_for(connection, user_id)
  if not ways:
    raise AccountProblem(
      "Your account uses two-step login, but we have no confirmed email address or textable phone number to send "
      "the link to. Please ask the site's administrators to turn two-step login off for your account.",
      403,
    )
  connection.execute("DELETE FROM two_step_logins WHERE expires_at < now()")
  wait_token = secrets.token_urlsafe(32)
  connection.execute(
    "INSERT INTO two_step_logins (user_id, wait_hash, expires_at) VALUES (%s, %s, %s)",
    (user_id, _hash_token(wait_token), datetime.now(timezone.utc) + timedelta(minutes=WAIT_MINUTES)),
  )
  return TwoStepNeeded(wait_token, ways)


_EXPIRED = "This login has expired. Please log in again."


def send_link(wait_token: str | None, way: str, remember: bool) -> tuple[str, str, str, str]:
  """Makes the link for a waiting login and says where to send it: (way, address or number, masked, link token).
  A new link replaces the one before. The caller sends it (send_email_link or send_text_link)."""
  if way not in ("email", "sms"):
    raise AccountProblem("Please choose email or a text message.")
  refusal = None
  with connect() as connection:
    row = connection.execute(
      """
      SELECT id, user_id, sends, way, sent_at > now() - make_interval(secs => %s) FROM two_step_logins
      WHERE wait_hash = %s AND expires_at > now() AND confirmed_at IS NULL
      """,
      (RESEND_SECONDS, _hash_token(wait_token or "")),
    ).fetchone()
    if row is None:
      raise AccountProblem(_EXPIRED, 410)
    login_id, user_id, sends, last_way, too_soon = row
    # The wait is only for asking again the same way: switching to the other way sends at once.
    if too_soon and last_way == way:
      raise AccountProblem("A link was just sent. Please wait a moment before asking for another.", 409)
    if sends >= MOST_SENDS:
      raise AccountProblem("That is as many links as we can send for one login. Please log in again later.", 409)
    destination = _address(connection, user_id) if way == "email" else _number(connection, user_id)
    if destination is None:
      refusal = AccountProblem("We cannot send the link that way. Please choose the other one.")
    else:
      link_token = secrets.token_urlsafe(32)
      connection.execute(
        """
        UPDATE two_step_logins SET link_hash = %s, way = %s, remember = %s, sends = sends + 1, sent_at = now()
        WHERE id = %s
        """,
        (_hash_token(link_token), way, remember, login_id),
      )
  if refusal:
    raise refusal
  masked = _mask_email(destination) if way == "email" else _mask_number(destination)
  return way, destination, masked, link_token


def send_email_link(address: str, link_token: str) -> None:
  title = get_public_settings()["title"]
  send_account_email(
    address,
    f"Your link to log in to {title}",
    f"To finish logging in to {title}, open this link and press “Yes, log me in”:\n\n"
    f"{site_link('two-step=' + link_token)}\n\n"
    f"The link works once and for {WAIT_MINUTES} minutes. It logs in the browser where you typed your password, "
    "whichever device you open it on.\n\n"
    "If you did not just try to log in, do not open it: someone may know your password, so please change it.\n",
  )


def send_text_link(number: str, link_token: str) -> None:
  title = get_public_settings()["title"]
  text = (
    f"{title}: to finish logging in, open {site_link('two-step=' + link_token)} (it works once, for {WAIT_MINUTES} "
    "minutes). If you did not just try to log in, ignore this and change your password."
  )
  if not sms.send_text(number, text):
    logger.error("Login link not texted.")


def confirm(link_token: str) -> None:
  """The member pressed "Yes, log me in" on the link's page (any device). The waiting browser is then logged in
  when it next asks (status)."""
  with connect() as connection:
    row = connection.execute(
      """
      UPDATE two_step_logins SET confirmed_at = now(), link_hash = NULL
      WHERE link_hash = %s AND expires_at > now() AND confirmed_at IS NULL
      RETURNING id
      """,
      (_hash_token(link_token or ""),),
    ).fetchone()
  if row is None:
    raise AccountProblem("This link has expired or has already been used. Please log in again.", 400)


def pending(wait_token: str | None) -> dict:
  """The ways to send the link of the login waiting in this browser ({ways, minutes}), for a login that did not
  come from the login form (Log in with Planning Center). AccountProblem (410) when there is none."""
  with connect() as connection:
    row = connection.execute(
      "SELECT user_id FROM two_step_logins WHERE wait_hash = %s AND expires_at > now() AND confirmed_at IS NULL",
      (_hash_token(wait_token or ""),),
    ).fetchone()
    if row is None:
      raise AccountProblem(_EXPIRED, 410)
    return {"ways": ways_for(connection, row[0]), "minutes": WAIT_MINUTES}


def status(wait_token: str | None) -> tuple[dict, str, str | None] | None:
  """Asked by the waiting browser every few seconds. None while the link has not been confirmed; once it has:
  (user, session token, device token or None) and the waiting login is used up. AccountProblem (410) when it is
  gone or expired."""
  with connect() as connection:
    row = connection.execute(
      "SELECT id, user_id, remember, confirmed_at IS NOT NULL FROM two_step_logins WHERE wait_hash = %s AND expires_at > now()",
      (_hash_token(wait_token or ""),),
    ).fetchone()
    if row is None:
      raise AccountProblem(_EXPIRED, 410)
    login_id, user_id, remember, confirmed = row
    if not confirmed:
      return None
    connection.execute("DELETE FROM two_step_logins WHERE id = %s", (login_id,))
    found = connection.execute(
      f"SELECT {_USER_COLUMNS} FROM users WHERE id = %s AND disabled_at IS NULL AND login", (user_id,)
    ).fetchone()
    if found is None:
      raise AccountProblem(_EXPIRED, 410)
    session_token = open_session(connection, user_id)
    device_token = None
    if remember:
      device_token = secrets.token_urlsafe(32)
      connection.execute("DELETE FROM trusted_devices WHERE expires_at < now()")
      connection.execute(
        "INSERT INTO trusted_devices (token_hash, user_id, expires_at) VALUES (%s, %s, %s)",
        (_hash_token(device_token), user_id, datetime.now(timezone.utc) + timedelta(days=REMEMBER_DAYS)),
      )
  return _describe_user(found), session_token, device_token
