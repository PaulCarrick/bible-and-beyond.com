"""Tests for managing the main site's accounts from Drupal. They use the real users tables and remove only
their own accounts (addresses at site-users-test.example) before and after."""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from accounts import AccountProblem, create_account, log_in, password_matches, start_password_reset, update_phone
import pii
from search import connect
from site_users import UserProblem, create_user, delete_user, get_user, list_users, update_user, username_for
import pii_sql

PASSWORD = "a long enough password"
DOMAIN = "site-users-test.example"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "manage_users.py"


@pytest.fixture(autouse=True)
def clean_accounts():
  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  yield
  clear()


def stored_hash(user_id):
  with connect() as connection:
    return connection.execute("SELECT password_hash FROM users WHERE id = %s", (user_id,)).fetchone()[0]


def test_a_new_account_is_stored_with_its_settings_and_a_hashed_password():
  user = create_user(f" Ann@{DOMAIN.upper()} ", PASSWORD, email_verified=True, open_ai_queries=False)

  assert user["email"] == f"ann@{DOMAIN}"
  assert user["email_verified"] is True and user["open_ai_queries"] is False
  assert user["note_count"] == 0 and user["subscription_count"] == 0 and user["last_login_at"] is None
  assert "password" not in json.dumps(user)
  assert password_matches(PASSWORD, stored_hash(user["id"]))
  assert log_in(f"ann@{DOMAIN}", PASSWORD)[0]["id"] == user["id"]


def test_an_administrator_can_set_change_and_clear_the_names_and_phone():
  user = create_user(f"ann@{DOMAIN}", PASSWORD, False, False, first_name=" Ann ", last_name="Lee", phone="555 0199")
  assert (user["first_name"], user["last_name"], user["phone"]) == ("Ann", "Lee", "555 0199")

  changed = update_user(user["id"], last_name="Lee-Smith")
  assert (changed["first_name"], changed["last_name"], changed["phone"]) == ("Ann", "Lee-Smith", "555 0199")

  changed = update_user(user["id"], phone="")
  assert changed["phone"] == "" and changed["first_name"] == "Ann"
  with connect() as connection:
    assert connection.execute("SELECT phone FROM users WHERE id = %s", (user["id"],)).fetchone()[0] is None


def test_an_administrator_may_leave_the_names_empty_but_not_send_bad_ones():
  user = create_user(f"ann@{DOMAIN}", PASSWORD, False, False)
  assert (user["first_name"], user["last_name"], user["phone"]) == ("", "", "")

  for profile, fragment in [
    ({"first_name": "A" * 101}, "at most 100"),
    ({"last_name": "Lee\rX"}, "on one line"),
    ({"phone": "5" * 41}, "at most 40"),
  ]:
    with pytest.raises(UserProblem, match=fragment):
      create_user(f"bob@{DOMAIN}", PASSWORD, False, False, **profile)
    with pytest.raises(UserProblem, match=fragment):
      update_user(user["id"], **profile)
  assert list_users(DOMAIN)["total"] == 1


def test_the_list_can_be_searched_by_name():
  create_user(f"ann@{DOMAIN}", PASSWORD, False, False, first_name="Ann", last_name="Lee")
  create_user(f"bob@{DOMAIN}", PASSWORD, False, False)

  assert [user["email"] for user in list_users("ann lee")["users"]] == [f"ann@{DOMAIN}"]
  assert list_users("LEE")["users"][0]["last_name"] == "Lee"


def test_open_ai_queries_is_off_for_accounts_made_on_the_site():
  with connect() as connection:
    user_id = pii_sql.insert_user(connection, email=f"bob@{DOMAIN}", password_hash="x")

  assert get_user(user_id)["open_ai_queries"] is False


def test_bad_details_are_refused_and_nothing_is_saved():
  create_user(f"ann@{DOMAIN}", PASSWORD, False, False)
  for email, password, fragment in [
    ("not an address", PASSWORD, "valid email"),
    (f"bob@{DOMAIN}", "short", "at least 8"),
    (f"bob@{DOMAIN}", "x" * 129, "at most 128"),
    (f"ANN@{DOMAIN}", PASSWORD, "already exists"),
  ]:
    with pytest.raises(UserProblem, match=fragment):
      create_user(email, password, False, False)

  assert list_users(DOMAIN)["total"] == 1


