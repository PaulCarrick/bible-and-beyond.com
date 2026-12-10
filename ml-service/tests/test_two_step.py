"""Two-step login (two_step.py). Real users tables; only their own @two-step-test.example accounts (and a
+1555 phone-only account). Nothing is emailed or texted: both are collected."""

import re

import pytest
from fastapi.testclient import TestClient

import accounts
import site_users
import sms
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
EMAIL = "ann@two-step-test.example"
client = TestClient(app)


@pytest.fixture(autouse=True)
def sent(monkeypatch):
  messages = []
  monkeypatch.setattr(accounts, "send_plain_message", lambda address, subject, text, **options: messages.append(("email", address, text)))
  monkeypatch.setattr(sms, "is_configured", lambda: True)
  monkeypatch.setattr(sms, "send_text", lambda number, text, media_url=None: messages.append(("sms", number, text)) or True)
  monkeypatch.setenv("SITE_URL", "https://site.example")

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, "%@two-step-test.example")
      pii_sql.delete_users(connection, phone_like="+15552349876")

  clear()
  client.cookies.clear()
  yield messages
  clear()


def make_account(sent, confirmed=True, **profile):
  response = client.post(
    "/account/register",
    json={"email": EMAIL, "password": PASSWORD, "password_confirmation": PASSWORD, "first_name": "Ann", **profile},
  )
  assert response.status_code == 200
  if confirmed:
    token = next(found.group(1) for each in reversed(sent) if (found := re.search(r"\?verify=([\w-]+)", each[2])))
    assert client.post("/account/verify", json={"token": token}).status_code == 200
  return response.json()["user"]


def link_in(text):
  return re.search(r"\?two-step=([\w-]+)", text).group(1)


def log_in(identifier=EMAIL):
  return client.post("/account/login", json={"email": identifier, "password": PASSWORD})


def test_it_is_off_to_start_and_needs_a_way_to_send_the_link(sent):
  user = make_account(sent, confirmed=False)
  assert user["two_step"] is False
  refused = client.put("/account/two-step", json={"enabled": True})
  assert refused.status_code == 422 and "confirmed email address" in refused.json()["detail"]
  client.cookies.clear()
  # Logging in is as before.
  assert log_in().json()["user"]["id"] == user["id"]


def test_the_waiting_browser_is_logged_in_once_the_link_is_confirmed_on_another_device(sent):
  make_account(sent)
  assert client.put("/account/two-step", json={"enabled": True}).json()["user"]["two_step"] is True
  client.post("/account/logout")
  client.cookies.clear()

  answer = log_in()
  assert answer.status_code == 200 and answer.json()["user"] is None
  assert answer.json()["two_step"]["ways"] == [{"way": "email", "to": "a•••@two-step-test.example"}]
  assert client.get("/account/me").json()["user"] is None
  assert client.get("/account/two-step/status").json() == {"user": None}

  sent_link = client.post("/account/two-step/send", json={"way": "email", "remember": False})
  assert sent_link.json() == {"sent": True, "way": "email", "to": "a•••@two-step-test.example"}
  assert sent[-1][1] == EMAIL
  token = link_in(sent[-1][2])
  # Too soon for another.
  assert client.post("/account/two-step/send", json={"way": "email"}).status_code == 409

  phone = TestClient(app)
  assert phone.post("/account/two-step/confirm", json={"token": "made-up"}).status_code == 400
  assert phone.post("/account/two-step/confirm", json={"token": token}).status_code == 200
  # The device that opened the link is not logged in; the link is used up.
  assert phone.get("/account/me").json()["user"] is None
  assert phone.post("/account/two-step/confirm", json={"token": token}).status_code == 400

  done = client.get("/account/two-step/status")
  assert done.json()["user"]["email"] == EMAIL
  assert client.get("/account/me").json()["user"]["email"] == EMAIL
  assert "trusted_device" not in client.cookies
  # The waiting login is used up.
  assert client.get("/account/two-step/status").status_code == 410


def test_a_remembered_browser_is_not_asked_again_until_two_step_is_turned_off_and_on(sent):
  make_account(sent)
  client.put("/account/two-step", json={"enabled": True})
  client.post("/account/logout")
  log_in()
  client.post("/account/two-step/send", json={"way": "email", "remember": True})
  TestClient(app).post("/account/two-step/confirm", json={"token": link_in(sent[-1][2])})
  assert client.get("/account/two-step/status").json()["user"] is not None
  assert client.cookies.get("trusted_device")

  client.post("/account/logout")
  assert log_in().json()["user"]["email"] == EMAIL
  # Another browser is still asked.
  other = TestClient(app)
  assert other.post("/account/login", json={"email": EMAIL, "password": PASSWORD}).json()["user"] is None

  client.put("/account/two-step", json={"enabled": False})
  client.put("/account/two-step", json={"enabled": True})
  client.post("/account/logout")
  assert log_in().json()["user"] is None


