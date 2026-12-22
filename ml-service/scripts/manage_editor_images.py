"""Saves a picture put in one of the admin editors (editor_images.py). Used by the Image button of the Drupal admin.

Prints one JSON object. On success it has "ok": true and "image" ({name, url, width, height}; url is the public
address). On failure it has "ok": false and an "error" written for the administrator, and the exit status is not 0.

    manage_editor_images.py upload FILE
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import editor_images  # noqa: E402
from editor_images import ImageProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("upload").add_argument("file")
  return parser.parse_args(arguments)


def main():
  arguments = parse_arguments()
  try:
    path = Path(arguments.file)
    if not path.is_file():
      raise ImageProblem("The uploaded file was not found.")
    result = {"ok": True, "image": editor_images.upload(path)}
  except ImageProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
