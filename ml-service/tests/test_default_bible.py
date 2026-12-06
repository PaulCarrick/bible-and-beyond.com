"""Default version (accounts.set_default_bible; My account, 2026-12-06): the Bible a member's Bible lists start on. A
published Bible of this site or a YouVersion Bible the site offers; "" (or the BSB) is the site's own. Real users and
translations tables; only their own @default-bible-test.example accounts."""

import pytest
from fastapi.testclient import TestClient

import accounts
import youversion_reader
from main import app
from search import connect
import pii_sql

PASSWORD = "correct horse battery"
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
  monkeypatch.setattr(accounts, "send_plain_message", lambda *arguments, **options: None)
  monkeypatch.setattr(youversion_reader, "reader_bibles", lambda: [{"code": "YV-111", "name": "New International Version"}])

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, "%@default-bible-test.example")

  clear()
  client.cookies.clear()
  yield
  clear()


def published_bible_other_than_the_bsb():
  with connect() as connection:
    row = connection.execute("SELECT code FROM translations WHERE is_published AND code <> 'BSB' ORDER BY code LIMIT 1").fetchone()
  if row is None:
    pytest.skip("no published Bible besides the BSB")
  return row[0]


def test_a_member_chooses_a_default_version_and_it_comes_with_the_account():
  client.post("/account/register", json={"email": "ann@default-bible-test.example", "password": PASSWORD, "password_confirmation": PASSWORD})
  assert client.get("/account/me").json()["user"]["default_bible"] == ""

  other = published_bible_other_than_the_bsb()
  saved = client.put("/account/default-bible", json={"bible": other.lower()})
  assert saved.status_code == 200 and saved.json()["user"]["default_bible"] == other
  assert client.get("/account/me").json()["user"]["default_bible"] == other

  # A YouVersion Bible the site offers; one it does not, or a Bible not on the site, is refused and nothing changes.
  assert client.put("/account/default-bible", json={"bible": "YV-111"}).json()["user"]["default_bible"] == "YV-111"
  assert client.put("/account/default-bible", json={"bible": "YV-999"}).status_code == 422
  assert client.put("/account/default-bible", json={"bible": "NOPE"}).status_code == 422
  assert client.get("/account/me").json()["user"]["default_bible"] == "YV-111"

  # The site's own, by name or empty, clears it.
  assert client.put("/account/default-bible", json={"bible": "BSB"}).json()["user"]["default_bible"] == ""

  client.post("/account/logout")
  assert client.put("/account/default-bible", json={"bible": other}).status_code == 401
