"""Find in Planning Center's Connect (scripts/import_from_planning_center.py connect) and the connected state Find
shows. Planning Center is faked; the database is real, with this file's own @pc-connect-test.example accounts."""

import importlib.util
from pathlib import Path

import pytest

import pii_sql
import planning_center
import planning_center_login
from search import connect

DOMAIN = "pc-connect-test.example"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "import_from_planning_center.py"


def load_tool():
  spec = importlib.util.spec_from_file_location("import_tool_connect", SCRIPT)
  tool = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(tool)
  return tool


@pytest.fixture(autouse=True)
def setting_up(monkeypatch):
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: "77")
  yield
  with connect() as connection:
    pii_sql.delete_users(connection, f"%@{DOMAIN}")


def account(name, **columns):
  with connect() as connection:
    return pii_sql.insert_user(connection, email=f"{name}@{DOMAIN}", password_hash="x", **columns)


def person_is(monkeypatch, email, phone=""):
  asked = []

  def person(person_id):
    asked.append(person_id)
    return {"id": person_id, "first_name": "Ruth", "last_name": "Moab", "email": email, "phone": phone}

  monkeypatch.setattr(planning_center, "person", person)
  return asked


def connected(user_id):
  with connect() as connection:
    return connection.execute(
      "SELECT planning_center_person_id, planning_center_org_id FROM users WHERE id = %s", (user_id,),
    ).fetchone()


def test_the_account_with_the_persons_email_is_connected(monkeypatch):
  tool = load_tool()
  user_id = account("ruth")
  asked = person_is(monkeypatch, f"Ruth@{DOMAIN}")
  assert tool.connect_person(user_id, "123456") == {"ok": True, "user_id": user_id, "person_id": "123456"}
  assert asked == ["123456"]
  assert connected(user_id) == ("123456", "77")


def test_another_account_is_not_connected(monkeypatch):
  tool = load_tool()
  account("ruth")
  someone_else = account("orpah")
  person_is(monkeypatch, f"ruth@{DOMAIN}")
  with pytest.raises(tool.ConnectRefused, match="does not have that person's email address or phone"):
    tool.connect_person(someone_else, "123456")
  assert connected(someone_else) == (None, None)


def test_a_person_already_connected_to_another_account_is_refused(monkeypatch):
  tool = load_tool()
  account("naomi", planning_center_person_id="123456", planning_center_org_id="77")
  user_id = account("ruth")
  person_is(monkeypatch, f"ruth@{DOMAIN}")
  with pytest.raises(tool.ConnectRefused, match="Another site account is already connected"):
    tool.connect_person(user_id, "123456")


def test_a_bad_person_id_or_no_church_is_refused(monkeypatch):
  tool = load_tool()
  user_id = account("ruth")
  person_is(monkeypatch, f"ruth@{DOMAIN}")
  with pytest.raises(tool.ConnectRefused, match="not a Planning Center person"):
    tool.connect_person(user_id, "AC123")
  monkeypatch.setattr(planning_center_login, "_church_id", lambda: None)
  with pytest.raises(tool.ConnectRefused, match="which church"):
    tool.connect_person(user_id, "123456")
  assert connected(user_id) == (None, None)


def test_find_says_which_person_an_account_is_connected_to(monkeypatch):
  tool = load_tool()
  user_id = account("ruth", planning_center_person_id="123456", planning_center_org_id="77")
  account("boaz")
  monkeypatch.setattr(planning_center, "find_matches", lambda name: {"exact": True, "people": [
    {"id": "123456", "first_name": "Ruth", "last_name": "Moab", "email": f"ruth@{DOMAIN}", "phone": "", "matches": 1, "name": "Ruth Moab", "can_import": True},
    {"id": "222", "first_name": "Boaz", "last_name": "Moab", "email": f"boaz@{DOMAIN}", "phone": "", "matches": 1, "name": "Boaz Moab", "can_import": True},
    {"id": "333", "first_name": "Eli", "last_name": "Moab", "email": "", "phone": "", "matches": 1, "name": "Eli Moab", "can_import": False},
  ]})
  people = tool.show("Moab")["people"]
  assert [(each["id"], bool(each["existing_user_id"]), each["existing_connected_to"]) for each in people] == [
    ("123456", True, "123456"), ("222", True, ""), ("333", False, ""),
  ]
  assert people[0]["existing_user_id"] == user_id
