"""The Planning Center sync (planning_center_sync.py): accounts made, found and connected, batches, the pass, the
pace. Planning Center is faked; the database is real, with @pc-sync-test.example accounts and person ids from
990000001."""

import time
from datetime import datetime, timedelta, timezone

import pytest

import pii_sql
import planning_center
import planning_center_group_events
import planning_center_login
import planning_center_schedule
import planning_center_sync
from search import connect

DOMAIN = "pc-sync-test.example"
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


def person(number, first, last="Moab", emails=(), phones=(), active=True, child=False):
  return {
    "id": str(990000000 + number), "first_name": first, "last_name": last, "name": f"{first} {last}",
    "first_names": {first.casefold()}, "active": active, "child": child, "emails": list(emails), "phones": list(phones),
  }


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM users WHERE planning_center_person_id LIKE '99000%%'")
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
    connection.execute("DELETE FROM planning_center_sync_state")


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  fake = {"people": [], "imported": []}
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: fake["people"])

  def schedule(user_id, today=None):
    fake["imported"].append(("schedule", user_id))
    return {"added": 2, "removed": 0}

  def events(user_id, now=None):
    fake["imported"].append(("events", user_id))
    return {"added": 1, "removed": 1}

  monkeypatch.setattr(planning_center_schedule, "import_schedule", schedule)
  monkeypatch.setattr(planning_center_group_events, "import_events", events)
  _clean()
  yield fake
  _clean()


def account_of(person_id):
  with connect() as connection:
    row = connection.execute(
      """SELECT id, first_name, last_name, email, login_phone, email_verified_at, phone_verified_at, open_ai_queries,
        use_conversations, use_maps, share_lists, login, send_via_sms, sms_number, planning_center_sync_created_at
      FROM users WHERE planning_center_person_id = %s""",
      (person_id,),
    ).fetchone()
  if not row:
    return None
  import pii

  names = ("id", "first_name", "last_name", "email", "login_phone", "email_verified_at", "phone_verified_at",
           "open_ai_queries", "use_conversations", "use_maps", "share_lists", "login", "send_via_sms", "sms_number",
           "created_by_sync")
  found = dict(zip(names, row))
  found["email"], found["login_phone"] = pii.decrypt(found["email"]), pii.decrypt(found["login_phone"])
  return found


def test_a_person_with_no_account_gets_one_connected_and_filled_in(faked):
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"], phones=["(206) 555-0101"])]
  result = planning_center_sync.run(now=NOW)
  made = account_of("990000001")
  assert made and made["first_name"] == "Ruth" and made["last_name"] == "Moab" and made["email"] == f"ruth@{DOMAIN}"
  assert made["email_verified_at"] is None and made["phone_verified_at"] is None
  assert made["open_ai_queries"] and made["use_conversations"] and made["use_maps"] and made["share_lists"] and made["login"]
  assert not made["send_via_sms"] and made["sms_number"] is None
  assert made["created_by_sync"] is not None
  assert result["counts"]["created"] == 1
  assert faked["imported"] == [("schedule", made["id"]), ("events", made["id"])]
  assert result["counts"]["schedule_added"] == 2 and result["counts"]["events_removed"] == 1


def test_an_existing_account_with_their_address_is_connected_not_doubled(faked):
  with connect() as connection:
    user_id = pii_sql.insert_user(connection, email=f"Ruth@{DOMAIN}", password_hash="x", first_name="Ruthie")
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])]
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["connected"] == 1 and result["counts"]["created"] == 0
  assert account_of("990000001")["id"] == user_id
  assert faked["imported"] == [("schedule", user_id), ("events", user_id)]


def test_an_account_already_connected_is_only_brought_up_to_date(faked):
  with connect() as connection:
    user_id = pii_sql.insert_user(
      connection, email=f"other@{DOMAIN}", password_hash="x", planning_center_person_id="990000001",
    )
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])]
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["had"] == 1 and result["counts"]["created"] == 0
  assert faked["imported"] == [("schedule", user_id), ("events", user_id)]


def test_a_family_sharing_an_address(faked):
  shared = f"family@{DOMAIN}"
  faked["people"] = [
    person(1, "Boaz", emails=[shared]),
    person(2, "Ruth", emails=[shared], phones=["206-555-0102"]),
    person(3, "Obed", emails=[shared]),
  ]
  result = planning_center_sync.run(now=NOW)
  assert account_of("990000001")["email"] == shared
  ruth = account_of("990000002")
  assert ruth["email"] is None and ruth["login_phone"] == "+12065550102"
  assert account_of("990000003") is None
  assert result["counts"]["created"] == 2 and result["counts"]["no-address"] == 1
  assert [each["person_id"] for each in result["problems"]] == ["990000003"]


def test_a_shared_address_account_goes_to_the_one_whose_first_name_it_has(faked):
  shared = f"family@{DOMAIN}"
  with connect() as connection:
    user_id = pii_sql.insert_user(connection, email=shared, password_hash="x", first_name="Ruth")
  faked["people"] = [person(1, "Boaz", emails=[shared], phones=["206-555-0103"]), person(2, "Ruth", emails=[shared])]
  planning_center_sync.run(now=NOW)
  assert account_of("990000002")["id"] == user_id
  boaz = account_of("990000001")
  assert boaz["id"] != user_id and boaz["login_phone"] == "+12065550103"


