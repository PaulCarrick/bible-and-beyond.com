"""Voice calls from the Drupal admin (voice.py): the Call action on Site users, Scheduled tasks and a group's members.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an "error"
written for the administrator, and the exit status is not 0. The words go on standard input as JSON, never as
arguments, so they never show in the server's process list. Drupal checks who may call whom before running it.

    manage_calls.py target (--user=ID | --group=ID --member=ID | --voicemail=ID)   {name, number, reason}: who would be called
    manage_calls.py call (--user=ID | --group=ID --member=ID)     input {words, caller, sent_by}: places the call
    manage_calls.py status --call=ID                              how a call went
    manage_calls.py token                                         {token, caller_number}: a login for a live call
                                                                  from the administrator's browser (WebRTC)
    manage_calls.py caller --number=+15551234567                 {name}: the site account with that phone, for an
                                                                  incoming call ringing in an admin page
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voice  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  for name in ("target", "call"):
    command = commands.add_parser(name)
    command.add_argument("--user", type=int)
    command.add_argument("--group", type=int)
    command.add_argument("--member", type=int)
    command.add_argument("--voicemail", type=int)
  commands.add_parser("status").add_argument("--call", type=int, required=True)
  commands.add_parser("token")
  commands.add_parser("caller").add_argument("--number", required=True)
  return parser.parse_args(arguments)


def who(arguments) -> dict:
  if arguments.voicemail is not None:
    return {"voicemail_id": arguments.voicemail}
  if arguments.member is not None and arguments.group is not None:
    return {"group_id": arguments.group, "member_id": arguments.member}
  if arguments.user is not None:
    return {"user_id": arguments.user}
  raise voice.CallNotPlaced("Give --user, or --group and --member.")


def run(arguments) -> dict:
  if arguments.command == "caller":
    return {"ok": True, "name": voice.caller_name(arguments.number)}
  if arguments.command == "token":
    return {"ok": True, **voice.webrtc_token()}
  if arguments.command == "status":
    return {"ok": True, "call": voice.call_result(arguments.call)}
  if arguments.command == "target":
    target = voice.call_target(**who(arguments))
    shown = {key: target[key] for key in ("name", "number", "reason", "can_read", "can_talk")}
    # The number in the form the browser dials (+15551234567), for a live call.
    shown["dial"] = target["_number"] or ""
    return {"ok": True, "target": shown}
  details = json.loads(sys.stdin.read() or "{}")
  placed = voice.call_person(
    str(details.get("words", "")), str(details.get("caller", "")), str(details.get("sent_by", "")), **who(arguments),
  )
  return {"ok": True, "call": placed}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except voice.CallNotPlaced as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
