"""Planning Center People forms the site offers (planning_center_forms.py). Used by the "Planning Center forms" part of
the Drupal Forms page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an "error"
written for the administrator, and the exit status is not 0. Details go on the standard input as JSON.

    manage_planning_center_forms.py list               the church's forms in use, with what the site offers
    manage_planning_center_forms.py get --id=FORM      one form with its fields and anything that stops it being offered
    manage_planning_center_forms.py save --id=FORM --by=NAME   input {is_offered, group_ids}
    manage_planning_center_forms.py sends [--form=FORM] [--page=N]   forms members sent to Planning Center, newest first
    manage_planning_center_forms.py send --id=N [--no-answers]  one of them, with its answers read back (only read)
    manage_planning_center_forms.py delete-send --id=N  deletes the site's record only, never Planning Center's
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import planning_center_forms  # noqa: E402
from planning_center_forms import FormsProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list")
  commands.add_parser("get").add_argument("--id", required=True)
  save = commands.add_parser("save")
  save.add_argument("--id", required=True)
  save.add_argument("--by", default="")
  sends = commands.add_parser("sends")
  sends.add_argument("--form", default="")
  sends.add_argument("--page", type=int, default=1)
  send = commands.add_parser("send")
  send.add_argument("--id", type=int, required=True)
  send.add_argument("--no-answers", action="store_true")
  commands.add_parser("delete-send").add_argument("--id", type=int, required=True)
  return parser.parse_args(arguments)


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, **planning_center_forms.list_forms()}
  if arguments.command == "get":
    return {"ok": True, "form": planning_center_forms.get_form(arguments.id)}
  if arguments.command == "sends":
    return {"ok": True, **planning_center_forms.admin_sends(arguments.form or None, arguments.page)}
  if arguments.command == "send":
    return {"ok": True, "send": planning_center_forms.admin_send(arguments.id, not arguments.no_answers)}
  if arguments.command == "delete-send":
    return {"ok": True, "send": planning_center_forms.delete_send(arguments.id)}
  try:
    details = json.loads(sys.stdin.read() or "{}")
  except json.JSONDecodeError as error:
    raise FormsProblem("The details could not be read.") from error
  return {"ok": True, "form": planning_center_forms.save_form(arguments.id, details, arguments.by)}


def main():
  arguments = parse_arguments()
  try:
    print(json.dumps(run(arguments)))
  except FormsProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(1)


if __name__ == "__main__":
  main()
