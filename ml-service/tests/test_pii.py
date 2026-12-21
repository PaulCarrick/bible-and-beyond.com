"""Encryption of email addresses and phone numbers (pii.py) and the conversion of plain rows (scripts/encrypt_pii.py).
Real users table; only its own @pii-test.example accounts."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import accounts
import pii
import pii_sql
from main import app
from search import connect

PASSWORD = "correct horse battery"
DOMAIN = "pii-test.example"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "encrypt_pii.py"
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
  monkeypatch.setattr(accounts, "send_plain_message", lambda *arguments, **keywords: None)

  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  client.cookies.clear()
  yield
  clear()


def test_a_value_encrypts_differently_each_time_and_decrypts_back():
  first, second = pii.encrypt("ann@example.org"), pii.encrypt("ann@example.org")
  assert first != second and first.startswith("pii1:") and "ann" not in first
  assert pii.decrypt(first) == pii.decrypt(second) == "ann@example.org"
  assert pii.encrypt(None) is None and pii.decrypt(None) is None
  assert pii.decrypt(pii.encrypt("")) == ""


def test_plain_text_and_tampered_values_are_refused():
  with pytest.raises(ValueError):
    pii.decrypt("ann@example.org")
  sealed = pii.encrypt("ann@example.org")
  tampered = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")
  with pytest.raises(Exception):
    pii.decrypt(tampered)


def test_fingerprints_match_however_the_value_is_written():
  assert pii.email_lookup(" Ann@Example.ORG ") == pii.email_lookup("ann@example.org")
  assert pii.email_lookup("ann@example.org") != pii.email_lookup("bob@example.org")
  assert pii.phone_lookup("(555) 234-5678") == pii.phone_lookup("+1 555 234 5678") == pii.phone_lookup("+15552345678")
  assert pii.phone_lookup("") is None and pii.email_lookup(None) is None
  # A number and an address never share a fingerprint.
  assert pii.phone_lookup("5552345678") != pii.email_lookup("5552345678")


def test_missing_or_bad_keys_stop_everything(monkeypatch):
  monkeypatch.setenv("PII_ENCRYPTION_KEY", "")
  monkeypatch.setenv("PII_LOOKUP_KEY", "")
  monkeypatch.setattr(pii, "KEYS_FILE", Path("/nonexistent/pii-keys.json"))
  pii.forget_keys()
  try:
    with pytest.raises(pii.KeysMissing):
      pii.encrypt("x")
    monkeypatch.setenv("PII_ENCRYPTION_KEY", "c2hvcnQ=")
    monkeypatch.setenv("PII_LOOKUP_KEY", "c2hvcnQ=")
    pii.forget_keys()
    with pytest.raises(pii.KeysMissing):
      pii.encrypt("x")
  finally:
    monkeypatch.undo()
    pii.forget_keys()


def test_an_account_is_stored_encrypted_and_still_logs_in():
  client.post(
    "/account/register",
    json={"email": f"ann@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD, "phone": "555-234-5678", "phone_is_cell": True},
  )
  with connect() as connection:
    row = connection.execute(
      "SELECT email, phone, email_lookup FROM users WHERE email_lookup = %s", (pii.email_lookup(f"ann@{DOMAIN}"),)
    ).fetchone()
  assert row is not None
  stored = " ".join(str(value) for value in row)
  assert "ann@" not in stored and "555" not in stored
  assert pii.decrypt(row[0]) == f"ann@{DOMAIN}" and pii.decrypt(row[1]) == "+1 (555) 234-5678"
  client.cookies.clear()
  answer = client.post("/account/login", json={"email": f"ANN@{DOMAIN}", "password": PASSWORD})
  assert answer.status_code == 200 and answer.json()["user"]["email"] == f"ann@{DOMAIN}"
  # The same address cannot be used twice, in any case.
  again = client.post("/account/register", json={"email": f"Ann@{DOMAIN}", "password": PASSWORD, "password_confirmation": PASSWORD})
  assert again.status_code == 409


def run(*arguments):
  completed = subprocess.run([sys.executable, str(SCRIPT), *arguments], capture_output=True, text=True, cwd=SCRIPT.parent.parent)
  return completed.returncode, completed.stdout + completed.stderr


def test_the_conversion_encrypts_plain_rows_checks_them_and_runs_again_safely():
  with connect() as connection:
    plain_id = connection.execute(
      "INSERT INTO users (email, password_hash, phone, login_phone) VALUES (%s, 'x', '+1 (555) 234-0001', NULL) RETURNING id",
      (f"plain@{DOMAIN}",),
    ).fetchone()[0]
  # A rehearsal changes nothing.
  code, output = run("--check")
  assert code == 0 and "rolled back" in output and "plain@" not in output
  with connect() as connection:
    assert connection.execute("SELECT email FROM users WHERE id = %s", (plain_id,)).fetchone()[0] == f"plain@{DOMAIN}"
  # --verify notices the plain row and changes nothing.
  code, output = run("--verify")
  assert code == 1 and "not encrypted" in output
  # The real run encrypts it, with its fingerprints, and checks it.
  code, output = run()
  assert code == 0 and "committed" in output
  with connect() as connection:
    email, phone, lookup, phone_lookup = connection.execute(
      "SELECT email, phone, email_lookup, phone_lookup FROM users WHERE id = %s", (plain_id,)
    ).fetchone()
  assert pii.decrypt(email) == f"plain@{DOMAIN}" and pii.decrypt(phone) == "+1 (555) 234-0001"
  assert lookup == pii.email_lookup(f"plain@{DOMAIN}") and phone_lookup == pii.phone_lookup("5552340001")
  # Running again changes nothing and still checks out.
  code, output = run()
  assert code == 0 and "users: 0 rows encrypted" in output
  assert run("--verify")[0] == 0


def looks_like_a_phone_number(sealed):
  """True when the digits in an encrypted value happen to read as a US number, as about one in twelve do."""
  digits = "".join(character for character in sealed if character in "0123456789")
  return len(digits) == 11 and digits[0] == "1" and digits[1] in "23456789" and digits[4] in "23456789"


def test_the_migrations_run_again_at_each_deploy_never_change_an_encrypted_phone_number():
  """Migration 037 writes plain US numbers the site's way. Run again after the encryption, it once took the digits of
  the encrypted text for a number and saved that over the member's own (found 2026-12-21)."""
  sealed = next(value for value in iter(lambda: pii.encrypt("+1 (360) 555-0142"), None) if looks_like_a_phone_number(value))
  migration = (SCRIPT.parent.parent / "database" / "migrations" / "037_add_text_messages.sql").read_text()
  with connect() as connection:
    add = "INSERT INTO users (email, password_hash, phone) VALUES (%s, 'x', %s) RETURNING id"
    encrypted_id = connection.execute(add, (f"sealed@{DOMAIN}", sealed)).fetchone()[0]
    plain_id = connection.execute(add, (f"typed@{DOMAIN}", "360.555.0143")).fetchone()[0]
    connection.execute(migration)
    phones = dict(connection.execute("SELECT id, phone FROM users WHERE id = ANY(%s)", ([encrypted_id, plain_id],)).fetchall())
    connection.rollback()
  assert phones[encrypted_id] == sealed
  assert phones[plain_id] == "+1 (360) 555-0143"


def test_an_empty_address_already_encrypted_is_not_counted_again():
  """A group with no leader's address (as the Planning Center sync makes them) has an encrypted empty address and no
  fingerprint; the conversion must leave it alone instead of reporting it at every deploy."""
  with connect() as connection:
    group_id = connection.execute(
      """INSERT INTO member_groups (name, owner_uid, owner_name, owner_email, owner_email_lookup)
      VALUES ('pii-test empty leader', 0, 'Planning Center', %s, NULL) RETURNING id""",
      (pii.encrypt(""),),
    ).fetchone()[0]
  try:
    run()
    code, output = run()
    assert code == 0 and "member_groups: 0 rows encrypted" in output and "group_members: 0 rows encrypted" in output
  finally:
    with connect() as connection:
      connection.execute("DELETE FROM member_groups WHERE id = %s", (group_id,))
