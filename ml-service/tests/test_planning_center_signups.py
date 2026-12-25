"""Team sign-ups sent to Planning Center plans (planning_center_signups.py): a scheduled task whose task stands for a
Planning Center team position puts its person on the first plan of that date, waits when there is none (tried again
at each sync), and comes off the plan when it is removed on the site. Planning Center is faked (never the live one);
the database is real, with @pc-signups-test.example accounts, a team with Planning Center team id 993000101 and
tasks owned by OWNER, all removed after."""

from datetime import date

import pytest

import admin_tasks
import member_task_requests
import pii
import pii_sql
import planning_center
import planning_center_signups
import scheduled_tasks
from search import connect

DOMAIN = "pc-signups-test.example"
OWNER = 990501
TEAM = "993000101"
POSITION = "993000201"
TODAY = date(2026, 12, 18)  # a Friday
SUNDAY = {"name": "Greeter", "description": {"text": "Welcome people"}, "repeat": "weekly", "weekdays": [6],
          "interval_count": 1, "first_date": "2026-11-01", "owner_email": "dan@example.test"}


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM admin_tasks WHERE owner_uid = %s", (OWNER,))
    connection.execute("DELETE FROM member_groups WHERE owner_uid = %s", (OWNER,))
    connection.execute("DELETE FROM planning_center_signups WHERE team_id = %s", (TEAM,))
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


