"""My forms (added 2026-12-16 at the owner's request): a member logged in on the site sees the API forms offered to
their groups, downloads one (a copy stamped with its own
hidden id, public_forms.download), and sees the forms they sent in, read only.

Which forms: those an administrator marked "Anyone may send it in from the PDF's own Submit button" (the only ones a
member can send in without an API token), that are taking forms, that have fields, and whose "Who may download it" is
All or names a group the member is in (api_forms.may_download; changed from Planning Center memberships the same
day, at the owner's request, and no longer needing a Planning Center connection). The account menu offers My forms when the member has any
such form or has sent one in.

Whose submissions: a copy downloaded while logged in records the account on its hidden id, and the form sent in with
that id records the account too (api_form_submissions.user_id, migration 118). A copy downloaded while logged out, or
a form sent in through the API, belongs to no member. Nothing here changes or deletes a submission.

Two more ways to send a form in (added the same day at the owner's request, as a PDF reader may hide the site's
reply to its Submit button): upload the filled-in copy here (upload: it must be a copy downloaded from the site, by its
hidden id, and is answered on the page), or fill the form in on the site itself (template_pdf shows the PDF itself in
the page with PDF.js, its fields fillable in place, the owner's request the same day; fill takes the values, checked
against the fields form_layout.py reads, and the server fills in the PDF). Either way the member is sent a note that it came in (form_receipts.py).
"""

import api_forms
import form_layout
import public_forms
from api_forms import FormProblem
from search import connect

MOST_SUBMISSIONS = 200
FILLED_A_DAY = 20
_layouts: dict[str, list[dict]] = {}


def _is_open(user_id: int) -> bool:
  with connect() as connection:
    row = connection.execute("SELECT 1 FROM users WHERE id = %s AND disabled_at IS NULL", (user_id,)).fetchone()
  return row is not None


def offered_forms(user_id: int) -> list[dict]:
  """The forms the member may download now, by title."""
  if not _is_open(user_id):
    return []
  forms = []
  for template in api_forms.list_templates(accepting_only=True):
    if not template["is_public"] or not template["fields"] or not api_forms.may_download(template, user_id):
      continue
    forms.append({
      "id": template["id"], "link_name": template["link_name"], "title": template["title"],
      "description": template["description"], "download_url": api_forms.public_download_url(template["link_name"]),
      "download_days": template["download_days"],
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


def _name(user_id: int) -> str:
  with connect() as connection:
    row = connection.execute("SELECT first_name, last_name, username FROM users WHERE id = %s", (user_id,)).fetchone()
  if row is None:
    return "A member"
  name = " ".join(part for part in (row[0], row[1]) if part) or row[2] or "A member"
  return f"{name} (on My forms)"


def upload(user_id: int, body: bytes, address: str) -> dict:
  """Takes a filled-in copy of a form uploaded on My forms: {submission_id, duplicate, title}, or a
  public_forms.PublicFormProblem saying why not, in words for the member."""
  if not _is_open(user_id):
    raise public_forms.PublicFormProblem("Please log in to send in a form.", status=401)
  form_id = public_forms.form_of_copy(body)
  _, result = public_forms.take(form_id, body, "application/pdf", address, source="upload", uploader_id=user_id,
                                submitted_by=_name(user_id))
  return {key: result[key] for key in ("submission_id", "duplicate", "title")}


def _offered(user_id: int, form_id: str) -> dict:
  if not any(form["id"] == form_id for form in offered_forms(user_id)):
    raise FormProblem("That form was not found.", not_found=True)
  return api_forms.get_template(form_id)


def template_pdf(user_id: int, form_id: str) -> tuple[bytes, str]:
  """(the form's PDF as uploaded, its file name), for a form offered to the member, to be shown and filled in on the
  page (MyFormFill, PDF.js). It has no hidden id: what is filled in there is sent as values (fill)."""
  template = _offered(user_id, form_id)
  return api_forms.template_path(template["file_name"]).read_bytes(), f"{template['link_name']}.pdf"


def _layout(template: dict) -> list[dict]:
  """The template's fields laid out for the site, read once for each PDF file."""
  file_name = template["file_name"]
  if file_name not in _layouts:
    data = api_forms.template_path(file_name).read_bytes()
    _layouts[file_name] = form_layout.layout(data, template["fields"], {public_forms.KEY_FIELD})
  return _layouts[file_name]


def fields(user_id: int, form_id: str) -> dict:
  """A form offered to the member, with its fields to fill in on the site: {id, title, description, fields}."""
  template = _offered(user_id, form_id)
  return {"id": template["id"], "title": template["title"], "description": template["description"],
          "fields": _layout(template)}


def _filled_lately(user_id: int) -> int:
  with connect() as connection:
    return connection.execute(
      """SELECT count(*) FROM api_form_submissions WHERE user_id = %s AND source = 'site'
      AND submitted_at > now() - interval '1 day'""",
      (user_id,),
    ).fetchone()[0]


def fill(user_id: int, form_id: str, data) -> dict:
  """Takes a form filled in on the site: {submission_id, duplicate, title}, or a FormProblem in words for the
  member. Only the form's own fields are kept; the ones marked required must be filled in."""
  template = _offered(user_id, form_id)
  if not isinstance(data, dict):
    raise FormProblem("Please fill in the form.")
  kept = {}
  missing = []
  for field in _layout(template):
    value = data.get(field["name"])
    if field["type"] == "checkbox":
      kept[field["name"]] = value is True
      filled = value is True
    else:
      text = "" if value is None or isinstance(value, (dict, list)) else str(value)
      text = text.replace("\r\n", "\n").replace("\r", "\n")
      if field["type"] in ("radio", "choice") and not text:
        filled = False
      else:
        kept[field["name"]] = text
        filled = bool(text.strip())
    if field["required"] and not filled:
      missing.append(field["label"])
  if missing:
    raise FormProblem("Please fill in: " + "; ".join(missing[:10]) + ("; and more." if len(missing) > 10 else "."))
  if not any(value is True or (isinstance(value, str) and value.strip()) for value in kept.values()):
    raise FormProblem("Nothing was filled in.")
  checked = api_forms.check_data(template, kept)
  if api_forms.sent_lately(template["id"], api_forms.data_fingerprint(template["id"], checked)):
    return {"submission_id": None, "duplicate": True, "title": template["title"]}
  if _filled_lately(user_id) >= FILLED_A_DAY:
    raise FormProblem("You have sent in as many forms as you can today. Please try again tomorrow.")
  submission = api_forms.submit(template["id"], checked, _name(user_id), None, source="site", template=template,
                                user_id=user_id)
  import form_receipts

  form_receipts.tell_later(user_id, template["title"], True)
  return {"submission_id": submission["id"], "duplicate": False, "title": template["title"]}
