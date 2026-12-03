"""Emails to the chosen administrators about each new account (new_account_emails.py). Drush and the mail server
are faked; real users table, only their own @new-account-test.example accounts."""

import pytest
from fastapi.testclient import TestClient

import contact
import new_account_emails
from main import app
from search import connect
from site_users import create_user
import pii_sql

DOMAIN = "new-account-test.example"
PASSWORD = "a long enough password"


@pytest.fixture(autouse=True)
def clean_accounts(monkeypatch):
  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  monkeypatch.setenv("NEW_ACCOUNT_EMAILS", "on")
  clear()
  yield
  clear()


@pytest.fixture
def sent(monkeypatch):
  emails = []
  monkeypatch.setattr(contact, "send_plain_message", lambda address, subject, text: emails.append((address, subject, text)))
  monkeypatch.setattr(new_account_emails, "recipients", lambda: {
    "url": "https://cms.example/admin/site-users", "timezone": "America/Chicago",
    "recipients": [{"name": "Pastor", "email": f"pastor@{DOMAIN}"}, {"name": "Deacon", "email": f"deacon@{DOMAIN}"}],
  })
  return emails


def test_an_account_added_on_site_users_is_emailed_to_each_chosen_person(sent):
  user = create_user(f"ruth@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, first_name="Ruth", last_name="Moab", phone="555 201 4567")
  assert new_account_emails.notify(user["id"], "Paul") == 2
  assert [address for address, _, _ in sent] == [f"pastor@{DOMAIN}", f"deacon@{DOMAIN}"]
  _, subject, text = sent[0]
  assert subject == "New account: Ruth Moab"
  assert text.startswith("A new account was added on ") and "added on the site." not in text
  # Never the address or phone; a username when there is one.
  assert "ruth@" not in subject + text and "201" not in text and "Username" not in text
  from site_users import update_user

  update_user(user["id"], username="RuthM")
  new_account_emails.notify(user["id"], "Paul")
  assert sent[-1][1] == "New account: Ruth Moab (RuthM)" and "Username: RuthM" in sent[-1][2]
  assert "How: Added by Paul on the Site users page" in text
  assert f"https://cms.example/admin/site-users/{user['id']}/edit" in text
  # The link that adds them to groups, and the groups they are in or will join (none here).
  assert f"https://cms.example/admin/site-users/{user['id']}/groups" in text and "In the groups" not in text


def test_a_visitors_own_sign_up_is_emailed(sent):
  answer = TestClient(app).post("/account/register", json={
    "email": f"naomi@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": "Naomi",
  })
  assert answer.status_code == 200, answer.text
  assert len(sent) == 2
  assert sent[0][1] == "New account: Naomi" and "naomi@" not in sent[0][2]


def test_the_email_names_the_groups_a_contact_with_its_address_is_in(sent):
  import groups

  group = groups.save_group(None, {"name": "Welcome team"}, 990101, "Leader", "leader@example.org")
  try:
    groups.add_member(group["id"], {"email": f"joan@{DOMAIN}", "name": "Joan"})
    waiting = create_user(f"joan@{DOMAIN}", PASSWORD, email_verified=False, open_ai_queries=False, first_name="Joan")
    new_account_emails.notify(waiting["id"])
    assert "Joins once their email address is confirmed: Welcome team" in sent[-1][2]
    groups.add_member(group["id"], {"email": f"amos@{DOMAIN}", "name": "Amos"})
    joined = create_user(f"amos@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, first_name="Amos")
    new_account_emails.notify(joined["id"], "Paul")
    assert "In the groups: Welcome team" in sent[-1][2]
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE id = %s", (group["id"],))
  assert "How: Set up by the visitor on the site" in sent[0][2]


def test_nothing_is_sent_when_no_one_is_chosen_or_drush_fails_or_it_is_off(sent, monkeypatch):
  user = create_user(f"boaz@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False)
  monkeypatch.setattr(new_account_emails, "recipients", lambda: {"url": "", "timezone": "UTC", "recipients": []})
  assert new_account_emails.notify(user["id"]) == 0

  def broken():
    raise new_account_emails.NoticeProblem("drush could not read who to email about new accounts")

  monkeypatch.setattr(new_account_emails, "recipients", broken)
  assert new_account_emails.notify(user["id"]) == 0
  monkeypatch.setenv("NEW_ACCOUNT_EMAILS", "off")
  assert new_account_emails.notify(user["id"]) == 0
  assert sent == []
