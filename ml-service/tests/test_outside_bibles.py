"""Tests for hiding the Bibles from outside the site (outside_bibles.py; added 2026-12-04): a hidden YouVersion
Bible leaves the public lists, a hidden API.Bible Bible leaves /translations and cannot be searched, and showing it
brings it back. YouVersion is faked."""

import pytest
from fastapi.testclient import TestClient

import outside_bibles
import youversion_reader
from main import app
from search import connect

client = TestClient(app)
NIV = {"code": "YV-111", "name": "New International Version", "abbreviation": "NIV", "language": "en", "source": "youversion"}
AMP = {"code": "YV-1588", "name": "Amplified Bible", "abbreviation": "AMP", "language": "en", "source": "youversion"}


@pytest.fixture(autouse=True)
def setup(monkeypatch):
  monkeypatch.setattr(youversion_reader, "all_reader_bibles", lambda: [AMP, NIV])
  with connect() as connection:
    kept = connection.execute("SELECT code, hidden_by FROM hidden_bibles").fetchall()
    connection.execute("DELETE FROM hidden_bibles")
  outside_bibles.forget()
  yield
  with connect() as connection:
    connection.execute("DELETE FROM hidden_bibles")
    for code, by in kept:
      connection.execute("INSERT INTO hidden_bibles (code, hidden_by) VALUES (%s, %s)", (code, by))
  outside_bibles.forget()


def test_hidden_outside_bibles_leave_the_public_lists_and_come_back():
  listed = outside_bibles.list_all()
  assert [(each["code"], each["source"], each["hidden"]) for each in listed][:2] == [("YV-1588", "youversion", False), ("YV-111", "youversion", False)]
  assert {"NIV", "NASB", "MSG"} <= {each["code"] for each in listed if each["source"] == "api_bible"}

  outside_bibles.set_hidden("yv-1588", True, "Admin")
  outside_bibles.set_hidden("MSG", True, "Admin")
  assert [each["code"] for each in youversion_reader.reader_bibles()] == ["YV-111"]
  assert [each["code"] for each in client.get("/youversion-bibles").json()["bibles"]] == ["YV-111"]
  assert "MSG" not in [each["code"] for each in client.get("/translations").json()]
  refused = client.get("/search", params={"query": "love", "translations": "MSG"})
  assert refused.status_code == 404 and "not available" in refused.json()["detail"]
  assert {each["code"]: each["hidden"] for each in outside_bibles.list_all()}["YV-1588"] is True

  outside_bibles.set_hidden("YV-1588", False)
  assert [each["code"] for each in youversion_reader.reader_bibles()] == ["YV-1588", "YV-111"]
  with pytest.raises(outside_bibles.OutsideBibleProblem):
    outside_bibles.set_hidden("YV-9", True)
