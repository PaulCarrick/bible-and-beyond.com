"""List, add, change, move and delete the connections on the Connect page (connecting.py). Used by the Drupal
"Connecting" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the administrator, and the exit status is not 0. The details go on the standard input as JSON.

    manage_connecting.py list
    manage_connecting.py get --id=ID
    manage_connecting.py create                          input {name, description: {html} | {text}, address, is_shown, created_by}
    manage_connecting.py update --id=ID                  input {name, description, address, is_shown}
    manage_connecting.py move --id=ID --direction=up|down
    manage_connecting.py reorder                         input {ids: [every id, in the new order]}
    manage_connecting.py delete --id=ID
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import connecting  # noqa: E402
from connecting import ConnectingProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list")
  commands.add_parser("create")
  commands.add_parser("reorder")
  for name in ("get", "update", "delete", "move"):
    command = commands.add_parser(name)
    command.add_argument("--id", type=int, required=True)
    if name == "move":
      command.add_argument("--direction", choices=("up", "down"), required=True)
  return parser.parse_args(arguments)


def read_details() -> dict:
  try:
    details = json.loads(sys.stdin.read())
  except json.JSONDecodeError as error:
    raise ConnectingProblem("The connection could not be read.") from error
  if not isinstance(details, dict):
    raise ConnectingProblem("The connection could not be read.")
  return details


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, "items": connecting.list_items()}
  if arguments.command == "get":
    return {"ok": True, "item": connecting.get_item(arguments.id)}
  if arguments.command == "delete":
    return {"ok": True, "item": connecting.delete_item(arguments.id)}
  if arguments.command == "move":
    return {"ok": True, "item": connecting.move_item(arguments.id, arguments.direction)}
  details = read_details()
  if arguments.command == "reorder":
    return {"ok": True, "items": connecting.reorder_items(details.get("ids"))}
  if arguments.command == "create":
    return {"ok": True, "item": connecting.create_item(details, str(details.get("created_by") or ""))}
  return {"ok": True, "item": connecting.update_item(arguments.id, details)}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except ConnectingProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
