"""Workflow cards from Planning Center People (planning_center_workflows.py), the client's reading of them, and their
place on My schedule. Planning Center is faked; the database is real, with @pc-workflows-test.example accounts and
person ids from 992000001."""

import pytest

from datetime import datetime, timezone

import pii_sql
import planning_center
import planning_center_login
import planning_center_sync
import planning_center_workflows
import scheduled_tasks
from search import connect

# The real reader, kept before the fixture fakes it.
REAL_WORKFLOW_CARDS = planning_center.workflow_cards

DOMAIN = "pc-workflows-test.example"
PREFIX = "992000"


def _clean():
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  fake = {"workflows": [], "cards": {}}
  monkeypatch.setattr(planning_center, "workflows", lambda most=500: fake["workflows"])
  monkeypatch.setattr(planning_center, "workflow_cards", lambda workflow_id, most=5000: fake["cards"].get(workflow_id, []))
  _clean()
  yield fake
  _clean()


def account(name, person, closed=False):
  with connect() as connection:
    return pii_sql.insert_user(
      connection, email=f"{name}@{DOMAIN}", first_name=name.title(), last_name="Test", password_hash="x",
      planning_center_person_id=PREFIX + person, planning_center_org_id="77",
      disabled_at=pii_sql.Raw("now()") if closed else None,
    )


def card(number, about, assignee, step="Call them", due_days_ago=None, stage="ready", overdue=False):
  return {
    "id": PREFIX + str(500 + number), "person_id": PREFIX + about, "person_name": f"Person {about}",
    "assignee_id": (PREFIX + assignee) if assignee else "", "step": step, "stage": stage, "overdue": overdue,
    "snooze_until": "", "due_days_ago": due_days_ago, "moved_to_step_at": "2026-12-10T15:00:00Z",
    "created_at": "2026-12-01T15:00:00Z",
  }


def test_open_cards_assigned_to_connected_accounts_are_kept_and_follow_planning_center(faked):
  ruth = account("ruth", "001")
  boaz = account("boaz", "002")
  account("orpah", "003", closed=True)
  faked["workflows"] = [{"id": "11", "name": "New visitor"}, {"id": "12", "name": "Benevolence request"}]
  faked["cards"] = {
    "11": [card(1, "101", "001", due_days_ago=3), card(2, "102", "002", due_days_ago=-2), card(3, "103", "")],
    "12": [card(4, "104", "001", step="Meet"), card(5, "105", "003"), card(6, "106", "009")],
  }

  counts = planning_center_workflows.import_cards()

  assert counts == {
    "workflows": 2, "cards": 6, "added": 3, "updated": 0, "removed": 0, "not_connected": 2, "unassigned": 1,
  }
  ruths = planning_center_workflows.member_cards(ruth)
  assert [each["person_name"] for each in ruths] == ["Person 101", "Person 104"]
  assert ruths[0]["due"] == "Overdue by 3 days" and ruths[0]["overdue"]
  assert ruths[0]["address"] == "https://people.planningcenteronline.com/workflows/11"
  assert ruths[1]["workflow_name"] == "Benevolence request" and ruths[1]["step_name"] == "Meet"
  assert planning_center_workflows.member_cards(boaz)[0]["due"] == "Due in 2 days"
  assert scheduled_tasks.member_tasks(ruth)["workflow_cards"] == ruths

  # In Planning Center: Ruth's first card moves on a step, her second is completed (no longer listed), and Boaz's is
  # given to Ruth.
  faked["cards"] = {
    "11": [card(1, "101", "001", step="Visit", due_days_ago=0), card(2, "102", "001", due_days_ago=-2)],
    "12": [],
  }
  counts = planning_center_workflows.import_cards()

  assert (counts["added"], counts["updated"], counts["removed"]) == (1, 1, 2)
  ruths = planning_center_workflows.member_cards(ruth)
  assert [(each["person_name"], each["step_name"], each["due"]) for each in ruths] == [
    ("Person 101", "Visit", "Due today"), ("Person 102", "Call them", "Due in 2 days"),
  ]
  assert planning_center_workflows.member_cards(boaz) == []