def test_the_link_can_be_texted_to_a_phone_only_account(sent):
  response = client.post(
    "/account/register",
    json={"email": "", "phone": "555-234-9876", "password": PASSWORD, "password_confirmation": PASSWORD},
  )
  code = re.search(r"code is (\d{6})", sent[-1][2]).group(1)
  assert client.post("/account/confirm-phone", json={"code": code}).status_code == 200
  assert client.put("/account/two-step", json={"enabled": True}).status_code == 200
  client.post("/account/logout")
  client.cookies.clear()

  answer = log_in("5552349876")
  assert answer.json()["two_step"]["ways"] == [{"way": "sms", "to": "(•••) •••-9876"}]
  assert client.post("/account/two-step/send", json={"way": "email"}).status_code == 422
  assert client.post("/account/two-step/send", json={"way": "sms"}).json()["to"] == "(•••) •••-9876"
  assert sent[-1][:2] == ("sms", "+15552349876")
  TestClient(app).post("/account/two-step/confirm", json={"token": link_in(sent[-1][2])})
  assert client.get("/account/two-step/status").json()["user"]["id"] == response.json()["user"]["id"]


def test_no_way_to_send_refuses_and_an_administrator_can_turn_it_off(sent):
  user = make_account(sent)
  client.put("/account/two-step", json={"enabled": True})
  client.post("/account/logout")
  with connect() as connection:
    connection.execute("UPDATE users SET email_verified_at = NULL WHERE id = %s", (user["id"],))
  refused = log_in()
  assert refused.status_code == 403 and "administrators" in refused.json()["detail"]
  assert client.get("/account/two-step/status").status_code == 410

  assert site_users.update_user(user["id"], two_step=False)["two_step"] is False
  assert log_in().json()["user"]["id"] == user["id"]
  with pytest.raises(site_users.UserProblem):
    site_users.update_user(user["id"], two_step=True)


def test_changing_the_password_forgets_other_remembered_browsers(sent):
  make_account(sent)
  client.put("/account/two-step", json={"enabled": True})
  with connect() as connection:
    connection.execute("INSERT INTO trusted_devices (token_hash, user_id, expires_at) SELECT 'other', id, now() + interval '1 day' FROM users WHERE email = %s", (EMAIL,))
  changed = client.post(
    "/account/password",
    json={"current_password": PASSWORD, "password": PASSWORD + "!", "password_confirmation": PASSWORD + "!"},
  )
  assert changed.status_code == 200
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM trusted_devices WHERE token_hash = 'other'").fetchone()[0] == 0


def test_a_link_opened_in_the_same_browser_logs_it_in_at_once(sent):
  make_account(sent)
  client.put("/account/two-step", json={"enabled": True})
  client.post("/account/logout")
  log_in()
  client.post("/account/two-step/send", json={"way": "email", "remember": False})
  answer = client.post("/account/two-step/confirm", json={"token": link_in(sent[-1][2])})
  assert answer.json()["user"]["email"] == EMAIL
  assert client.get("/account/me").json()["user"]["email"] == EMAIL


def test_the_status_answer_is_never_cached_even_when_the_login_is_gone():
  gone = client.get("/account/two-step/status")
  assert gone.status_code == 410 and gone.headers["cache-control"] == "no-store"


def test_switching_to_the_other_way_sends_at_once_but_the_same_way_waits(sent):
  make_account(sent, phone="555-234-9876", phone_is_cell=True, send_via_email=True, send_via_sms=True)
  assert client.put("/account/two-step", json={"enabled": True}).status_code == 200
  client.post("/account/logout")
  client.cookies.clear()

  assert [each["way"] for each in log_in().json()["two_step"]["ways"]] == ["email", "sms"]
  assert client.post("/account/two-step/send", json={"way": "email"}).status_code == 200
  assert client.post("/account/two-step/send", json={"way": "email"}).status_code == 409
  # The other way is not held up by the wait.
  assert client.post("/account/two-step/send", json={"way": "sms"}).status_code == 200
  assert sent[-1][:2] == ("sms", "+15552349876")
  assert client.post("/account/two-step/send", json={"way": "sms"}).status_code == 409
  assert client.post("/account/two-step/send", json={"way": "email"}).status_code == 200
