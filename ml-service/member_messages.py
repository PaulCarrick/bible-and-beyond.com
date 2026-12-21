"""Messages from the site's administrators to one member (added 2026-12-03 at the owner's request).

An administrator writes one on the Drupal Site users page (Message user: the editor, Save and Cancel); it is kept in
member_messages and shown to the member in a banner at the top of the Welcome page the next time they open it while
logged in. Showing it marks it read (the owner's rule: once displayed it is read), so it is not in the banner again;
My messages (the banner's Show all, and the account menu) lists every message the member was sent. Nothing is
emailed or texted. The HTML is cleaned with the admin editor's allowlist (formatted_text.clean).

A message may have two dates (2026-12-21, the owner's request), whole days in the site's time zone, which Drupal sends:
"Effective on" (it shows nowhere before that day; empty is now) and "Expires on" (its last day; empty is never). An
expired message is not shown any more even if it was never read; one the member did see stays on My messages.
send_to_all leaves a message for every open account (All users on the Groups page)."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import formatted_text
from search import connect

MAX_MESSAGES_PER_USER = 1000
# How a message is shown (the owner's request, 2026-12-03): notification green, warning yellow, important red.
LEVELS = ("notification", "warning", "important")
SENDER_LIMIT = 200


class MessageProblem(Exception):
  """The message cannot be saved; the text says why and is fit for the administrator."""


def _describe(row) -> dict:
  return {
    "id": row[0],
    "html": row[1],
    "sent_by": row[2],
    "created_at": row[3].isoformat(),
    "read_at": row[4].isoformat() if row[4] else None,
    "level": row[5],
  }


# A message set for a later day is dated from that day, not from when it was written.
SHOWN_FROM = "coalesce(effective_at, created_at)"
COLUMNS = f"id, html, sent_by, {SHOWN_FROM}, read_at, level"
IS_EFFECTIVE = "(effective_at IS NULL OR effective_at <= now())"
IS_NOT_EXPIRED = "(expires_at IS NULL OR expires_at > now())"


def _date(value, label: str) -> date | None:
  if not value:
    return None
  try:
    return date.fromisoformat(str(value))
  except ValueError as problem:
    raise MessageProblem(f"Please give {label} as a date.") from problem


def dates(details) -> dict:
  """The two moments {effective_at, expires_at} of details' effective_on and expires_on (YYYY-MM-DD, either may be
  missing or empty) in its timezone (an IANA name; UTC when missing). Raises MessageProblem for dates that make no
  sense."""
  effective_on = _date(details.get("effective_on"), "Effective on")
  expires_on = _date(details.get("expires_on"), "Expires on")
  try:
    zone = ZoneInfo(str(details.get("timezone") or "UTC"))
  except (ValueError, OSError, KeyError) as problem:
    raise MessageProblem("The site's time zone is not known.") from problem
  now = datetime.now(timezone.utc)
  today = now.astimezone(zone).date()
  if effective_on and expires_on and expires_on < effective_on:
    raise MessageProblem("Expires on cannot be before Effective on.")
  if expires_on and expires_on < today:
    raise MessageProblem("Expires on has already passed.")
  if expires_on == date.max:
    raise MessageProblem("Please give an earlier Expires on.")
  return {
    # Today or earlier is now.
    "effective_at": datetime.combine(effective_on, time.min, zone) if effective_on and effective_on > today else None,
    # The start of the next day, so the message still shows on the date itself.
    "expires_at": datetime.combine(expires_on + timedelta(days=1), time.min, zone) if expires_on else None,
  }


def _checked(message, sent_by: str, level: str, when: dict | None) -> dict:
  if level not in LEVELS:
    raise MessageProblem("Please choose Notification, Warning or Important.")
  try:
    cleaned = formatted_text.clean(message, "message", required=True)
  except formatted_text.FormattedTextProblem as problem:
    raise MessageProblem(str(problem)) from problem
  return {
    "html": cleaned["html"],
    "text": cleaned["text"],
    "sent_by": " ".join((sent_by or "").split())[:SENDER_LIMIT],
    "level": level,
    "effective_at": (when or {}).get("effective_at"),
    "expires_at": (when or {}).get("expires_at"),
  }


def send(user_id: int, message, sent_by: str, level: str = "notification", when: dict | None = None) -> dict:
  """Keeps a message for a member. message: {"html": ...} (from the editor) or {"text": ...}; level one of LEVELS;
  when: what dates() gave (None: from now on, never expires)."""
  values = _checked(message, sent_by, level, when) | {"user_id": user_id}
  with connect() as connection:
    if connection.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone() is None:
      raise MessageProblem("There is no such account. It may have been deleted.")
    count = connection.execute("SELECT count(*) FROM member_messages WHERE user_id = %s", (user_id,)).fetchone()[0]
    if count >= MAX_MESSAGES_PER_USER:
      raise MessageProblem(f"This account already has {MAX_MESSAGES_PER_USER} messages.")
    row = connection.execute(
      f"""
      INSERT INTO member_messages (user_id, html, text, sent_by, level, effective_at, expires_at)
      VALUES (%(user_id)s, %(html)s, %(text)s, %(sent_by)s, %(level)s, %(effective_at)s, %(expires_at)s)
      RETURNING {COLUMNS}
      """,
      values,
    ).fetchone()
  return _describe(row)


def count_all_users() -> int:
  """How many accounts a message to all users goes to: every account that is not closed."""
  with connect() as connection:
    return connection.execute("SELECT count(*) FROM users WHERE disabled_at IS NULL").fetchone()[0]


def send_to_all(message, sent_by: str, level: str = "notification", when: dict | None = None) -> int:
  """Keeps a message for every account that is not closed, in one statement (all or none). An account already at
  MAX_MESSAGES_PER_USER is left out, and one made later does not get it. Returns how many it was left for."""
  values = _checked(message, sent_by, level, when) | {"most": MAX_MESSAGES_PER_USER}
  with connect() as connection:
    return connection.execute(
      """
      INSERT INTO member_messages (user_id, html, text, sent_by, level, effective_at, expires_at)
      SELECT u.id, %(html)s, %(text)s, %(sent_by)s, %(level)s, %(effective_at)s, %(expires_at)s
      FROM users u
      WHERE u.disabled_at IS NULL AND (SELECT count(*) FROM member_messages m WHERE m.user_id = u.id) < %(most)s
      """,
      values,
    ).rowcount


def take_unread(user_id: int) -> list[dict]:
  """The member's unread messages that are effective and not expired, newest first, marked read as they are handed over (they are about to be shown)."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      UPDATE member_messages SET read_at = now()
      WHERE user_id = %s AND read_at IS NULL AND {IS_EFFECTIVE} AND {IS_NOT_EXPIRED}
      RETURNING {COLUMNS}
      """,
      (user_id,),
    ).fetchall()
  return sorted((_describe(row) for row in rows), key=lambda message: (message["created_at"], message["id"]), reverse=True)


def all_messages(user_id: int) -> list[dict]:
  """Every message the member was sent, newest first, but not one still to come, nor one that expired unread."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      SELECT {COLUMNS} FROM member_messages
      WHERE user_id = %s AND {IS_EFFECTIVE} AND ({IS_NOT_EXPIRED} OR read_at IS NOT NULL)
      ORDER BY {SHOWN_FROM} DESC, id DESC
      """,
      (user_id,),
    ).fetchall()
  return [_describe(row) for row in rows]
