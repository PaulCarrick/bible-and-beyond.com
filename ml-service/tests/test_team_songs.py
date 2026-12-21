"""Team songs (team_songs.py): members of a team whose Can View Songs box is ticked view the Planning Center songs.
Planning Center is faked (the fixture of test_planning_center_songs); real database, their own songs, teams and
@team-songs-test.example accounts."""

from datetime import date, timedelta

import pytest

import accounts
import groups
import planning_center
import planning_center_songs
import scheduled_tasks
import team_songs
from pii_sql import delete_users, insert_user
from search import connect
from test_planning_center_songs import PREFIX, _sync, arrangement, attachment, faked, song  # noqa: F401

EMAIL_PATTERN = "%@team-songs-test.example"
GROUP_PREFIX = "Team songs test"


def _clean():
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE name LIKE %s", (f"{GROUP_PREFIX}%",))
    delete_users(connection, EMAIL_PATTERN)


@pytest.fixture
def people(faked):
  _clean()
  with connect() as connection:
    singer = insert_user(connection, email="singer@team-songs-test.example", password_hash="x", first_name="Sam")
    usher = insert_user(connection, email="usher@team-songs-test.example", password_hash="x", first_name="Una")
  worship = groups.save_group(None, {"name": f"{GROUP_PREFIX} worship", "kind": "team"}, 7, "Leader", "leader@example.org")
  ushers = groups.save_group(None, {"name": f"{GROUP_PREFIX} ushers", "kind": "team"}, 7, "Leader", "leader@example.org")
  groups.add_accounts(worship["id"], [singer])
  groups.add_accounts(ushers["id"], [usher])
  yield {"singer": singer, "usher": usher, "worship": worship, "ushers": ushers}
  _clean()


def _allow(team: dict, allowed: bool = True) -> dict:
  return groups.save_group(team["id"], {"name": team["name"], "can_view_songs": allowed}, 7, "Leader", "leader@example.org")


def test_only_members_of_a_ticked_team_may_view_the_songs(people, monkeypatch):
  assert people["worship"]["can_view_songs"] is False
  assert not team_songs.may_view(people["singer"])
  assert _allow(people["worship"])["can_view_songs"] is True
  assert team_songs.may_view(people["singer"])
  assert not team_songs.may_view(people["usher"])
  # The account answer offers Team songs only to them.
  with connect() as connection:
    described = {
      user_id: accounts._describe_user(connection.execute(f"SELECT {accounts._USER_COLUMNS} FROM users WHERE id = %s", (user_id,)).fetchone())
      for user_id in (people["singer"], people["usher"])
    }
  assert described[people["singer"]]["can_view_songs"] is True
  assert described[people["usher"]]["can_view_songs"] is False
  with pytest.raises(team_songs.TeamSongsProblem) as refused:
    team_songs.library(people["usher"])
  assert refused.value.status == 403
  # A change that leaves the box out keeps it.
  kept = groups.save_group(people["worship"]["id"], {"name": people["worship"]["name"]}, 7, "Leader", "leader@example.org")
  assert kept["can_view_songs"] is True
  # Nothing of it without Planning Center.
  monkeypatch.setattr(planning_center, "is_configured", lambda: False)
  assert not team_songs.may_view(people["singer"])
  monkeypatch.undo()


def test_a_group_cannot_be_given_the_songs():
  _clean()
  group = groups.save_group(None, {"name": f"{GROUP_PREFIX} group"}, 7, "Leader", "leader@example.org")
  try:
    with pytest.raises(groups.GroupProblem):
      groups.save_group(group["id"], {"name": group["name"], "can_view_songs": True}, 7, "Leader", "leader@example.org")
  finally:
    _clean()


def test_files_are_shown_by_kind_and_what_a_browser_cannot_show_is_never_served():
  assert team_songs.view_of("text", "", "") == "text"
  assert team_songs.view_of("attachment", "application/pdf", "Grace.pdf") == "pdf"
  assert team_songs.view_of("attachment", "", "Grace.PDF") == "pdf"
  assert team_songs.view_of("attachment", "image/png", "chart.png") == "image"
  assert team_songs.view_of("attachment", "image/svg+xml", "chart.svg") is None
  assert team_songs.view_of("attachment", "audio/mpeg", "Grace.mp3") == "audio"
  assert team_songs.view_of("attachment", "video/mp4", "Grace.mp4") == "video"
  assert team_songs.view_of("attachment", "application/msword", "Grace.docx") is None
  assert planning_center_songs.kind_of(attachment(1, "Grace.mp4", content_type="video/mp4")) == "video"
  assert planning_center_songs.kind_of(attachment(1, "Grace.mov", content_type="")) == "video"


def test_the_library_lists_every_song_and_an_item_is_fetched_once_to_view(people, faked):
  _allow(people["worship"])
  faked["songs"] = [song(1, "Amazing Grace")]
  faked["arrangements"] = {f"{PREFIX}001": [arrangement(11, "Default", lyrics="Amazing grace, how sweet the sound")]}
  faked["attachments"] = {f"{PREFIX}011": [
    attachment(21, "Grace Lead Sheet.pdf"),
    attachment(22, "Grace.mp4", content_type="video/mp4"),
    attachment(23, "Grace notes.docx", content_type="application/msword"),
  ]}
  _sync(faked)

  library = team_songs.library(people["singer"])
  ours = next(each for each in library["songs"] if each["title"] == "Amazing Grace")
  items = ours["arrangements"][0]["items"]
  assert [(item["kind"], item["view"]) for item in items] == [
    ("lyrics", "text"), ("score", "pdf"), ("video", "video"), ("other", None),
  ]

  path, media_type = team_songs.open_item(people["singer"], items[0]["id"])
  assert media_type.startswith("text/plain")
  assert path.read_text(encoding="utf-8").startswith("Amazing grace")
  path, media_type = team_songs.open_item(people["singer"], items[1]["id"])
  assert media_type == "application/pdf"
  team_songs.open_item(people["singer"], items[1]["id"])
  assert faked["opened"] == [f"{PREFIX}021"]  # fetched from Planning Center once, then from the cache

  with pytest.raises(team_songs.TeamSongsProblem) as refused:
    team_songs.open_item(people["singer"], items[3]["id"])
  assert refused.value.status == 404
  with pytest.raises(team_songs.TeamSongsProblem) as refused:
    team_songs.open_item(people["usher"], items[1]["id"])
  assert refused.value.status == 403