@pytest.fixture
def setup(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setattr(member_task_requests, "send_email", lambda *arguments, **options: None)
  monkeypatch.setattr(member_task_requests, "load_mail_settings", lambda: {"from_address": "site@example.test"})
  # Planning Center faked: plans by date, people on them, and every add and remove recorded (never sent).
  fake = {"plans": {}, "on_plan": {}, "added": [], "removed": [], "refuse_add": False, "refuse_remove": False}
  monkeypatch.setattr(planning_center, "team_service_type_ids", lambda team_id: ["55", "56"] if team_id == TEAM else [])

  def plans_on(service_type_id, day):
    return [plan for plan in fake["plans"].get(day, []) if plan["service_type_id"] == service_type_id]

  def plan_person_on(service_type_id, plan_id, person_id, team_id, position_name):
    return fake["on_plan"].get((plan_id, person_id, position_name))

  def add_plan_person(service_type_id, plan_id, team_id, person_id, position_name):
    if fake["refuse_add"]:
      raise planning_center.PlanningCenterProblem("Planning Center refused it.", status=403)
    fake["added"].append((service_type_id, plan_id, team_id, person_id, position_name))
    return f"pp-{len(fake['added'])}"

  def remove_plan_person(service_type_id, plan_id, plan_person_id):
    if fake["refuse_remove"]:
      raise planning_center.PlanningCenterProblem("Planning Center did not answer.", status=503)
    fake["removed"].append((service_type_id, plan_id, plan_person_id))

  monkeypatch.setattr(planning_center, "plans_on", plans_on)
  monkeypatch.setattr(planning_center, "plan_person_on", plan_person_on)
  monkeypatch.setattr(planning_center, "add_plan_person", add_plan_person)
  monkeypatch.setattr(planning_center, "remove_plan_person", remove_plan_person)
  monkeypatch.setattr(planning_center, "position_filled", lambda *arguments: False)
  planning_center_signups._filled.clear()
  monkeypatch.setattr(planning_center, "post", lambda *arguments, **options: pytest.fail("nothing else is sent"))
  monkeypatch.setattr(planning_center, "delete", lambda *arguments, **options: pytest.fail("nothing else is removed"))
  _clean()
  with connect() as connection:
    grace = pii_sql.insert_user(connection, email=f"grace@{DOMAIN}", password_hash="x", first_name="Grace", last_name="Sample",
                                email_verified_at=pii_sql.Raw("now()"), planning_center_person_id="993000001", planning_center_org_id="77")
    sam = pii_sql.insert_user(connection, email=f"sam@{DOMAIN}", password_hash="x", first_name="Sam", last_name="Sample",
                              email_verified_at=pii_sql.Raw("now()"))
    team = connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, kind, planning_center_team_id)
      VALUES ('Hospitality', %s, 'Pastor Dan', %s, 'team', %s) RETURNING id""",
      (OWNER, pii.encrypt("dan@example.test"), TEAM),
    ).fetchone()[0]
    position = connection.execute(
      "INSERT INTO team_positions (group_id, name, planning_center_position_id) VALUES (%s, 'Greeter', %s) RETURNING id",
      (team, POSITION),
    ).fetchone()[0]
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, 'pc-signups-token')", (team, grace))
  task = admin_tasks.create_task({**SUNDAY, "group_id": team, "team_position_id": position}, OWNER, "Pastor Dan")
  plain = admin_tasks.create_task({**SUNDAY, "name": "Ushers"}, OWNER, "Pastor Dan")
  yield {"grace": grace, "sam": sam, "team": team, "position": position, "task": task, "plain": plain, "fake": fake}
  _clean()


def plan(fake, day, plan_id, service_type_id="55", hour="09"):
  fake["plans"].setdefault(day, []).append({"id": plan_id, "service_type_id": service_type_id, "sort_date": f"{day}T{hour}:00:00Z"})


def schedule(setup, day, user="grace", task="task"):
  return scheduled_tasks.add_scheduled(setup[task]["id"], {"user_id": setup[user], "on_date": day}, OWNER, "Pastor Dan", TODAY)


def state_of(scheduled_id):
  return scheduled_tasks.get_scheduled(scheduled_id, TODAY)["planning_center_state"]


def test_only_the_team_positions_from_planning_center_are_offered_and_kept(setup):
  choices = planning_center_signups.position_choices()
  assert {
    "id": setup["position"], "team": "Hospitality", "position": "Greeter", "team_id": setup["team"],
    "label": "Hospitality – Greeter", "hide_from_tasks": False,
  } in choices
  assert setup["task"]["team_position_id"] == setup["position"]
  # Left out of a change, it stays; "" clears it; one not offered is refused.
  kept = admin_tasks.update_task(setup["task"]["id"], {**SUNDAY, "group_id": setup["team"]})
  assert kept["team_position_id"] == setup["position"]
  with pytest.raises(admin_tasks.TaskProblem, match="team position"):
    admin_tasks.update_task(setup["plain"]["id"], {**SUNDAY, "team_position_id": 999999999})
  assert admin_tasks.update_task(setup["task"]["id"], {**SUNDAY, "team_position_id": ""})["team_position_id"] is None


def test_a_sign_up_goes_on_the_first_plan_of_that_date(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-late", "56", hour="17")
  plan(fake, "2026-12-20", "plan-early", "55", hour="09")
  scheduled = schedule(setup, "2026-12-20")
  assert scheduled["planning_center_state"] == "new"
  # A task that is the site's alone has no sign-up.
  assert schedule(setup, "2026-12-20", task="plain")["planning_center"] is None
  counts = planning_center_signups.process(today=TODAY)
  assert counts["sent"] == 1
  assert fake["added"] == [("55", "plan-early", TEAM, "993000001", "Greeter")]
  assert state_of(scheduled["id"]) == "sent"
  assert scheduled_tasks.get_scheduled(scheduled["id"], TODAY)["planning_center"] == "On the Planning Center plan"
  # Sent once only.
  planning_center_signups.process(today=TODAY)
  assert len(fake["added"]) == 1


def test_with_no_plan_yet_it_waits_for_the_next_sync(setup):
  fake = setup["fake"]
  scheduled = schedule(setup, "2026-12-27")
  planning_center_signups.process(today=TODAY)
  assert state_of(scheduled["id"]) == "waiting" and fake["added"] == []
  # The run after the next sign-up leaves it alone; the sync's retry sends it once the plan is there.
  plan(fake, "2026-12-27", "plan-27")
  planning_center_signups.process(today=TODAY)
  assert fake["added"] == []
  planning_center_signups.retry(today=TODAY)
  assert state_of(scheduled["id"]) == "sent" and fake["added"][0][1] == "plan-27"


def test_a_sign_up_still_waiting_when_its_date_has_passed_expires(setup):
  scheduled = schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  planning_center_signups.retry(today=date(2026, 12, 21))
  assert state_of(scheduled["id"]) == "expired"
  assert "no plan" in scheduled_tasks.get_scheduled(scheduled["id"], TODAY)["planning_center"]


def test_an_account_not_connected_or_a_refusal_is_not_sent(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  with connect() as connection:
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, 'pc-signups-sam')", (setup["team"], setup["sam"]))
  not_connected = schedule(setup, "2026-12-20", user="sam")
  fake["refuse_add"] = True
  refused = schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  assert scheduled_tasks.get_scheduled(not_connected["id"], TODAY)["planning_center"] == (
    "Not sent to Planning Center: their account is not connected to Planning Center")
  assert scheduled_tasks.get_scheduled(refused["id"], TODAY)["planning_center"] == (
    "Not sent to Planning Center: Planning Center refused it.")
  assert fake["added"] == []


def test_someone_already_on_the_plan_is_not_added_again_or_taken_off(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  fake["on_plan"][("plan-20", "993000001", "Greeter")] = "pp-leader-made"
  scheduled = schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  assert state_of(scheduled["id"]) == "sent" and fake["added"] == []
  # A Planning Center leader put them there, so removing the task on the site leaves Planning Center alone.
  scheduled_tasks.remove_scheduled(scheduled["id"])
  planning_center_signups.process(today=TODAY)
  assert fake["removed"] == []


def test_removing_a_sign_up_takes_it_off_the_plan_and_a_failure_is_tried_again(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  plan(fake, "2026-12-27", "plan-27")
  first = schedule(setup, "2026-12-20")
  second = member_task_requests.request_task(setup["grace"], setup["task"]["id"], "2026-12-27", TODAY)["scheduled"]
  planning_center_signups.process(today=TODAY)
  assert len(fake["added"]) == 2
  # Removed by an administrator, and withdrawn by the member: both come off.
  scheduled_tasks.remove_scheduled(first["id"])
  assert planning_center_signups.process(today=TODAY)["removed"] == 1
  assert fake["removed"] == [("55", "plan-20", "pp-1")]
  fake["refuse_remove"] = True
  member_task_requests.withdraw(setup["grace"], second["id"], TODAY)
  assert planning_center_signups.process(today=TODAY)["remove_failed"] == 1
  # The failed one waits for the sync, then goes.
  fake["refuse_remove"] = False
  planning_center_signups.process(today=TODAY)
  assert len(fake["removed"]) == 1
  assert planning_center_signups.retry(today=TODAY)["removed"] == 1
  assert fake["removed"][-1] == ("55", "plan-27", "pp-2")
  with connect() as connection:
    left = connection.execute("SELECT count(*) FROM planning_center_signups WHERE team_id = %s", (TEAM,)).fetchone()[0]
  assert left == 0


def test_a_new_date_takes_the_old_one_off_and_sends_the_new_one(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  plan(fake, "2026-12-27", "plan-27")
  scheduled = schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  scheduled_tasks.update_scheduled(scheduled["id"], {"user_id": setup["grace"], "on_date": "2026-12-27"}, TODAY)
  assert state_of(scheduled["id"]) == "new"
  planning_center_signups.process(today=TODAY)
  assert fake["removed"] == [("55", "plan-20", "pp-1")]
  assert fake["added"][-1][1] == "plan-27" and state_of(scheduled["id"]) == "sent"
  # A change of note only leaves it on the plan.
  scheduled_tasks.update_scheduled(scheduled["id"], {"user_id": setup["grace"], "on_date": "2026-12-27", "note": {"text": "Bring cups"}}, TODAY)
  assert state_of(scheduled["id"]) == "sent"


def test_my_schedule_shows_a_sent_sign_up_once(setup, monkeypatch):
  import planning_center_schedule
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  # The import brings the same place back from Planning Center: it is left out, as the site's task shows it.
  imported = [
    {"on_date": "2026-12-20", "planning_center_team_id": TEAM, "planning_center_position_id": POSITION,
     "task_name": "Hospitality – Greeter", "source": "planning_center"},
    {"on_date": "2026-12-20", "planning_center_team_id": TEAM, "planning_center_position_id": "993000299",
     "task_name": "Hospitality – Coffee", "source": "planning_center"},
  ]
  monkeypatch.setattr(planning_center_schedule, "member_items", lambda user_id, since: list(imported))
  upcoming = scheduled_tasks.member_tasks(setup["grace"], TODAY)["upcoming"]
  assert [task["task_name"] for task in upcoming] == ["Greeter", "Hospitality – Coffee"]
  assert upcoming[0]["planning_center"] == "On the Planning Center plan"
  # The site's own flag is not ticked, but a sign-up on the plan shows Planning Center's status: confirmed until the
  # import says otherwise (the owner, 2026-12-19: his place showed "Not confirmed yet").
  assert upcoming[0]["confirmed"] is True
  imported[0]["confirmed"] = False
  assert scheduled_tasks.member_tasks(setup["grace"], TODAY)["upcoming"][0]["confirmed"] is False
  imported[0]["confirmed"] = True
  assert scheduled_tasks.member_tasks(setup["grace"], TODAY)["upcoming"][0]["confirmed"] is True


def test_nothing_is_sent_without_planning_center(setup, monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  schedule(setup, "2026-12-20")
  assert not any(planning_center_signups.process(today=TODAY).values())
  assert setup["fake"]["added"] == []


def test_a_date_whose_planning_center_places_are_filled_is_not_offered(setup, monkeypatch):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-full")
  plan(fake, "2026-12-27", "plan-open")
  asked = []

  def position_filled(service_type_id, plan_id, team_id, position_name):
    asked.append((service_type_id, plan_id, team_id, position_name))
    return plan_id == "plan-full"

  monkeypatch.setattr(planning_center, "position_filled", position_filled)
  offered = member_task_requests.offered(setup["grace"], TODAY)
  dates = {each["value"] for task in offered["tasks"] if task["id"] == setup["task"]["id"] for each in task["dates"]}
  # Dec 20 is filled on its plan; Dec 27 has room; Jan 3 has no plan yet, so it is offered.
  assert "2026-12-20" not in dates and {"2026-12-27", "2027-01-03"} <= dates
  assert ("55", "plan-full", TEAM, "Greeter") in asked
  with pytest.raises(member_task_requests.RequestProblem, match="not offered"):
    member_task_requests.request_task(setup["grace"], setup["task"]["id"], "2026-12-20", TODAY)
  # The answers are kept a while, so asking again costs Planning Center nothing.
  count = len(asked)
  member_task_requests.offered(setup["grace"], TODAY)
  assert len(asked) == count


def test_when_planning_center_cannot_answer_the_dates_stay_offered(setup, monkeypatch):
  plan(setup["fake"], "2026-12-20", "plan-full")

  def refuse(*arguments):
    raise planning_center.PlanningCenterProblem("Planning Center did not answer.", status=503)

  monkeypatch.setattr(planning_center, "position_filled", refuse)
  offered = member_task_requests.offered(setup["grace"], TODAY)
  dates = {each["value"] for task in offered["tasks"] if task["id"] == setup["task"]["id"] for each in task["dates"]}
  assert "2026-12-20" in dates


def test_a_position_is_filled_only_when_someone_is_on_it_and_nothing_more_is_needed(monkeypatch):
  answers = {}
  monkeypatch.setattr(planning_center, "get_all", lambda path, params=None, most=2000: (answers[path.rsplit("/", 1)[1]], {}))
  usher = {"team_position_name": "Usher", "status": "C", "relationships": {"team": TEAM}}
  answers["team_members"] = [usher]
  answers["needed_positions"] = []
  assert planning_center.position_filled("55", "1", TEAM, "usher")
  # Still a place open.
  answers["needed_positions"] = [{"team_position_name": "Usher", "quantity": 1, "relationships": {"team": TEAM}}]
  assert not planning_center.position_filled("55", "1", TEAM, "Usher")
  # Nobody on it (or only someone who declined): never counted as filled.
  answers["needed_positions"] = []
  answers["team_members"] = [{**usher, "status": "D"}]
  assert not planning_center.position_filled("55", "1", TEAM, "Usher")
  answers["team_members"] = [{**usher, "relationships": {"team": "other-team"}}]
  assert not planning_center.position_filled("55", "1", TEAM, "Usher")


def test_a_removed_sign_up_takes_the_same_imported_place_off_my_schedule(setup):
  fake = setup["fake"]
  plan(fake, "2026-12-20", "plan-20")
  scheduled = schedule(setup, "2026-12-20")
  planning_center_signups.process(today=TODAY)
  with connect() as connection:
    # The import brought the place back from Planning Center, and another of Grace's places on that day.
    for schedule_id, position_id in (("993000401", POSITION), ("993000402", "993000299")):
      connection.execute(
        """INSERT INTO planning_center_schedule_items
          (user_id, schedule_id, plan_id, on_date, dates_text, service_type_name, team_name, position_name, status,
           planning_center_team_id, planning_center_position_id)
        VALUES (%s, %s, 'plan-20', '2026-12-20', 'December 20, 2026', 'Sunday', 'Hospitality', 'Greeter', 'confirmed',
          %s, %s)""",
        (setup["grace"], schedule_id, TEAM, position_id),
      )
  scheduled_tasks.remove_scheduled(scheduled["id"])
  assert planning_center_signups.process(today=TODAY)["removed"] == 1
  with connect() as connection:
    left = [row[0] for row in connection.execute(
      "SELECT schedule_id FROM planning_center_schedule_items WHERE user_id = %s", (setup["grace"],),
    ).fetchall()]
  assert left == ["993000402"]


def test_generate_tasks_makes_a_sunday_task_without_notices_for_each_position_with_none(setup, monkeypatch):
  with connect() as connection:
    usher = connection.execute(
      "INSERT INTO team_positions (group_id, name, sequence, planning_center_position_id) VALUES (%s, 'Usher', 2, '993000202') RETURNING id",
      (setup["team"],),
    ).fetchone()[0]
    # A position made on the site cannot stand for a task, so none is made for it.
    connection.execute("INSERT INTO team_positions (group_id, name, sequence) VALUES (%s, 'Helper', 3)", (setup["team"],))
    # Another tied team's position is left alone: Generate tasks is for one team only.
    other = connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, kind, linked_planning_center_team_id)
      VALUES ('Pulpit', %s, 'Pastor Dan', 'team', '993000099') RETURNING id""", (OWNER,),
    ).fetchone()[0]
    connection.execute(
      "INSERT INTO team_positions (group_id, name, planning_center_position_id) VALUES (%s, 'Reader', '993000203')", (other,),
    )
    untied = connection.execute(
      "INSERT INTO member_groups (name, owner_uid, owner_name, kind) VALUES ('Setup', %s, 'Pastor Dan', 'team') RETURNING id",
      (OWNER,),
    ).fetchone()[0]
  # The coming plans need two Ushers: the new task expects two at once.
  monkeypatch.setattr(planning_center, "upcoming_plans", lambda service_type_id, most=12: [{"id": "p1", "sort_date": "2026-12-27T09:00:00Z"}])
  monkeypatch.setattr(planning_center, "people_needed", lambda service_type_id, plan_id: {(TEAM, "usher"): 2})
  answer = admin_tasks.generate_team_tasks(setup["team"], OWNER, "Pastor Dan", "dan@example.test", "America/Chicago")
  # Greeter already has a task (setup's), so only the Usher gets one.
  assert answer["skipped"] == 1 and answer["left_out"] == 0
  assert answer["expected_updated"] == 1 and answer["created"][0]["expected_occurrences"] == 2
  assert [task["team_position_id"] for task in answer["created"]] == [usher]
  task = answer["created"][0]
  assert task["name"] == "Hospitality – Usher" and task["group_id"] == setup["team"]
  assert task["repeat"] == "weekly" and task["weekdays"] == [6] and task["interval_count"] == 1
  assert task["first_notice_on"] is False and task["second_notice_on"] is False
  assert task["owner_uid"] == OWNER
  # Pressed again, nothing more is made.
  again = admin_tasks.generate_team_tasks(setup["team"], OWNER, "Pastor Dan", "dan@example.test", "America/Chicago")
  assert again == {"created": [], "skipped": 2, "left_out": 0, "expected_updated": 0}
  with connect() as connection:
    assert connection.execute(
      "SELECT count(*) FROM admin_tasks t JOIN team_positions p ON p.id = t.team_position_id WHERE p.group_id = %s", (other,),
    ).fetchone()[0] == 0
  # A team not tied to Planning Center, and a group that is no team, are refused.
  with pytest.raises(admin_tasks.TaskProblem, match="not tied"):
    admin_tasks.generate_team_tasks(untied, OWNER, "Pastor Dan")
  with pytest.raises(admin_tasks.TaskProblem, match="not found"):
    admin_tasks.generate_team_tasks(999999999, OWNER, "Pastor Dan")


