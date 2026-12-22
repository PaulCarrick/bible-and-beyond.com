"""Managing the accounts of the main site's visitors from the Drupal admin ("Site users" page).

These are the accounts in the Bible database (accounts.py), not Drupal's own users. Drupal runs
scripts/manage_users.py, which calls these functions. Passwords are checked by the same rules as sign-up
and kept only as a scrypt hash; they are never returned or logged.
"""

import logging
import re
import secrets
import unicodedata

import psycopg

import pii
import planning_center_details

import card_pictures
import card_songs
import card_videos
import head_shots
import saved_cards
import scheduled_cards

from accounts import AccountProblem, check_new_password, check_profile, check_username, hash_password, normalize_email
from search import connect
from sms import texting_number, welcome_text

logger = logging.getLogger(__name__)

PER_PAGE = 50
QUERY_LIMIT = 200

_COLUMNS = """
  users.id, users.email, users.created_at, users.last_login_at, users.email_verified_at IS NOT NULL,
  users.open_ai_queries, COALESCE(users.first_name, ''), COALESCE(users.last_name, ''), users.phone,
  (SELECT count(*) FROM notes WHERE notes.user_id = users.id),
  (SELECT count(*) FROM devotional_subscriptions WHERE devotional_subscriptions.user_id = users.id),
  users.use_conversations, users.see_private_prayers, users.sms_opt_in, users.sms_stopped_at IS NOT NULL,
  users.use_maps, (SELECT count(*) FROM map_marks WHERE map_marks.user_id = users.id), users.disabled_at,
  users.phone_verified_at IS NOT NULL, users.login_phone, users.share_lists,
  (SELECT count(*) FROM saved_lists WHERE saved_lists.user_id = users.id AND saved_lists.shared_at IS NOT NULL),
  users.get_conversation_posts, users.drupal_uid, users.two_step, COALESCE(users.username, ''), users.login,
  users.planning_center_person_id IS NOT NULL, users.birthday, users.anniversary, users.postal_address,
  users.planning_center_sync_created_at, users.share_faq_questions, users.planning_center_membership,
  users.shares_login, users.planning_center_created_at
"""


class UserProblem(Exception):
  """The change cannot be made; the text says why and is fit to show the administrator."""


def _describe(row) -> dict:
  return {
    "id": row[0],
    # "" for an account set up with a phone number only (it logs in with login_phone; 2026-11-17).
    # Addresses and numbers are kept encrypted (pii.py).
    "email": pii.decrypt(row[1]) or "",
    "created_at": row[2].isoformat(),
    "last_login_at": row[3].isoformat() if row[3] else None,
    "email_verified": row[4],
    "open_ai_queries": row[5],
    "first_name": row[6],
    "last_name": row[7],
    "phone": pii.decrypt(row[8]) or "",
    "note_count": row[9],
    "subscription_count": row[10],
    "use_conversations": row[11],
    # The site's own administrators: their prayer list email also holds private requests (prayer_list.py).
    "see_private_prayers": row[12],
    # Text messages (sms.py): chosen by the member on My account, or set here with their agreement ("Texts on",
    # texts= on create_user and update_user; 2026-11-22).
    "sms_opt_in": row[13],
    "sms_stopped": row[14],
    # Notes, pins and routes on the maps (map_marks.py).
    "use_maps": row[15],
    "map_mark_count": row[16],
    # Closed by its owner on My account (accounts.close_account): no login, no emails or texts. Reopened here.
    "closed": row[17] is not None,
    "closed_at": row[17].isoformat() if row[17] else None,
    # Phone login (accounts.py): the number it logs in with (+15551234567) and whether it is confirmed.
    "phone_verified": row[18],
    "login_phone": pii.decrypt(row[19]),
    # May share its lists on Public lists (saved_lists.py), and how many it shares now.
    "share_lists": row[20],
    "shared_list_count": row[21],
    # Emailed every new Conversations post and reply (conversations.send_new_post_emails; 2026-11-22).
    "get_conversation_posts": row[22],
    # The Drupal administrator account this site account belongs to (saved_cards.account_for_admin; 2026-11-26),
    # None when it is matched by email address only.
    "drupal_uid": row[23],
    # Two-step login (two_step.py): the member turns it on; an administrator can turn it off (a lost phone).
    "two_step": row[24],
    # The username the member may log in with (accounts.set_username), "" when none.
    "username": row[25],
    # Login (2026-12-03): False when an administrator stopped this account logging in; never shown to the member.
    "login": row[26],
    # Connected to a person in Planning Center (Log in with Planning Center; planning_center_login.py).
    "planning_center": row[27],
    # From Planning Center (planning_center_details.py; the Edit page shows them, Planning Center changes them).
    **planning_center_details.describe(row[28], row[29], row[30]),
    "address_line": planning_center_details.one_line(planning_center_details.describe(row[28], row[29], row[30])["address"]),
    # Made by the Planning Center sync (planning_center_sync.py), and when.
    "made_by_sync_at": row[31].isoformat() if row[31] else None,
    # Share my FAQ questions (2026-12-11): the questions this account asks go on "Questions others have asked".
    "share_faq_questions": row[32],
    # Membership in Planning Center ("Member", "Regular Attender" ...; planning_center_details.py, 2026-12-16):
    # administrators only, never on My account. "" for none.
    "membership": planning_center_details.membership(row[33]),
    # Shares its email address or login phone with another account, which is the one that logs in with it
    # (2026-12-21): this one logs in with its username.
    "shares_login": row[34],
    # When the connected person was added to Planning Center (planning_center_details.keep_created_at; 2026-12-22):
    # administrators only. None until a sync has read it.
    "planning_center_created_at": row[35].isoformat() if row[35] else None,
  }