def test_changes_apply_only_to_what_is_given():
  user = create_user(f"ann@{DOMAIN}", PASSWORD, False, False)
  before = stored_hash(user["id"])

  changed = update_user(user["id"], open_ai_queries=True)
  assert changed["open_ai_queries"] is True and changed["email"] == f"ann@{DOMAIN}" and changed["email_verified"] is False
  assert stored_hash(user["id"]) == before

  changed = update_user(user["id"], email=f"Anne@{DOMAIN}", email_verified=True)
  assert changed["email"] == f"anne@{DOMAIN}" and changed["email_verified"] is True and changed["open_ai_queries"] is True

  changed = update_user(user["id"], email_verified=False, open_ai_queries=False)
  assert changed["email_verified"] is False and changed["open_ai_queries"] is False


def test_a_new_password_logs_the_account_out_everywhere():
  user = create_user(f"ann@{DOMAIN}", PASSWORD, True, False)
  log_in(f"ann@{DOMAIN}", PASSWORD)
  with connect() as connection:
    connection.execute(
      "INSERT INTO account_tokens (token_hash, user_id, purpose, expires_at) VALUES ('test-reset', %s, 'reset', %s)",
      (user["id"], datetime.now(timezone.utc) + timedelta(hours=1)),
    )

  update_user(user["id"], password="a different password")

  assert password_matches("a different password", stored_hash(user["id"]))
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM user_sessions WHERE user_id = %s", (user["id"],)).fetchone()[0] == 0
    assert connection.execute("SELECT count(*) FROM account_tokens WHERE user_id = %s", (user["id"],)).fetchone()[0] == 0


def test_an_address_used_by_another_account_is_refused():
  create_user(f"ann@{DOMAIN}", PASSWORD, False, False)
  bob = create_user(f"bob@{DOMAIN}", PASSWORD, False, False)

  with pytest.raises(UserProblem, match="Another account"):
    update_user(bob["id"], email=f"ann@{DOMAIN}")
  with pytest.raises(UserProblem, match="at least 8"):
    update_user(bob["id"], password="short")
  assert get_user(bob["id"])["email"] == f"bob@{DOMAIN}"


def test_deleting_an_account_removes_its_notes_too():
  user = create_user(f"ann@{DOMAIN}", PASSWORD, False, False)
  with connect() as connection:
    connection.execute(
      "INSERT INTO notes (user_id, item_type, source_code, book_number, chapter, verse, body, body_text) "
      "VALUES (%s, 'bible_verse', 'BSB', 43, 3, 16, '<p>x</p>', 'x')",
      (user["id"],),
    )
  assert get_user(user["id"])["note_count"] == 1

  assert delete_user(user["id"])["email"] == f"ann@{DOMAIN}"
  with pytest.raises(UserProblem, match="no such account"):
    get_user(user["id"])
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM notes WHERE user_id = %s", (user["id"],)).fetchone()[0] == 0


def test_the_list_is_newest_first_searchable_and_paged(monkeypatch):
  import site_users

  monkeypatch.setattr(site_users, "PER_PAGE", 2)
  for name in ("ann", "bob", "cat"):
    create_user(f"{name}@{DOMAIN}", PASSWORD, False, False)

  first = list_users(DOMAIN, 1)
  assert first["total"] == 3 and [user["email"] for user in first["users"]] == [f"cat@{DOMAIN}", f"bob@{DOMAIN}"]
  assert [user["email"] for user in list_users(DOMAIN, 2)["users"]] == [f"ann@{DOMAIN}"]
  assert list_users(f"BOB@{DOMAIN}")["total"] == 1
  # "%" and "_" are taken literally, not as patterns.
  assert list_users(f"%@{DOMAIN}")["total"] == 0
  assert list_users(f"a_n@{DOMAIN}")["total"] == 0


def run_tool(*arguments, password=None):
  completed = subprocess.run(
    [sys.executable, str(SCRIPT), *arguments], input=password, capture_output=True, text=True, check=False
  )
  return completed.returncode, json.loads(completed.stdout), completed.stderr


