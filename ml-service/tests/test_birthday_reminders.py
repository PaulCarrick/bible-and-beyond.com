"""Birthday Reminders (birthday_reminders.py): a group's leader is emailed 3 days before each member's birthday. Real
database; only their own @birthday-reminders-test.example accounts and groups."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import birthday_reminders
import groups
import pii
from contact import MailUnavailable
from search import connect
from tests import pii_sql

DOMAIN = "birthday-reminders-test.example"
LEADER = f"leader@{DOMAIN}"
OWNER_UID = 990162
PACIFIC = ZoneInfo("America/Los_Angeles")


def _clean() -> None:
  with connect() as connection:
    connection.execute("DELETE FROM member_groups WHERE owner_uid IN (%s, %s) OR name LIKE 'Birthday test%%'", (OWNER_UID, OWNER_UID + 1))
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


@pytest.fixture(autouse=True)
def emails(monkeypatch):
  _clean()
  sent = []
  monkeypatch.setattr(birthday_reminders, "send_plain_message", lambda to, subject, text: sent.append((to, subject, text)))
  monkeypatch.setattr(birthday_reminders, "PAUSE_SECONDS", 0)
  yield sent
  _clean()


def _group(ticked=True, leader=LEADER, **details) -> dict:
  return groups.save_group(None, {"name": "Birthday test", "birthday_reminders": ticked, "leader_timezone": "America/Los_Angeles", **details}, OWNER_UID, "Lee", leader)


def _member(group: dict, first_name: str, birthday: str | None, **columns) -> int:
  with connect() as connection:
    user_id = pii_sql.insert_user(
      connection, email=f"{first_name.lower() or 'nameless'}@{DOMAIN}", password_hash="x", first_name=first_name or None,
      last_name="Baker" if first_name else None, birthday=pii.encrypt(birthday) if birthday is not None else None, **columns,
    )
    connection.execute("INSERT INTO group_members (group_id, user_id, stop_token) VALUES (%s, %s, %s)", (group["id"], user_id, f"birthday-test-{user_id}"))
  return user_id


def _at(year, month, day, hour=8, minute=0) -> datetime:
  return datetime(year, month, day, hour, minute, tzinfo=PACIFIC)


def test_the_checkbox_is_off_to_start_and_kept_when_left_out():
  group = groups.save_group(None, {"name": "Birthday test"}, OWNER_UID, "Lee", LEADER)
  assert group["birthday_reminders"] is False
  assert groups.save_group(group["id"], {"name": "Birthday test", "birthday_reminders": True}, OWNER_UID, "Lee", LEADER)["birthday_reminders"] is True
  assert groups.save_group(group["id"], {"name": "Birthday test"}, OWNER_UID, "Lee", LEADER)["birthday_reminders"] is True
  assert groups.save_group(group["id"], {"name": "Birthday test", "birthday_reminders": False}, OWNER_UID, "Lee", LEADER)["birthday_reminders"] is False
  with pytest.raises(groups.GroupProblem):
    _group(leader_timezone="Nowhere/Here")


def test_the_leader_is_told_once_three_days_before_at_eight(emails):
  _member(_group(), "Ruth", "1961-06-20")
  birthday_reminders.send_due(_at(2027, 6, 17, 7, 55))
  assert emails == []
  assert birthday_reminders.send_due(_at(2027, 6, 17))["sent"] == 1
  birthday_reminders.send_due(_at(2027, 6, 17, 8, 5))
  birthday_reminders.send_due(_at(2027, 6, 20))
  [(to_address, subject, text)] = emails
  assert to_address == LEADER
  assert subject == "Birthday reminder: Ruth Baker, June 20"
  assert "Ruth Baker has a birthday in 3 days: Sunday, June 20." in text and "your group “Birthday test”" in text
  assert "1961" not in text and "cms." not in text
  # And again the next year.
  birthday_reminders.send_due(_at(2028, 6, 17))
  assert len(emails) == 2


def test_early_january_and_february_29():
  assert birthday_reminders.next_birthday(date(1980, 1, 1), date(2026, 12, 29)) == date(2027, 1, 1)
  assert birthday_reminders.next_birthday(date(1980, 12, 31), date(2026, 12, 31)) == date(2026, 12, 31)
  assert birthday_reminders.next_birthday(date(1980, 2, 29), date(2027, 2, 25)) == date(2027, 2, 28)
  assert birthday_reminders.next_birthday(date(1980, 2, 29), date(2028, 2, 25)) == date(2028, 2, 29)
  assert birthday_reminders.next_birthday(date(1980, 2, 29), date(2027, 3, 1)) == date(2028, 2, 29)


def test_a_january_birthday_is_told_in_december(emails):
  _member(_group(), "Ruth", "1961-01-02")
  birthday_reminders.send_due(_at(2026, 12, 30))
  assert [subject for _, subject, _ in emails] == ["Birthday reminder: Ruth Baker, January 2"]


def test_a_late_reminder_still_goes_up_to_the_birthday(emails):
  group = _group(ticked=False)
  _member(group, "Ruth", "1961-06-20")
  _member(group, "Daniel", "1970-06-18")
  birthday_reminders.send_due(_at(2027, 6, 17))
  assert emails == []
  groups.save_group(group["id"], {"name": "Birthday test", "birthday_reminders": True}, OWNER_UID, "Lee", LEADER)
  birthday_reminders.send_due(_at(2027, 6, 19, 15))
  assert ["tomorrow: Sunday, June 20" in text for _, _, text in emails] == [True]


def test_who_is_left_out(emails):
  group = _group()
  _member(group, "Ann", None)
  _member(group, "Bea", "")
  _member(group, "Closed", "1961-06-20", disabled_at=pii_sql.Raw("now()"))
  _member(group, "Leader", "1961-06-20")
  _member(group, "Linked", "1961-06-20", drupal_uid=OWNER_UID)
  groups.add_member(group["id"], {"email": f"contact@{DOMAIN}", "name": "A contact"})
  assert birthday_reminders.send_due(_at(2027, 6, 17)) == {"sent": 0, "failed": 0, "already_running": False}
  # A member with no name is named by their address.
  _member(group, "", "1961-06-20")
  birthday_reminders.send_due(_at(2027, 6, 17))
  assert [subject for _, subject, _ in emails] == [f"Birthday reminder: nameless@{DOMAIN}, June 20"]


def test_a_team_has_it_and_a_leader_without_an_address_gets_nothing(emails):
  _member(_group(kind="team"), "Ruth", "1961-06-20")
  _member(_group(leader=""), "Daniel", "1961-06-20")
  birthday_reminders.send_due(_at(2027, 6, 17))
  assert len(emails) == 1 and "your team “Birthday test”" in emails[0][2]


def test_an_email_that_could_not_go_is_tried_again_an_hour_later(emails, monkeypatch):
  _member(_group(), "Ruth", "1961-06-20")
  works = birthday_reminders.send_plain_message

  def fails(*_):
    raise MailUnavailable("no mail server")

  monkeypatch.setattr(birthday_reminders, "send_plain_message", fails)
  now = _at(2027, 6, 17)
  assert birthday_reminders.send_due(now)["failed"] == 1
  monkeypatch.setattr(birthday_reminders, "send_plain_message", works)
  assert birthday_reminders.send_due(now + timedelta(minutes=5))["sent"] == 0
  assert birthday_reminders.send_due(now + timedelta(hours=1))["sent"] == 1
  assert birthday_reminders.send_due(now + timedelta(hours=3))["sent"] == 0
