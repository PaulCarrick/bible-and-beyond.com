"""Usernames (accounts.set_username): optional, set on My account, and a way to log in instead of the email address
or phone number. Real users table; only their own @usernames-test.example accounts."""

import re

import pytest
from fastapi.testclient import TestClient

import accounts
import site_users
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
client = TestClient(app)


@pytest.fixture(autouse=True)
def sent(monkeypatch):
  messages = []
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text, **options: messages.append((address, text)))
  monkeypatch.setenv("SITE_URL", "https://site.example")

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, "%@usernames-test.example")

  clear()
  client.cookies.clear()
  yield messages
  clear()


def register(email="ann@usernames-test.example"):
  return client.post("/account/register", json={"email": email, "password": PASSWORD, "password_confirmation": PASSWORD})


def test_an_account_has_no_username_until_one_is_chosen_and_then_logs_in_with_it():
  user = register().json()["user"]
  assert user["username"] == ""
  saved = client.put("/account/username", json={"username": "  Ann.Lee_2 "})
  assert saved.status_code == 200 and saved.json()["user"]["username"] == "Ann.Lee_2"
  client.post("/account/logout")
  # Any case; the email address still works too.
  for typed in ("ann.lee_2", "ANN.LEE_2", "ann@usernames-test.example"):
    client.cookies.clear()
    answer = client.post("/account/login", json={"email": typed, "password": PASSWORD})
    assert answer.status_code == 200 and answer.json()["user"]["id"] == user["id"]
  wrong = client.post("/account/login", json={"email": "ann.lee_2", "password": "not it at all"})
  assert wrong.status_code == 401


@pytest.mark.parametrize("bad", ["ab", "a" * 31, "has space", "no@sign", "12345", "555-234-5678", "ünïcode"])
def test_usernames_that_are_not_allowed_are_refused(bad):
  register()
  refused = client.put("/account/username", json={"username": bad})
  assert refused.status_code == 422


def test_a_username_is_unique_whatever_the_case_and_an_empty_box_keeps_it():
  register()
  client.put("/account/username", json={"username": "Grace"})
  client.cookies.clear()
  register("bob@usernames-test.example")
  taken = client.put("/account/username", json={"username": "grace"})
  assert taken.status_code == 409 and "taken" in taken.json()["detail"]
  client.cookies.clear()
  client.post("/account/login", json={"email": "ann@usernames-test.example", "password": PASSWORD})
  # An empty box leaves it as it is; another name replaces it.
  assert client.put("/account/username", json={"username": ""}).json()["user"]["username"] == "Grace"
  assert client.put("/account/username", json={"username": "Gracie"}).json()["user"]["username"] == "Gracie"
  client.post("/account/logout")
  assert client.post("/account/login", json={"email": "grace", "password": PASSWORD}).status_code == 401


def test_a_forgotten_password_can_be_asked_for_by_username(sent):
  register()
  client.put("/account/username", json={"username": "annlee"})
  client.cookies.clear()
  assert client.post("/account/forgot-password", json={"email": "AnnLee"}).status_code == 200
  assert sent[-1][0] == "ann@usernames-test.example" and re.search(r"\?reset=", sent[-1][1])


def test_an_administrator_can_set_or_clear_a_username():
  user = register().json()["user"]
  assert site_users.update_user(user["id"], username="Annie")["username"] == "Annie"
  with pytest.raises(site_users.UserProblem):
    site_users.update_user(user["id"], username="no good!")
  assert site_users.update_user(user["id"], username="")["username"] == ""


def test_a_username_can_be_chosen_when_signing_up():
  def sign_up(email, username):
    client.cookies.clear()
    return client.post("/account/register", json={
      "email": email, "password": PASSWORD, "password_confirmation": PASSWORD, "username": username,
    })

  answer = sign_up("eve@usernames-test.example", " EveR ")
  assert answer.status_code == 200, answer.text
  assert answer.json()["user"]["username"] == "EveR"
  client.cookies.clear()
  assert client.post("/account/login", json={"email": "ever", "password": PASSWORD}).status_code == 200
  # Taken in any case, or not allowed: refused and no account is made.
  taken = sign_up("other@usernames-test.example", "ever")
  assert taken.status_code == 409 and "taken" in taken.json()["detail"]
  assert sign_up("other@usernames-test.example", "12345").status_code == 422
  with connect() as connection:
    assert pii_sql.user_ids(connection, "other@usernames-test.example") == []
  # Left empty: no username, as before.
  assert sign_up("plain@usernames-test.example", "").json()["user"]["username"] == ""