def test_a_finished_sync_imports_the_cards_and_counts_them(faked, monkeypatch):
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: [])
  monkeypatch.setattr(planning_center_sync, "_gone", lambda *arguments, **options: None)
  monkeypatch.setattr(planning_center_sync, "activity", lambda now: {"services": {}, "groups": {}, "groups_keys": {}, "events_by_group": {}})
  monkeypatch.setattr(
    planning_center_sync.planning_center_groups, "import_groups",
    lambda *arguments: {"counts": {"groups_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_teams, "import_teams",
    lambda *arguments: {"counts": {"teams_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_songs, "sync_songs",
    lambda: {"counts": {"songs_added": 0, "arrangements_added": 0}, "problems": []},
  )
  ruth = account("ruth", "001")
  faked["workflows"] = [{"id": "11", "name": "New visitor"}]
  faked["cards"] = {"11": [card(1, "101", "001")]}
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_sync_state")

  result = planning_center_sync.run(now=datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc))

  assert result["finished"]
  assert result["counts"]["workflow_cards_added"] == 1
  assert "Workflow cards: 1 added" in planning_center_sync.summary(result)
  assert len(planning_center_workflows.member_cards(ruth)) == 1
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_sync_state")


def test_planning_center_not_answering_changes_nothing(faked, monkeypatch):
  ruth = account("ruth", "001")
  faked["workflows"] = [{"id": "11", "name": "New visitor"}]
  faked["cards"] = {"11": [card(1, "101", "001")]}
  planning_center_workflows.import_cards()

  def refuse(workflow_id, most=5000):
    raise planning_center.PlanningCenterProblem("Planning Center is busy.", 503)

  monkeypatch.setattr(planning_center, "workflow_cards", refuse)
  with pytest.raises(planning_center_workflows.ImportProblem):
    planning_center_workflows.import_cards()
  assert len(planning_center_workflows.member_cards(ruth)) == 1


def test_the_client_keeps_only_open_cards_with_their_person_and_step(monkeypatch):
  def get_all(path, params=None, most=2000):
    assert path == "people/v2/workflows/11/cards"
    assert params["include"] == "current_step,person"
    items = [
      {"id": "1", "type": "WorkflowCard", "stage": "ready", "overdue": True, "calculated_due_at_in_days_ago": 4,
       "relationships": {"person": "101", "assignee": "201", "current_step": "31"}},
      {"id": "2", "type": "WorkflowCard", "stage": "completed", "completed_at": "2026-12-01T00:00:00Z",
       "relationships": {"person": "102", "assignee": "201", "current_step": "31"}},
      {"id": "3", "type": "WorkflowCard", "stage": "ready", "removed_at": "2026-12-01T00:00:00Z",
       "relationships": {"person": "103", "assignee": "201"}},
      {"id": "4", "type": "WorkflowCard", "stage": "snoozed", "snooze_until": "2026-12-20T00:00:00Z",
       "relationships": {"person": "104"}},
    ]
    included = {
      ("Person", "101"): {"first_name": "Naomi", "last_name": "Test"},
      ("Person", "104"): {"name": "Jesse Test"},
      ("WorkflowStep", "31"): {"name": "Call them"},
    }
    return items, included

  monkeypatch.setattr(planning_center, "get_all", get_all)
  cards = REAL_WORKFLOW_CARDS("11")
  assert [each["id"] for each in cards] == ["1", "4"]
  assert cards[0]["person_name"] == "Naomi Test" and cards[0]["assignee_id"] == "201"
  assert cards[0]["step"] == "Call them" and cards[0]["due_days_ago"] == 4
  assert cards[1]["person_name"] == "Jesse Test" and cards[1]["assignee_id"] == "" and cards[1]["stage"] == "snoozed"
