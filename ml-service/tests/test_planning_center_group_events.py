"""Import from Planning Center on My appointments (planning_center_group_events.py). Planning Center is faked; the
database is real, with this file's own @pc-events-test.example accounts."""

from datetime import datetime, timezone

import httpx
import pytest

import pii_sql
import planning_center
import planning_center_group_events
from search import connect

DOMAIN = "pc-events-test.example"
ROOT = planning_center.API_ADDRESS
NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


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


def event(event_id, starts_at, name="Bible study", canceled=False, location_id=None, description=""):
  return {
    "type": "Event", "id": event_id,
    "attributes": {
      "name": name, "starts_at": starts_at, "ends_at": starts_at.replace("T19", "T20"), "canceled": canceled,
      "description": description,
    },
    "relationships": {"location": {"data": {"type": "Location", "id": location_id} if location_id else None}},
  }


def fake(monkeypatch, groups, events_by_group, refuse_filter=False):
  """groups: [(id, name)]; events_by_group: {group id: [event, ...]}."""
  asked = []

  def get(address, params=None, auth=None, headers=None, timeout=None):
    asked.append((address, params))
    if "/people/" in address and address.endswith("/groups"):
      return Answer(200, {
        "data": [{"type": "Group", "id": group_id, "attributes": {"name": name}} for group_id, name in groups],
        "links": {},
      })
    if "/events" in address:
      if refuse_filter and "where[starts_at][gte]" in (params or {}):
        return Answer(400)
      group_id = address.split("/groups/v2/groups/")[1].split("/")[0]
      return Answer(200, {
        "data": events_by_group.get(group_id, []),
        "included": [{"type": "Location", "id": "L1", "attributes": {"name": "Fellowship Hall"}}],
        "links": {},
      })
    if address.endswith("/people/v2"):
      return Answer(200, {"data": {"type": "Organization", "id": "77", "attributes": {"time_zone": "America/Los_Angeles"}}})
    return Answer(404)

  monkeypatch.setattr(httpx, "get", get)
  return asked


def test_the_coming_events_of_every_group_are_imported_and_a_second_run_adds_nothing(monkeypatch):
  user_id = account("ruth", planning_center_person_id="555", planning_center_org_id="77")
  asked = fake(monkeypatch, [("10", "Men's study"), ("20", "Prayer team")], {
    "10": [
      event("e1", "2026-12-09T19:00:00Z", location_id="L1", description="<p>Bring a <b>Bible</b> &amp; a friend</p>"),
      event("e0", "2026-11-30T19:00:00Z"),
      event("e2", "2026-12-16T19:00:00Z", canceled=True),
    ],
    "20": [event("e3", "2026-12-07T19:00:00Z", name="Prayer night")],
  })

  first = planning_center_group_events.import_events(user_id, now=NOW)
  assert first == {"added": 2, "skipped": 0, "canceled": 1, "removed": 0, "groups": 2}
  assert asked[0][0] == f"{ROOT}/groups/v2/people/555/groups"
  assert any(params and params.get("where[starts_at][gte]") == "2026-12-05T18:00:00Z" for address, params in asked if "/events" in address)

  planning_center._cache.clear()
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 0, "skipped": 2, "canceled": 1, "removed": 0, "groups": 2}

  events = planning_center_group_events.member_events(user_id, now=NOW)
  assert [(each["name"], each["group_name"]) for each in events] == [("Prayer night", "Prayer team"), ("Bible study", "Men's study")]
  study = events[1]
  assert study["when"] == "Wednesday, December 9, 2026 at 11:00 AM PST"
  assert study["length"] == "1 hour" and study["location"] == "Fellowship Hall"
  assert study["description"] == "Bring a Bible & a friend"


def test_only_new_events_are_added_when_a_group_has_more(monkeypatch):
  user_id = account("boaz", planning_center_person_id="556", planning_center_org_id="77")
  fake(monkeypatch, [("10", "Study")], {"10": [event("e1", "2026-12-09T19:00:00Z")]})
  assert planning_center_group_events.import_events(user_id, now=NOW)["added"] == 1
  planning_center._cache.clear()
  fake(monkeypatch, [("10", "Study")], {"10": [event("e1", "2026-12-09T19:00:00Z"), event("e9", "2027-01-06T19:00:00Z")]})
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 1, "skipped": 1, "canceled": 0, "removed": 0, "groups": 1}