def test_the_tool_reads_the_password_from_its_input_and_answers_in_json():
  status, answer, _ = run_tool("create", f"--email=ann@{DOMAIN}", "--open-ai-queries", "--password-on-input", password=PASSWORD + "\n")
  assert status == 0 and answer["ok"] and answer["user"]["open_ai_queries"] is True
  user_id = answer["user"]["id"]
  assert password_matches(PASSWORD, stored_hash(user_id))

  status, answer, _ = run_tool("update", f"--id={user_id}", "--open-ai-queries=no", "--email-verified=yes")
  assert status == 0 and answer["user"]["open_ai_queries"] is False and answer["user"]["email_verified"] is True

  status, answer, _ = run_tool("update", f"--id={user_id}", "--first-name=Ann", "--last-name=Lee", "--phone=555 0199")
  assert status == 0 and (answer["user"]["first_name"], answer["user"]["phone"]) == ("Ann", "555 0199")
  status, answer, _ = run_tool("update", f"--id={user_id}", "--phone=")
  assert status == 0 and answer["user"]["phone"] == "" and answer["user"]["last_name"] == "Lee"

  status, answer, _ = run_tool("list", f"--query={DOMAIN}")
  assert status == 0 and answer["total"] == 1

  status, answer, _ = run_tool("create", f"--email=bob@{DOMAIN}", "--password-on-input", password="short\n")
  assert status == 1 and answer == {"ok": False, "error": "The password must be at least 8 characters."}

  status, answer, _ = run_tool("delete", f"--id={user_id}")
  assert status == 0 and answer["user"]["email"] == f"ann@{DOMAIN}"
  status, answer, _ = run_tool("get", f"--id={user_id}")
  assert status == 1 and "no such account" in answer["error"]


