"""Messages to one member, for Drupal's Site users page (Message user; member_messages.py). JSON answers.
  manage_member_messages.py send --user=ID --by=NAME [--level=notification|warning|important]   (the message as {"html": ...} or {"text": ...} on stdin)
  manage_member_messages.py list --user=ID"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import member_messages  # noqa: E402


def main() -> int:
  parser = argparse.ArgumentParser()
  commands = parser.add_subparsers(dest="command", required=True)
  send = commands.add_parser("send")
  send.add_argument("--user", type=int, required=True)
  send.add_argument("--by", default="")
  send.add_argument("--level", default="notification")
  listing = commands.add_parser("list")
  listing.add_argument("--user", type=int, required=True)
  arguments = parser.parse_args()
  try:
    if arguments.command == "send":
      try:
        details = json.loads(sys.stdin.read() or "{}")
      except ValueError:
        raise member_messages.MessageProblem("The message could not be read.")
      result = {"ok": True, "message": member_messages.send(arguments.user, details, arguments.by, arguments.level)}
    else:
      result = {"ok": True, "messages": member_messages.all_messages(arguments.user)}
  except member_messages.MessageProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    return 1
  print(json.dumps(result))
  return 0


if __name__ == "__main__":
  sys.exit(main())