def _checked_email(email: str) -> str:
  try:
    return normalize_email(email)
  except AccountProblem as problem:
    raise UserProblem(str(problem)) from problem


def _checked_password(password: str) -> None:
  try:
    check_new_password(password, password)
  except AccountProblem as problem:
    raise UserProblem(str(problem)) from problem


def _checked_profile(first_name: str, last_name: str, phone: str) -> tuple[str, str, str]:
  try:
    return check_profile(first_name, last_name, phone)
  except AccountProblem as problem:
    raise UserProblem(str(problem)) from problem


def _matches(user: dict, query: str) -> bool:
  """An account matches a search when its address, its name ("first last") or its username contains it, or its phone
  number contains the digits searched for (3 or more). Done here, not in the database, since the addresses and
  numbers are encrypted there (pii.py; the owner's choice, 2026-12-01)."""
  if not query:
    return True
  name = " ".join(part for part in (user["first_name"], user["last_name"], user["username"]) if part).lower()
  if query in user["email"].lower() or query in name:
    return True
  digits = "".join(character for character in query if character.isdigit())
  return len(digits) >= 3 and digits in "".join(character for character in user["phone"] if character.isdigit())


def _sorted(users: list[dict], sort: str, direction: str) -> list[dict]:
  """By name or by address, either way (accounts with no name, or no address, last either way), else newest first;
  ties by the newest account (the larger id)."""
  descending = direction == "desc"
  users = sorted(users, key=lambda user: -user["id"])
  if sort == "newest":
    return sorted(users, key=lambda user: user["created_at"], reverse=True)
  name = lambda user: " ".join(part for part in (user["first_name"], user["last_name"]) if part).strip().lower()  # noqa: E731
  if sort == "name":
    users = sorted(users, key=lambda user: (user["email"] or user["phone"]).lower())
    users = sorted(users, key=name, reverse=descending)
    return sorted(users, key=lambda user: name(user) == "")
  users = sorted(users, key=name)
  users = sorted(users, key=lambda user: user["email"].lower(), reverse=descending)
  return sorted(users, key=lambda user: user["email"] == "")


