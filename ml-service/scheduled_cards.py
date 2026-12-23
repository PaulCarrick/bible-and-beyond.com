"""Verse cards sent later (added 2026-12-22 at the owner's request: "ask for a date and time (default to now) to send the
card"): the Send box of Make your own card and My cards (custom_cards.py) has a date and time, now to start.

- A card for now (up to a minute ahead, or up to NOW_MINUTES ago, as the box may stand open a while) goes at once, as
  before. A later one is kept in scheduled_cards with a copy of its picture (in the saved cards' folder), so it goes
  as it was when it was scheduled, even if the card on My cards is changed or deleted.
- One may go as the video made of the card (card_videos.py) instead of its picture (2026-12-22, the owner's request).
  The video is kept a month from when it goes; one deleted meanwhile leaves the picture to go, and one made anew takes
  the old one's place, here too.
- The five-minute job (scripts/send_devotional_emails.py) sends it, so within about five minutes after its time. It is
  claimed before sending, so it never goes twice; one that could not go is tried again at the next runs, TRIES times
  in all. One more than LATE_HOURS late (the job was not running, or an older backup was restored) is not sent and says
  so. The sender must still be able to log in, and the recipient is checked again.
- My cards lists the waiting ones, to cancel, and those that went or failed for KEEP_DAYS days.
- It counts toward the sender's cards a day on the day it is scheduled. At most MOST_WAITING wait for one member.
- A typed email address is kept encrypted (pii.py) and never logged.
"""

import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import card_videos
import custom_cards
import message_cards
import pii
import saved_cards
from appointments import when_label
from custom_cards import CardProblem
from search import connect

logger = logging.getLogger("scheduled_cards")

# Only one run at a time sends (a Postgres advisory lock number; the other jobs use 7281001 to 7281011).
LOCK_NUMBER = 7281012
NOW_MINUTES = 10
DAYS_AHEAD = 366
MOST_WAITING = 50
TRIES = 3
LATE_HOURS = 24
KEEP_DAYS = 7
PAUSE_SECONDS = 0.5

_NAME = "NULLIF(trim(concat_ws(' ', recipient.first_name, recipient.last_name)), '')"


def later_moment(send_at: datetime | None, now: datetime | None = None) -> datetime | None:
  """The moment a card should go when that is later, or None when it should go now."""
  if send_at is None:
    return None
  if send_at.tzinfo is None:
    raise CardProblem("Choose a date and time.")
  now = now or datetime.now(timezone.utc)
  if send_at < now - timedelta(minutes=NOW_MINUTES):
    raise CardProblem("Choose a date and time that has not passed yet.")
  if send_at <= now + timedelta(minutes=1):
    return None
  if send_at > now + timedelta(days=DAYS_AHEAD):
    raise CardProblem("Choose a date within the next year.")
  return send_at


