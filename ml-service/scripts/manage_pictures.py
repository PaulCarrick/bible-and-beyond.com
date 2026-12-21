"""Site users' pictures in the admin's lists (people_pictures.py).

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an "error"
written for the administrator, and the exit status is not 0.

    manage_pictures.py small --ids=1,2,3      a small picture (data: address) of each account and whether a larger one may be shown
    manage_pictures.py photo --id=ID          the path and type of the account's larger picture (Drupal serves the file)
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import people_pictures  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("small").add_argument("--ids", default="")
  commands.add_parser("photo").add_argument("--id", type=int, required=True)
  return parser.parse_args(arguments)


def run(arguments) -> dict:
  if arguments.command == "small":
    return {"ok": True, "pictures": people_pictures.small(arguments.ids.split(","))}
  return {"ok": True, "photo": people_pictures.photo(arguments.id)}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except people_pictures.PictureProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
