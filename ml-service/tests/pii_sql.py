"""Helpers for tests that touch the users table directly. Email addresses and phone numbers are stored encrypted
(pii.py), so SQL cannot match them with LIKE or =: these find, delete and add accounts through the same encryption
the site uses."""

import re

import pii


def _like(pattern: str):
  """A SQL LIKE pattern ('%@notes-test.example') as a regular expression, in any case."""
  parts = [".*" if part == "%" else "." if part == "_" else re.escape(part) for part in re.split(r"([%_])", pattern)]
  return re.compile("^" + "".join(parts) + "$", re.IGNORECASE)


def user_ids(connection, email_like: str | None = None, phone_like: str | None = None) -> list[int]:
  """The accounts whose decrypted address (or login or texting number) matches the LIKE pattern."""
  found = []
  email_pattern = _like(email_like) if email_like else None
  phone_pattern = _like(phone_like) if phone_like else None
  for user_id, email, login_phone, sms_number in connection.execute("SELECT id, email, login_phone, sms_number FROM users").fetchall():
    try:
      # A plain-text value (left by a test before it was changed) is matched as it is, so it is cleaned up too.
      email, login_phone, sms_number = (value if not pii.is_encrypted(value) else pii.decrypt(value) for value in (email, login_phone, sms_number))
    except Exception:  # a row made with other keys: not a test's
      continue
    if email_pattern and email and email_pattern.match(email):
      found.append(user_id)
    elif phone_pattern and any(number and phone_pattern.match(number) for number in (login_phone, sms_number)):
      found.append(user_id)
  return found


def delete_users(connection, email_like: str | None = None, phone_like: str | None = None) -> None:
  ids = user_ids(connection, email_like, phone_like)
  if ids:
    connection.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))


def user_id(connection, email: str) -> int | None:
  row = connection.execute("SELECT id FROM users WHERE email_lookup = %s", (pii.email_lookup(email),)).fetchone()
  return row[0] if row else None


def insert_user(connection, **columns) -> int:
  """Adds an account with these columns; email, phone, sms_number and login_phone are encrypted (with their
  fingerprints). SQL expressions such as now() can be given as pii_sql.Raw("now()")."""
  values = {}
  for name, value in columns.items():
    if name in pii.USER_COLUMNS:
      values.update(pii.user_values(**{name: value}))
    else:
      values[name] = value
  names = list(values)
  placeholders = [value.sql if isinstance(value, Raw) else "%s" for value in values.values()]
  parameters = [value for value in values.values() if not isinstance(value, Raw)]
  return connection.execute(
    f"INSERT INTO users ({', '.join(names)}) VALUES ({', '.join(placeholders)}) RETURNING id", parameters
  ).fetchone()[0]


class Raw:
  def __init__(self, sql: str):
    self.sql = sql