def test_people_needed_counts_those_on_the_plan_not_declined_and_the_open_places(monkeypatch):
  answers = {
    "team_members": [
      {"team_position_name": "Greeter", "status": "C", "relationships": {"team": TEAM}},
      {"team_position_name": "greeter ", "status": "U", "relationships": {"team": TEAM}},
      {"team_position_name": "Greeter", "status": "D", "relationships": {"team": TEAM}},
      {"team_position_name": "Greeter", "status": "C", "relationships": {"team": "other"}},
    ],
    "needed_positions": [
      {"team_position_name": "Greeter", "quantity": 2, "relationships": {"team": TEAM}},
      {"team_position_name": "Usher", "quantity": 3, "relationships": {"team": TEAM}},
      {"team_position_name": "Door", "quantity": 0, "relationships": {"team": TEAM}},
    ],
  }
  monkeypatch.setattr(planning_center, "get_all", lambda path, params=None, most=2000: (answers[path.rsplit("/", 1)[1]], {}))
  assert planning_center.people_needed("55", "1") == {(TEAM, "greeter"): 4, ("other", "greeter"): 1, (TEAM, "usher"): 3}


def test_a_task_expects_the_most_people_any_coming_plan_needs(setup, monkeypatch):
  needs = {
    ("55", "p1"): {(TEAM, "greeter"): 2},
    ("55", "p2"): {(TEAM, "greeter"): 4, (TEAM, "usher"): 9},
    ("56", "p3"): {(TEAM, "greeter"): 3},
  }
  monkeypatch.setattr(planning_center, "upcoming_plans", lambda service_type_id, most=12: [
    {"id": plan_id, "sort_date": f"2026-12-2{index}T09:00:00Z"} for index, (each, plan_id) in enumerate(needs) if each == service_type_id
  ])
  monkeypatch.setattr(planning_center, "people_needed", lambda service_type_id, plan_id: needs[(service_type_id, plan_id)])
  # Sync Team asks for its own team's tasks only: another team's leaves this one alone.
  assert planning_center_signups.update_expected(setup["team"] + 100000)["updated"] == 0
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == 1
  assert planning_center_signups.update_expected(setup["team"]) == {"tasks": 1, "updated": 1}
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == 4
  with connect() as connection:
    connection.execute("UPDATE admin_tasks SET expected_occurrences = 1 WHERE id = %s", (setup["task"]["id"],))
  # Tasks of other teams in the database have no service types here (the fake), so only this one changes.
  assert planning_center_signups.update_expected()["updated"] == 1
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == 4
  assert admin_tasks.get_task(setup["plain"]["id"])["expected_occurrences"] == 1
  # The same again changes nothing; more than the most a task may expect is held to it.
  assert planning_center_signups.update_expected()["updated"] == 0
  needs[("55", "p1")] = {(TEAM, "greeter"): 50}
  planning_center_signups.update_expected()
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == admin_tasks.MAX_EXPECTED
  # When no coming plan needs anyone there, the task keeps its own.
  for key in needs:
    needs[key] = {}
  assert planning_center_signups.update_expected()["updated"] == 0
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == admin_tasks.MAX_EXPECTED


