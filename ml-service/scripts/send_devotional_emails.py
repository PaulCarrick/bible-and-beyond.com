"""Send the daily devotional emails, the prayer list emails, the verses a day, the groups' scheduled messages
(group_schedules.py), the task reminders (scheduled_tasks.py), the appointment reminders
(appointments.py), the verse cards members scheduled (scheduled_cards.py) and the birthday reminders to group leaders
(birthday_reminders.py) that are due, and starts the Planning Center sync when its schedule says
(planning_center_sync_schedule.py). It also deletes the card videos past their month (card_videos.py). A systemd timer runs this every few minutes.

    .venv/bin/python scripts/send_devotional_emails.py

It sends what is due now (a visitor's chosen time, in their own time zone, has come and today's email has not
gone yet), prints how many it sent, and exits. It is safe to run at any time and more than once.
"""

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import appointments  # noqa: E402
import birthday_reminders  # noqa: E402
import card_videos  # noqa: E402
import group_schedules  # noqa: E402
import planning_center_sync_schedule  # noqa: E402
import prayer_list  # noqa: E402
import scheduled_cards  # noqa: E402
import scheduled_tasks  # noqa: E402
import verse_a_day  # noqa: E402
from subscriptions import send_due  # noqa: E402


def main() -> int:
  logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
  result = send_due()
  print(f"devotionals: sent {result['sent']}, failed {result['failed']}, skipped {result['skipped']}" + (" (another run was sending)" if result["already_running"] else ""))
  prayers = prayer_list.send_due()
  print(f"prayer list: sent {prayers['sent']}, failed {prayers['failed']}, nothing new {prayers['empty']}" + (" (another run was sending)" if prayers["already_running"] else ""))
  verses = verse_a_day.send_due()
  print(f"verse a day: sent {verses['sent']}, failed {verses['failed']}" + (" (another run was sending)" if verses["already_running"] else ""))
  scheduled = group_schedules.send_due()
  print(f"group schedules: sent {scheduled['sent']}, failed {scheduled['failed']}, too late {scheduled['late']}" + (" (another run was sending)" if scheduled["already_running"] else ""))
  reminders = scheduled_tasks.send_due()
  print(f"task reminders: sent {reminders['sent']}, failed {reminders['failed']}, skipped {reminders['skipped']}" + (" (another run was sending)" if reminders["already_running"] else ""))
  appointment_reminders = appointments.send_due()
  print(f"appointment reminders: sent {appointment_reminders['sent']}, failed {appointment_reminders['failed']}, skipped {appointment_reminders['skipped']}" + (" (another run was sending)" if appointment_reminders["already_running"] else ""))
  cards = scheduled_cards.send_due()
  print(f"scheduled cards: sent {cards['sent']}, failed {cards['failed']}, to try again {cards['waiting']}" + (" (another run was sending)" if cards["already_running"] else ""))
  birthdays = birthday_reminders.send_due()
  print(f"birthday reminders: sent {birthdays['sent']}, failed {birthdays['failed']}" + (" (another run was sending)" if birthdays["already_running"] else ""))
  # After the scheduled emails, which keep the videos they send for another month.
  videos = card_videos.remove_old()
  if videos:
    print(f"card videos: deleted {videos} past their month")
  sync = planning_center_sync_schedule.start_due()
  if sync["started"] or sync["skipped"]:
    print("planning center sync: " + ("started" if sync["started"] else f"skipped, {sync['reason']}"))
  return 1 if result["failed"] or prayers["failed"] or verses["failed"] or scheduled["failed"] or reminders["failed"] or appointment_reminders["failed"] or cards["failed"] or birthdays["failed"] else 0


if __name__ == "__main__":
  sys.exit(main())
