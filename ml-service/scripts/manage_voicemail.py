"""Voicemail (voicemail.py): the Drupal "Voicemail" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an "error"
written for the administrator, and the exit status is not 0.

    manage_voicemail.py list                        the messages, newest first, and how many are new
    manage_voicemail.py get --id=ID                 one message (with the path of its file, which Drupal serves)
    manage_voicemail.py heard --id=ID --by=NAME     marks it heard
    manage_voicemail.py delete --id=ID              deletes it and its file
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voicemail  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list")
  for name in ("get", "delete"):
    commands.add_parser(name).add_argument("--id", type=int, required=True)
  heard = commands.add_parser("heard")
  heard.add_argument("--id", type=int, required=True)
  heard.add_argument("--by", default="")
  return parser.parse_args(arguments)


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, **voicemail.list_messages()}
  if arguments.command == "get":
    return {"ok": True, "message": voicemail.get_message(arguments.id)}
  if arguments.command == "heard":
    return {"ok": True, "message": voicemail.mark_heard(arguments.id, arguments.by)}
  return {"ok": True, "message": voicemail.delete(arguments.id)}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except voicemail.VoicemailProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
