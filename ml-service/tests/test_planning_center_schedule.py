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
    connection.execute("DELETE FROM member_groups WHERE name LIKE 'PC schedule test %%'")
  yield
  planning_center._cache.clear()
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
    connection.execute("DELETE FROM member_groups WHERE name LIKE 'PC schedule test %%'")


def account(name, **columns):
  with connect() as connection:
    return pii_sql.insert_user(connection, email=f"{name}@{DOMAIN}", password_hash="x", **columns)


def schedule(schedule_id, sort_date, status="C", team="Worship", position="Vocals", plan_id="900", relationships=None):
  return {
    "type": "Schedule", "id": schedule_id,
    "attributes": {
      "sort_date": sort_date, "dates": "Some Sunday", "service_type_name": "Sunday Service",
      "team_name": team, "team_position_name": position, "status": status,
    },
    "relationships": {"plan": {"data": {"type": "Plan", "id": plan_id}}, **(relationships or {})},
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

  # Without the Planning Center token nothing of Planning Center shows on My schedule (the owner's rule, 2026-12-19).
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  hidden = scheduled_tasks.member_tasks(user_id, today=TODAY)
  assert [task for task in hidden["upcoming"] if task.get("source") == "planning_center"] == []
  assert hidden["workflow_cards"] == []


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


def test_items_keep_planning_centers_team_and_position_ids_and_are_tied_to_site_teams_by_id(monkeypatch):
  user_id = account("lydia", planning_center_person_id="557", planning_center_org_id="77")
  with connect() as connection:
    imported = connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, kind, planning_center_team_id,
        made_from_planning_center) VALUES ('PC schedule test Worship', 1, 'Leader', '', 'team', 'sched-t1', true)
      RETURNING id""").fetchone()[0]
    connection.execute(
      "INSERT INTO team_positions (group_id, name, planning_center_position_id) VALUES (%s, 'Vocals', 'sched-p1')",
      (imported,))
    linked = connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, kind, linked_planning_center_team_id)
      VALUES ('PC schedule test Singers', 1, 'Leader', '', 'team', 'sched-t1') RETURNING id""").fetchone()[0]
    connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, kind)
      VALUES ('PC schedule test Worship', 1, 'Leader', '', 'team')""")
  # Imported before the ids were kept: no team id, as a row from before would have.
  fake_schedule(monkeypatch, [schedule("s1", "2026-12-13T09:00:00Z")])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY)["added"] == 1
  first = planning_center_schedule.member_items(user_id, TODAY)[0]
  assert first["planning_center_team_id"] is None and first["teams"] == []

  # The next import fills in the ids of the item already there (Planning Center's schedule names the team; the
  # position comes from the imported team's own Planning Center positions) and adds one that names its position.
  planning_center._cache.clear()
  team = {"team": {"data": {"type": "Team", "id": "sched-t1"}}}
  fake_schedule(monkeypatch, [
    schedule("s1", "2026-12-13T09:00:00Z", relationships=team),
    schedule("s2", "2026-12-20T09:00:00Z", position="Keys",
             relationships={**team, "team_position": {"data": {"type": "TeamPosition", "id": "sched-p2"}}}),
    schedule("s3", "2026-12-27T09:00:00Z", team="Ushers", relationships={"team": {"data": {"type": "Team", "id": "sched-t9"}}}),
  ])
  assert planning_center_schedule.import_schedule(user_id, today=TODAY) == {
    "added": 2, "skipped": 1, "declined": 0, "removed": 0,
  }
  items = planning_center_schedule.member_items(user_id, TODAY)
  assert [(item["planning_center_team_id"], item["planning_center_position_id"]) for item in items] == [
    ("sched-t1", "sched-p1"), ("sched-t1", "sched-p2"), ("sched-t9", None),
  ]
  # Tied to the imported team and the site team linked to it, never to the site team that only shares the name.
  assert [team["id"] for team in items[0]["teams"]] == [linked, imported]
  assert "Team on this site: PC schedule test Singers, PC schedule test Worship" in items[0]["description_html"]
  assert items[2]["teams"] == [] and "Team on this site" not in items[2]["description_html"]
  # My schedule's heading for each: the site team imported from its team (before one only linked), else Planning Center.
  assert [item["group"] for item in items] == ["PC schedule test Worship", "PC schedule test Worship", "Planning Center"]


def imported_item(monkeypatch, name, person_id):
  """A connected member with one coming imported item, "s1" on plan 900; answers (user id, item id)."""
  user_id = account(name, planning_center_person_id=person_id, planning_center_org_id="77")
  fake_schedule(monkeypatch, [schedule("s1", "2026-12-13T09:00:00Z")])
  planning_center_schedule.import_schedule(user_id, today=TODAY)
  planning_center._cache.clear()
  with connect() as connection:
    item_id = connection.execute(
      "SELECT id FROM planning_center_schedule_items WHERE user_id = %s", (user_id,),
    ).fetchone()[0]
  return user_id, item_id


def fake_place(monkeypatch, person_id, status=200, plan_person="777", deleted_status=204):
  """Planning Center answering the schedule item's own address, and recording what is deleted."""
  deleted = []

  def get(address, params=None, auth=None, headers=None, timeout=None):
    assert address == f"{ROOT}/services/v2/people/{person_id}/schedules/s1"
    if status != 200:
      return Answer(status)
    relationships = {
      "service_type": {"data": {"type": "ServiceType", "id": "12"}},
      "plan": {"data": {"type": "Plan", "id": "900"}},
      "team": {"data": {"type": "Team", "id": "31"}},
    }
    if plan_person:
      relationships["plan_person"] = {"data": {"type": "PlanPerson", "id": plan_person}}
    return Answer(200, {"data": {"type": "Schedule", "id": "s1", "attributes": {"team_position_name": "Vocals"},
                                  "relationships": relationships}})

  def delete(address, auth=None, headers=None, timeout=None):
    deleted.append(address)
    return Answer(deleted_status)

  monkeypatch.setattr(httpx, "get", get)
  monkeypatch.setattr(httpx, "delete", delete)
  return deleted