def test_a_plans_songs_are_offered_only_on_places_in_a_team_that_may_view_songs(people, faked, monkeypatch):
  plan_id = f"{PREFIX}701"
  other_plan_id = f"{PREFIX}702"
  worship_team_id = f"{PREFIX}801"
  ushers_team_id = f"{PREFIX}802"
  on_date = date.today() + timedelta(days=7)
  with connect() as connection:
    connection.execute("UPDATE member_groups SET planning_center_team_id = %s WHERE id = %s", (worship_team_id, people["worship"]["id"]))
    connection.execute("UPDATE member_groups SET planning_center_team_id = %s WHERE id = %s", (ushers_team_id, people["ushers"]["id"]))
    # The singer is on the plan as a singer (a ticked team) and on another plan as an usher (not ticked).
    groups.add_accounts(people["ushers"]["id"], [people["singer"]])
    for schedule_id, plan, team_id in (("s1", plan_id, worship_team_id), ("s2", other_plan_id, ushers_team_id)):
      connection.execute(
        """INSERT INTO planning_center_schedule_items
        (user_id, schedule_id, plan_id, on_date, service_type_name, team_name, position_name, status, planning_center_team_id)
        VALUES (%s, %s, %s, %s, 'Sunday Service', 'Team', 'Place', 'confirmed', %s)""",
        (people["singer"], f"{PREFIX}{schedule_id}", plan, on_date, team_id),
      )

  faked["songs"] = [song(1, "Amazing Grace"), song(2, "Be Thou My Vision"), song(3, "Come Thou Fount")]
  faked["arrangements"] = {
    f"{PREFIX}001": [arrangement(11, "Default", lyrics="Amazing grace"), arrangement(12, "Acoustic", lyrics="Amazing grace, slow")],
    f"{PREFIX}002": [arrangement(21, "Default", lyrics="Be thou my vision")],
    f"{PREFIX}003": [arrangement(31, "Default", lyrics="Come thou fount")],
  }
  faked["service_types"] = [{"id": f"{PREFIX}901", "name": "Sunday Service"}]
  faked["plans"] = {f"{PREFIX}901": [{"id": plan_id, "sort_date": f"{on_date.isoformat()}T10:00:00Z", "dates": ""}]}
  faked["plan_items"] = {plan_id: [
    {"id": "1", "title": "Be Thou My Vision", "song_id": f"{PREFIX}002", "arrangement_id": f"{PREFIX}021"},
    {"id": "2", "title": "Amazing Grace", "song_id": f"{PREFIX}001", "arrangement_id": f"{PREFIX}012"},
    {"id": "3", "title": "A song not here yet", "song_id": f"{PREFIX}099", "arrangement_id": ""},
  ]}
  try:
    _sync(faked)
    with connect() as connection:
      kept = connection.execute(
        "SELECT position, song_id FROM planning_center_plan_songs WHERE plan_id = %s ORDER BY position", (plan_id,),
      ).fetchall()
    assert kept == [(1, f"{PREFIX}002"), (2, f"{PREFIX}001"), (3, f"{PREFIX}099")]

    # Not before the team may view songs.
    assert team_songs.song_plans(people["singer"]) == {"planning_center": {}, "site": {}}
    _allow(people["worship"])
    plans = team_songs.song_plans(people["singer"])
    assert set(plans["planning_center"].values()) == {plan_id}
    assert team_songs.song_plans(people["usher"]) == {"planning_center": {}, "site": {}}

    upcoming = scheduled_tasks.member_tasks(people["singer"])["upcoming"]
    assert sorted(task.get("songs_plan_id") or "" for task in upcoming) == ["", plan_id]

    library = team_songs.plan_library(people["singer"], plan_id)
    assert [each["title"] for each in library["songs"]] == ["Be Thou My Vision", "Amazing Grace"]
    assert [each["name"] for each in library["songs"][1]["arrangements"]] == ["Acoustic"]  # only the plan's arrangement
    assert library["missing"] == ["A song not here yet"]
    assert library["plan"] == {"id": plan_id, "date": on_date.isoformat(), "service_type": "Sunday Service"}

    for refused_plan in (other_plan_id, "not-a-plan"):
      with pytest.raises(team_songs.TeamSongsProblem):
        team_songs.plan_library(people["singer"], refused_plan)
    with pytest.raises(team_songs.TeamSongsProblem) as refused:
      team_songs.plan_library(people["usher"], plan_id)
    assert refused.value.status == 403

    # When Planning Center does not answer, the songs as the last sync kept them.
    def not_answering(service_type_id, plan):
      raise planning_center.PlanningCenterProblem("busy", 503)
    monkeypatch.setattr(planning_center, "plan_song_items", not_answering)
    library = team_songs.plan_library(people["singer"], plan_id)
    assert [each["title"] for each in library["songs"]] == ["Be Thou My Vision", "Amazing Grace"]
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM planning_center_schedule_items WHERE schedule_id LIKE %s", (f"{PREFIX}%",))
