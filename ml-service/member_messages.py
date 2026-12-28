"""Messages from the site's administrators to one member (added 2026-12-03 at the owner's request).

An administrator writes one on the Drupal Site users page (Message user: the editor, Save and Cancel); it is kept in
member_messages and shown to the member in a banner at the top of the Welcome page the next time they open it while
logged in. Showing it marks it read (the owner's rule: once displayed it is read), so it is not in the banner again;
My messages (the banner's Show all, and the account menu) lists every message the member was sent. Nothing is
emailed or texted. The HTML is cleaned with the admin editor's allowlist (formatted_text.clean).

A message may have two dates (2026-12-21, the owner's request), whole days in the site's time zone, which Drupal sends:
"Effective on" (it shows nowhere before that day; empty is now) and "Expires on" (its last day; empty is never). An
expired message is not shown any more even if it was never read; one the member did see stays on My messages.
send_to_all leaves a message for every open account (All users on the Groups page).

Each message sent is also one notice (member_notices, 2026-12-22, the owner's request: "a way to edit all fields in a
notice including the dates"), to one account, a group or all users; every account's copy points to it. update_notice
changes its words, level and dates for everyone who got it, and delete_notice takes it away from everyone. A change
never marks a copy unread, so someone who has seen it finds the new version on My messages, not in the banner.

A notice may carry one of the sender's card videos (saved_video_id; card_videos.py, 2026-12-22), which plays under its
words until the video is deleted, a month after the notice takes effect.

The same message is shown to a member once (2026-12-28, the owner's request, after two "Merry Christmas" ones): when it
reached them twice, such as to a group and to all users, only the newest shows (_without_duplicates). The copies are
kept, so each notice's count of who has it and who has seen it stays true. The notices of the member's own day
(day_notices.py) are shown with these."""

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import formatted_text
from card_videos import CardVideoProblem, chosen, keep_for_message
from contact import message_to_text
from search import connect

MAX_MESSAGES_PER_USER = 1000
# How a message is shown (the owner's request, 2026-12-03): notification green, warning yellow, important red.
LEVELS = ("notification", "warning", "important")
SENDER_LIMIT = 200
# Who a notice went to: one account, a group or team, or every open account.
AUDIENCES = ("user", "group", "all")
MOST_NOTICES_LISTED = 100
# The same message is a duplicate when it comes this soon before or after the other. A week or more later it is sent
# again on purpose ("Meeting tonight" each week), so it shows.
DUPLICATE_WITHIN = timedelta(days=6)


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
    # The key of its video (card_videos.py), or None.
    "video": row[6],
  }


# A message set for a later day is dated from that day, not from when it was written.
SHOWN_FROM = "coalesce(effective_at, created_at)"
COLUMNS = f"id, html, sent_by, {SHOWN_FROM}, read_at, level, (SELECT v.key FROM member_notices n JOIN card_videos v ON v.id = n.saved_video_id WHERE n.id = notice_id)"
IS_EFFECTIVE = "(effective_at IS NULL OR effective_at <= now())"
IS_NOT_EXPIRED = "(expires_at IS NULL OR expires_at > now())"


def _date(value, label: str) -> date | None:
  if not value:
    return None
  try:
    return date.fromisoformat(str(value))
  except ValueError as problem:
    raise MessageProblem(f"Please give {label} as a date.") from problem


def _zone(name) -> ZoneInfo:
  try:
    return ZoneInfo(str(name or "UTC"))
  except (ValueError, OSError, KeyError) as problem:
    raise MessageProblem("The site's time zone is not known.") from problem


def dates(details, notice: dict | None = None) -> dict:
  """The two moments {effective_at, expires_at} of details' effective_on and expires_on (YYYY-MM-DD, either may be
  missing or empty) in its timezone (an IANA name; UTC when missing). Raises MessageProblem for dates that make no
  sense. notice: the one being changed (get_notice in the same time zone); a day of it left as it was stays exactly as
  it was, also once it has passed."""
  effective_on = _date(details.get("effective_on"), "Effective on")
  expires_on = _date(details.get("expires_on"), "Expires on")
  zone = _zone(details.get("timezone"))
  keeps_effective = notice is not None and effective_on is not None and effective_on.isoformat() == notice["effective_on"]
  keeps_expires = notice is not None and expires_on is not None and expires_on.isoformat() == notice["expires_on"]
  now = datetime.now(timezone.utc)
  today = now.astimezone(zone).date()
  if effective_on and expires_on and expires_on < effective_on:
    raise MessageProblem("Expires on cannot be before Effective on.")
  if expires_on and expires_on < today and not keeps_expires:
    raise MessageProblem("Expires on has already passed.")
  if expires_on == date.max:
    raise MessageProblem("Please give an earlier Expires on.")
  # Today or earlier is now.
  effective_at = datetime.combine(effective_on, time.min, zone) if effective_on and effective_on > today else None
  if keeps_effective:
    effective_at = datetime.fromisoformat(notice["effective_at"]) if notice["effective_at"] else None
  return {
    "effective_at": effective_at,
    # The start of the next day, so the message still shows on the date itself.
    "expires_at": datetime.combine(expires_on + timedelta(days=1), time.min, zone) if expires_on else None,
  }