def change(setup, **details):
  """The task saved from its form, as it is but for these details."""
  task = admin_tasks.get_task(setup["task"]["id"])
  return admin_tasks.update_task(task["id"], {**SUNDAY, "expected_occurrences": task["expected_occurrences"], **details})


def needs(monkeypatch, count):
  """The coming plan needs this many Greeters."""
  monkeypatch.setattr(planning_center, "upcoming_plans", lambda service_type_id, most=12: [{"id": "p1", "sort_date": "2026-12-27T09:00:00Z"}])
  monkeypatch.setattr(planning_center, "people_needed", lambda service_type_id, plan_id: {(TEAM, "greeter"): count})


def test_a_number_changed_on_the_site_is_locked_from_every_sync_until_it_is_unticked(setup, monkeypatch):
  needs(monkeypatch, 2)
  assert planning_center_signups.update_expected()["updated"] == 1
  # Saved for another reason, the number is still Planning Center's.
  assert change(setup, name="Greeters", expected_occurrences_shown=2, expected_occurrences_locked=False)["expected_occurrences_locked"] is False
  # Changed, it is locked even with the box left unticked.
  saved = change(setup, expected_occurrences=5, expected_occurrences_shown=2, expected_occurrences_locked=False)
  assert (saved["expected_occurrences"], saved["expected_occurrences_locked"]) == (5, True)
  # Neither the main sync nor Sync Team (and Generate tasks, which asks the same) changes it.
  assert planning_center_signups.update_expected()["updated"] == 0
  assert planning_center_signups.update_expected(setup["team"]) == {"tasks": 0, "updated": 0}
  # A save that leaves the box out keeps the lock; another number while locked stays locked.
  assert change(setup, name="Greeter")["expected_occurrences_locked"] is True
  assert change(setup, expected_occurrences=6, expected_occurrences_shown=5, expected_occurrences_locked=True)["expected_occurrences_locked"] is True
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == 6
  # Unticked, the next sync sets it again.
  assert change(setup, expected_occurrences_shown=6, expected_occurrences_locked=False)["expected_occurrences_locked"] is False
  assert planning_center_signups.update_expected()["updated"] == 1
  assert admin_tasks.get_task(setup["task"]["id"])["expected_occurrences"] == 2


