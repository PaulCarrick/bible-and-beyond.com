"""The members' appointments for the Drupal Appointments page (added 2026-12-05 at the owner's request: an
administrator records the answer of someone who replied to the email instead of pressing its buttons). Prints one
JSON object, like the other tools.

    manage_appointments.py list [--past]
    manage_appointments.py get --id=7
    manage_appointments.py change --id=7 --by="Name" [--tell=yes|no]
        ({"answers": {invitation id: status}, "add": [{"user_id", "required"}], "remove": [invitation ids]} on stdin)

change records answers (waiting, confirmed or declined), invites more members and takes people off (also asked for
on 2026-12-05). The people added always get their invitation; with --tell=yes (the default) the organizer hears of
each answer recorded and of anyone taken off, and those taken off are told, each the way they chose (email, text or
both), saying an administrator made the change."""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import appointments  # noqa: E402


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, "appointments": appointments.admin_list(arguments.past)}
  if arguments.command == "get":
    return {"ok": True, "appointment": appointments.admin_get(arguments.id)}
  details = json.loads(sys.stdin.read() or "{}")
  result = appointments.admin_change(arguments.id, details, arguments.by)
  try:
    told = appointments.admin_tell(arguments.id, result, arguments.by, arguments.tell)
  except Exception:  # the changes stand; someone was just not told
    traceback.print_exc(file=sys.stderr)
    told = {}
  return {
    "ok": True, "answered": len(result["answered"]), "added": result["added"], "removed": len(result["removed"]),
    "told": told, "appointment": appointments.admin_get(arguments.id),
  }


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list").add_argument("--past", action="store_true")
  commands.add_parser("get").add_argument("--id", type=int, required=True)
  change = commands.add_parser("change")
  change.add_argument("--id", type=int, required=True)
  change.add_argument("--by", default="")
  change.add_argument("--tell", choices=("yes", "no"), default="yes")
  arguments = parser.parse_args()
  if arguments.command == "change":
    arguments.tell = arguments.tell == "yes"
  try:
    result = run(arguments)
  except appointments.AppointmentProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
