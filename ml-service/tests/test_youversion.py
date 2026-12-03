"""The YouVersion client (youversion.py) and the App Key on GET /site-settings. YouVersion is faked."""

import httpx
import pytest
from fastapi.testclient import TestClient

import service_settings
import youversion
from main import app


class Answer:
  def __init__(self, status, body=None, headers=None):
    self.status_code = status
    self._body = body
    self.headers = headers or {}

  def json(self):
    return self._body


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
  youversion._cache.clear()
  monkeypatch.setenv("YOUVERSION_APP_KEY", "test-app-key")
  yield
  youversion._cache.clear()


def test_requests_carry_the_key_and_answers_are_kept(monkeypatch):
  calls = []

  def fake_get(address, params=None, headers=None, timeout=None):
    calls.append((address, dict(params or {}), headers))
    if address.endswith("/bibles"):
      if "page_token" not in params:
        return Answer(200, {"data": [{"id": 3034, "abbreviation": "BSB", "title": "Berean Standard Bible", "copyright": "Public domain"}], "next_page_token": "p2"})
      return Answer(200, {"data": [{"id": 111, "abbreviation": "NIV", "title": "New International Version", "copyright": "", "promotional_content": "NIV notice"}]})
    if address.endswith("/passages/JHN.3.16"):
      return Answer(200, {"id": "JHN.3.16", "reference": "John 3:16", "content": "For God so loved the world"})
    return Answer(200, {"id": 3034, "copyright": "Public domain"})

  monkeypatch.setattr(httpx, "get", fake_get)
  bibles = youversion.list_bibles("en")
  assert [bible["abbreviation"] for bible in bibles] == ["BSB", "NIV"] and bibles[1]["copyright"] == "NIV notice"
  assert calls[0][2] == {"X-YVP-App-Key": "test-app-key"} and calls[0][1]["language_ranges[]"] == "en"
  found = youversion.passage(3034, "JHN.3.16")
  assert found["reference"] == "John 3:16" and found["copyright"] == "Public domain"
  count = len(calls)
  youversion.passage(3034, "JHN.3.16")
  assert len(calls) == count


def test_refusals_are_explained_and_no_key_means_nothing_is_asked(monkeypatch):
  monkeypatch.setattr(httpx, "get", lambda *arguments, **options: Answer(403))
  with pytest.raises(youversion.YouVersionProblem, match="not licensed") as raised:
    youversion.passage(1, "JHN.3.16")
  assert raised.value.status == 403
  monkeypatch.setenv("YOUVERSION_APP_KEY", "")
  monkeypatch.setattr(httpx, "get", lambda *arguments, **options: pytest.fail("YouVersion was asked"))
  assert not youversion.is_configured()
  with pytest.raises(youversion.YouVersionProblem, match="No YouVersion App Key"):
    youversion.list_bibles()


def test_the_app_key_is_given_to_the_pages():
  assert TestClient(app).get("/site-settings").json()["youversion_app_key"] == "test-app-key"
  assert service_settings.SETTINGS["youversion_app_key"][1] is False
