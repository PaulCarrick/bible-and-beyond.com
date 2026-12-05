"""Import from Planning Center on My schedule (planning_center_schedule.py). Planning Center is faked; the database is
real, with this file's own @pc-schedule-test.example accounts."""

from datetime import date

import httpx
import pytest

import pii_sql
import planning_center
import planning_center_schedule
import scheduled_tasks
from search import connect

DOMAIN = "pc-schedule-test.example"
ROOT = planning_center.API_ADDRESS
TODAY = date(2026, 12, 5)


class Answer:
  def __init__(self, status, body=None):
    self.status_code = status
    self._body = body or {}
    self.headers = {}

  def json(self):
    return self._body


@pytest.fixture(autouse=True)
def setting_up(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  planning_center._cache.clear()
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
  yield
  planning_center._cache.clear()
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


def account(name, **columns):
  with connect() as connection:
    return pii_sql.insert_user(connection, email=f"{name}@{DOMAIN}", password_hash="x", **columns)


def schedule(schedule_id, sort_date, status="C", team="Worship", position="Vocals", plan_id="900"):
  return {
    "type": "Schedule", "id": schedule_id,
    "attributes": {
      "sort_date": sort_date, "dates": "Some Sunday", "service_type_name": "Sunday Service",
      "team_name": team, "team_position_name": position, "status": status,
    },
    "relationships": {"plan": {"data": {"type": "Plan", "id": plan_id}}},
  }


def fake_schedule(monkeypatch, items, refuse_filter=False):
  asked = []

  def get(address, params=None, auth=None, headers=None, timeout=None):
    asked.append((address, params))
    if refuse_filter and (params or {}).get("filter"):
      return Answer(400)
    return Answer(200, {"data": items, "links": {}})

  monkeypatch.setattr(httpx, "get", get)
  return asked


def test_the_coming_schedule_is_imported_and_a_second_run_adds_nothing(monkeypatch):
  user_id = account("ruth", planning_center_person_id="555", planning_center_org_id="77")
  asked = fake_schedule(monkeypatch, [
    schedule("s1", "2026-12-13T09:00:00Z"),
    schedule("s2", "2026-12-20T09:00:00Z", status="U", team="Hospitality", position="Greeter"),
    schedule("s3", "2026-12-27T09:00:00Z", status="D"),
    schedule("s0", "2026-11-29T09:00:00Z"),
  ])

  first = planning_center_schedule.import_schedule(user_id, today=TODAY)
  assert first == {"added": 2, "skipped": 0, "declined": 1, "removed": 0}
  assert asked[0][0] == f"{ROOT}/services/v2/people/555/schedules"
  assert asked[0][1]["filter"] == "future"

  planning_center._cache.clear()
  again = planning_center_schedule.import_schedule(user_id, today=TODAY)
  assert again == {"added": 0, "skipped": 2, "declined": 1, "removed": 0}

  lists = scheduled_tasks.member_tasks(user_id, today=TODAY)
  imported = [task for task in lists["upcoming"] if task.get("source") == "planning_center"]
  assert [(task["task_name"], task["on_date"], task["confirmed"]) for task in imported] == [
    ("Worship – Vocals", "2026-12-13", True),
    ("Hospitality – Greeter", "2026-12-20", False),
  ]
  assert imported[0]["owner_name"] == "Planning Center"
  assert "Sunday Service" in imported[0]["description_html"]


def test_only_new_items_are_added_when_planning_center_has_more(monkeypatch):
  user_id = account("boaz", planning_center_person_id="556", planning_center_org_id="77")
  fake_schedule(monkeypatch, [schedule("s1", "2026-12-13T09:00:00Z")])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY)["added"] == 1

  planning_center._cache.clear()
  fake_schedule(monkeypatch, [schedule("s1", "2026-12-13T09:00:00Z"), schedule("s9", "2027-01-03T09:00:00Z")])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY) == {"added": 1, "skipped": 1, "declined": 0, "removed": 0}


def test_without_the_future_filter_the_past_is_left_out(monkeypatch):
  user_id = account("naomi", planning_center_person_id="557", planning_center_org_id="77")
  asked = fake_schedule(
    monkeypatch, [schedule("old", "2026-10-04T09:00:00Z"), schedule("new", "2026-12-06T09:00:00Z")], refuse_filter=True,
  )
  assert planning_center_schedule.import_schedule(user_id, today=TODAY) == {"added": 1, "skipped": 0, "declined": 0, "removed": 0}
  assert "filter" not in (asked[-1][1] or {})


def test_an_account_not_connected_or_a_site_without_the_token_is_refused(monkeypatch):
  user_id = account("eli")
  fake_schedule(monkeypatch, [])
  with pytest.raises(planning_center_schedule.ImportProblem, match="not connected to Planning Center") as refused:
    planning_center_schedule.import_schedule(user_id, today=TODAY)
  assert refused.value.status_code == 400

  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  with pytest.raises(planning_center_schedule.ImportProblem, match="site is not connected") as refused:
    planning_center_schedule.import_schedule(user_id, today=TODAY)
  assert refused.value.status_code == 503


def test_a_planning_center_refusal_is_explained(monkeypatch):
  user_id = account("ruth2", planning_center_person_id="558", planning_center_org_id="77")
  monkeypatch.setattr(httpx, "get", lambda *arguments, **keywords: Answer(401))
  with pytest.raises(planning_center_schedule.ImportProblem, match="did not accept") as refused:
    planning_center_schedule.import_schedule(user_id, today=TODAY)
  assert refused.value.status_code == 502


def test_items_no_longer_in_planning_center_are_taken_off_but_past_and_today_stay(monkeypatch):
  user_id = account("ruth3", planning_center_person_id="559", planning_center_org_id="77")
  fake_schedule(monkeypatch, [
    schedule("today", "2026-12-05T18:00:00Z"), schedule("gone", "2026-12-13T09:00:00Z"),
    schedule("stays", "2026-12-20T09:00:00Z"), schedule("declined-later", "2026-12-27T09:00:00Z"),
  ])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY)["added"] == 4
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_schedule_items (user_id, schedule_id, on_date) VALUES (%s, 'old', '2026-11-01')""",
      (user_id,),
    )

  planning_center._cache.clear()
  # Planning Center now lists one fewer, and one was declined since; "today" has dropped off its "future" list.
  fake_schedule(monkeypatch, [schedule("stays", "2026-12-20T09:00:00Z"), schedule("declined-later", "2026-12-27T09:00:00Z", status="D")])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY) == {"added": 0, "skipped": 1, "declined": 1, "removed": 2}
  with connect() as connection:
    left = [row[0] for row in connection.execute(
      "SELECT schedule_id FROM planning_center_schedule_items WHERE user_id = %s ORDER BY on_date", (user_id,),
    ).fetchall()]
  assert left == ["old", "today", "stays"]


def test_nothing_is_removed_when_planning_center_does_not_answer(monkeypatch):
  user_id = account("ruth4", planning_center_person_id="560", planning_center_org_id="77")
  fake_schedule(monkeypatch, [schedule("s1", "2026-12-13T09:00:00Z")])
  planning_center_schedule.import_schedule(user_id, today=TODAY)
  planning_center._cache.clear()
  monkeypatch.setattr(httpx, "get", lambda *arguments, **keywords: Answer(500))
  with pytest.raises(planning_center_schedule.ImportProblem):
    planning_center_schedule.import_schedule(user_id, today=TODAY)
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM planning_center_schedule_items WHERE user_id = %s", (user_id,)).fetchone()[0] == 1