def items_of(user_id):
  with connect() as connection:
    return connection.execute("SELECT count(*) FROM planning_center_schedule_items WHERE user_id = %s", (user_id,)).fetchone()[0]


def test_remove_takes_the_member_off_the_planning_center_plan_and_my_schedule(monkeypatch):
  user_id, item_id = imported_item(monkeypatch, "naomi", "601")
  deleted = fake_place(monkeypatch, "601")
  removed = planning_center_schedule.remove_item(user_id, item_id, today=TODAY)
  assert deleted == [f"{ROOT}/services/v2/service_types/12/plans/900/team_members/777"]
  assert removed == {"task_name": "Worship – Vocals", "on_date": "2026-12-13", "was_confirmed": True, "team_id": ""}
  assert items_of(user_id) == 0


def test_a_refusal_by_planning_center_changes_nothing(monkeypatch):
  user_id, item_id = imported_item(monkeypatch, "naomi2", "602")
  fake_place(monkeypatch, "602", deleted_status=403)
  with pytest.raises(planning_center_schedule.ImportProblem, match="did not take you off") as refused:
    planning_center_schedule.remove_item(user_id, item_id, today=TODAY)
  assert refused.value.status_code == 502
  assert items_of(user_id) == 1


def test_an_item_gone_from_planning_center_is_only_removed_here(monkeypatch):
  user_id, item_id = imported_item(monkeypatch, "naomi3", "603")
  deleted = fake_place(monkeypatch, "603", status=404)
  planning_center_schedule.remove_item(user_id, item_id, today=TODAY)
  assert deleted == []
  assert items_of(user_id) == 0


def test_without_its_plan_person_the_place_is_found_on_the_plan(monkeypatch):
  user_id, item_id = imported_item(monkeypatch, "naomi4", "604")
  deleted = fake_place(monkeypatch, "604", plan_person="")
  schedule_get = httpx.get

  def get(address, params=None, auth=None, headers=None, timeout=None):
    if address.endswith("/plans/900/team_members"):
      return Answer(200, {"data": [
        {"type": "PlanPerson", "id": "880", "attributes": {"team_position_name": "Vocals"},
         "relationships": {"person": {"data": {"id": "999"}}, "team": {"data": {"id": "31"}}}},
        {"type": "PlanPerson", "id": "881", "attributes": {"team_position_name": "vocals"},
         "relationships": {"person": {"data": {"id": "604"}}, "team": {"data": {"id": "31"}}}},
      ], "links": {}})
    return schedule_get(address, params, auth, headers, timeout)

  monkeypatch.setattr(httpx, "get", get)
  planning_center_schedule.remove_item(user_id, item_id, today=TODAY)
  assert deleted == [f"{ROOT}/services/v2/service_types/12/plans/900/team_members/881"]


def test_a_past_item_or_another_members_item_is_refused(monkeypatch):
  user_id, item_id = imported_item(monkeypatch, "naomi5", "605")
  other = account("orpah", planning_center_person_id="606", planning_center_org_id="77")
  deleted = fake_place(monkeypatch, "605")
  with pytest.raises(planning_center_schedule.ImportProblem) as missing:
    planning_center_schedule.remove_item(other, item_id, today=TODAY)
  assert missing.value.status_code == 404
  with pytest.raises(planning_center_schedule.ImportProblem, match="already happened"):
    planning_center_schedule.remove_item(user_id, item_id, today=date(2026, 12, 14))
  assert deleted == [] and items_of(user_id) == 1
