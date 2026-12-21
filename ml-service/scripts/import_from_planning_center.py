"""Look up one person in Planning Center People by full name, for the Drupal Site users page's "Import from
Planning Center" (added 2026-12-05 at the owner's request). Prints one JSON object, like the other tools.

    import_from_planning_center.py lookup      (the full name as JSON {"name": ...} on the standard input)
    import_from_planning_center.py show        (the same; Find in Planning Center, which only shows)
    import_from_planning_center.py connect     ({"user_id": ..., "person_id": ...} on the standard input; Find's
                                               Connect: the existing site account linked to that person)

show answers {"ok": true, "exact": true if anyone has the full name, "people": [{the fields below, name, can_import,
existing_user_id}]}: everyone with that full name, else everyone with its last name; for one word, everyone whose first or last name
it is ("one_name": true, "total": how many before the list was cut).

On success: {"ok": true, "person": {first_name, last_name, email, phone, matches}, "existing_user_id": id or null}.
existing_user_id is the site account that already has that email address or phone, if any. When no one has the
full name but some people have its last name: {"ok": true, "person": null, "message": why, "suggestions": [{the
same fields, name, can_import, existing_user_id}]}, so the page can ask which, if any, is the right person. On failure:
{"ok": false, "error": ...} with words for the administrator (no one by that name, several who differ, nothing
to import, Planning Center not set up or not answering). The name, address and phone are never written to a log
or given as arguments (they are personal information).

show also gives each person's "existing_connected_to": the Planning Center person id the matching site account is
already connected to ("" when not connected, or no account). connect (2026-12-05, the owner's request: get the ID
with Find, so an account made before Planning Center can be connected) reads the person from Planning Center again,
checks the site account is the one with that person's email address or phone, and connects it in the church's
organization (planning_center_login.connect_account): {"ok": true, "user_id", "person_id"}, or {"ok": false, "error"}."""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pii  # noqa: E402
import planning_center  # noqa: E402
import planning_center_login  # noqa: E402
from search import connect  # noqa: E402
from site_users import full_name  # noqa: E402


def existing_user_id(email: str, phone: str, person: dict | None = None) -> int | None:
  """The site account with this email address, or this phone (as its login, contact or texting number). People may
  share one (2026-12-21), so with person the account connected to them comes first, then one with their name."""
  checks, values = [], []
  if email:
    checks.append("email_lookup = %s")
    values.append(pii.email_lookup(email))
  if phone:
    fingerprint = pii.phone_lookup(phone)
    checks.append("login_phone_lookup = %s OR phone_lookup = %s OR sms_number_lookup = %s")
    values += [fingerprint, fingerprint, fingerprint]
  if not checks:
    return None
  with connect() as connection:
    rows = connection.execute(
      f"""SELECT id, planning_center_person_id, first_name, last_name FROM users
      WHERE {' OR '.join(f'({each})' for each in checks)} ORDER BY id""", values,
    ).fetchall()
  if person:
    name = full_name(person.get("first_name"), person.get("last_name"))
    rows.sort(key=lambda row: (row[1] != str(person.get("id") or ""), full_name(row[2], row[3]) != name, row[0]))
  return rows[0][0] if rows else None


def account_to_report(person: dict) -> int | None:
  """The account that stops an import: theirs, or one that may be. Not one connected to someone else in Planning
  Center, who only shares the address or phone."""
  account = existing_user_id(person["email"], person["phone"], person)
  return account if connected_to(account) in ("", str(person["id"])) else None


# "id": the person in Planning Center (Import saves it, so the account can Log in with Planning Center).
FIELDS = ("id", "first_name", "last_name", "email", "phone", "matches")


def look_up(full_name: str) -> dict:
  try:
    person = planning_center.find_by_full_name(full_name)
  except planning_center.NoOneByThatName as problem:
    if not problem.suggestions:
      raise
    return {
      "ok": True, "person": None, "message": str(problem),
      "suggestions": [
        {
          **{key: each[key] for key in FIELDS}, "name": each["name"], "can_import": each["can_import"],
          "existing_user_id": account_to_report(each),
        }
        for each in problem.suggestions
      ],
    }
  return {
    "ok": True,
    "person": {key: person[key] for key in FIELDS},
    "existing_user_id": account_to_report(person),
  }


def connected_to(user_id: int | None) -> str:
  """The Planning Center person id a site account is connected to ("" when none)."""
  if not user_id:
    return ""
  with connect() as connection:
    row = connection.execute("SELECT planning_center_person_id FROM users WHERE id = %s", (user_id,)).fetchone()
  return (row[0] or "") if row else ""


def show(full_name: str) -> dict:
  found = planning_center.find_matches(full_name)
  people = []
  for each in found["people"]:
    account = existing_user_id(each["email"], each["phone"], each)
    people.append({
      **{key: each[key] for key in FIELDS}, "name": each["name"], "can_import": each["can_import"],
      "existing_user_id": account, "existing_connected_to": connected_to(account),
    })
  return {
    "ok": True, "exact": found["exact"], "one_name": found.get("one_name", False),
    "total": found.get("total", len(found["people"])), "people": people,
  }


class ConnectRefused(Exception):
  """Connect could not be done; the text is for the administrator."""


def connect_person(user_id: int, person_id: str) -> dict:
  """Find's Connect: the existing site account connected to this Planning Center person, only when the account is
  the one with that person's email address or phone (so a wrong click cannot link someone else's account)."""
  person_id = str(person_id or "").strip()
  if not person_id.isdigit() or not user_id:
    raise ConnectRefused("That is not a Planning Center person and a site account.")
  person = planning_center.person(person_id)
  if existing_user_id(person["email"], person["phone"], person) != user_id:
    raise ConnectRefused("This site account does not have that person's email address or phone in Planning Center, so it was not connected.")
  church = planning_center_login._church_id()
  if not church:
    raise ConnectRefused("Planning Center did not say which church the token belongs to; check the Planning Center settings.")
  try:
    planning_center_login.connect_account(user_id, person_id, church)
  except planning_center_login.PlanningCenterLoginProblem as problem:
    if str(problem) == "taken":
      raise ConnectRefused("Another site account is already connected to this person in Planning Center.") from problem
    raise ConnectRefused("That site account could not be connected (it may be closed).") from problem
  return {"ok": True, "user_id": user_id, "person_id": person_id}


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("command", choices=["lookup", "show", "connect"])
  arguments = parser.parse_args()
  try:
    details = json.loads(sys.stdin.read() or "{}")
    if arguments.command == "connect":
      result = connect_person(int(details.get("user_id") or 0), str(details.get("person_id") or ""))
    else:
      result = (show if arguments.command == "show" else look_up)(str(details.get("name") or ""))
  except ConnectRefused as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except planning_center.PlanningCenterProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never a stack trace on the page; it goes to the log (without the person's details).
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
