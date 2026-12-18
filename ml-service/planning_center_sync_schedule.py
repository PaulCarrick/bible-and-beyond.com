"""A schedule for the Planning Center sync (2026-12-18, the owner's request: "Sync is taking too long. For the first
step, let's add a scheduled sync button to the sync page. If clicked, it should ask for a period (daily, weekly,
monthly) for weekly and monthly, we need the day of the week or the day of the month. We also need a time. On the
back end, run the sync as a background job that occurs based on the period selected").

One schedule at most (table planning_center_sync_schedule, migration 128), its days chosen as a task's on the
Tasks page (the owner's request the same day: "Look to the scheduled tasks to design the occurrence"; admin_tasks.py:
every few weeks on weekdays, every few months on a day, or on the first ... last of weekdays) or every day, at a time
in a time zone. The five-minute job
(scripts/send_devotional_emails.py) calls start_due(), which, once next_run_at has come, moves next_run_at on to the
next time first (so it starts once however often the job runs) and then starts the sync in the background, the same
way as the Sync button (planning_center_sync.start_in_background). A sync still running at that time is left alone
and that time is skipped; a sync that stopped part way is carried on from there, as with the button. A time missed
while the job was not running is caught up once, not once for every time missed.

The Sync button still works as before, at any time."""

import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import admin_tasks
import planning_center
import planning_center_sync
from search import connect

log = logging.getLogger(__name__)

LOCK_NUMBER = 7281008


class ScheduleProblem(ValueError):
  """A schedule that cannot be kept, with words for the page."""


# --- when ----------------------------------------------------------------------------------------------------

def _falls_on(schedule: dict, day: date) -> bool:
  if schedule["repeat"] == "daily":
    return day >= schedule["first_date"]
  return admin_tasks.occurs_on(schedule, day)


def next_time(schedule: dict, after: datetime) -> datetime:
  """The first time the schedule falls strictly after `after` (UTC)."""
  zone = ZoneInfo(schedule["timezone"])
  day = max(after.astimezone(zone).date(), schedule["first_date"])
  for _ in range(admin_tasks.LOOK_AHEAD_DAYS):
    if _falls_on(schedule, day):
      moment = datetime.combine(day, schedule["run_time"], tzinfo=zone).astimezone(timezone.utc)
      if moment > after:
        return moment
    day += timedelta(days=1)
  raise ScheduleProblem("That schedule has no date in the next two years.")


def describe(schedule: dict) -> str:
  """The schedule in words, such as "Every week on Monday at 2:00 AM (America/Los_Angeles)"."""
  clock = schedule["run_time"].strftime("%I:%M %p").lstrip("0")
  days = "Every day" if schedule["repeat"] == "daily" else admin_tasks.describe(schedule)
  return f"{days} at {clock} ({schedule['timezone']})"


# --- keeping it ----------------------------------------------------------------------------------------------

COLUMNS = (
  "repeat", "interval_count", "weekdays", "weeks_of_month", "day_of_month", "first_date", "run_time", "timezone",
  "next_run_at", "last_run_at", "last_result", "set_by", "updated_at",
)


def _read(connection, lock: bool = False) -> dict | None:
  row = connection.execute(
    f"SELECT {', '.join(COLUMNS)} FROM planning_center_sync_schedule WHERE id = 1" + (" FOR UPDATE" if lock else ""),
  ).fetchone()
  if not row:
    return None
  schedule = dict(zip(COLUMNS, row))
  schedule["weekdays"] = list(schedule["weekdays"] or [])
  schedule["weeks_of_month"] = list(schedule["weeks_of_month"] or [])
  return schedule


def _public(schedule: dict | None) -> dict | None:
  """The schedule as the tool answers it (dates and times as text, the words for the page)."""
  if schedule is None:
    return None
  return {
    "repeat": schedule["repeat"],
    "interval_count": schedule["interval_count"],
    "weekdays": schedule["weekdays"],
    "weeks_of_month": schedule["weeks_of_month"],
    "day_of_month": schedule["day_of_month"],
    "first_date": schedule["first_date"].isoformat(),
    "run_time": schedule["run_time"].strftime("%H:%M"),
    "timezone": schedule["timezone"],
    "next_run_at": schedule["next_run_at"].isoformat(),
    "last_run_at": schedule["last_run_at"].isoformat() if schedule["last_run_at"] else None,
    "last_result": schedule["last_result"],
    "set_by": schedule["set_by"],
    "description": describe(schedule),
  }


def get() -> dict | None:
  with connect() as connection:
    return _public(_read(connection))


