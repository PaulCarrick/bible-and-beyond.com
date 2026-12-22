"""Encrypts the email addresses and phone numbers still stored as plain text, and fills their fingerprints (pii.py,
migration 083). Safe to run any number of times: a value already encrypted is left as it is (its fingerprint is
filled if missing).

Everything happens in one transaction. Before committing, every value is read back, decrypted and compared with
the original; any difference, or a value left unencrypted, rolls the whole thing back and nothing changes.

    encrypt_pii.py            convert, check, commit
    encrypt_pii.py --check    convert and check, then roll back (a rehearsal; nothing changes)
    encrypt_pii.py --verify   only check that every value is encrypted and decrypts (changes nothing)

Prints one line per table and a summary; the exit status is 0 only when everything checked out. Never prints an
address or a number.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pii  # noqa: E402
from cryptography.exceptions import InvalidTag  # noqa: E402
from search import connect  # noqa: E402

# table, key column, [(column, fingerprint column or None, kind of fingerprint)]
SCALAR_COLUMNS = [
  ("users", "id", [
    ("email", "email_lookup", "email"),
    ("phone", "phone_lookup", "phone"),
    ("sms_number", "sms_number_lookup", "phone"),
    ("login_phone", "login_phone_lookup", "phone"),
    # From Planning Center (migration 107; planning_center_sync.py): written encrypted, checked here.
    ("birthday", None, None),
    ("anniversary", None, None),
    ("postal_address", None, None),
    ("planning_center_membership", None, None),
  ]),
  ("group_members", "id", [("email", "email_lookup", "email"), ("phone", None, None)]),
  ("member_groups", "id", [("owner_email", "owner_email_lookup", "email")]),
  ("admin_tasks", "id", [("owner_email", None, None)]),
  ("group_message_copies", "message_id", [("from_address", None, None), ("to_address", None, None), ("reply_to", None, None)]),
  ("scheduled_cards", "id", [("email", None, None)]),
  ("email_copies", "id", [("email", None, None)]),
]
LIST_COLUMNS = [("group_message_copies", "message_id", "bcc")]


class CheckFailed(Exception):
  pass


def _fingerprint(kind, value):
  return pii.email_lookup(value) if kind == "email" else pii.phone_lookup(value)


def convert(connection) -> dict:
  """Encrypts what is plain, fills missing fingerprints; returns {table: rows changed} and the originals to check."""
  changed, originals = {}, {}
  for table, key, columns in SCALAR_COLUMNS:
    names = [column for column, _, _ in columns] + [lookup for _, lookup, _ in columns if lookup]
    rows = connection.execute(f"SELECT {key}, {', '.join(names)} FROM {table}").fetchall()
    count = 0
    for row in rows:
      values = dict(zip(names, row[1:]))
      updates = {}
      for column, lookup, kind in columns:
        value = values[column]
        if value is None:
          continue
        plain = pii.decrypt(value) if pii.is_encrypted(value) else value
        originals[(table, row[0], column)] = plain
        if not pii.is_encrypted(value):
          updates[column] = pii.encrypt(plain)
        if lookup and (values[lookup] is None or not pii.is_encrypted(value)):
          # An empty value has no fingerprint (None), so a row whose stored fingerprint is already right is left
          # alone: such rows (groups made by the Planning Center sync, which have no leader's address) were rewritten
          # and counted as "encrypted" at every deploy.
          fingerprint = _fingerprint(kind, plain)
          if fingerprint != values[lookup]:
            updates[lookup] = fingerprint
      if updates:
        assignments = ", ".join(f"{column} = %s" for column in updates)
        connection.execute(f"UPDATE {table} SET {assignments} WHERE {key} = %s", (*updates.values(), row[0]))
        count += 1
    changed[table] = count
  for table, key, column in LIST_COLUMNS:
    count = 0
    for row_key, values in connection.execute(f"SELECT {key}, {column} FROM {table}").fetchall():
      if not values:
        continue
      plain = [pii.decrypt(value) if pii.is_encrypted(value) else value for value in values]
      originals[(table, row_key, column)] = plain
      if any(not pii.is_encrypted(value) for value in values):
        connection.execute(f"UPDATE {table} SET {column} = %s WHERE {key} = %s", (pii.encrypt_list(plain), row_key))
        count += 1
    changed[f"{table}.{column}"] = count
  return {"changed": changed, "originals": originals}


def verify(connection, originals: dict | None = None) -> int:
  """Every value is encrypted, decrypts, has its fingerprint, and (when given) equals its original. Returns how many
  values were checked; raises CheckFailed otherwise."""
  checked = 0
  for table, key, columns in SCALAR_COLUMNS:
    names = [column for column, _, _ in columns] + [lookup for _, lookup, _ in columns if lookup]
    for row in connection.execute(f"SELECT {key}, {', '.join(names)} FROM {table}").fetchall():
      values = dict(zip(names, row[1:]))
      for column, lookup, kind in columns:
        value = values[column]
        if value is None:
          if lookup and values[lookup] is not None:
            raise CheckFailed(f"{table} {row[0]}: {lookup} is set but {column} is empty.")
          continue
        if not pii.is_encrypted(value):
          raise CheckFailed(f"{table} {row[0]}: {column} is not encrypted.")
        plain = pii.decrypt(value)
        if originals is not None and originals.get((table, row[0], column)) != plain:
          raise CheckFailed(f"{table} {row[0]}: {column} does not decrypt to what it was.")
        if lookup and values[lookup] != _fingerprint(kind, plain):
          raise CheckFailed(f"{table} {row[0]}: {lookup} does not match {column}.")
        checked += 1
  for table, key, column in LIST_COLUMNS:
    for row_key, values in connection.execute(f"SELECT {key}, {column} FROM {table}").fetchall():
      for value in values or []:
        if not pii.is_encrypted(value):
          raise CheckFailed(f"{table} {row_key}: a {column} entry is not encrypted.")
      plain = pii.decrypt_list(values)
      if originals is not None and values and originals.get((table, row_key, column)) != plain:
        raise CheckFailed(f"{table} {row_key}: {column} does not decrypt to what it was.")
      checked += len(values or [])
  # The fingerprints must be unique where the values had to be.
  duplicates = connection.execute(
    "SELECT count(*) FROM (SELECT email_lookup FROM users WHERE email_lookup IS NOT NULL AND NOT shares_login GROUP BY email_lookup HAVING count(*) > 1) d"
  ).fetchone()[0]
  if duplicates:
    raise CheckFailed(f"{duplicates} email addresses are shared by more than one account.")
  return checked


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--check", action="store_true", help="convert and check, then roll back")
  parser.add_argument("--verify", action="store_true", help="only check the stored values")
  arguments = parser.parse_args()
  try:
    pii._keys()
  except pii.KeysMissing as problem:
    print(f"encrypt_pii: {problem}", file=sys.stderr)
    return 1
  try:
    with connect() as connection:
      if arguments.verify:
        print(f"encrypt_pii: {verify(connection)} values encrypted and readable.")
        return 0
      connection.execute("LOCK TABLE users, group_members, member_groups, admin_tasks, group_message_copies, scheduled_cards IN SHARE ROW EXCLUSIVE MODE")
      result = convert(connection)
      checked = verify(connection, result["originals"])
      for table, count in result["changed"].items():
        print(f"encrypt_pii: {table}: {count} rows encrypted")
      if arguments.check:
        connection.rollback()
        print(f"encrypt_pii: rehearsal: {checked} values checked, all rolled back.")
        return 0
    print(f"encrypt_pii: {checked} values encrypted and checked; committed.")
    return 0
  except CheckFailed as problem:
    print(f"encrypt_pii: STOPPED, nothing changed: {problem}", file=sys.stderr)
    return 1
  except InvalidTag:
    print(
      "encrypt_pii: STOPPED, nothing changed: an encrypted value cannot be read with these keys (was it encrypted "
      "with another site's keys, as in a backup from another site?).",
      file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
  sys.exit(main())
