"""The Planning Center sync (planning_center_sync.py): accounts made, found and connected, batches, the pass, the
pace. Planning Center is faked; the database is real, with @pc-sync-test.example accounts and person ids from
990000001."""

import time
from datetime import datetime, timedelta, timezone

import pytest

import pii
import pii_sql
import planning_center
import planning_center_group_events
import planning_center_login
import planning_center_schedule
import planning_center_sync
from search import connect
from site_users import get_user

# The sweep itself, kept before the fixture below fakes it for the other tests.
REAL_ACTIVITY = planning_center_sync.activity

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
    connection.execute("DELETE FROM planning_center_sync_people WHERE person_id LIKE '99000%%'")


@pytest.fixture(autouse=True)
def faked(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  monkeypatch.setattr(planning_center, "set_pace", lambda *arguments, **options: None)
  fake = {
    "people": [], "imported": [],
    "activity": {"services": {}, "groups": {}, "groups_keys": {}, "events_by_group": {}},
  }
  monkeypatch.setattr(planning_center_sync, "everyone", lambda: fake["people"])
  # The groups and teams are imported at the end of a finished sync; tested in test_planning_center_groups.py and
  # test_planning_center_teams.py.
  monkeypatch.setattr(
    planning_center_sync.planning_center_groups, "import_groups",
    lambda *arguments: {"counts": {"groups_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_teams, "import_teams",
    lambda *arguments: {"counts": {"teams_created": 0, "members_added": 0}, "problems": []},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_workflows, "import_cards",
    lambda: {"added": 0, "updated": 0, "removed": 0},
  )
  monkeypatch.setattr(
    planning_center_sync.planning_center_songs, "sync_songs",
    lambda: {"counts": {"songs_added": 0, "arrangements_added": 0}, "problems": []},
  )
  monkeypatch.setattr(planning_center_sync, "activity", lambda now: fake["activity"])

  def schedule(user_id, today=None):
    fake["imported"].append(("schedule", user_id))
    return {"added": 2, "removed": 0}

  def events(user_id, now=None, **options):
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
  assert made["email_verified_at"] is not None and made["phone_verified_at"] is None
  assert made["open_ai_queries"] and made["use_conversations"] and made["use_maps"] and made["share_lists"] and made["login"]
  assert not made["send_via_sms"] and made["sms_number"] is None
  assert made["created_by_sync"] is not None
  assert result["counts"]["created"] == 1
  assert faked["imported"] == [("schedule", made["id"]), ("events", made["id"])]
  assert result["counts"]["schedule_added"] == 2 and result["counts"]["events_removed"] == 1


def test_the_persons_photo_becomes_the_new_accounts_picture_once(faked, monkeypatch):
  import io

  from PIL import Image

  import head_shots
  import planning_center_photos

  def download(address):
    output = io.BytesIO()
    Image.new("RGB", (300, 300), (10, 120, 60)).save(output, "JPEG")
    return output.getvalue()

  monkeypatch.setattr(planning_center_photos, "_download", download)
  faked["people"] = [
    {**person(1, "Ruth", emails=[f"ruth@{DOMAIN}"]), "avatar": "https://avatars.planningcenteronline.com/uploads/person/1/a.jpg"},
    {**person(2, "Orpah", emails=[f"orpah@{DOMAIN}"]), "avatar": "https://people.planningcenteronline.com/static/no_photo_thumbnail_gray.png"},
  ]
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["pictures_added"] == 1
  ruth = account_of("990000001")["id"]
  assert head_shots.path_for(ruth).exists()
  head_shots.remove(ruth)
  result = planning_center_sync.run(now=NOW + timedelta(days=8), full=True)
  assert result["counts"]["pictures_added"] == 0 and not head_shots.path_for(ruth).exists()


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


def member(number, first, membership="Member", **options):
  return {**person(number, first, **options), "details": {"membership": membership}}


def site_user(person_id):
  return get_user(account_of(person_id)["id"])


def test_a_family_sharing_an_address(faked):
  shared = f"family@{DOMAIN}"
  faked["people"] = [
    person(1, "Boaz", emails=[shared]),
    person(2, "Ruth", emails=[shared], phones=["206-555-0102"]),
    person(3, "Obed", emails=[shared]),
  ]
  result = planning_center_sync.run(now=NOW)
  assert account_of("990000001")["email"] == shared
  # One item is shared and the other her own: she logs in with that.
  ruth = site_user("990000002")
  assert ruth["email"] == "" and ruth["login_phone"] == "+12065550102" and not ruth["shares_login"]
  # Everything is shared but the name: a username.
  obed = site_user("990000003")
  assert obed["email"] == shared and obed["shares_login"] and obed["username"] == "ObedMoab"
  assert result["counts"]["created"] == 3 and result["counts"]["shared"] == 1 and result["problems"] == []


def test_the_same_address_and_phone_with_another_name_logs_in_with_a_username(faked):
  shared = {"emails": [f"family@{DOMAIN}"], "phones": ["206-555-0104"]}
  faked["people"] = [person(1, "Boaz", **shared), person(2, "Ruth", **shared), person(3, "Ruth", **shared)]
  result = planning_center_sync.run(now=NOW)
  assert not site_user("990000001")["shares_login"]
  ruth = site_user("990000002")
  assert ruth["shares_login"] and ruth["username"] == "RuthMoab"
  # The same name too: an exact match, the only kind left out.
  assert account_of("990000003") is None
  assert [(each["person_id"], each["reason"]) for each in result["problems"]] == [("990000003", "same-name")]
  # A second full sync makes nothing more and moves nothing.
  again = planning_center_sync.run(now=NOW + timedelta(days=8), full=True)
  assert again["counts"]["created"] == 0 and again["counts"]["had"] == 2 and again["counts"]["logins_moved"] == 0
  assert again["counts"]["email_changed"] == 0 and again["counts"]["phone_changed"] == 0


def test_the_same_phone_with_another_address_gives_both_a_login_of_their_own(faked):
  faked["people"] = [
    person(1, "Boaz", emails=[f"boaz@{DOMAIN}"], phones=["206-555-0104"]),
    person(2, "Ruth", emails=[f"ruth@{DOMAIN}"], phones=["206-555-0104"]),
  ]
  result = planning_center_sync.run(now=NOW)
  assert account_of("990000002")["email"] == f"ruth@{DOMAIN}"
  assert result["counts"]["created"] == 2 and result["counts"]["shared"] == 0


def test_someone_with_no_address_or_cell_phone_gets_a_username(faked):
  faked["people"] = [person(1, "Ruth"), person(2, "Boaz"), person(3, "Ruth")]
  dry = planning_center_sync.run(dry_run=True, now=NOW)
  assert dry["counts"]["username_only"] == 2 and dry["counts"]["same-name"] == 1
  result = planning_center_sync.run(now=NOW)
  ruth = site_user("990000001")
  assert ruth["username"] == "RuthMoab" and ruth["email"] == "" and ruth["login_phone"] is None and not ruth["shares_login"]
  assert site_user("990000002")["username"] == "BoazMoab"
  # The same name with nothing to tell them apart is an exact match.
  assert account_of("990000003") is None
  assert [each["reason"] for each in result["problems"]] == ["same-name"]
  assert result["counts"]["username_only"] == 2
  again = planning_center_sync.run(now=NOW, full=True)
  assert again["counts"]["created"] == 0 and again["counts"]["had"] == 2


def test_someone_with_only_a_username_gets_the_address_planning_center_has_later(faked):
  shared = f"family@{DOMAIN}"
  faked["people"] = [person(1, "Ruth"), person(2, "Boaz"), person(3, "Obed", emails=[shared])]
  planning_center_sync.run(now=NOW)
  faked["people"] = [person(1, "Ruth", emails=[f"ruth@{DOMAIN}"]), person(2, "Boaz", emails=[shared]), person(3, "Obed", emails=[shared])]
  result = planning_center_sync.run(now=NOW, full=True)
  ruth, boaz = site_user("990000001"), site_user("990000002")
  assert ruth["email"] == f"ruth@{DOMAIN}" and not ruth["shares_login"]
  assert boaz["email"] == shared and boaz["shares_login"] and boaz["username"] == "BoazMoab"
  assert result["counts"]["logins_given"] == 1 and result["counts"]["email_changed"] == 1


def test_someone_with_no_address_cell_phone_or_name_is_left_out(faked):
  faked["people"] = [{**person(1, ""), "last_name": ""}]
  result = planning_center_sync.run(now=NOW)
  assert account_of("990000001") is None
  assert [each["reason"] for each in result["problems"]] == ["no-address"]


def test_a_member_gets_the_login_of_an_account_the_sync_made_that_nobody_used(faked):
  shared = f"family@{DOMAIN}"
  boaz, ruth = member(1, "Boaz", "Regular Attender", emails=[shared]), member(2, "Ruth", emails=[shared])
  faked["people"] = [boaz, ruth]
  result = planning_center_sync.run(now=NOW)
  assert result["counts"]["logins_moved"] == 1
  assert not site_user("990000002")["shares_login"]
  first = site_user("990000001")
  assert first["shares_login"] and first["username"] == "BoazMoab" and first["email"] == shared
  again = planning_center_sync.run(now=NOW + timedelta(days=8), full=True)
  assert again["counts"]["logins_moved"] == 0 and site_user("990000001")["shares_login"]


def test_a_login_someone_has_used_is_never_taken_for_a_member(faked):
  shared = f"family@{DOMAIN}"
  faked["people"] = [member(1, "Boaz", "Regular Attender", emails=[shared])]
  planning_center_sync.run(now=NOW)
  with connect() as connection:
    connection.execute("UPDATE users SET last_login_at = now() WHERE planning_center_person_id = '990000001'")
  faked["people"].append(member(2, "Ruth", emails=[shared]))
  planning_center_sync.run(now=NOW + timedelta(days=1))
  assert not site_user("990000001")["shares_login"]
  assert site_user("990000002")["username"] == "RuthMoab" and site_user("990000002")["shares_login"]


def test_someone_who_shared_gets_an_address_of_their_own_later(faked):
  shared = f"family@{DOMAIN}"
  faked["people"] = [person(1, "Boaz", emails=[shared]), person(2, "Ruth", emails=[shared])]
  planning_center_sync.run(now=NOW)
  assert site_user("990000002")["shares_login"]
  faked["people"][1] = person(2, "Ruth", emails=[f"ruth@{DOMAIN}", shared])
  result = planning_center_sync.run(now=NOW + timedelta(days=8), full=True)
  ruth = site_user("990000002")
  assert ruth["email"] == f"ruth@{DOMAIN}" and not ruth["shares_login"] and ruth["username"] == "RuthMoab"
  assert result["counts"]["logins_given"] == 1


def test_a_dry_run_counts_the_people_who_share(faked):
  shared = {"emails": [f"family@{DOMAIN}"], "phones": ["206-555-0104"]}
  faked["people"] = [person(1, "Boaz", **shared), person(2, "Ruth", **shared), person(3, "Ruth", **shared)]
  counts = planning_center_sync.run(now=NOW, dry_run=True)["counts"]
  assert (counts["created"], counts["shared"], counts["same-name"]) == (2, 1, 1)
  assert account_of("990000001") is None


@pytest.mark.parametrize(
  "membership, expected",
  [("Member", True), ("Active Member", True), ("Former Member", False), ("Non-Member", False), ("Visitor", False), ("", False)],
)
def test_who_counts_as_a_member(membership, expected):
  assert planning_center_sync.is_member(member(1, "Ruth", membership)) is expected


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


def test_every_connected_accounts_email_is_confirmed_and_no_others(faked):
  faked["people"] = [{**person(1, "Ruth", emails=[f"ruth@{DOMAIN}"]), "key": "same"}, person(2, "Boaz", phones=["206-555-0104"])]
  first = planning_center_sync.run(now=NOW)
  assert first["counts"]["emails_confirmed"] == 1
  assert account_of("990000002")["email_verified_at"] is None
  with connect() as connection:
    connection.execute("UPDATE users SET email_verified_at = NULL WHERE planning_center_person_id = '990000001'")
    # Connected, with an address Planning Center does not have for the person.
    pii_sql.insert_user(connection, email=f"naomi@{DOMAIN}", password_hash="x", planning_center_person_id="990000003")
    alone = pii_sql.insert_user(connection, email=f"alone@{DOMAIN}", password_hash="x")
    group_id = connection.execute(
      "INSERT INTO member_groups (owner_uid, owner_name, name) VALUES (990001, 'Leader', 'Confirm test') RETURNING id"
    ).fetchone()[0]
  try:
    with connect() as connection:
      # In a group as a contact, from before the account was connected.
      connection.execute(
        "INSERT INTO group_members (group_id, name, email, email_lookup, stop_token) VALUES (%s, 'Naomi', %s, %s, 'confirm-test')",
        (group_id, pii.encrypt(f"naomi@{DOMAIN}"), pii.email_lookup(f"naomi@{DOMAIN}")),
      )
    faked["people"].append(person(3, "Naomi", emails=[f"another@{DOMAIN}"]))
    dry = planning_center_sync.run(now=NOW, dry_run=True)
    assert dry["counts"]["emails_confirmed"] == 0 and account_of("990000001")["email_verified_at"] is None
    again = planning_center_sync.run(now=NOW + timedelta(days=1))
    # Ruth's record is unchanged, so the sync skipped her; her address is confirmed all the same.
    assert again["counts"]["unchanged"] == 1 and again["counts"]["emails_confirmed"] == 2
    assert account_of("990000001")["email_verified_at"] and account_of("990000003")["email_verified_at"]
    assert not get_user(alone)["email_verified"]
    with connect() as connection:
      joined = connection.execute("SELECT user_id FROM group_members WHERE group_id = %s", (group_id,)).fetchall()
    assert joined == [(account_of("990000003")["id"],)]
    assert planning_center_sync.run(now=NOW + timedelta(days=2))["counts"]["emails_confirmed"] == 0
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE id = %s", (group_id,))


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
  faked["people"] = [person(1, "Obed", emails=[]), person(2, "Obed", emails=[])]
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


def test_a_second_sync_skips_what_has_not_changed(faked):
  ruth = person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])
  ruth["key"] = "people-1"
  faked["people"] = [ruth]
  faked["activity"] = {
    "services": {ruth["id"]: "services-1"}, "groups": {ruth["id"]: [{"id": "5", "name": "Men"}]},
    "groups_keys": {ruth["id"]: "groups-1"}, "events_by_group": {"5": []},
  }
  first = planning_center_sync.run(now=NOW)
  assert first["full"] and len(faked["imported"]) == 2
  faked["imported"].clear()
  second = planning_center_sync.run(now=NOW + timedelta(days=1))
  assert not second["full"] and second["counts"]["unchanged"] == 1 and faked["imported"] == []
  # Only her schedule changed in Planning Center: only it is read again.
  faked["activity"]["services"][ruth["id"]] = "services-2"
  third = planning_center_sync.run(now=NOW + timedelta(days=2))
  user_id = account_of(ruth["id"])["id"]
  assert faked["imported"] == [("schedule", user_id)] and third["counts"]["unchanged"] == 0
  faked["imported"].clear()
  # Her group's events changed: only they are read again.
  faked["activity"]["groups_keys"][ruth["id"]] = "groups-2"
  planning_center_sync.run(now=NOW + timedelta(days=3))
  assert faked["imported"] == [("events", user_id)]
  faked["imported"].clear()
  # A week after the last full sync, everyone is done again.
  last = planning_center_sync.run(now=NOW + timedelta(days=8))
  assert last["full"] and faked["imported"] == [("schedule", user_id), ("events", user_id)]


def test_a_changed_person_has_their_details_compared_again(faked, monkeypatch):
  ruth = person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])
  ruth["key"] = "people-1"
  faked["people"] = [ruth]
  planning_center_sync.run(now=NOW)
  compared = []
  monkeypatch.setattr(
    planning_center_sync.planning_center_details, "update", lambda user_id, details: compared.append(user_id) or [],
  )
  planning_center_sync.run(now=NOW + timedelta(days=1))
  assert compared == []
  ruth["key"] = "people-2"
  planning_center_sync.run(now=NOW + timedelta(days=2))
  assert compared == [account_of(ruth["id"])["id"]]


