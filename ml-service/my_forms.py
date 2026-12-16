"""My forms (added 2026-12-16 at the owner's request): a member logged in on the site and connected to Planning
Center sees the API forms offered to their Planning Center membership, downloads one (a copy stamped with its own
hidden id, public_forms.download), and sees the forms they sent in, read only.

Which forms: those an administrator marked "Anyone may send it in from the PDF's own Submit button" (the only ones a
member can send in without an API token), that are taking forms, that have fields, and whose "Who may download it" is
All or names the member's membership (api_forms.may_download). The account menu offers My forms when the member has any
such form or has sent one in.

Whose submissions: a copy downloaded while logged in records the account on its hidden id, and the form sent in with
that id records the account too (api_form_submissions.user_id, migration 118). A copy downloaded while logged out, or
a form sent in through the API, belongs to no member. Nothing here changes or deletes a submission.
"""

import api_forms
import planning_center_details
from api_forms import FormProblem
from search import connect

MOST_SUBMISSIONS = 200


def _member(user_id: int) -> tuple[bool, str]:
  """(connected to Planning Center, the membership or "")."""
  with connect() as connection:
    row = connection.execute(
      "SELECT planning_center_person_id IS NOT NULL, planning_center_membership FROM users WHERE id = %s AND disabled_at IS NULL",
      (user_id,),
    ).fetchone()
  if row is None:
    return False, ""
  return bool(row[0]), planning_center_details.membership(row[1])


def offered_forms(user_id: int) -> list[dict]:
  """The forms the member may download now (none unless connected to Planning Center), by title."""
  connected, membership = _member(user_id)
  if not connected:
    return []
  forms = []
  for template in api_forms.list_templates(accepting_only=True):
    if not template["is_public"] or not template["fields"] or not api_forms.may_download(template, membership):
      continue
    forms.append({
      "id": template["id"], "title": template["title"], "description": template["description"],
      "download_url": api_forms.public_download_url(template["id"]), "download_days": template["download_days"],
    })
  return sorted(forms, key=lambda form: form["title"].casefold())


def _submissions(user_id: int) -> list[dict]:
  with connect() as connection:
    rows = connection.execute(
      """SELECT s.id, s.template_id, t.title, s.submitted_at FROM api_form_submissions s
      JOIN api_form_templates t ON t.id = s.template_id WHERE s.user_id = %s
      ORDER BY s.submitted_at DESC, s.id DESC LIMIT %s""",
      (user_id, MOST_SUBMISSIONS),
    ).fetchall()
  return [{"id": row[0], "form_id": row[1], "form_title": row[2], "submitted_at": row[3].isoformat()} for row in rows]


def my_forms(user_id: int) -> dict:
  """{forms (to download), submissions (sent in, newest first, without their data)}."""
  return {"forms": offered_forms(user_id), "submissions": _submissions(user_id)}


def _own_submission(user_id: int, submission_id: int) -> dict:
  try:
    submission = api_forms.get_submission(submission_id)
  except FormProblem as problem:
    raise FormProblem("That form was not found.", not_found=True) from problem
  if submission["user_id"] != user_id:
    raise FormProblem("That form was not found.", not_found=True)
  return submission


def submission(user_id: int, submission_id: int) -> dict:
  """One of the member's own submissions with its values, in the order of the form's fields (a checkbox as Yes or
  No). Another member's, or one that does not exist, is "not found"."""
  found = _own_submission(user_id, submission_id)
  data = found["data"]
  try:
    order = [field["name"] for field in api_forms.get_template(found["form_id"])["fields"]]
  except FormProblem:
    order = []
  names = [name for name in order if name in data] + [name for name in data if name not in order]
  values = []
  for name in names:
    value = data[name]
    if isinstance(value, bool):
      value = "Yes" if value else "No"
    values.append({"name": name, "value": "" if value is None else str(value)})
  return {
    "id": found["id"], "form_id": found["form_id"], "form_title": found["form_title"],
    "submitted_at": found["submitted_at"], "values": values,
  }


def submission_pdf(user_id: int, submission_id: int) -> tuple[bytes, str]:
  """(the filled-in PDF, its file name) of one of the member's own submissions."""
  _own_submission(user_id, submission_id)
  return api_forms.filled_pdf(submission_id)
