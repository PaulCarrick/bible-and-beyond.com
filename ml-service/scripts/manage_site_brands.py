"""List, add, change and delete the site addresses with their own branding (site_brands.py), and their icons.
Used by the Drupal "Site addresses" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the administrator, and the exit status is not 0. The details go on the standard input as JSON.

    manage_site_brands.py list
    manage_site_brands.py get --marker=M                 with each icon's preview
    manage_site_brands.py create        input {marker, addresses, title, tagline, welcome: {html|text}, copyright, created_by}
    manage_site_brands.py update --marker=M              input {addresses, title, tagline, welcome, copyright}
    manage_site_brands.py delete --marker=M              its icons go too
    manage_site_brands.py upload-icon --marker=M --kind=header|tab --file=PATH --name=ORIGINAL-NAME
    manage_site_brands.py remove-icon --marker=M --kind=header|tab
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import site_brands  # noqa: E402
import site_icons  # noqa: E402
from site_brands import BrandProblem  # noqa: E402
from site_icons import IconProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("list")
  commands.add_parser("create")
  for name in ("get", "update", "delete"):
    commands.add_parser(name).add_argument("--marker", required=True)
  upload = commands.add_parser("upload-icon")
  upload.add_argument("--marker", required=True)
  upload.add_argument("--kind", required=True)
  upload.add_argument("--file", required=True)
  upload.add_argument("--name", required=True)
  remove = commands.add_parser("remove-icon")
  remove.add_argument("--marker", required=True)
  remove.add_argument("--kind", required=True)
  return parser.parse_args(arguments)


def read_details() -> dict:
  try:
    details = json.loads(sys.stdin.read())
  except json.JSONDecodeError as error:
    raise BrandProblem("The site address could not be read.") from error
  if not isinstance(details, dict):
    raise BrandProblem("The site address could not be read.")
  return details


def run(arguments) -> dict:
  if arguments.command == "list":
    return {"ok": True, "brands": site_brands.list_brands()}
  if arguments.command == "get":
    return {"ok": True, "brand": site_brands.get_brand(arguments.marker, with_icons=True)}
  if arguments.command == "delete":
    return {"ok": True, "brand": site_brands.delete_brand(arguments.marker)}
  if arguments.command in ("upload-icon", "remove-icon"):
    marker = site_brands.get_brand(arguments.marker)["marker"]
    if arguments.command == "upload-icon":
      path = Path(arguments.file)
      if not path.is_file():
        raise IconProblem("The uploaded file was not found.")
      site_icons.save(arguments.kind, path, arguments.name, brand=marker)
    else:
      site_icons.remove(arguments.kind, brand=marker)
    return {"ok": True, "brand": site_brands.get_brand(marker, with_icons=True)}
  details = read_details()
  if arguments.command == "create":
    return {"ok": True, "brand": site_brands.create_brand(details, str(details.get("created_by") or ""))}
  return {"ok": True, "brand": site_brands.update_brand(arguments.marker, details)}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except (BrandProblem, IconProblem) as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