def test_the_box_alone_locks_the_number_and_a_sync_while_the_form_was_open_does_not(setup):
  assert change(setup, expected_occurrences_shown=1, expected_occurrences_locked=True)["expected_occurrences_locked"] is True
  assert change(setup, expected_occurrences_shown=1, expected_occurrences_locked=False)["expected_occurrences_locked"] is False
  with connect() as connection:
    connection.execute("UPDATE admin_tasks SET expected_occurrences = 3 WHERE id = %s", (setup["task"]["id"],))
  # The form opened with 1 and a sync made it 3 meanwhile: saved unchanged, the 3 stays and nothing is locked.
  saved = change(setup, expected_occurrences=1, expected_occurrences_shown=1, expected_occurrences_locked=False)
  assert (saved["expected_occurrences"], saved["expected_occurrences_locked"]) == (3, False)


def test_only_a_task_with_a_planning_center_position_is_locked(setup):
  plain = admin_tasks.update_task(setup["plain"]["id"], {**SUNDAY, "name": "Ushers", "expected_occurrences": 4, "expected_occurrences_locked": True})
  assert (plain["expected_occurrences"], plain["expected_occurrences_locked"]) == (4, False)
  made = admin_tasks.create_task({**SUNDAY, "team_position_id": setup["position"], "expected_occurrences": 5}, OWNER, "Pastor Dan")
  assert made["expected_occurrences_locked"] is True and setup["task"]["expected_occurrences_locked"] is False
  # Taken off its position, there is nothing to lock it from.
  assert change(setup, expected_occurrences=5)["expected_occurrences_locked"] is True
  assert change(setup, team_position_id=None)["expected_occurrences_locked"] is False


