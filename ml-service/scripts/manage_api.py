"""The external API's tokens, form templates and submissions (api_tokens.py, api_forms.py). Used by the Drupal
"API tokens" and "API forms" pages.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the administrator, and the exit status is not 0. Details go on the standard input as JSON.

    manage_api.py tokens [--uid=UID]                 one Drupal user's tokens, or everyone's
    manage_api.py create-token --uid=UID             input {name, expires_in_days, drupal_name}; answers the token once
    manage_api.py revoke-token --id=ID [--uid=UID]   only that user's token when --uid is given
    manage_api.py forms
    manage_api.py form --id=FORM
    manage_api.py upload FILE --name=NAME --id=FORM  input {title, description, is_accepting, is_public, download_days, group_ids, notify_user_ids, planning_center_form_id, created_by}
    manage_api.py update-form --id=FORM              input {title, description, is_accepting, is_public, download_days, group_ids, notify_user_ids, planning_center_form_id}
    manage_api.py groups                             the site's groups to offer as "Who may download it"
    manage_api.py notify-choices                     the site's accounts to offer as the people emailed about forms
    manage_api.py planning-center-forms              the Planning Center forms a form's answers can go on to
    manage_api.py delete-form --id=FORM
    manage_api.py template-file --id=FORM            the path of the template's PDF
    manage_api.py submissions [--form=FORM] [--page=N]
    manage_api.py submission --id=ID
    manage_api.py delete-submission --id=ID
    manage_api.py filled --id=ID --output=PATH       writes the filled-in PDF to PATH
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import api_forms  # noqa: E402
import api_tokens  # noqa: E402
from api_forms import FormProblem  # noqa: E402
from api_tokens import TokenProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("tokens").add_argument("--uid", type=int)
  commands.add_parser("create-token").add_argument("--uid", type=int, required=True)
  revoke = commands.add_parser("revoke-token")
  revoke.add_argument("--id", type=int, required=True)
  revoke.add_argument("--uid", type=int)
  commands.add_parser("forms")
  commands.add_parser("groups")
  commands.add_parser("notify-choices")
  commands.add_parser("planning-center-forms")
  for name in ("form", "update-form", "delete-form", "template-file"):
    commands.add_parser(name).add_argument("--id", required=True)
  upload = commands.add_parser("upload")
  upload.add_argument("file")
  upload.add_argument("--name", default="")
  upload.add_argument("--id", required=True)
  filled_upload = commands.add_parser("upload-filled")
  filled_upload.add_argument("file")
  filled_upload.add_argument("--id", required=True)
  filled_upload.add_argument("--by", default="")
  submissions = commands.add_parser("submissions")
  submissions.add_argument("--form")
  submissions.add_argument("--page", type=int, default=1)
  for name in ("submission", "delete-submission"):
    commands.add_parser(name).add_argument("--id", type=int, required=True)
  filled = commands.add_parser("filled")
  filled.add_argument("--id", type=int, required=True)
  filled.add_argument("--output", required=True)
  return parser.parse_args(arguments)


def read_details() -> dict:
  try:
    details = json.loads(sys.stdin.read() or "{}")
  except json.JSONDecodeError as error:
    raise FormProblem("The details could not be read.") from error
  if not isinstance(details, dict):
    raise FormProblem("The details could not be read.")
  return details


def run(arguments) -> dict:
  command = arguments.command
  if command == "tokens":
    return {"ok": True, "tokens": api_tokens.list_tokens(arguments.uid)}
  if command == "create-token":
    details = read_details()
    try:
      days = int(details.get("expires_in_days") or 0)
    except (TypeError, ValueError) as error:
      raise TokenProblem("Choose when the token stops working.") from error
    return {"ok": True, "token": api_tokens.create_token(arguments.uid, str(details.get("drupal_name") or ""), details.get("name"), days)}
  if command == "revoke-token":
    return {"ok": True, "token": api_tokens.revoke_token(arguments.id, arguments.uid)}
  if command == "forms":
    return {"ok": True, "forms": api_forms.list_templates()}
  if command == "form":
    return {"ok": True, "form": api_forms.get_template(arguments.id)}
  if command == "groups":
    return {"ok": True, "groups": api_forms.group_choices()}
  if command == "notify-choices":
    return {"ok": True, "people": api_forms.notify_choices()}
  if command == "planning-center-forms":
    import planning_center_form_forward

    return {"ok": True, "forms": planning_center_form_forward.choices()}
  if command == "template-file":
    return {"ok": True, "path": str(api_forms.template_file(arguments.id))}
  if command == "upload":
    details = read_details()
    return {"ok": True, "form": api_forms.upload_template(
      arguments.id, Path(arguments.file), arguments.name, details, str(details.get("created_by") or ""),
    )}
  if command == "upload-filled":
    import public_forms

    try:
      submission = public_forms.admin_upload(arguments.id, Path(arguments.file).read_bytes(), arguments.by)
    except public_forms.PublicFormProblem as problem:
      raise FormProblem(str(problem)) from problem
    del submission["data"]
    return {"ok": True, "submission": submission}
  if command == "update-form":
    return {"ok": True, "form": api_forms.update_template(arguments.id, read_details())}
  if command == "delete-form":
    return {"ok": True, "form": api_forms.delete_template(arguments.id)}
  if command == "submissions":
    return {"ok": True, **api_forms.list_submissions(arguments.form or None, arguments.page)}
  if command == "submission":
    return {"ok": True, "submission": api_forms.get_submission(arguments.id)}
  if command == "delete-submission":
    submission = api_forms.delete_submission(arguments.id)
    del submission["data"]
    return {"ok": True, "submission": submission}
  content, file_name = api_forms.filled_pdf(arguments.id)
  output = Path(arguments.output)
  output.write_bytes(content)
  return {"ok": True, "path": str(output), "file_name": file_name}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except (FormProblem, TokenProblem) as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