def chosen_video(details: dict) -> int | None:
  """The sender's card video chosen for a notice (details["saved_video"] and "admin"), or None."""
  try:
    found = chosen(details)
  except CardVideoProblem as problem:
    raise MessageProblem(str(problem)) from problem
  return found[1] if found else None


def _checked(message, sent_by: str, level: str, when: dict | None, video_id: int | None) -> dict:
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
    "saved_video_id": video_id,
  }


def _add_notice(connection, audience: str, target_id: int | None, values: dict) -> int:
  keep_for_message(connection, values["saved_video_id"], values["effective_at"])
  return connection.execute(
    """
    INSERT INTO member_notices (audience, user_id, group_id, html, text, sent_by, level, effective_at, expires_at, saved_video_id)
    VALUES (%(audience)s, %(notice_user_id)s, %(group_id)s, %(html)s, %(text)s, %(sent_by)s, %(level)s, %(effective_at)s, %(expires_at)s, %(saved_video_id)s)
    RETURNING id
    """,
    values | {
      "audience": audience,
      "notice_user_id": target_id if audience == "user" else None,
      "group_id": target_id if audience == "group" else None,
    },
  ).fetchone()[0]


def _add_copies(connection, notice_id: int, values: dict, user_ids: list[int] | None) -> int:
  """A copy of the notice for each of user_ids (None: every account) that is not closed, in one statement; an account
  already at MAX_MESSAGES_PER_USER is left out. Returns how many."""
  return connection.execute(
    f"""
    INSERT INTO member_messages (user_id, html, text, sent_by, level, effective_at, expires_at, notice_id)
    SELECT u.id, %(html)s, %(text)s, %(sent_by)s, %(level)s, %(effective_at)s, %(expires_at)s, %(notice_id)s
    FROM users u
    WHERE u.disabled_at IS NULL AND (SELECT count(*) FROM member_messages m WHERE m.user_id = u.id) < %(most)s
      {"" if user_ids is None else "AND u.id = ANY (%(user_ids)s)"}
    """,
    values | {"notice_id": notice_id, "most": MAX_MESSAGES_PER_USER, "user_ids": user_ids},
  ).rowcount


def send(user_id: int, message, sent_by: str, level: str = "notification", when: dict | None = None, video_id: int | None = None) -> dict:
  """Keeps a message for a member. message: {"html": ...} (from the editor) or {"text": ...}; level one of LEVELS;
  when: what dates() gave (None: from now on, never expires); video_id: one of the sender's
  card videos (card_videos.chosen)."""
  values = _checked(message, sent_by, level, when, video_id) | {"user_id": user_id}
  with connect() as connection:
    if connection.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone() is None:
      raise MessageProblem("There is no such account. It may have been deleted.")
    count = connection.execute("SELECT count(*) FROM member_messages WHERE user_id = %s", (user_id,)).fetchone()[0]
    if count >= MAX_MESSAGES_PER_USER:
      raise MessageProblem(f"This account already has {MAX_MESSAGES_PER_USER} messages.")
    row = connection.execute(
      f"""
      INSERT INTO member_messages (user_id, html, text, sent_by, level, effective_at, expires_at, notice_id)
      VALUES (%(user_id)s, %(html)s, %(text)s, %(sent_by)s, %(level)s, %(effective_at)s, %(expires_at)s, %(notice_id)s)
      RETURNING {COLUMNS}
      """,
      values | {"notice_id": _add_notice(connection, "user", user_id, values)},
    ).fetchone()
  return _describe(row)


def count_all_users() -> int:
  """How many accounts a message to all users goes to: every account that is not closed."""
  with connect() as connection:
    return connection.execute("SELECT count(*) FROM users WHERE disabled_at IS NULL").fetchone()[0]


def send_to_all(message, sent_by: str, level: str = "notification", when: dict | None = None, video_id: int | None = None) -> int:
  """Keeps a message for every account that is not closed, in one statement (all or none). An account already at
  MAX_MESSAGES_PER_USER is left out, and one made later does not get it. Returns how many it was left for."""
  values = _checked(message, sent_by, level, when, video_id)
  with connect() as connection:
    return _add_copies(connection, _add_notice(connection, "all", None, values), values, None)


