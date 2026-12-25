"""Hide from tasks (member_groups.hide_from_tasks, on Change the team): the team's tasks are not offered to members and
are marked for the admin lists to leave out, while what is scheduled stays. Real database; the accounts, team and tasks
of test_planning_center_signups.setup."""

import pytest

import admin_tasks
import groups
import member_task_requests
import planning_center_signups
import scheduled_tasks
import signup_sheet
from test_planning_center_signups import OWNER, SUNDAY, TODAY, schedule, setup  # noqa: F401 (setup is a fixture)


def _hide(setup, hidden):
  return groups.save_group(setup["team"], {"name": "Hospitality", "hide_from_tasks": hidden}, OWNER, "Pastor Dan", "dan@example.test")


def _offered(setup):
  return [task["id"] for task in member_task_requests.offered(setup["grace"], TODAY)["tasks"]]


def test_a_team_is_not_hidden_to_start_and_a_change_without_the_box_keeps_it(setup):
  assert groups.get_group(setup["team"])["hide_from_tasks"] is False
  assert _hide(setup, True)["hide_from_tasks"] is True
  assert _hide(setup, None)["hide_from_tasks"] is True
  assert _hide(setup, False)["hide_from_tasks"] is False


def test_only_a_team_can_be_hidden(setup):
  group = groups.save_group(None, {"name": "Care"}, OWNER, "Pastor Dan", "dan@example.test")
  with pytest.raises(groups.GroupProblem, match="Only a team"):
    groups.save_group(group["id"], {"name": "Care", "hide_from_tasks": True}, OWNER, "Pastor Dan", "dan@example.test")
  # The group form sends nothing, or false, for a group.
  assert groups.save_group(group["id"], {"name": "Care", "hide_from_tasks": False}, OWNER, "Pastor Dan", "")["hide_from_tasks"] is False


def test_a_hidden_teams_tasks_are_not_offered_to_members_until_it_is_shown_again(setup):
  assert _offered(setup) == [setup["task"]["id"]]
  _hide(setup, True)
  assert _offered(setup) == []
  with pytest.raises(member_task_requests.RequestProblem, match="not one you can ask for"):
    member_task_requests.request_task(setup["grace"], setup["task"]["id"], "2026-12-20", TODAY)
  _hide(setup, False)
  assert _offered(setup) == [setup["task"]["id"]]


def test_the_admin_lists_are_told_which_tasks_and_teams_are_hidden(setup):
  # A task may have the team only through its Planning Center position.
  by_position = admin_tasks.create_task({**SUNDAY, "name": "Door", "team_position_id": setup["position"]}, OWNER, "Pastor Dan")
  _hide(setup, True)
  hidden = {task["id"]: task["is_team_hidden"] for task in admin_tasks.list_tasks(OWNER)}
  assert hidden == {setup["task"]["id"]: True, by_position["id"]: True, setup["plain"]["id"]: False}
  assert [group["hide_from_tasks"] for group in signup_sheet.groups(OWNER) if group["id"] == setup["team"]] == [True]
  assert [choice["hide_from_tasks"] for choice in planning_center_signups.position_choices() if choice["id"] == setup["position"]] == [True]


def test_what_is_scheduled_stays_and_the_task_can_still_be_changed(setup):
  scheduled = schedule(setup, "2026-12-20")
  _hide(setup, True)
  assert scheduled["id"] in [each["id"] for each in scheduled_tasks.list_scheduled(OWNER)]
  assert [task["id"] for task in scheduled_tasks.member_tasks(setup["grace"], TODAY)["upcoming"]] == [scheduled["id"]]
  changed = admin_tasks.update_task(
    setup["task"]["id"], {**SUNDAY, "name": "Welcomer", "group_id": setup["team"], "team_position_id": setup["position"]}
  )
  assert (changed["name"], changed["group_id"], changed["team_position_id"]) == ("Welcomer", setup["team"], setup["position"])