def test_inactive_people_and_children_are_left_out(faked):
  faked["people"] = [
    person(1, "Naomi", emails=[f"naomi@{DOMAIN}"], active=False),
    person(2, "Obed", emails=[f"obed@{DOMAIN}"], child=True),
  ]
  result = planning_center_sync.run(now=NOW)
  assert account_of("990000001") is None and account_of("990000002") is None
  assert result["counts"]["inactive"] == 1 and result["counts"]["child"] == 1 and result["finished"]


def test_a_closed_account_is_not_reopened_or_doubled(faked):
  with connect() as connection:
    pii_sql.insert_user(connection, email=f"ruth@{DOMAIN}", password_hash="x", disabled_at=pii_sql.Raw("now()"))
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])]
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["closed"] == 1 and account_of("990000001") is None and faked["imported"] == []


def test_progress_is_saved_and_a_finished_sync_starts_again_from_the_first(faked, monkeypatch):
  monkeypatch.setattr(planning_center_sync, "BATCH", 2)
  faked["people"] = [person(number, f"P{number}", emails=[f"p{number}@{DOMAIN}"]) for number in (1, 2, 3)]
  first = planning_center_sync.run(now=NOW)
  assert first["finished"] and first["counts"]["created"] == 3
  status = planning_center_sync.status()
  assert not status["running"] and status["finished_at"] and status["result"]["done"] == 3
  assert status["result"]["total"] == 3 and status["result"]["counts"]["created"] == 3
  again = planning_center_sync.run(now=NOW + timedelta(days=1))
  assert again["finished"] and again["counts"]["had"] == 3 and again["counts"]["created"] == 0


def test_a_dry_run_changes_nothing(faked):
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])]
  result = planning_center_sync.run(now=NOW, dry_run=True)
  assert result["counts"]["created"] == 1 and account_of("990000001") is None and faked["imported"] == []
  with connect() as connection:
    assert connection.execute("SELECT last_run_at FROM planning_center_sync_state").fetchone()[0] is None
  assert "would be made" in planning_center_sync.summary(result)


def test_planning_center_refusing_stops_the_sync_and_sync_again_carries_on(faked, monkeypatch):
  faked["people"] = [person(number, f"P{number}", emails=[f"p{number}@{DOMAIN}"]) for number in (1, 2)]
  real = planning_center_schedule.import_schedule

  def refused(user_id, today=None):
    if account_of("990000002") and account_of("990000002")["id"] == user_id:
      try:
        raise planning_center.PlanningCenterProblem("limited", 429)
      except planning_center.PlanningCenterProblem as problem:
        raise planning_center_schedule.ImportProblem("no") from problem
    return real(user_id, today)

  monkeypatch.setattr(planning_center_schedule, "import_schedule", refused)
  result = planning_center_sync.run(now=NOW)
  assert result["stopped"] and not result["finished"]
  status = planning_center_sync.status()
  assert not status["finished_at"] and status["result"]["stopped"] and status["result"]["done"] == 1
  with connect() as connection:
    assert connection.execute("SELECT last_person_id FROM planning_center_sync_state").fetchone()[0] == 990000001
  monkeypatch.setattr(planning_center_schedule, "import_schedule", real)
  carried_on = planning_center_sync.run(now=NOW)
  assert carried_on["finished"] and carried_on["counts"]["created"] == 2 and carried_on["counts"]["had"] == 1
  assert planning_center_sync.status()["result"]["done"] == 2


def test_only_one_sync_runs_at_a_time(faked):
  with connect() as connection:
    connection.execute("SELECT pg_advisory_lock(%s)", (planning_center_sync.LOCK_NUMBER,))
    try:
      assert planning_center_sync.is_running()
      assert "running already" in planning_center_sync.run(now=NOW)["idle"]
    finally:
      connection.execute("SELECT pg_advisory_unlock(%s)", (planning_center_sync.LOCK_NUMBER,))
  assert not planning_center_sync.is_running()


def test_names_are_left_out_of_the_summary_unless_asked(faked):
  faked["people"] = [person(1, "Obed", emails=[])]
  result = planning_center_sync.run(now=NOW)
  assert "Obed" not in planning_center_sync.summary(result)
  assert "Obed Moab" in planning_center_sync.summary(result, show_names=True)


def test_the_pace_keeps_requests_within_the_window(monkeypatch):
  monkeypatch.setattr(planning_center, "_pace", None)
  started = time.monotonic()
  monkeypatch.setattr(planning_center, "_pace", {"most": 2, "seconds": 0.3, "tries": 2, "longest_wait": 1, "keep": 60})
  planning_center._sent.clear()
  for _ in range(3):
    planning_center._wait_turn()
  assert time.monotonic() - started >= 0.29
  planning_center._sent.clear()


def test_someone_not_in_services_or_groups_is_not_a_failed_import(faked, monkeypatch):
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])]

  def not_there(user_id, today=None):
    try:
      raise planning_center.PlanningCenterProblem("no such person", 404)
    except planning_center.PlanningCenterProblem as problem:
      raise planning_center_schedule.ImportProblem("no") from problem

  monkeypatch.setattr(planning_center_schedule, "import_schedule", not_there)
  result = planning_center_sync.run(now=NOW)
  assert result["finished"] and result["counts"]["import_failed"] == 0 and result["counts"]["events_added"] == 1
