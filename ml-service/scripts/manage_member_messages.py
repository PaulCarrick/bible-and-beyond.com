"""Messages to one member, for Drupal's Site users page (Message user; member_messages.py), and to every open account
(All users on the Groups page). JSON answers.
  manage_member_messages.py send --user=ID --by=NAME [--level=notification|warning|important]   (the message as {"html": ...} or {"text": ...} on stdin,
      with effective_on and expires_on, YYYY-MM-DD or empty, and timezone when it has dates)
      saved_video, the number of one of the sender's card videos, needs admin, {"uid", "email"} of the Drupal user.
  manage_member_messages.py send-all --by=NAME [--level=...]   (the same on stdin)
  manage_member_messages.py count-all   (how many accounts send-all goes to)
  manage_member_messages.py list --user=ID
The notices sent, each to one account (--user), one group (--group) or all users (neither):
  manage_member_messages.py notices [--user=ID|--group=ID] [--timezone=NAME]
  manage_member_messages.py get-notice --id=ID [--user=ID|--group=ID] [--timezone=NAME]
  manage_member_messages.py update-notice --id=ID [--user=ID|--group=ID]   (html or text, level, effective_on, expires_on, timezone on stdin)
  manage_member_messages.py delete-notice --id=ID [--user=ID|--group=ID]"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import member_messages  # noqa: E402


def read_details() -> dict:
  try:
    return json.loads(sys.stdin.read() or "{}")
  except ValueError:
    raise member_messages.MessageProblem("The message could not be read.")


def run_notices(arguments) -> dict:
  """The commands on the notices sent."""
  audience = ("user", arguments.user) if arguments.user is not None else ("group", arguments.group) if arguments.group is not None else ("all", None)
  if arguments.command == "notices":
    return {"ok": True, "notices": member_messages.list_notices(*audience, arguments.timezone)}
  if arguments.command == "get-notice":
    return {"ok": True, "notice": member_messages.get_notice(arguments.id, *audience, arguments.timezone)}
  if arguments.command == "update-notice":
    return {"ok": True, "notice": member_messages.update_notice(arguments.id, *audience, read_details())}
  return {"ok": True, "notice": member_messages.delete_notice(arguments.id, *audience)}


def main() -> int:
  parser = argparse.ArgumentParser()
  commands = parser.add_subparsers(dest="command", required=True)
  send = commands.add_parser("send")
  send.add_argument("--user", type=int, required=True)
  send.add_argument("--by", default="")
  send.add_argument("--level", default="notification")
  send_all = commands.add_parser("send-all")
  send_all.add_argument("--by", default="")
  send_all.add_argument("--level", default="notification")
  commands.add_parser("count-all")
  listing = commands.add_parser("list")
  listing.add_argument("--user", type=int, required=True)
  for name in ("notices", "get-notice", "update-notice", "delete-notice"):
    command = commands.add_parser(name)
    whose = command.add_mutually_exclusive_group()
    whose.add_argument("--user", type=int)
    whose.add_argument("--group", type=int)
    command.add_argument("--timezone", default="UTC")
    if name != "notices":
      command.add_argument("--id", type=int, required=True)
  arguments = parser.parse_args()
  try:
    if arguments.command in ("send", "send-all"):
      details = read_details()
      when = member_messages.dates(details)
      video_id = member_messages.chosen_video(details)
      if arguments.command == "send-all":
        result = {"ok": True, "sent": member_messages.send_to_all(details, arguments.by, arguments.level, when, video_id)}
      else:
        result = {"ok": True, "message": member_messages.send(arguments.user, details, arguments.by, arguments.level, when, video_id)}
    elif arguments.command == "count-all":
      result = {"ok": True, "count": member_messages.count_all_users()}
    elif "notice" in arguments.command:
      result = run_notices(arguments)
    else:
      result = {"ok": True, "messages": member_messages.all_messages(arguments.user)}
  except member_messages.MessageProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    return 1
  print(json.dumps(result))
  return 0


if __name__ == "__main__":
  sys.exit(main())