def check(details: dict) -> dict:
  """The schedule's fields from the page, checked; only the fields its repeat uses are kept. Every day, or how often
  as a task comes round on the Tasks page (admin_tasks._check_repeat)."""
  repeat = str(details.get("repeat") or "")
  if repeat == "daily":
    try:
      start = date.fromisoformat(str(details.get("first_date"))) if details.get("first_date") else date.today()
    except ValueError:
      raise ScheduleProblem("Choose the date the schedule starts from.") from None
    values = {"repeat": "daily", "interval_count": 1, "weekdays": [], "weeks_of_month": [], "day_of_month": None, "first_date": start}
  else:
    try:
      values = admin_tasks._check_repeat({**details, "repeat": repeat})
    except admin_tasks.TaskProblem as problem:
      raise ScheduleProblem(str(problem).replace("the task comes round", "the sync runs")) from None
    values.pop("weekday", None)
  try:
    values["run_time"] = time.fromisoformat(str(details.get("run_time") or "").strip()).replace(second=0, microsecond=0, tzinfo=None)
  except ValueError:
    raise ScheduleProblem("Give the time as hours and minutes, such as 02:00.") from None
  zone_name = str(details.get("timezone") or "").strip()
  try:
    ZoneInfo(zone_name)
  except (ZoneInfoNotFoundError, ValueError):
    raise ScheduleProblem("Choose a time zone.") from None
  values["timezone"] = zone_name
  return values


def save(details: dict, set_by: str, now: datetime | None = None) -> dict:
  """Keeps the schedule (replacing any other); the first sync is at its next time after now."""
  schedule = check(details)
  schedule["next_run_at"] = next_time(schedule, now or datetime.now(timezone.utc))
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_sync_schedule (id, repeat, interval_count, weekdays, weeks_of_month,
        day_of_month, first_date, run_time, timezone, next_run_at, set_by, updated_at)
      VALUES (1, %(repeat)s, %(interval_count)s, %(weekdays)s, %(weeks_of_month)s, %(day_of_month)s, %(first_date)s,
        %(run_time)s, %(timezone)s, %(next_run_at)s, %(set_by)s, now())
      ON CONFLICT (id) DO UPDATE SET repeat = EXCLUDED.repeat, interval_count = EXCLUDED.interval_count,
        weekdays = EXCLUDED.weekdays, weeks_of_month = EXCLUDED.weeks_of_month, day_of_month = EXCLUDED.day_of_month,
        first_date = EXCLUDED.first_date, run_time = EXCLUDED.run_time, timezone = EXCLUDED.timezone,
        next_run_at = EXCLUDED.next_run_at, set_by = EXCLUDED.set_by, updated_at = now()""",
      {
        **schedule, "weekdays": schedule["weekdays"] or None, "weeks_of_month": schedule["weeks_of_month"] or None,
        "set_by": str(set_by or "")[:200],
      },
    )
    return _public(_read(connection))


def remove() -> bool:
  """Takes the schedule away (a sync running now carries on). True when there was one."""
  with connect() as connection:
    return connection.execute("DELETE FROM planning_center_sync_schedule WHERE id = 1").rowcount > 0


def start_due(now: datetime | None = None) -> dict:
  """Starts the sync when its time has come: {"started", "skipped", "reason"}. Safe to run at any time and more
  than once: the time is moved on before the sync is started."""
  now = now or datetime.now(timezone.utc)
  with connect() as connection:
    if not connection.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      return {"started": False, "skipped": False, "reason": "another run was starting it"}
    schedule = _read(connection, lock=True)
    if schedule is None or schedule["next_run_at"] > now:
      return {"started": False, "skipped": False, "reason": ""}
    if not planning_center.is_configured():
      outcome = {"started": False, "skipped": True, "reason": "Planning Center is not set up (Site settings, Planning Center)."}
    elif planning_center_sync.is_running():
      outcome = {"started": False, "skipped": True, "reason": "A sync was still running."}
    else:
      outcome = {"started": True, "skipped": False, "reason": ""}
    result = "Started." if outcome["started"] else f"Skipped: {outcome['reason']}"
    connection.execute(
      """UPDATE planning_center_sync_schedule SET next_run_at = %s, last_run_at = %s, last_result = %s WHERE id = 1""",
      (next_time(schedule, now), now, result),
    )
  # After the new time is saved, so a failure here never starts it again and again.
  if outcome["started"]:
    try:
      planning_center_sync.start_in_background()
      log.info("The scheduled Planning Center sync was started.")
    except Exception as error:  # Kept on the schedule for the page; the next time tries again.
      log.exception("The scheduled Planning Center sync could not be started.")
      with connect() as connection:
        connection.execute(
          "UPDATE planning_center_sync_schedule SET last_result = %s WHERE id = 1",
          (f"Not started: {type(error).__name__}",),
        )
      outcome = {"started": False, "skipped": True, "reason": f"it could not be started ({type(error).__name__})"}
  return outcome
