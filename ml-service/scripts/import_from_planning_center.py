"""Look up one person in Planning Center People by full name, for the Drupal Site users page's "Import from
Planning Center" (added 2026-12-05 at the owner's request). Prints one JSON object, like the other tools.

    import_from_planning_center.py lookup      (the full name as JSON {"name": ...} on the standard input)
    import_from_planning_center.py show        (the same; Find in Planning Center, which only shows)

show answers {"ok": true, "exact": true if anyone has the full name, "people": [{the fields below, name, can_import,
existing_user_id}]}: everyone with that full name, else everyone with its last name; for one word, everyone whose first or last name
it is ("one_name": true, "total": how many before the list was cut).

On success: {"ok": true, "person": {first_name, last_name, email, phone, matches}, "existing_user_id": id or null}.
existing_user_id is the site account that already has that email address or phone, if any. When no one has the
full name but some people have its last name: {"ok": true, "person": null, "message": why, "suggestions": [{the
same fields, name, can_import, existing_user_id}]}, so the page can ask which, if any, is the right person. On failure:
{"ok": false, "error": ...} with words for the administrator (no one by that name, several who differ, nothing
to import, Planning Center not set up or not answering). The name, address and phone are never written to a log
or given as arguments (they are personal information)."""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pii  # noqa: E402
import planning_center  # noqa: E402
from search import connect  # noqa: E402


def existing_user_id(email: str, phone: str) -> int | None:
  """The site account with this email address, or this phone (as its login, contact or texting number)."""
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
    row = connection.execute(
      f"SELECT id FROM users WHERE {' OR '.join(f'({each})' for each in checks)} ORDER BY id LIMIT 1", values,
    ).fetchone()
  return row[0] if row else None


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
          "existing_user_id": existing_user_id(each["email"], each["phone"]),
        }
        for each in problem.suggestions
      ],
    }
  return {
    "ok": True,
    "person": {key: person[key] for key in FIELDS},
    "existing_user_id": existing_user_id(person["email"], person["phone"]),
  }


def show(full_name: str) -> dict:
  found = planning_center.find_matches(full_name)
  return {
    "ok": True, "exact": found["exact"], "one_name": found.get("one_name", False),
    "total": found.get("total", len(found["people"])),
    "people": [
      {
        **{key: each[key] for key in FIELDS}, "name": each["name"], "can_import": each["can_import"],
        "existing_user_id": existing_user_id(each["email"], each["phone"]),
      }
      for each in found["people"]
    ],
  }


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("command", choices=["lookup", "show"])
  arguments = parser.parse_args()
  try:
    details = json.loads(sys.stdin.read() or "{}")
    result = (show if arguments.command == "show" else look_up)(str(details.get("name") or ""))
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
