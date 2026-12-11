"""List, change, hide and delete the questions others have asked on the FAQ page (faq_asked.py). Used by the
Drupal "FAQ asked questions" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the administrator, and the exit status is not 0.

    manage_faq_asked.py list               every kept question, shown or hidden, newest asked first
    manage_faq_asked.py get --id=3
    manage_faq_asked.py update --id=3      reads {"question": ..., "answer": ..., "is_shown": true} on the standard input
    manage_faq_asked.py delete --id=3

The question and answer are sent on the standard input rather than as arguments, because they can be long.
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from faq_asked import AskedQuestionProblem, admin_delete, admin_get, admin_list, admin_update  # noqa: E402


def parse_arguments():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list")
  for name in ("get", "update", "delete"):
    commands.add_parser(name).add_argument("--id", type=int, required=True)
  return parser.parse_args()


def read_change() -> tuple[str, str, bool]:
  try:
    values = json.loads(sys.stdin.read())
  except json.JSONDecodeError as error:
    raise AskedQuestionProblem("The change could not be read.") from error
  if (
    not isinstance(values, dict)
    or not isinstance(values.get("question"), str)
    or not isinstance(values.get("answer"), str)
    or not isinstance(values.get("is_shown"), bool)
  ):
    raise AskedQuestionProblem("The change could not be read.")
  return values["question"], values["answer"], values["is_shown"]


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, "questions": admin_list()}
  if arguments.command == "get":
    return {"ok": True, "question": admin_get(arguments.id)}
  if arguments.command == "delete":
    return {"ok": True, "question": admin_delete(arguments.id)}
  question, answer, is_shown = read_change()
  return {"ok": True, "question": admin_update(arguments.id, question, answer, is_shown)}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except AskedQuestionProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