def test_without_the_start_time_condition_the_past_is_left_out(monkeypatch):
  user_id = account("naomi", planning_center_person_id="557", planning_center_org_id="77")
  fake(monkeypatch, [("10", "Study")], {"10": [event("old", "2026-10-07T19:00:00Z"), event("new", "2026-12-09T19:00:00Z")]}, refuse_filter=True)
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 1, "skipped": 0, "canceled": 0, "removed": 0, "groups": 1}


def test_an_account_not_connected_or_a_site_without_the_token_is_refused(monkeypatch):
  user_id = account("eli")
  fake(monkeypatch, [], {})
  with pytest.raises(planning_center_group_events.ImportProblem, match="not connected to Planning Center") as refused:
    planning_center_group_events.import_events(user_id, now=NOW)
  assert refused.value.status_code == 400
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  with pytest.raises(planning_center_group_events.ImportProblem, match="site is not connected") as refused:
    planning_center_group_events.import_events(user_id, now=NOW)
  assert refused.value.status_code == 503


def test_a_planning_center_refusal_is_explained(monkeypatch):
  user_id = account("ruth2", planning_center_person_id="558", planning_center_org_id="77")
  monkeypatch.setattr(httpx, "get", lambda *arguments, **keywords: Answer(401))
  with pytest.raises(planning_center_group_events.ImportProblem, match="did not accept") as refused:
    planning_center_group_events.import_events(user_id, now=NOW)
  assert refused.value.status_code == 502


def test_no_groups_imports_nothing(monkeypatch):
  user_id = account("orpah", planning_center_person_id="559", planning_center_org_id="77")
  fake(monkeypatch, [], {})
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 0, "skipped": 0, "canceled": 0, "removed": 0, "groups": 0}
  assert planning_center_group_events.member_events(user_id, now=NOW) == []


def test_events_no_longer_in_planning_center_are_taken_off_but_past_ones_stay(monkeypatch):
  user_id = account("ruth5", planning_center_person_id="561", planning_center_org_id="77")
  fake(monkeypatch, [("10", "Study"), ("20", "Prayer")], {
    "10": [event("keep", "2026-12-09T19:00:00Z"), event("deleted", "2026-12-16T19:00:00Z"), event("canceled-later", "2026-12-23T19:00:00Z")],
    "20": [event("left-group", "2026-12-10T19:00:00Z")],
  })
  assert planning_center_group_events.import_events(user_id, now=NOW)["added"] == 4
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_group_events (user_id, event_id, starts_at) VALUES (%s, 'past', '2026-11-01T19:00:00Z')""",
      (user_id,),
    )

  planning_center._cache.clear()
  fake(monkeypatch, [("10", "Study")], {
    "10": [event("keep", "2026-12-09T19:00:00Z"), event("canceled-later", "2026-12-23T19:00:00Z", canceled=True)],
  })
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 0, "skipped": 1, "canceled": 1, "removed": 3, "groups": 1}
  with connect() as connection:
    left = [row[0] for row in connection.execute(
      "SELECT event_id FROM planning_center_group_events WHERE user_id = %s ORDER BY starts_at", (user_id,),
    ).fetchall()]
  assert left == ["past", "keep"]


def test_leaving_every_group_takes_their_coming_events_off(monkeypatch):
  user_id = account("ruth6", planning_center_person_id="562", planning_center_org_id="77")
  fake(monkeypatch, [("10", "Study")], {"10": [event("e1", "2026-12-09T19:00:00Z")]})
  planning_center_group_events.import_events(user_id, now=NOW)
  planning_center._cache.clear()
  fake(monkeypatch, [], {})
  assert planning_center_group_events.import_events(user_id, now=NOW) == {"added": 0, "skipped": 0, "canceled": 0, "removed": 1, "groups": 0}