def subject_of(text: str) -> str:
  """The start of a notice's words, for lists and a group's Sent table."""
  subject = " ".join(text.split())
  return subject if len(subject) <= 80 else subject[:79].rstrip() + "…"


def send_to_group(group_id: int, user_ids: list[int], message, sent_by: str, sender: str, level: str, when: dict, skipped: int, video_id: int | None = None) -> int:
  """A notice to a group: a copy for each of user_ids, all or none, and its line in the group's Sent table (by sent_by;
  skipped members had no copy to get). sender is the name the members see. Returns how many it was left for."""
  values = _checked(message, sender, level, when, video_id)
  with connect() as connection:
    notice_id = _add_notice(connection, "group", group_id, values)
    sent = _add_copies(connection, notice_id, values, user_ids)
    connection.execute(
      """
      WITH line AS (
        INSERT INTO group_messages (group_id, kind, subject, text, sent_by, emailed, skipped)
        VALUES (%s, 'notice', %s, %s, %s, %s, %s) RETURNING id
      )
      UPDATE member_notices SET group_message_id = (SELECT id FROM line) WHERE id = %s
      """,
      (group_id, subject_of(values["text"]), values["text"], sent_by, sent, skipped + len(user_ids) - sent, notice_id),
    )
  return sent


NOTICE_COLUMNS = """
  n.id, n.html, n.text, n.sent_by, n.level, n.effective_at, n.expires_at, n.created_at, n.updated_at,
  CASE WHEN n.effective_at > now() THEN 'waiting' WHEN n.expires_at <= now() THEN 'expired' ELSE 'showing' END,
  (SELECT count(*) FROM member_messages m WHERE m.notice_id = n.id),
  (SELECT count(*) FROM member_messages m WHERE m.notice_id = n.id AND m.read_at IS NOT NULL),
  n.saved_video_id
"""


def _describe_notice(row, zone: ZoneInfo) -> dict:
  effective_at, expires_at, created_at, updated_at = row[5:9]
  return {
    "id": row[0],
    "subject": subject_of(row[2]),
    "html": row[1],
    "sent_by": row[3],
    "level": row[4],
    "effective_at": effective_at.isoformat() if effective_at else None,
    # The days as the forms show them: the first day it shows, and the last (the day before expires_at).
    "effective_on": (effective_at or created_at).astimezone(zone).date().isoformat(),
    "expires_on": (expires_at.astimezone(zone).date() - timedelta(days=1)).isoformat() if expires_at else "",
    "sent_on": created_at.astimezone(zone).date().isoformat(),
    "edited_on": updated_at.astimezone(zone).date().isoformat() if updated_at else "",
    "state": row[9],
    "recipients": row[10],
    "seen": row[11],
    "saved_video_id": row[12],
  }


def _audience(audience: str, target_id: int | None) -> tuple[str, list]:
  """The condition for the notices of one account, one group or all users, so that a notice is only ever reached
  through the page it belongs to."""
  if audience not in AUDIENCES:
    raise MessageProblem("Please say whose notices.")
  if audience == "all":
    return "n.audience = 'all'", []
  return f"n.audience = '{audience}' AND n.{audience}_id = %s", [target_id]


def list_notices(audience: str, target_id: int | None = None, timezone_name: str = "UTC") -> list[dict]:
  """The latest notices sent to an account ("user"), a group ("group") or all users ("all"), newest first, each with
  its state (waiting, showing or expired), how many have it and how many have seen it."""
  zone = _zone(timezone_name)
  condition, parameters = _audience(audience, target_id)
  with connect() as connection:
    rows = connection.execute(
      f"SELECT {NOTICE_COLUMNS} FROM member_notices n WHERE {condition} ORDER BY n.created_at DESC, n.id DESC LIMIT %s",
      [*parameters, MOST_NOTICES_LISTED],
    ).fetchall()
  return [_describe_notice(row, zone) for row in rows]


def get_notice(notice_id: int, audience: str, target_id: int | None = None, timezone_name: str = "UTC") -> dict:
  zone = _zone(timezone_name)
  condition, parameters = _audience(audience, target_id)
  with connect() as connection:
    row = connection.execute(
      f"SELECT {NOTICE_COLUMNS} FROM member_notices n WHERE n.id = %s AND {condition}", [notice_id, *parameters]
    ).fetchone()
  if row is None:
    raise MessageProblem("There is no such notice here. It may have been deleted.")
  return _describe_notice(row, zone)


