"""The verse cards that the scheduled messages of a member's groups and teams will carry, listed on My cards (added
2026-12-22 at the owner's request: "display any scheduled cards that the user as a team leader will send ... list the
group").

A schedule (group_schedules.py) is listed while it waits to go and carries a card: a saved card, a card's video, or a
verse card (a new random verse each time, so it has no picture yet). Whose: those of the groups and teams the member
leads (led_schedule.led_group_ids), and those that carry a card of the member's own, whoever leads the group.

Only shown here: a schedule is changed and removed on the group's page of the admin site.
"""

from pathlib import Path

import card_videos
import group_schedules
import groups
import led_schedule
import saved_cards
from appointments import when_label
from custom_cards import CardProblem
from search import connect

# Which schedules, of those the member may see. A card or video that was deleted leaves its schedule without one.
_SHOWN = """
  s.next_run_at IS NOT NULL
  AND (s.group_id = ANY(%(led)s) OR s.card_user_id = %(user)s)
  AND (card.id IS NOT NULL OR video.id IS NOT NULL OR s.kind = 'verse')
"""

_FROM = """
  FROM group_schedules s
  JOIN member_groups g ON g.id = s.group_id
  LEFT JOIN saved_cards card ON card.id = s.saved_card_id
  LEFT JOIN card_videos video ON video.id = s.saved_video_id
"""


def list_scheduled(user_id: int) -> list[dict]:
  """The waiting schedules that carry a card, the soonest first."""
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT s.id, {groups.shown_name('g')}, s.subject, s.kind, s.next_run_at, s.member_id IS NOT NULL,
            card.caption, card.words, card.message_html, card.file_name, video.title, video.key,
            s.repeat, s.on_date, s.day_of_month, s.weekday, s.week_of_month, s.send_time, s.timezone
          {_FROM} WHERE {_SHOWN} ORDER BY s.next_run_at, s.id""",
      {"led": led_schedule.led_group_ids(connection, user_id), "user": user_id},
    ).fetchall()
  return [_describe(row) for row in rows]


def _describe(row) -> dict:
  schedule_id, group, subject, kind, next_run_at, to_one_member, caption, words, message_html, file_name, video_title, video_key = row[:12]
  schedule = dict(zip(("repeat", "on_date", "day_of_month", "weekday", "week_of_month", "send_time", "timezone"), row[12:]))
  picture = Path(file_name).stem if file_name else video_key
  if kind == "verse":
    title = "A verse card, with a new random verse each time"
  elif video_key:
    title = video_title
  else:
    # A card with the member's own message has nothing of the verse: its words instead.
    title = words if message_html else caption
  return {
    "id": schedule_id,
    "group": group,
    "to_one_member": to_one_member,
    "subject": subject,
    "title": title,
    "when": when_label(next_run_at, schedule["timezone"]),
    "repeats": None if schedule["repeat"] == "once" else group_schedules.describe(schedule),
    "is_video": video_key is not None,
    "thumbnail": f"/scheduled-group-cards/{schedule_id}/thumbnail?v={picture[:8]}" if picture else None,
  }


def thumbnail(user_id: int, schedule_id: int) -> Path:
  """The picture of the card or video a schedule carries, only for someone it is listed for."""
  with connect() as connection:
    row = connection.execute(
      f"SELECT card.file_name, video.key {_FROM} WHERE s.id = %(schedule)s AND {_SHOWN}",
      {"led": led_schedule.led_group_ids(connection, user_id), "user": user_id, "schedule": schedule_id},
    ).fetchone()
  path = None
  if row and row[0]:
    path = saved_cards.thumbnail_path(row[0])
  elif row and row[1]:
    path = card_videos.public_file(row[1], ".jpg")
  if path is None or not path.is_file():
    raise CardProblem("That card is not one of your groups'.", 404)
  return path
