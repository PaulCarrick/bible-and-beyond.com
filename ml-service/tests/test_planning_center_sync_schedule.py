"""The schedule of the Planning Center sync (planning_center_sync_schedule.py): the times, the checks, and the sync
started once at its time by the five-minute job. The sync itself is faked (start_in_background, is_running)."""

from datetime import date, datetime, time, timedelta, timezone

import pytest

import planning_center
import planning_center_sync
import planning_center_sync_schedule as schedules
from search import connect

# A Friday.
NOW = datetime(2026, 12, 18, 13, 0, tzinfo=timezone.utc)


def rule(**values):
  base = {
    "repeat": "weekly", "interval_count": 1, "weekdays": [], "weeks_of_month": [], "day_of_month": None,
    "first_date": date(2026, 12, 1), "run_time": time(2, 0), "timezone": "America/Los_Angeles",
  }
  return {**base, **values}


@pytest.fixture(autouse=True)
def clean():
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_sync_schedule")
  yield
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_sync_schedule")


@pytest.fixture
def started(monkeypatch):
  calls = []
  monkeypatch.setattr(planning_center, "is_configured", lambda: True)
  monkeypatch.setattr(planning_center_sync, "is_running", lambda: False)
  monkeypatch.setattr(planning_center_sync, "start_in_background", lambda: calls.append(True))
  return calls


def test_the_next_time_for_each_kind_in_the_schedules_own_time_zone():
  # 2:00 AM in Los Angeles is 10:00 UTC in December.
  assert schedules.next_time(rule(repeat="daily"), NOW) == datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
  assert schedules.next_time(rule(weekdays=[0]), NOW) == datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)
  assert schedules.next_time(rule(weekdays=[4]), NOW) == datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
  assert schedules.next_time(rule(repeat="monthly_day", day_of_month=31), NOW) == datetime(2026, 12, 31, 10, 0, tzinfo=timezone.utc)
  # The 31st is the last day of February.
  after_january = datetime(2027, 1, 31, 12, 0, tzinfo=timezone.utc)
  assert schedules.next_time(rule(repeat="monthly_day", day_of_month=31), after_january).date() == date(2027, 2, 28)
  first_sunday = rule(repeat="monthly_weekday", weekdays=[6], weeks_of_month=[1])
  assert schedules.next_time(first_sunday, NOW).date() == date(2027, 1, 3)
  # Nothing before the start.
  assert schedules.next_time(rule(repeat="daily", first_date=date(2027, 3, 1)), NOW).date() == date(2027, 3, 1)


def test_the_words():
  assert schedules.describe(rule(repeat="daily")) == "Every day at 2:00 AM (America/Los_Angeles)"
  assert schedules.describe(rule(weekdays=[0])) == "Every week on Monday at 2:00 AM (America/Los_Angeles)"
  assert schedules.describe(rule(repeat="monthly_day", day_of_month=15, run_time=time(23, 30))).startswith("Every month on the 15th at 11:30 PM")


@pytest.mark.parametrize("details, words", [
  ({"repeat": "hourly"}, "how often"),
  ({"repeat": "weekly", "weekdays": []}, "day of the week"),
  ({"repeat": "monthly_day"}, "day of the month"),
  ({"repeat": "daily", "run_time": "late"}, "hours and minutes"),
  ({"repeat": "daily", "run_time": "02:00", "timezone": "Mars/Olympus"}, "time zone"),
])
def test_a_schedule_that_cannot_be_kept_is_refused(details, words):
  with pytest.raises(schedules.ScheduleProblem, match=words):
    schedules.check({"run_time": "02:00", "timezone": "UTC", **details})


def test_saved_replaced_and_removed():
  saved = schedules.save({"repeat": "weekly", "weekdays": [0], "first_date": "2026-12-01", "run_time": "02:00", "timezone": "America/Los_Angeles"}, "admin", now=NOW)
  assert saved["next_run_at"] == "2026-12-21T10:00:00+00:00"
  assert saved["description"] == "Every week on Monday at 2:00 AM (America/Los_Angeles)"
  assert saved["set_by"] == "admin"
  # Only the fields its repeat uses are kept.
  saved = schedules.save({"repeat": "daily", "weekdays": [3], "first_date": "2026-12-01", "run_time": "04:15", "timezone": "UTC"}, "paul", now=NOW)
  assert (saved["repeat"], saved["weekdays"], saved["run_time"]) == ("daily", [], "04:15")
  assert schedules.get()["next_run_at"] == "2026-12-19T04:15:00+00:00"
  assert schedules.remove() is True
  assert schedules.get() is None
  assert schedules.remove() is False


def test_the_sync_starts_once_at_its_time_and_the_time_moves_on(started):
  schedules.save({"repeat": "daily", "first_date": "2026-12-01", "run_time": "02:00", "timezone": "UTC"}, "admin", now=NOW)
  assert schedules.start_due(now=NOW)["started"] is False
  due = datetime(2026, 12, 19, 2, 1, tzinfo=timezone.utc)
  assert schedules.start_due(now=due)["started"] is True
  # The five-minute job again: nothing more.
  assert schedules.start_due(now=due + timedelta(minutes=5))["started"] is False
  assert started == [True]
  schedule = schedules.get()
  assert schedule["next_run_at"] == "2026-12-20T02:00:00+00:00"
  assert schedule["last_result"] == "Started."


def test_a_time_missed_is_caught_up_once(started):
  schedules.save({"repeat": "daily", "first_date": "2026-12-01", "run_time": "02:00", "timezone": "UTC"}, "admin", now=NOW)
  later = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
  assert schedules.start_due(now=later)["started"] is True
  assert schedules.start_due(now=later)["started"] is False
  assert started == [True]
  assert schedules.get()["next_run_at"] == "2026-12-26T02:00:00+00:00"


def test_a_sync_still_running_or_planning_center_not_set_up_skips_that_time(started, monkeypatch):
  schedules.save({"repeat": "daily", "first_date": "2026-12-01", "run_time": "02:00", "timezone": "UTC"}, "admin", now=NOW)
  monkeypatch.setattr(planning_center_sync, "is_running", lambda: True)
  outcome = schedules.start_due(now=datetime(2026, 12, 19, 2, 0, tzinfo=timezone.utc))
  assert (outcome["started"], outcome["skipped"]) == (False, True)
  assert schedules.get()["last_result"] == "Skipped: A sync was still running."
  monkeypatch.setattr(planning_center_sync, "is_running", lambda: False)
  monkeypatch.setattr(planning_center, "is_configured", lambda: False)
  assert schedules.start_due(now=datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc))["skipped"] is True
  assert started == []
  assert schedules.get()["next_run_at"] == "2026-12-21T02:00:00+00:00"