def test_a_new_person_is_done_in_a_sync_that_skips_the_others(faked):
  ruth = person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])
  ruth["key"] = "people-1"
  faked["people"] = [ruth]
  planning_center_sync.run(now=NOW)
  faked["imported"].clear()
  naomi = person(2, "Naomi", emails=[f"naomi@{DOMAIN}"])
  naomi["key"] = "people-1"
  faked["people"] = [ruth, naomi]
  result = planning_center_sync.run(now=NOW + timedelta(days=1))
  made = account_of(naomi["id"])
  assert result["counts"]["created"] == 1 and result["counts"]["unchanged"] == 1
  assert faked["imported"] == [("schedule", made["id"]), ("events", made["id"])]


def test_an_account_whose_person_is_gone_from_planning_center_is_disconnected(faked):
  ruth = person(1, "Ruth", emails=[f"ruth@{DOMAIN}"])
  naomi = person(2, "Naomi", emails=[f"naomi@{DOMAIN}"])
  faked["people"] = [ruth, naomi]
  planning_center_sync.run(now=NOW)
  naomi_account = account_of(naomi["id"])["id"]
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_schedule_items (user_id, schedule_id, plan_id, on_date, status)
      VALUES (%s, 's1', 'p1', %s, 'confirmed'), (%s, 's0', 'p0', %s, 'confirmed')""",
      (naomi_account, (NOW + timedelta(days=5)).date(), naomi_account, (NOW - timedelta(days=5)).date()),
    )
  faked["people"] = [ruth]
  result = planning_center_sync.run(now=NOW + timedelta(days=1))
  assert result["counts"]["deleted"] == 1 and account_of(naomi["id"]) is None
  assert {"person_id": naomi["id"], "name": "Naomi Moab", "reason": "deleted"} in result["problems"]
  with connect() as connection:
    left = connection.execute(
      "SELECT schedule_id FROM planning_center_schedule_items WHERE user_id = %s", (naomi_account,),
    ).fetchall()
    assert left == [("s0",)]
    assert connection.execute("SELECT 1 FROM users WHERE id = %s", (naomi_account,)).fetchone()
    connection.execute("DELETE FROM users WHERE id = %s", (naomi_account,))


def test_many_people_gone_at_once_changes_nothing(faked):
  faked["people"] = [person(number, f"Name{number}", emails=[f"p{number}@{DOMAIN}"]) for number in range(1, 13)]
  planning_center_sync.run(now=NOW)
  faked["people"] = []
  result = planning_center_sync.run(now=NOW + timedelta(days=1))
  assert result["counts"]["deleted"] == 0
  assert [each["reason"] for each in result["problems"]] == ["gone-held"]
  assert account_of(str(990000001))


def test_activity_reads_the_whole_church_once_and_keys_each_person(monkeypatch):
  monkeypatch.setattr(planning_center, "service_types", lambda: [{"id": "1", "name": "Sunday"}])
  monkeypatch.setattr(planning_center, "upcoming_plans", lambda service_type_id, most=12: [{"id": "10"}, {"id": "11"}])
  members = {
    "10": [{"id": "a", "person_id": "7", "updated_at": "t1", "status": "confirmed"}],
    "11": [{"id": "b", "person_id": "7", "updated_at": "t1", "status": "unconfirmed"},
           {"id": "c", "person_id": "8", "updated_at": "t1", "status": "confirmed"}],
  }
  monkeypatch.setattr(planning_center, "plan_team_members", lambda service_type_id, plan_id: members[plan_id])
  monkeypatch.setattr(planning_center, "groups", lambda: [
    {"id": "5", "name": "Men", "members_count": 2, "archived": False},
    {"id": "6", "name": "Old", "members_count": 9, "archived": True},
  ])
  events = {"5": [{"id": "e1", "starts_at": "2026-12-10T19:00:00Z"}]}
  monkeypatch.setattr(planning_center, "group_events", lambda group_id, since: events[group_id])
  monkeypatch.setattr(planning_center, "group_member_ids", lambda group_id: ["7", "9"])
  found = REAL_ACTIVITY(NOW)
  assert set(found["services"]) == {"7", "8"} and found["groups"]["9"] == [{"id": "5", "name": "Men"}]
  assert found["events_by_group"] == {"5": events["5"]} and set(found["groups_keys"]) == {"7", "9"}
  before = dict(found["services"])
  members["11"][1]["status"] = "declined"
  again = REAL_ACTIVITY(NOW)
  assert again["services"]["7"] == before["7"] and again["services"]["8"] != before["8"]
  events["5"].append({"id": "e2", "starts_at": "2026-12-17T19:00:00Z"})
  assert REAL_ACTIVITY(NOW)["groups_keys"]["9"] != found["groups_keys"]["9"]
  # The members could not be read: each person's groups are asked for instead.
  monkeypatch.setattr(planning_center, "group_member_ids", lambda group_id: [])
  assert REAL_ACTIVITY(NOW)["groups"] is None


def test_a_persons_key_changes_with_their_emails_phones_and_addresses():
  person_record = {"updated_at": "2026-12-01T00:00:00Z"}
  email = {"type": "Email", "id": "1", "updated_at": "2026-12-01T00:00:00Z"}
  first = planning_center_sync._people_key(person_record, [email])
  assert planning_center_sync._people_key(person_record, [email]) == first
  assert planning_center_sync._people_key(person_record, [{**email, "updated_at": "2026-12-02T00:00:00Z"}]) != first
  assert planning_center_sync._people_key(person_record, []) != first
  assert planning_center_sync._people_key({}, [email]) is None
