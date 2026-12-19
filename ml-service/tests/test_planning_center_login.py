"""Log in with Planning Center (planning_center_login.py). Planning Center is faked; the database is real, with this
file's own @pc-login-test.example accounts."""

from urllib.parse import parse_qs, urlparse

import httpx
import pytest

import pii_sql
import planning_center
import planning_center_login as login
from accounts import user_for_token
from search import connect

DOMAIN = "pc-login-test.example"


class Answer:
  def __init__(self, status, body=None):
    self.status_code = status
    self._body = body or {}

  def json(self):
    return self._body


@pytest.fixture(autouse=True)
def setting_up(monkeypatch):
  monkeypatch.setenv("PLANNING_CENTER_CLIENT_ID", "client-1")
  monkeypatch.setenv("PLANNING_CENTER_CLIENT_SECRET", "secret-1")
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "")
  monkeypatch.setenv("SITE_URL", "https://site.example")
  monkeypatch.delenv("PUBLIC_API_URL", raising=False)
  planning_center._cache.clear()
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
  yield
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


def fake_planning_center(monkeypatch, claims, token_status=200):
  sent = []

  def post(address, data=None, headers=None, timeout=None):
    sent.append((address, data))
    if address == login.TOKEN_ADDRESS:
      return Answer(token_status, {"access_token": "access-1"})
    return Answer(200)

  def get(address, headers=None, timeout=None, **keywords):
    sent.append((address, headers))
    return Answer(200, claims)

  monkeypatch.setattr(httpx, "post", post)
  monkeypatch.setattr(httpx, "get", get)
  return sent


def account(name, **columns):
  with connect() as connection:
    return pii_sql.insert_user(connection, email=f"{name}@{DOMAIN}", password_hash="x", **columns)


def test_the_start_sends_the_browser_to_planning_center_with_pkce_and_openid_only():
  address, state = login.begin("login")
  query = parse_qs(urlparse(address).query)
  assert address.startswith(login.AUTHORIZE_ADDRESS)
  assert query["scope"] == ["openid"] and query["state"] == [state] and query["code_challenge_method"] == ["S256"]
  assert query["redirect_uri"] == ["https://site.example/api/account/planning-center/return"]
  assert query["client_id"] == ["client-1"]
  with pytest.raises(login.PlanningCenterLoginProblem, match="log-in-first"):
    login.begin("connect")


def test_a_connected_account_logs_in_and_others_do_not(monkeypatch):
  user_id = account("ruth", planning_center_person_id="555", planning_center_org_id="77")
  sent = fake_planning_center(monkeypatch, {"sub": "555", "organization_id": 77, "name": "Ruth", "email": "x@y"})
  _, state = login.begin("login")
  result = login.finish(state, state, "code-1")
  assert result["purpose"] == "login" and result["user"]["id"] == user_id
  assert user_for_token(result["token"])["id"] == user_id
  token_request = next(data for address, data in sent if address == login.TOKEN_ADDRESS)
  assert token_request["code"] == "code-1" and token_request["code_verifier"] and token_request["client_secret"] == "secret-1"
  # The state is used up.
  with pytest.raises(login.PlanningCenterLoginProblem, match="expired"):
    login.finish(state, state, "code-1")
  # Another person, or the same person number in another organization: not connected.
  fake_planning_center(monkeypatch, {"sub": "555", "organization_id": 78})
  _, state = login.begin("login")
  with pytest.raises(login.PlanningCenterLoginProblem, match="not-connected"):
    login.finish(state, state, "code-2")


def test_a_state_from_another_browser_or_a_cancelled_sign_in_is_refused(monkeypatch):
  fake_planning_center(monkeypatch, {"sub": "1", "organization_id": "2"})
  _, state = login.begin("login")
  with pytest.raises(login.PlanningCenterLoginProblem, match="expired"):
    login.finish(state, "another-browser", "code")
  _, state = login.begin("login")
  with pytest.raises(login.PlanningCenterLoginProblem, match="cancelled"):
    login.finish(state, state, "")
  _, state = login.begin("login")
  fake_planning_center(monkeypatch, {"sub": "1", "organization_id": "2"}, token_status=400)
  with pytest.raises(login.PlanningCenterLoginProblem, match="failed"):
    login.finish(state, state, "code")


def test_connecting_an_account_and_one_person_only_once(monkeypatch):
  first = account("naomi")
  second = account("orpah")
  fake_planning_center(monkeypatch, {"sub": "900", "organization_id": "77"})
  # The account shows as connected only while the site has its Planning Center token (2026-12-19).
  monkeypatch.setattr(planning_center, "is_configured", lambda: True)
  _, state = login.begin("connect", first)
  result = login.finish(state, state, "code")
  assert result["purpose"] == "connect" and result["user"]["planning_center"] is True
  _, state = login.begin("connect", second)
  with pytest.raises(login.PlanningCenterLoginProblem) as raised:
    login.finish(state, state, "code")
  assert raised.value.code == "taken" and raised.value.purpose == "connect"
  assert login.disconnect_account(first)["planning_center"] is False


def test_another_church_is_refused_when_the_token_names_the_church(monkeypatch):
  account("boaz", planning_center_person_id="1", planning_center_org_id="99")
  fake_planning_center(monkeypatch, {"sub": "1", "organization_id": "99"})
  monkeypatch.setattr(planning_center, "is_configured", lambda: True)
  monkeypatch.setattr(planning_center, "organization", lambda: {"id": "77"})
  _, state = login.begin("login")
  with pytest.raises(login.PlanningCenterLoginProblem, match="wrong-church"):
    login.finish(state, state, "code")
  user_id = account("jesse")
  assert login.connect_imported(user_id, "321") is True
  with connect() as connection:
    assert connection.execute("SELECT planning_center_person_id, planning_center_org_id FROM users WHERE id = %s", (user_id,)).fetchone() == ("321", "77")


def test_two_step_login_still_asks_for_its_link(monkeypatch):
  import two_step

  account("eli", planning_center_person_id="42", planning_center_org_id="77", two_step=True, email_verified_at=pii_sql.Raw("now()"))
  fake_planning_center(monkeypatch, {"sub": "42", "organization_id": "77"})
  _, state = login.begin("login")
  with pytest.raises(two_step.TwoStepNeeded) as raised:
    login.finish(state, state, "code")
  assert two_step.pending(raised.value.wait_token)["ways"][0]["way"] == "email"
