"""Team songs (team_songs.py): members of a team whose Can View Songs box is ticked view the Planning Center songs.
Planning Center is faked (the fixture of test_planning_center_songs); real database, their own songs, teams and
@team-songs-test.example accounts."""

import pytest

import accounts
import groups
import planning_center
import planning_center_songs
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