def list_users(query: str = "", page: int = 1, sort: str = "newest", direction: str = "asc") -> dict:
  """The accounts, PER_PAGE at a time, sorted by name or email (direction asc or desc), or newest first; query keeps
  those whose address, name or username contains it (or whose phone has its digits). Every account is read and
  decrypted, then searched and sorted here (pii.py)."""
  if sort not in ("name", "email", "newest"):
    sort = "newest"
  query = query.strip().lower()[:QUERY_LIMIT]
  page = max(page, 1)
  with connect() as connection:
    rows = connection.execute(f"SELECT {_COLUMNS} FROM users").fetchall()
  found = _sorted([user for user in map(_describe, rows) if _matches(user, query)], sort, direction)
  start = (page - 1) * PER_PAGE
  return {"users": found[start:start + PER_PAGE], "total": len(found), "page": page, "per_page": PER_PAGE}


def get_user(user_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {_COLUMNS} FROM users WHERE users.id = %s", (user_id,)).fetchone()
  if row is None:
    raise UserProblem("There is no such account. It may have been deleted.")
  return _describe(row)


def login_holders(connection, email: str | None, login_phone: str | None, except_id: int = 0) -> list[dict]:
  """The accounts with this email address, or logging in with this phone: {id, name, shares_login}, name being the
  first and last name in lower case. At most one of them logs in with it; the others only share it."""
  rows = connection.execute(
    """SELECT id, COALESCE(first_name, ''), COALESCE(last_name, ''), shares_login FROM users
    WHERE (email_lookup = %s OR login_phone_lookup = %s) AND id <> %s ORDER BY shares_login, id""",
    (pii.email_lookup(email), pii.phone_lookup(login_phone), except_id),
  ).fetchall()
  return [{"id": row[0], "name": full_name(row[1], row[2]), "shares_login": row[3]} for row in rows]


def full_name(first_name: str | None, last_name: str | None) -> str:
  """A name to compare with another: any case and spacing."""
  return " ".join(f"{first_name or ''} {last_name or ''}".split()).casefold()


def username_for(connection, first_name: str | None, last_name: str | None) -> str:
  """A username nobody has, made of the name with initial capitals: "TomTredwell", then "TomTredwell2" (2026-12-21,
  the owner's request, for someone who shares everything they could log in with)."""
  plain = unicodedata.normalize("NFKD", f"{first_name or ''} {last_name or ''}").encode("ascii", "ignore").decode()
  words = re.findall(r"[A-Za-z0-9]+", plain.replace("'", ""))
  base = "".join(word.capitalize() if word.isupper() else word[0].upper() + word[1:] for word in words)
  if len(base) < 3 or not re.search(r"[A-Za-z]", base):
    base = f"Member{base}"
  number = 1
  while True:
    ending = "" if number == 1 else str(number)
    username = base[:30 - len(ending)] + ending
    if not connection.execute("SELECT 1 FROM users WHERE lower(username) = %s", (username.lower(),)).fetchone():
      return username
    number += 1


def create_user(
  email: str,
  password: str,
  email_verified: bool,
  open_ai_queries: bool,
  first_name: str = "",
  last_name: str = "",
  phone: str = "",
  use_conversations: bool = False,
  see_private_prayers: bool = False,
  use_maps: bool = False,
  phone_verified: bool = False,
  share_lists: bool = False,
  get_conversation_posts: bool = False,
  texts: bool = False,
  login: bool = True,
  username: str = "",
  share_faq_questions: bool = True,
) -> dict:
  """Adds an account with an email address, or with a cell phone number only (no email: it logs in with the number;
  phone_verified says whether it is confirmed, as email_verified does for an address). texts: the person agreed to
  texts (as Send via SMS on My account): the phone must be a US or Canadian cell number; a welcome text is sent.
  Someone else may already have the address or phone (2026-12-21, the owner's request: a husband and wife with one
  address). An account with the same name is refused as the same person; with another name this one is made with
  shares_login: it logs in with its username, one made of the name when none is given (username_for).
  With a username, neither an address nor a cell phone is needed: the account logs in with the username only, and an
  administrator sets its password (Forgot password has nowhere to send a link)."""
  email = _checked_email(email) if (email or "").strip() else None
  first_name, last_name, phone = _checked_profile(first_name, last_name, phone)
  try:
    username = check_username(username)
  except AccountProblem as problem:
    raise UserProblem(str(problem)) from problem
  login_phone = None if email else _login_number(phone, username)
  text_number = _texting_number(phone) if texts else None
  _checked_password(password)
  password_hash = hash_password(password)
  what = "email address" if email else "phone number"
  try:
    with connect() as connection:
      holders = login_holders(connection, email, login_phone)
      name = full_name(first_name, last_name)
      if holders and not name:
        raise UserProblem(f"An account with that {what} already exists. To add another person who shares it, give their name.")
      if any(each["name"] == name for each in holders):
        raise UserProblem(f"An account with that {what} already exists, with the same name.")
      # Not when the others only share it too: then this account logs in with it.
      shares = any(not each["shares_login"] for each in holders)
      if shares and not username:
        username = username_for(connection, first_name, last_name)
      user_id = connection.execute(
        """
        INSERT INTO users
          (email, email_lookup, password_hash, email_verified_at, open_ai_queries, first_name, last_name, phone,
           phone_lookup, use_conversations, see_private_prayers, use_maps, login_phone, login_phone_lookup,
           phone_is_cell, phone_verified_at, send_via_email, shares_login, username)
        VALUES (%(email)s, %(email_lookup)s, %(password)s, CASE WHEN %(verified)s THEN now() END, %(ai)s,
                NULLIF(%(first)s, ''), NULLIF(%(last)s, ''), %(phone)s, %(phone_lookup)s, %(conversations)s,
                %(private)s, %(maps)s, %(login_phone)s, %(login_phone_lookup)s, %(cell)s,
                CASE WHEN %(phone_verified)s THEN now() END, %(by_email)s, %(shares)s,
                NULLIF(%(username)s, ''))
        RETURNING id
        """,
        {
          **pii.user_values(email=email, phone=phone, login_phone=login_phone),
          "password": password_hash, "verified": bool(email and email_verified), "ai": open_ai_queries,
          "first": first_name, "last": last_name, "conversations": use_conversations, "private": see_private_prayers,
          "maps": use_maps, "cell": login_phone is not None, "phone_verified": bool(login_phone and phone_verified),
          "by_email": email is not None, "shares": shares, "username": username or "",
        },
      ).fetchone()[0]
      if share_lists:
        connection.execute("UPDATE users SET share_lists = true WHERE id = %s", (user_id,))
      if not login:
        connection.execute("UPDATE users SET login = false WHERE id = %s", (user_id,))
      if not share_faq_questions:
        connection.execute("UPDATE users SET share_faq_questions = false WHERE id = %s", (user_id,))
      # Added with a confirmed address: a group's contact with it becomes this account (2026-12-03).
      import groups

      groups.claim_contacts(connection, user_id)
      if get_conversation_posts:
        _turn_on_conversation_posts(connection, user_id)
      if text_number:
        connection.execute(
          """UPDATE users SET phone_is_cell = true, sms_number = %s, sms_number_lookup = %s, sms_opt_in = true,
            sms_consent_at = now(), sms_stopped_at = NULL, send_via_sms = true WHERE id = %s""",
          (pii.encrypt(text_number), pii.phone_lookup(text_number), user_id),
        )
  except psycopg.errors.UniqueViolation as error:
    if error.diag.constraint_name == "users_username_unique":
      raise UserProblem("That username is taken. Please choose another.") from error
    raise UserProblem(f"An account with that {what} already exists.") from error
  if text_number:
    _welcome(text_number)
  return get_user(user_id)


def _texting_number(phone: str) -> str:
  number = texting_number(phone)
  if number is None:
    raise UserProblem("Texts can only be sent to a US or Canadian cell number with its area code, such as (555) 123-4567.")
  return number


def _welcome(number: str) -> None:
  """The welcome text that confirms texts are on and says how to stop. A failure never stops the change."""
  try:
    welcome_text(number)
  except Exception as problem:
    logger.error("The welcome text was not sent: %s", type(problem).__name__)


def _login_number(phone: str, username: str | None = None) -> str | None:
  """The number an account with no email address logs in with; None for one that has a username to log in with."""
  number = texting_number(phone)
  if number is None and not username:
    raise UserProblem(
      "Please give an email address, a US or Canadian cell phone number, or a username (the account then logs in with it)."
    )
  return number


def update_user(
  user_id: int,
  email: str | None = None,
  password: str | None = None,
  email_verified: bool | None = None,
  open_ai_queries: bool | None = None,
  first_name: str | None = None,
  last_name: str | None = None,
  phone: str | None = None,
  use_conversations: bool | None = None,
  see_private_prayers: bool | None = None,
  use_maps: bool | None = None,
  share_lists: bool | None = None,
  get_conversation_posts: bool | None = None,
  closed: bool | None = None,
  phone_verified: bool | None = None,
  texts: bool | None = None,
  drupal_uid: int | None = None,
  two_step: bool | None = None,
  username: str | None = None,
  login: bool | None = None,
  planning_center: bool | None = None,
  share_faq_questions: bool | None = None,
) -> dict:
  """Changes what is given and leaves the rest. login: False stops the account logging in (it is logged out
  everywhere and any emailed link is cancelled; emails and texts still go), True lets it log in again. two_step: two-step login on or off (off forgets the browsers it
  remembered; on needs a way to send the link). drupal_uid: the Drupal administrator account this site account
  belongs to (0 unlinks it; another site account linked to that Drupal account is unlinked). A new password logs the account out everywhere. An empty
  name or phone ("") clears it. closed: False reopens an account its owner closed (it can log in again and get
  emails); True closes it, as the owner's Close my account does but with no email. An empty email ("") leaves the
  account with only its phone: it then logs in with that number (a US or Canadian cell number; not needed when it has
  a username), and is never emailed. phone_verified: whether that number is confirmed (a new login number is not, unless ticked).
  texts: True turns texts on (the person agreed; the phone must be a US or Canadian cell number; a welcome text goes
  when they were off or the number is new), False turns them off; the same as now changes nothing, so a member who
  replied STOP keeps their choice for START. A new number turns texts off unless texts is True.
  An account that shares its address or phone with another (shares_login) logs in with its username, which it must
  keep, until neither is another account's login: given one of its own here, or the other account changed or deleted.
  An account with only a username must keep it too; given an address or phone someone of another name logs in with, it
  becomes one that shares it."""
  current = get_user(user_id)
  changes = []
  values: list = []
  new_email = current["email"] or None
  if email is not None:
    new_email = _checked_email(email) if email.strip() else None
    if new_email != (current["email"] or None):
      changes.append("email = %s, email_lookup = %s")
      values.extend([pii.encrypt(new_email), pii.email_lookup(new_email)])
      if new_email is None:
        changes.append("email_verified_at = NULL, send_via_email = false")
      elif not current["email"]:
        changes.append("send_via_email = true")
  checked = _checked_profile(first_name or "", last_name or "", phone or "")
  new_phone = checked[2] if phone is not None else current["phone"]
  # The number it logs in with: needed when it has no email address; kept (moved to the new number) when it had one.
  login_phone = current["login_phone"]
  try:
    new_username = current["username"] if username is None else check_username(username) or ""
  except AccountProblem as problem:
    raise UserProblem(str(problem)) from problem
  if new_email is None:
    login_phone = _login_number(new_phone, new_username)
  elif login_phone is not None and phone is not None:
    login_phone = texting_number(new_phone)
  still_shares = current["shares_login"]
  if still_shares:
    with connect() as connection:
      if new_email and login_phone and login_holders(connection, None, login_phone, user_id):
        login_phone = None  # It has an address now, so it no longer needs the phone someone else logs in with.
      if not any(not each["shares_login"] for each in login_holders(connection, new_email, login_phone, user_id)):
        still_shares = False
        changes.append("shares_login = false")
  elif not current["email"] and not current["login_phone"] and new_username and (new_email or login_phone):
    # It had only its username until now.
    with connect() as connection:
      holders = login_holders(connection, new_email, login_phone, user_id)
    name = full_name(
      current["first_name"] if first_name is None else first_name, current["last_name"] if last_name is None else last_name
    )
    if any(not each["shares_login"] for each in holders):
      if not name or any(each["name"] == name for each in holders):
        raise UserProblem("Another account already uses that email address or phone number.")
      still_shares = True
      changes.append("shares_login = true")
  if login_phone != current["login_phone"]:
    changes.append("login_phone = %s, login_phone_lookup = %s")
    values.extend([pii.encrypt(login_phone), pii.phone_lookup(login_phone)])
    if phone_verified is None:
      changes.append("phone_verified_at = NULL")
  if phone_verified is not None and login_phone is not None and phone_verified != current["phone_verified"]:
    changes.append("phone_verified_at = CASE WHEN %s THEN now() END")
    values.append(phone_verified)
  new_number = False
  for column, given, value in zip(("first_name", "last_name", "phone"), (first_name, last_name, phone), checked):
    if given is not None and value != current[column]:
      if column == "phone":
        changes.append("phone = %s, phone_lookup = %s")
        values.extend([pii.encrypt(value or None), pii.phone_lookup(value)])
      else:
        changes.append(f"{column} = NULLIF(%s, '')")
        values.append(value)
      if column == "phone":
        # The same number written another way (555-123-4567 becoming +1 (555) 123-4567) is not a new number.
        number = texting_number(value)
        new_number = number is None or number != texting_number(current["phone"])
  welcome_number = None
  if texts:
    text_number = _texting_number(new_phone)
    if new_number or not current["sms_opt_in"]:
      changes.append(
        "phone_is_cell = true, sms_number = %s, sms_number_lookup = %s, sms_opt_in = true, sms_consent_at = now(), sms_stopped_at = NULL, send_via_sms = true"
      )
      values.extend([pii.encrypt(text_number), pii.phone_lookup(text_number)])
      welcome_number = text_number
  elif new_number or (texts is False and current["sms_opt_in"]):
    # A new number has not been agreed to for texts (the member turns them on again on My account, or here).
    changes.append("sms_opt_in = false, send_via_sms = false, send_via_email = %s")
    values.append(new_email is not None)
    if new_number:
      changes.append("phone_is_cell = %s, sms_number = NULL, sms_number_lookup = NULL")
      values.append(login_phone is not None)
  if password:
    _checked_password(password)
    changes.append("password_hash = %s")
    values.append(hash_password(password))
  if email_verified is not None and new_email is not None and email_verified != current["email_verified"]:
    changes.append("email_verified_at = CASE WHEN %s THEN now() END")
    values.append(email_verified)
  if open_ai_queries is not None:
    changes.append("open_ai_queries = %s")
    values.append(open_ai_queries)
  if share_faq_questions is not None:
    changes.append("share_faq_questions = %s")
    values.append(share_faq_questions)
  if use_conversations is not None:
    changes.append("use_conversations = %s")
    values.append(use_conversations)
  if see_private_prayers is not None:
    changes.append("see_private_prayers = %s")
    values.append(see_private_prayers)
  if use_maps is not None:
    changes.append("use_maps = %s")
    values.append(use_maps)
  if share_lists is not None:
    changes.append("share_lists = %s")
    values.append(share_lists)
  if get_conversation_posts is not None:
    changes.append("get_conversation_posts = %s")
    values.append(get_conversation_posts)
    if get_conversation_posts:
      # The stop link of its emails (made once, kept when the box is unticked and ticked again).
      changes.append("conversation_posts_token = COALESCE(conversation_posts_token, %s)")
      values.append(secrets.token_urlsafe(24))
  if drupal_uid is not None:
    changes.append("drupal_uid = %s")
    values.append(drupal_uid or None)
  if closed is not None and closed != current["closed"]:
    changes.append("disabled_at = CASE WHEN %s THEN now() END")
    values.append(closed)
  if login is not None and login != current["login"]:
    changes.append("login = %s")
    values.append(login)
  if username is not None:
    if still_shares and not new_username:
      raise UserProblem("This account shares its email address or phone with another, so it needs a username to log in with.")
    if new_username != current["username"]:
      changes.append("username = %s")
      values.append(new_username or None)
  if two_step is not None and two_step != current["two_step"]:
    changes.append("two_step = %s")
    values.append(two_step)
  if planning_center is False and current["planning_center"]:
    # Disconnected from Planning Center (Log in with Planning Center stops working; the member can connect again).
    changes.append("planning_center_person_id = NULL, planning_center_org_id = NULL, planning_center_created_at = NULL")
  if changes:
    try:
      with connect() as connection:
        if drupal_uid:
          # One site account for each Drupal account.
          connection.execute("UPDATE users SET drupal_uid = NULL WHERE drupal_uid = %s AND id <> %s", (drupal_uid, user_id))
        connection.execute(f"UPDATE users SET {', '.join(changes)} WHERE id = %s", (*values, user_id))
        if closed or login is False:
          connection.execute("DELETE FROM user_sessions WHERE user_id = %s", (user_id,))
          connection.execute("DELETE FROM account_tokens WHERE user_id = %s", (user_id,))
        if password:
          # Whoever was logged in with the old password, and any reset link, no longer works.
          connection.execute("DELETE FROM user_sessions WHERE user_id = %s", (user_id,))
          connection.execute("DELETE FROM account_tokens WHERE user_id = %s AND purpose = 'reset'", (user_id,))
          connection.execute("DELETE FROM trusted_devices WHERE user_id = %s", (user_id,))
        if email_verified or new_email != (current["email"] or None):
          # The address is (now) confirmed: a group's contact with it becomes this account (2026-12-03).
          import groups

          groups.claim_contacts(connection, user_id)
        if two_step is False:
          connection.execute("DELETE FROM trusted_devices WHERE user_id = %s", (user_id,))
          connection.execute("DELETE FROM two_step_logins WHERE user_id = %s", (user_id,))
        if two_step and not current["two_step"]:
          import two_step as two_step_login

          if not two_step_login.ways_for(connection, user_id):
            raise UserProblem(
              "Two-step login needs a confirmed email address, or a cell phone number that can be texted."
            )
    except psycopg.errors.UniqueViolation as error:
      raise UserProblem("Another account already uses that email address, phone number or username.") from error
  if welcome_number:
    _welcome(welcome_number)
  return get_user(user_id)


def _turn_on_conversation_posts(connection, user_id: int) -> None:
  """Ticks Get Conversation Posts, with the stop link its emails carry."""
  connection.execute(
    "UPDATE users SET get_conversation_posts = true, conversation_posts_token = COALESCE(conversation_posts_token, %s) WHERE id = %s",
    (secrets.token_urlsafe(24), user_id),
  )


def delete_user(user_id: int) -> dict:
  """Deletes the account with its notes, conversation posts, email subscriptions, sessions and links (ON DELETE
  CASCADE)."""
  user = get_user(user_id)
  with connect() as connection:
    # Their saved cards' pictures (saved_cards.py); the rows go with the account.
    saved_cards.remove_all(connection, user_id)
    # And those of the cards they scheduled (scheduled_cards.py).
    scheduled_cards.remove_all(connection, user_id)
    connection.execute("DELETE FROM users WHERE id = %s", (user_id,))
  # Their head shot (head_shots.py) goes too.
  head_shots.path_for(user_id).unlink(missing_ok=True)
  # And their own pictures for verse cards (card_pictures.py).
  card_pictures.remove_all(user_id)
  # Their own songs, and their card videos (card_songs.py, card_videos.py).
  card_songs.remove_all(user_id)
  card_videos.remove_all(user_id)
  # And the pictures kept for the admin's lists (people_pictures.py).
  import people_pictures

  people_pictures.remove(user_id)
  return user