def update_notice(notice_id: int, audience: str, target_id: int | None, details: dict) -> dict:
  """Changes a notice's words, level, dates and video for everyone who got it. details: html or text, level,
  effective_on, expires_on, timezone and saved_video (left out it stays; the one it has may be anyone's, another must be
  the changer's own). Who sent it stays, and a copy that was seen stays seen."""
  timezone_name = str(details.get("timezone") or "UTC")
  notice = get_notice(notice_id, audience, target_id, timezone_name)
  video_id = notice["saved_video_id"]
  if "saved_video" in details and str(details["saved_video"] or "") != str(video_id or ""):
    video_id = chosen_video(details)
  values = _checked(details, notice["sent_by"], str(details.get("level") or ""), dates(details, notice), video_id) | {"id": notice_id}
  changes = "html = %(html)s, text = %(text)s, level = %(level)s, effective_at = %(effective_at)s, expires_at = %(expires_at)s"
  with connect() as connection:
    # A video it already had is only kept longer when the notice was moved to a later day.
    if video_id != notice["saved_video_id"] or values["effective_at"]:
      keep_for_message(connection, video_id, values["effective_at"])
    connection.execute(f"UPDATE member_notices SET {changes}, saved_video_id = %(saved_video_id)s, updated_at = now() WHERE id = %(id)s", values)
    connection.execute(f"UPDATE member_messages SET {changes} WHERE notice_id = %(id)s", values)
    connection.execute(
      """
      UPDATE group_messages SET subject = %(subject)s, text = %(text)s
      WHERE id = (SELECT group_message_id FROM member_notices WHERE id = %(id)s)
      """,
      values | {"subject": subject_of(values["text"])},
    )
  return get_notice(notice_id, audience, target_id, timezone_name)


def delete_notice(notice_id: int, audience: str, target_id: int | None = None) -> dict:
  """Takes a notice away from everyone who got it, seen or not, with its line in the group's Sent table."""
  notice = get_notice(notice_id, audience, target_id)
  with connect() as connection:
    connection.execute("DELETE FROM member_messages WHERE notice_id = %s", (notice_id,))
    connection.execute(
      "DELETE FROM group_messages WHERE id = (SELECT group_message_id FROM member_notices WHERE id = %s)", (notice_id,)
    )
    connection.execute("DELETE FROM member_notices WHERE id = %s", (notice_id,))
  return notice


def _sameness(message: dict) -> tuple:
  """What two messages share when a reader would take them for the same: the words (in any case, whatever the
  punctuation and formatting), the links and pictures, and the video."""
  text = message_to_text(message["html"])
  words = " ".join(re.findall(r"\w+", text.casefold())) or text
  return words, tuple(re.findall(r'(?:href|src)="([^"]*)"', message["html"])), message["video"]


def _is_duplicate(message: dict, other: dict) -> bool:
  apart = datetime.fromisoformat(message["created_at"]) - datetime.fromisoformat(other["created_at"])
  return abs(apart) <= DUPLICATE_WITHIN and _sameness(message) == _sameness(other)


def _without_duplicates(messages: list[dict]) -> list[dict]:
  """The messages, newest first as given, each one only once (the newest)."""
  kept = []
  for message in messages:
    if not any(_is_duplicate(message, other) for other in kept):
      kept.append(message)
  return kept


def take_unread(user_id: int) -> list[dict]:
  """The member's unread messages that are effective and not expired, newest first, marked read as they are handed over
  (they are about to be shown). A duplicate is marked read but not handed over: the same message among them, or one the
  member has seen already."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      UPDATE member_messages SET read_at = now()
      WHERE user_id = %s AND read_at IS NULL AND {IS_EFFECTIVE} AND {IS_NOT_EXPIRED}
      RETURNING {COLUMNS}
      """,
      (user_id,),
    ).fetchall()
    messages = _without_duplicates(
      sorted((_describe(row) for row in rows), key=lambda message: (message["created_at"], message["id"]), reverse=True)
    )
    if not messages:
      return []
    seen = [
      _describe(row)
      for row in connection.execute(
        f"SELECT {COLUMNS} FROM member_messages WHERE user_id = %s AND id <> ALL (%s) AND {IS_EFFECTIVE} AND read_at IS NOT NULL AND {SHOWN_FROM} >= %s",
        (user_id, [row[0] for row in rows], min(row[3] for row in rows) - DUPLICATE_WITHIN),
      ).fetchall()
    ]
  return [message for message in messages if not any(_is_duplicate(message, other) for other in seen)]


def all_messages(user_id: int) -> list[dict]:
  """Every message the member was sent, newest first, but not one still to come, nor one that expired unread, and a
  duplicate only once (the newest)."""
  with connect() as connection:
    rows = connection.execute(
      f"""
      SELECT {COLUMNS} FROM member_messages
      WHERE user_id = %s AND {IS_EFFECTIVE} AND ({IS_NOT_EXPIRED} OR read_at IS NOT NULL)
      ORDER BY {SHOWN_FROM} DESC, id DESC
      """,
      (user_id,),
    ).fetchall()
  return _without_duplicates([_describe(row) for row in rows])