def test_an_administrator_can_reopen_or_close_an_account():
  from accounts import AccountProblem, close_account

  user = create_user(f"reopen@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False)
  assert user["closed"] is False and user["closed_at"] is None
  close_account(user["id"], PASSWORD)
  closed = get_user(user["id"])
  assert closed["closed"] is True and closed["closed_at"] is not None
  assert any(found["closed"] for found in list_users(f"reopen@{DOMAIN}")["users"])
  with pytest.raises(AccountProblem, match="closed"):
    log_in(f"reopen@{DOMAIN}", PASSWORD)
  # Unticking "Account closed" reopens it: it can log in again; other edits leave the flag alone.
  assert update_user(user["id"], first_name="Ruth")["closed"] is True
  assert update_user(user["id"], closed=False)["closed"] is False
  assert log_in(f"reopen@{DOMAIN}", PASSWORD)[0]["id"] == user["id"]
  # Ticking it closes it and logs it out everywhere.
  assert update_user(user["id"], closed=True)["closed"] is True
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM user_sessions WHERE user_id = %s", (user["id"],)).fetchone()[0] == 0


def test_an_administrator_can_stop_an_account_logging_in():
  from accounts import AccountProblem, open_session, start_password_reset, user_for_token

  user = create_user(f"login@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False)
  assert user["login"] is True
  _, token = log_in(f"login@{DOMAIN}", PASSWORD)
  assert user_for_token(token)["id"] == user["id"]
  # Unticking Login: logged out everywhere, refused at login (only with the right password), no reset link.
  assert update_user(user["id"], login=False)["login"] is False
  assert user_for_token(token) is None
  with pytest.raises(AccountProblem, match="cannot log in"):
    log_in(f"login@{DOMAIN}", PASSWORD)
  with pytest.raises(AccountProblem, match="not right"):
    log_in(f"login@{DOMAIN}", "a wrong password here")
  assert start_password_reset(f"login@{DOMAIN}") is None
  # A session made some other way is not honoured either.
  with connect() as connection:
    other = open_session(connection, user["id"])
  assert user_for_token(other) is None
  # Other edits leave it alone; ticking it again lets the account log in.
  assert update_user(user["id"], first_name="Ruth")["login"] is False
  assert update_user(user["id"], login=True)["login"] is True
  assert log_in(f"login@{DOMAIN}", PASSWORD)[0]["id"] == user["id"]
  # It can be set when the account is added, and the member's own account answer never carries it.
  stopped = create_user(f"login2@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, login=False)
  assert stopped["login"] is False
  assert "login" not in log_in(f"login@{DOMAIN}", PASSWORD)[0]


def test_the_tool_sets_the_login_flag():
  def run(*arguments):
    done = subprocess.run([sys.executable, str(SCRIPT), *arguments], input=PASSWORD + "\n", capture_output=True, text=True, check=True)
    return json.loads(done.stdout)

  created = run("create", f"--email=tool-login@{DOMAIN}", "--login=no", "--password-on-input")
  assert created["user"]["login"] is False
  changed = run("update", f"--id={created['user']['id']}", "--login=yes")
  assert changed["user"]["login"] is True


def test_an_account_can_have_a_phone_instead_of_an_email():
  try:
    user = create_user("", PASSWORD, email_verified=False, open_ai_queries=False, phone="555 234 7777", first_name="Phone", phone_verified=True)
    assert user["email"] == "" and user["login_phone"] == "+15552347777" and user["phone_verified"] is True
    assert user["email_verified"] is False
    assert log_in("(555) 234-7777", PASSWORD)[0]["id"] == user["id"]
    # Found by the digits of its phone, however typed.
    assert [found["id"] for found in list_users("234-7777")["users"]] == [user["id"]]
    with pytest.raises(UserProblem, match="cell phone number"):
      create_user("", PASSWORD, email_verified=False, open_ai_queries=False, phone="")
    with pytest.raises(UserProblem, match="already exists"):
      create_user("", PASSWORD, email_verified=False, open_ai_queries=False, phone="5552347777")
    # Adding an address: it logs in either way; taking it away again needs the phone.
    both = update_user(user["id"], email=f"phone@{DOMAIN}")
    assert both["email"] == f"phone@{DOMAIN}" and both["login_phone"] == "+15552347777"
    assert log_in(f"phone@{DOMAIN}", PASSWORD)[0]["id"] == user["id"]
    back = update_user(user["id"], email="")
    assert back["email"] == "" and back["login_phone"] == "+15552347777"
    with pytest.raises(UserProblem, match="cell phone number"):
      update_user(user["id"], phone="")
    # A new number is the new login, not confirmed unless ticked.
    moved = update_user(user["id"], phone="555 234 8888")
    assert moved["login_phone"] == "+15552348888" and moved["phone_verified"] is False
    assert update_user(user["id"], phone_verified=True)["phone_verified"] is True
  finally:
    with connect() as connection:
      pii_sql.delete_users(connection, phone_like="+15552347777")
      pii_sql.delete_users(connection, phone_like="+15552348888")


def test_an_email_account_needs_its_email_unless_it_logs_in_with_a_phone():
  user = create_user(f"keep@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False)
  with pytest.raises(UserProblem, match="cell phone number"):
    update_user(user["id"], email="")


def texting(user_id):
  with connect() as connection:
    row = connection.execute(
      "SELECT sms_opt_in, sms_number, send_via_sms, send_via_email, sms_consent_at IS NOT NULL, sms_stopped_at IS NOT NULL FROM users WHERE id = %s",
      (user_id,),
    ).fetchone()
  # The texting number is kept encrypted (pii.py).
  return (row[0], pii.decrypt(row[1]), *row[2:])


@pytest.fixture
def welcomed(monkeypatch):
  import site_users

  numbers = []
  monkeypatch.setattr(site_users, "welcome_text", numbers.append)
  return numbers


def test_an_administrator_can_turn_texts_on_and_off(welcomed):
  user = create_user(f"ann@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, phone="555-201-4567", texts=True)
  assert user["sms_opt_in"] is True
  assert texting(user["id"]) == (True, "+15552014567", True, True, True, False)
  assert welcomed == ["+15552014567"]

  # Saving again with texts on (the form always sends the box) sends no second welcome.
  update_user(user["id"], first_name="Ann", texts=True)
  assert welcomed == ["+15552014567"]

  off = update_user(user["id"], texts=False)
  assert off["sms_opt_in"] is False and texting(user["id"])[:4] == (False, "+15552014567", False, True)

  # A member who replied STOP keeps their choice when the box is left unticked (so START brings texts back).
  with connect() as connection:
    connection.execute("UPDATE users SET sms_opt_in = false, sms_stopped_at = now(), send_via_sms = true WHERE id = %s", (user["id"],))
  update_user(user["id"], texts=False)
  assert texting(user["id"])[2] is True
  # Ticked again: on, the stop cleared, a welcome text.
  update_user(user["id"], texts=True)
  assert texting(user["id"]) == (True, "+15552014567", True, True, True, False) and len(welcomed) == 2


def test_texts_need_a_cell_number_and_a_new_number_turns_them_off_unless_ticked(welcomed):
  with pytest.raises(UserProblem, match="US or Canadian cell number"):
    create_user(f"bob@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, phone="", texts=True)
  user = create_user(f"bob@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, phone="555-201-4567", texts=True)
  update_user(user["id"], phone="555-201-9999")  # texts not given: a new number turns them off
  assert texting(user["id"])[:3] == (False, None, False)
  moved = update_user(user["id"], phone="555-201-8888", texts=True)
  assert moved["sms_opt_in"] is True and texting(user["id"])[1] == "+15552018888" and welcomed[-1] == "+15552018888"


def test_the_tool_turns_texts_on(welcomed):
  made = subprocess.run(
    [sys.executable, str(SCRIPT), "create", f"--email=tool@{DOMAIN}", "--phone=555-201-4567", "--password-on-input"],
    input=PASSWORD + "\n", capture_output=True, text=True,
  )
  user_id = json.loads(made.stdout)["user"]["id"]
  # The tool runs in its own process, so texting is turned off there: no welcome text is sent.
  import os

  quiet = {**os.environ, "OUTGOING_SMS": "off"}
  changed = subprocess.run(
    [sys.executable, str(SCRIPT), "update", f"--id={user_id}", "--texts=yes"], capture_output=True, text=True, env=quiet
  )
  assert json.loads(changed.stdout)["user"]["sms_opt_in"] is True


def test_the_list_sorts_by_name_or_email():
  for email, first in (("c-sort@" + DOMAIN, "Anna"), ("a-sort@" + DOMAIN, "Carl"), ("b-sort@" + DOMAIN, ""), ("d-sort@" + DOMAIN, "Bea")):
    create_user(email, PASSWORD, email_verified=True, open_ai_queries=False, first_name=first, last_name="Sorttest" if first else "")
  def names(sort, direction="asc"):
    return [user["email"] for user in list_users("sort@", 1, sort, direction)["users"]]
  # By name: no name last, either way.
  assert names("name") == [f"c-sort@{DOMAIN}", f"d-sort@{DOMAIN}", f"a-sort@{DOMAIN}", f"b-sort@{DOMAIN}"]
  assert names("name", "desc") == [f"a-sort@{DOMAIN}", f"d-sort@{DOMAIN}", f"c-sort@{DOMAIN}", f"b-sort@{DOMAIN}"]
  assert names("email") == [f"a-sort@{DOMAIN}", f"b-sort@{DOMAIN}", f"c-sort@{DOMAIN}", f"d-sort@{DOMAIN}"]
  assert names("email", "desc") == [f"d-sort@{DOMAIN}", f"c-sort@{DOMAIN}", f"b-sort@{DOMAIN}", f"a-sort@{DOMAIN}"]
  assert names("newest")[0] == f"d-sort@{DOMAIN}"  # the default still newest first
  assert names("nonsense")[0] == f"d-sort@{DOMAIN}"


def test_a_username_can_be_given_when_an_account_is_added():
  user = create_user(f"named@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, username=" NamedOne ")
  assert user["username"] == "NamedOne"
  assert log_in("namedone", PASSWORD)[0]["id"] == user["id"]
  # Taken in any case, or not allowed: refused and nothing added.
  with pytest.raises(UserProblem, match="taken"):
    create_user(f"other@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, username="NAMEDONE")
  with pytest.raises(UserProblem, match="3 to 30"):
    create_user(f"other@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False, username="12345")
  assert list_users(f"other@{DOMAIN}")["users"] == []
  assert create_user(f"plain@{DOMAIN}", PASSWORD, email_verified=True, open_ai_queries=False)["username"] == ""


def test_two_people_can_share_an_address_and_the_second_logs_in_with_a_username():
  shared = f"family@{DOMAIN}"
  tom = create_user(shared, PASSWORD, True, False, first_name="Tom", last_name="Tredwell")
  with pytest.raises(UserProblem, match="same name"):
    create_user(shared, PASSWORD, False, False, first_name="tom", last_name="TREDWELL")
  with pytest.raises(UserProblem, match="give their name"):
    create_user(shared, PASSWORD, False, False)
  other_password = "another long password"
  vicki = create_user(shared, other_password, False, False, first_name="vicki", last_name="Tredwell")
  assert vicki["shares_login"] and vicki["username"] == "VickiTredwell" and vicki["email"] == shared

  assert log_in(shared, PASSWORD)[0]["id"] == tom["id"]
  with pytest.raises(AccountProblem):
    log_in(shared, other_password)
  assert log_in("vickitredwell", other_password)[0]["id"] == vicki["id"]
  # The emailed link to choose a password: the shared address is Tom's, the username hers, sent to the same address.
  start_password_reset(shared)
  kind, address, _ = start_password_reset("VickiTredwell")
  assert (kind, address) == ("email", shared)
  with connect() as connection:
    waiting = connection.execute("SELECT user_id FROM account_tokens WHERE purpose = 'reset' AND user_id = ANY(%s) ORDER BY user_id", ([tom["id"], vicki["id"]],)).fetchall()
  assert waiting == [(tom["id"],), (vicki["id"],)]

  # Nobody can sign up with it, and she must keep a username while she shares.
  with pytest.raises(AccountProblem):
    create_account(shared, PASSWORD, PASSWORD)
  with pytest.raises(UserProblem, match="needs a username"):
    update_user(vicki["id"], username="")
  own = update_user(vicki["id"], email=f"vicki@{DOMAIN}")
  assert not own["shares_login"] and log_in(f"vicki@{DOMAIN}", other_password)[0]["id"] == vicki["id"]


def test_the_username_made_of_a_name_has_capitals_and_is_nobody_elses():
  create_user(f"one@{DOMAIN}", PASSWORD, False, False, username="AnnUsernametest")
  with connect() as connection:
    assert username_for(connection, "ann", "usernametest") == "AnnUsernametest2"
    assert username_for(connection, "José", "O'Neil-Smithtest") == "JoseONeilSmithtest"
    assert username_for(connection, "MARY ANN", "McDonaldtest") == "MaryAnnMcDonaldtest"
    assert username_for(connection, "李", "") .startswith("Member")
    assert len(username_for(connection, "A" * 20, "B" * 20)) == 30


def test_a_shared_phone_login_becomes_their_own_when_they_change_it():
  numbers = [f"+1206555{ending}" for ending in ("0171", "0172")]
  people = []
  try:
    tom = create_user("", PASSWORD, False, False, first_name="Tom", last_name="Tredwell", phone=numbers[0])
    people.append(tom["id"])
    vicki = create_user("", PASSWORD, False, False, first_name="Vicki", last_name="Tredwell", phone=numbers[0])
    people.append(vicki["id"])
    assert vicki["shares_login"]
    update_phone(vicki["id"], numbers[0], True, False)
    assert get_user(vicki["id"])["shares_login"]
    update_phone(vicki["id"], numbers[1], True, False)
    assert not get_user(vicki["id"])["shares_login"]
    assert log_in(numbers[1], PASSWORD)[0]["id"] == vicki["id"]
    with pytest.raises(AccountProblem):
      update_phone(vicki["id"], numbers[0], True, False)
  finally:
    for user_id in people:
      delete_user(user_id)


def test_an_account_can_have_only_a_username():
  with pytest.raises(UserProblem, match="or a username"):
    create_user("", PASSWORD, False, False, first_name="Tom", last_name="Tredwell")
  shared = f"family@{DOMAIN}"
  create_user(shared, PASSWORD, True, False, first_name="Vicki", last_name="Tredwell")
  tom = create_user("", PASSWORD, False, False, first_name="Tom", last_name="Tredwell", username="TomSiteUsersTest")
  try:
    assert tom["email"] == "" and tom["login_phone"] is None
    assert log_in("tomsiteuserstest", PASSWORD)[0]["id"] == tom["id"]
    assert start_password_reset("TomSiteUsersTest") is None
    with pytest.raises(UserProblem, match="or a username"):
      update_user(tom["id"], username="")
    # A cell phone nobody logs in with, added on My account, becomes a login too (to be confirmed).
    member, _ = update_phone(tom["id"], "206-555-0177", False, False)
    assert member["logs_in_with_phone"] and not member["phone_verified"]
    assert update_user(tom["id"], phone="")["login_phone"] is None
    # Given an address someone else logs in with, it shares it and still logs in with its username.
    tom = update_user(tom["id"], email=shared)
    assert tom["email"] == shared and tom["shares_login"]
    assert log_in("TomSiteUsersTest", PASSWORD)[0]["id"] == tom["id"]
  finally:
    delete_user(tom["id"])