def test_a_locked_number_decides_the_dates_offered_even_when_planning_center_is_full(setup, monkeypatch):
  def is_offered():
    tasks = member_task_requests.offered(setup["grace"], TODAY)["tasks"]
    return any(day["value"] == "2026-12-20" for task in tasks if task["id"] == setup["task"]["id"] for day in task["dates"])

  plan(setup["fake"], "2026-12-20", "plan-20")
  monkeypatch.setattr(planning_center, "position_filled", lambda *arguments: True)
  assert not is_offered()
  change(setup, expected_occurrences=2)
  assert is_offered()
  # One person here and one Planning Center has in the position make two: the number is reached.
  schedule(setup, "2026-12-20", user="sam")
  assert is_offered()
  with connect() as connection:
    other = pii_sql.insert_user(connection, email=f"ann@{DOMAIN}", password_hash="x", first_name="Ann", last_name="Sample")
    connection.execute(
      """INSERT INTO planning_center_schedule_items
        (user_id, schedule_id, plan_id, on_date, dates_text, service_type_name, team_name, position_name, status,
         planning_center_team_id, planning_center_position_id)
      VALUES (%s, '993000403', 'plan-20', '2026-12-20', 'December 20, 2026', 'Sunday', 'Hospitality', 'Greeter', 'confirmed', %s, %s)""",
      (other, TEAM, POSITION),
    )
  assert not is_offered()
