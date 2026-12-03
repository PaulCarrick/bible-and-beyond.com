"""Messages from the site's administrators to one member (added 2026-12-03 at the owner's request).

An administrator writes one on the Drupal Site users page (Message user: the editor, Save and Cancel); it is kept in
member_messages and shown to the member in a banner at the top of the site the next time a page opens while they are
logged in. Showing it marks it read (the owner's rule: once displayed it is read), so it is not in the banner again;
My messages (the banner's Show all, and the account menu) lists every message the member was sent. Nothing is
emailed or texted. The HTML is cleaned with the admin editor's allowlist (formatted_text.clean)."""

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


COLUMNS = "id, html, sent_by, created_at, read_at, level"


def send(user_id: int, message, sent_by: str, level: str = "notification") -> dict:
  """Keeps a message for a member. message: {"html": ...} (from the editor) or {"text": ...}; level one of LEVELS."""
  if level not in LEVELS:
    raise MessageProblem("Please choose Notification, Warning or Important.")
  try:
    cleaned = formatted_text.clean(message, "message", required=True)
  except formatted_text.FormattedTextProblem as problem:
    raise MessageProblem(str(problem)) from problem
  with connect() as connection:
    if connection.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone() is None:
      raise MessageProblem("There is no such account. It may have been deleted.")
    count = connection.execute("SELECT count(*) FROM member_messages WHERE user_id = %s", (user_id,)).fetchone()[0]
    if count >= MAX_MESSAGES_PER_USER:
      raise MessageProblem(f"This account already has {MAX_MESSAGES_PER_USER} messages.")
    row = connection.execute(
      f"INSERT INTO member_messages (user_id, html, text, sent_by, level) VALUES (%s, %s, %s, %s, %s) RETURNING {COLUMNS}",
      (user_id, cleaned["html"], cleaned["text"], " ".join((sent_by or "").split())[:SENDER_LIMIT], level),
    ).fetchone()
  return _describe(row)


def take_unread(user_id: int) -> list[dict]:
  """The member's unread messages, newest first, marked read as they are handed over (they are about to be shown)."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      UPDATE member_messages SET read_at = now() WHERE user_id = %s AND read_at IS NULL
      RETURNING {COLUMNS}
      """,
      (user_id,),
    ).fetchall()
  return sorted((_describe(row) for row in rows), key=lambda message: (message["created_at"], message["id"]), reverse=True)


def all_messages(user_id: int) -> list[dict]:
  """Every message the member was sent, newest first."""
  with connect() as connection:
    rows = connection.execute(
      f"SELECT {COLUMNS} FROM member_messages WHERE user_id = %s ORDER BY created_at DESC, id DESC", (user_id,)
    ).fetchall()
  return [_describe(row) for row in rows]