def schedule(
  sender: dict,
  send_at: datetime,
  timezone_name: str | None,
  recipient_id: int | None,
  email_address: str | None,
  editing_card_id: int | None,
  background_id: str | None,
  saved_card_id: int | None,
  send_video: bool = False,
  send_copy: bool = False,
  **choices,
) -> dict:
  """Keeps a card to be sent at send_at (from later_moment). background_id, saved_card_id and choices are
  custom_cards.prepare's; send_video:
  the video made of saved_card_id goes; send_copy: a copy goes to the sender when it is sent. Returns {"sent_to", "ways": [], "scheduled": when in words, "card": as kept on My cards}."""
  try:
    ZoneInfo(timezone_name or "")
  except Exception:
    timezone_name = "UTC"
  email_address = custom_cards.check_recipient(sender["id"], recipient_id, email_address)
  custom_cards.check_limit(sender["id"])
  with connect() as connection:
    waiting = connection.execute(
      "SELECT count(*) FROM scheduled_cards WHERE user_id = %s AND finished_at IS NULL", (sender["id"],)
    ).fetchone()[0]
  if waiting >= MOST_WAITING:
    raise CardProblem(f"You have {MOST_WAITING} cards waiting to be sent, the most there can be. Cancel one on My cards first.", 409)
  video_id = custom_cards.video_of(sender["id"], saved_card_id) if send_video else None
  found, picture = custom_cards.prepare(sender["id"], background_id=background_id, saved_card_id=saved_card_id, **choices)
  verse = found["verse"]
  message_html = found.get("message_html")
  # A YouVersion Bible's words are not kept in the database (CLAUDE.md).
  words = "" if verse["translation"].startswith("YV-") and not message_html else found["text"]
  file_name = saved_cards.write_files(picture)
  try:
    with connect() as connection:
      connection.execute(
        """INSERT INTO scheduled_cards (user_id, recipient_id, email, send_at, timezone, translation, book, chapter, verse,
             end_verse, reference, caption, words, copyright, message_html, file_name, video_id, send_copy, message_place)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (sender["id"], recipient_id, pii.encrypt(email_address) if email_address else None, send_at, timezone_name,
         verse["translation"], verse["book"], verse["chapter"], verse["verse"], verse.get("end_verse"),
         found["reference"], found["caption"], words, found.get("copyright") or "", message_html, file_name, video_id, send_copy, found.get("message_place")),
      )
      card_videos.keep_for_message(connection, video_id, send_at)
  except Exception:
    saved_cards.remove_files(file_name)
    raise
  custom_cards.count_send(sender["id"])
  logger.info("Member %s scheduled a verse card", sender["id"])
  return {
    "sent_to": email_address or custom_cards.recipient_name(sender["id"], recipient_id),
    "ways": [],
    "scheduled": when_label(send_at, timezone_name),
    "card": custom_cards.keep_sent(sender, found, background_id, picture, editing_card_id, saved_card_id),
  }


def list_scheduled(user_id: int) -> list[dict]:
  """The member's cards waiting to be sent, the soonest first, then those that went or failed lately."""
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT card.id, card.email, {_NAME}, card.send_at, card.timezone, card.caption, card.words, card.message_html,
            card.file_name, card.finished_at, card.sent_by, card.problem, card.video_id IS NOT NULL
          FROM scheduled_cards card LEFT JOIN users recipient ON recipient.id = card.recipient_id
          WHERE card.user_id = %s
          ORDER BY card.finished_at IS NOT NULL, CASE WHEN card.finished_at IS NULL THEN card.send_at END,
            card.finished_at DESC, card.id""",
      (user_id,),
    ).fetchall()
  return [
    {
      "id": row[0],
      "to": pii.decrypt(row[1]) if row[1] else row[2] or "someone who no longer has an account",
      "when": when_label(row[3], row[4]),
      # A card with the member's own message is named by the message.
      "title": row[6] if row[7] else row[5],
      "thumbnail": f"/scheduled-cards/{row[0]}/thumbnail?v={Path(row[8]).stem[:8]}",
      "state": "waiting" if row[9] is None else "failed" if row[11] else "sent",
      "sent_by": row[10],
      "problem": row[11],
      "is_video": row[12],
    }
    for row in rows
  ]


def thumbnail(user_id: int, scheduled_id: int) -> Path:
  with connect() as connection:
    row = connection.execute("SELECT file_name FROM scheduled_cards WHERE id = %s AND user_id = %s", (scheduled_id, user_id)).fetchone()
  if row is None or not saved_cards.thumbnail_path(row[0]).is_file():
    raise CardProblem("That card is not one of yours.", 404)
  return saved_cards.thumbnail_path(row[0])


def cancel(user_id: int, scheduled_id: int) -> None:
  """Takes a scheduled card away: a waiting one is not sent, one that went or failed is only no longer listed."""
  with connect() as connection:
    row = connection.execute(
      """DELETE FROM scheduled_cards WHERE id = %s AND user_id = %s AND (claimed_at IS NULL OR finished_at IS NOT NULL)
         RETURNING file_name""",
      (scheduled_id, user_id),
    ).fetchone()
    if row is None:
      being_sent = connection.execute("SELECT 1 FROM scheduled_cards WHERE id = %s AND user_id = %s", (scheduled_id, user_id)).fetchone()
      if being_sent:
        raise CardProblem("That card is being sent right now, so it cannot be canceled.", 409)
      raise CardProblem("That card is no longer scheduled.", 404)
  saved_cards.remove_files(row[0])


def remove_all(connection, user_id: int) -> None:
  """The files of a member's scheduled cards, when the account is deleted (the rows go with it, ON DELETE CASCADE)."""
  for (file_name,) in connection.execute("SELECT file_name FROM scheduled_cards WHERE user_id = %s", (user_id,)).fetchall():
    saved_cards.remove_files(file_name)


# --- sending (the five-minute job) --------------------------------------------------------------------------


def send_due(now: datetime | None = None) -> dict:
  """Sends each card whose time has come."""
  now = now or datetime.now(timezone.utc)
  result = {"sent": 0, "failed": 0, "waiting": 0, "already_running": False}
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      result["already_running"] = True
      return result
    try:
      _remove_old(now)
      with connect() as connection:
        # A run that was stopped while sending (only one runs at a time): never sent again, as it may have gone.
        connection.execute(
          """UPDATE scheduled_cards SET finished_at = %s, problem = 'Sending it was interrupted, so it may not have gone.'
             WHERE claimed_at IS NOT NULL AND finished_at IS NULL""",
          (now,),
        )
        late = connection.execute(
          """UPDATE scheduled_cards SET finished_at = %s, problem = 'It was not sent: the site was not running at its time.'
             WHERE finished_at IS NULL AND send_at < %s""",
          (now, now - timedelta(hours=LATE_HOURS)),
        ).rowcount
        result["failed"] += late
        due = connection.execute(
          "SELECT id FROM scheduled_cards WHERE finished_at IS NULL AND send_at <= %s ORDER BY send_at, id", (now,)
        ).fetchall()
      for index, (scheduled_id,) in enumerate(due):
        if index:
          time.sleep(PAUSE_SECONDS)
        outcome = _send_one(scheduled_id, now)
        if outcome:
          result[outcome] += 1
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return result


def _send_one(scheduled_id: int, now: datetime) -> str | None:
  """Claims and sends one card; returns "sent", "failed", "waiting" (to be tried again), or None when it was canceled
  meanwhile."""
  fields = ("user_id", "recipient_id", "email", "translation", "book", "chapter", "verse", "end_verse", "reference",
            "caption", "words", "copyright", "message_html", "file_name", "video_id", "send_copy", "attempts",
            "message_place")
  with connect() as connection:
    row = connection.execute(
      f"""UPDATE scheduled_cards SET claimed_at = %s, attempts = attempts + 1
          WHERE id = %s AND claimed_at IS NULL AND finished_at IS NULL RETURNING {', '.join(fields)}""",
      (now, scheduled_id),
    ).fetchone()
  if row is None:
    return None
  card = dict(zip(fields, row))
  try:
    ways = _deliver(card)
  except Exception as problem:
    is_known = isinstance(problem, CardProblem)
    if not is_known:
      logger.error("Scheduled card %s not sent: %s", scheduled_id, type(problem).__name__)
    may_help = not is_known or problem.status_code >= 500
    if may_help and card["attempts"] < TRIES:
      with connect() as connection:
        connection.execute("UPDATE scheduled_cards SET claimed_at = NULL WHERE id = %s", (scheduled_id,))
      return "waiting"
    _finish(scheduled_id, now, problem=str(problem) if is_known else "The card could not be sent.")
    return "failed"
  _finish(scheduled_id, now, sent_by=" and ".join(ways))
  return "sent"


def _deliver(card: dict) -> list[str]:
  with connect() as connection:
    row = connection.execute(
      "SELECT first_name, last_name, email, email_verified_at IS NOT NULL FROM users WHERE id = %s AND disabled_at IS NULL AND login", (card["user_id"],)
    ).fetchone()
  if row is None:
    raise CardProblem("The sender's account is closed.")
  if card["recipient_id"] is None and not card["email"]:
    raise CardProblem("The person it was for no longer has an account.")
  sender = {"id": card["user_id"], "first_name": row[0], "last_name": row[1], "email": pii.decrypt(row[2]) if row[2] else None, "email_verified": row[3]}
  picture = None
  if card["video_id"]:
    try:
      picture = card_videos.message_card(card["user_id"], card["video_id"])
    except card_videos.CardVideoProblem:
      logger.warning("The video of a scheduled card is gone, so its picture goes")
  if picture is None:
    picture = message_cards.save_card(saved_cards.open_picture(saved_cards.picture_path(card["file_name"])))
  address = pii.decrypt(card["email"]) if card["email"] else ""
  return custom_cards.deliver(sender, custom_cards.kept_words(card), picture, card["recipient_id"], address, card["send_copy"])["ways"]


def _finish(scheduled_id: int, now: datetime, sent_by: str | None = None, problem: str | None = None) -> None:
  with connect() as connection:
    connection.execute(
      "UPDATE scheduled_cards SET finished_at = %s, sent_by = %s, problem = %s WHERE id = %s", (now, sent_by, problem, scheduled_id)
    )


def _remove_old(now: datetime) -> None:
  """The cards that went or failed KEEP_DAYS ago, with their pictures."""
  with connect() as connection:
    rows = connection.execute(
      "DELETE FROM scheduled_cards WHERE finished_at < %s RETURNING file_name", (now - timedelta(days=KEEP_DAYS),)
    ).fetchall()
  for (file_name,) in rows:
    saved_cards.remove_files(file_name)
