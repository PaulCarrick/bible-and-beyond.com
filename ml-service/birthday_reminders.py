"""Birthday Reminders (2026-12-22, the owner's request): while a group or team has the checkbox ticked
(member_groups.birthday_reminders), its leader is emailed 3 days before each member's birthday with the member's name
and the date. The five-minute job (scripts/send_devotional_emails.py) sends them, at 8:00 AM in the leader's time zone.

A member's birthday is the one on their site account, kept encrypted (pii.py), so the dates are compared here and not
in SQL. A contact (no account), an account with no birthday, a closed account and the leader's own account are left
out. The year is never told. Someone born on February 29 is reminded of on February 28 in ordinary years."""

import logging
import time
from datetime import date, datetime, timedelta, timezone
from datetime import time as time_of_day
from zoneinfo import ZoneInfo

import pii
from contact import send_plain_message
from search import connect

logger = logging.getLogger(__name__)

DAYS_BEFORE = 3
SEND_HOUR = 8
# For a group saved without a time zone.
DEFAULT_TIMEZONE = "America/Los_Angeles"
# After an email that could not go, the next try is this much later, until the birthday has passed.
RETRY_AFTER = timedelta(hours=1)
PAUSE_SECONDS = 0.5
# Birthdays told are forgotten after this long.
KEEP_DAYS = 60
# An advisory lock, so that only one run sends at a time.
LOCK_NUMBER = 7281013


def is_timezone(name: str) -> bool:
  try:
    ZoneInfo(name)
  except (KeyError, ValueError, OSError):
    return False
  return True


def next_birthday(born_on: date, today: date) -> date:
  """The birthday that comes next, today included."""
  for year in (today.year, today.year + 1):
    try:
      birthday = born_on.replace(year=year)
    except ValueError:  # February 29 in an ordinary year
      birthday = date(year, 2, 28)
    if birthday >= today:
      return birthday
  raise AssertionError("A birthday comes every year.")


def is_due(birthday: date, now: datetime, zone: ZoneInfo) -> bool:
  """Whether its reminder may go: from 8:00 AM three days before. One whose time was missed (the box was ticked, the
  member added or the site down since) still goes, up to the birthday itself."""
  return now >= datetime.combine(birthday - timedelta(days=DAYS_BEFORE), time_of_day(SEND_HOUR), tzinfo=zone)


def send_due(now: datetime | None = None) -> dict:
  """Emails each leader about the birthdays that are due."""
  now = now or datetime.now(timezone.utc)
  result = {"sent": 0, "failed": 0, "already_running": False}
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      result["already_running"] = True
      return result
    try:
      with connect() as connection:
        connection.execute("DELETE FROM birthday_reminders_sent WHERE birthday_on < %s", (now.date() - timedelta(days=KEEP_DAYS),))
      for reminder in _due(now):
        if not _claim(reminder, now):
          continue
        if result["sent"] or result["failed"]:
          time.sleep(PAUSE_SECONDS)
        result["sent" if _send(reminder) else "failed"] += 1
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return result


def _due(now: datetime) -> list[dict]:
  """The birthdays whose reminder may go now, told already or not."""
  with connect() as connection:
    rows = connection.execute(
      """
      SELECT g.id, g.name, g.kind, g.owner_email, g.birthday_reminders_timezone,
        u.id, u.first_name, u.last_name, u.email, u.login_phone, u.birthday
      FROM member_groups g
      JOIN group_members m ON m.group_id = g.id
      JOIN users u ON u.id = m.user_id
      WHERE g.birthday_reminders AND u.disabled_at IS NULL AND COALESCE(u.birthday, '') <> ''
        AND u.email_lookup IS DISTINCT FROM g.owner_email_lookup
        AND (g.owner_uid = 0 OR u.drupal_uid IS DISTINCT FROM g.owner_uid)
      ORDER BY g.id, u.id
      """
    ).fetchall()
  due = []
  for group_id, group_name, kind, owner_email, timezone_name, user_id, first_name, last_name, email, login_phone, birthday in rows:
    leader_address = pii.decrypt(owner_email)
    if not leader_address:  # a group from Planning Center that was given no leader yet
      continue
    born_on = pii.decrypt(birthday)
    if not born_on:
      continue
    zone = ZoneInfo(timezone_name or DEFAULT_TIMEZONE)
    try:
      birthday_on = next_birthday(date.fromisoformat(born_on), now.astimezone(zone).date())
    except ValueError:
      logger.warning("The birthday of account %s is not a date", user_id)
      continue
    if is_due(birthday_on, now, zone):
      due.append({
        "group_id": group_id, "group_name": group_name, "kind": kind, "leader_address": leader_address,
        "user_id": user_id, "birthday_on": birthday_on, "days": (birthday_on - now.astimezone(zone).date()).days,
        "member_name": " ".join(f"{first_name or ''} {last_name or ''}".split())
          or pii.decrypt(email) or pii.decrypt(login_phone) or "A member with no name",
      })
  return due


def _claim(reminder: dict, now: datetime) -> bool:
  """Marks it as sent before it goes, so it never goes twice; False when it went already or was tried just now."""
  with connect() as connection:
    return connection.execute(
      """
      INSERT INTO birthday_reminders_sent AS told (group_id, user_id, birthday_on, tried_at, sent_at)
      VALUES (%s, %s, %s, %s, %s)
      ON CONFLICT (group_id, user_id, birthday_on) DO UPDATE SET tried_at = EXCLUDED.tried_at, sent_at = EXCLUDED.sent_at
      WHERE told.sent_at IS NULL AND told.tried_at <= %s
      RETURNING group_id
      """,
      (reminder["group_id"], reminder["user_id"], reminder["birthday_on"], now, now, now - RETRY_AFTER),
    ).fetchone() is not None


def _send(reminder: dict) -> bool:
  subject, text = compose(reminder)
  try:
    send_plain_message(reminder["leader_address"], subject, text)
  except Exception as problem:
    # Never the name or the address.
    logger.error("Birthday reminder for group %s not sent: %s", reminder["group_id"], type(problem).__name__)
    with connect() as connection:
      connection.execute(
        "UPDATE birthday_reminders_sent SET sent_at = NULL WHERE group_id = %s AND user_id = %s AND birthday_on = %s",
        (reminder["group_id"], reminder["user_id"], reminder["birthday_on"]),
      )
    return False
  return True


def compose(reminder: dict) -> tuple[str, str]:
  """The subject and the words of one reminder."""
  day = reminder["birthday_on"]
  when = f"{day:%A, %B} {day.day}"
  days = reminder["days"]
  away = "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
  group_name = " ".join(reminder["group_name"].split())
  subject = f"Birthday reminder: {reminder['member_name']}, {day:%B} {day.day}"
  text = (
    f"{reminder['member_name']} has a birthday {away}: {when}.\n\n"
    f"They are in your {reminder['kind']} “{group_name}”.\n\n"
    f"--\nYou get this because Birthday Reminders is ticked for the {reminder['kind']}. "
    f"To stop these emails, untick it on Change the {reminder['kind']}.\n"
  )
  return subject, text
