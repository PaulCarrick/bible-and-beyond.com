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

Forms I am working on (2026-12-21, the owner's request): the people a form is sent to ("Email these people when a form
is sent in", api_form_templates.notify_user_ids) see every form sent in from it, with the same View as the person who
sent it and an Edit like filling it in (working_on, working_on_form, working_on_edit_pdf, save_working_on). Each
request checks again that they are still one of those people. An edit changes the one submission, which stays the
sender's, and is only kept here: it is never sent to Planning Center (the owner's rule; api_forms.replace). Done (set_done) moves a form to the finished ones
for everyone it is sent to; they can still see it and move it back, and a change moves it back too.
"""

import json

import api_forms
import form_layout
import form_prefill
import pii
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


def _sender(data: dict, account_name: str) -> str:
  """Who a form is from, to tell the forms apart: the name on the form, else the name of the account it came from."""
  words = {name.casefold(): value.strip() for name, value in data.items() if isinstance(value, str)}
  on_the_form = words.get("full_name") or " ".join(
    part for part in (words.get("first_name"), words.get("last_name")) if part)
  return " ".join((on_the_form or account_name).split())[:200]


def receives_forms(user_id: int) -> bool:
  """Whether any form is sent to this member."""
  with connect() as connection:
    row = connection.execute(
      "SELECT 1 FROM api_form_templates WHERE %s = ANY(notify_user_ids) LIMIT 1", (user_id,)).fetchone()
  return row is not None


def working_on(user_id: int) -> list[dict]:
  """The forms sent in that are sent to this member, the ones to work on first, newest first, with who each is from but not the answers."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT s.id, s.template_id, t.title, s.submitted_at, s.updated_at, s.data, u.first_name, u.last_name,
      s.done_at, s.done_by
      FROM api_form_submissions s JOIN api_form_templates t ON t.id = s.template_id
      LEFT JOIN users u ON u.id = s.user_id WHERE %s = ANY(t.notify_user_ids)
      ORDER BY (s.done_at IS NULL) DESC, s.submitted_at DESC, s.id DESC LIMIT %s""",
      (user_id, MOST_SUBMISSIONS),
    ).fetchall()
  return [{
    "id": row[0], "form_id": row[1], "form_title": row[2], "submitted_at": row[3].isoformat(),
    "updated_at": row[4].isoformat() if row[4] else None,
    "sender": _sender(json.loads(pii.decrypt(row[5])), " ".join(part for part in row[6:8] if part)),
    "done_at": row[8].isoformat() if row[8] else None, "done_by": row[9] or "",
  } for row in rows]


def my_forms(user_id: int) -> dict:
  """{forms (to download), submissions (sent in, newest first, without their data), receives_forms, working_on (the
  forms sent to this member)}."""
  receives = receives_forms(user_id)
  return {"forms": offered_forms(user_id), "submissions": _submissions(user_id), "receives_forms": receives,
          "working_on": working_on(user_id) if receives else []}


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
  No). Another member's, or one that does not exist, is "not found". What the office wrote in the form since is
  never in it (the owner's rule, 2026-12-21; api_forms.as_sent)."""
  return _with_values(api_forms.as_sent(_own_submission(user_id, submission_id)))


def _with_values(found: dict) -> dict:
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
  return api_forms.filled_pdf(submission_id, for_sender=True)


def _name(user_id: int) -> str:
  with connect() as connection:
    row = connection.execute("SELECT first_name, last_name, username FROM users WHERE id = %s", (user_id,)).fetchone()
  if row is None:
    return "A member"
  name = " ".join(part for part in (row[0], row[1]) if part) or row[2] or "A member"
  return f"{name} (on My forms)"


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
  """A form offered to the member, with its fields to fill in on the site: {id, title, description, fields,
  prefill}. prefill holds the member's own details for the fields named after them (form_prefill.py), which the page
  puts in the PDF before it is shown."""
  template = _offered(user_id, form_id)
  laid_out = _layout(template)
  read_only = {field["name"] for field in laid_out if field.get("read_only")}
  max_lengths = {field["name"]: field["max_length"] for field in laid_out if field.get("max_length")}
  return {"id": template["id"], "title": template["title"], "description": template["description"],
          "fields": laid_out,
          "prefill": form_prefill.for_member(template["fields"], user_id, read_only, max_lengths)}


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


# --- Forms I am working on ----------------------------------------------------------------------------------------

def _sent_to_member(user_id: int, submission_id: int) -> dict:
  """A submission of a form that is sent to this member now; any other is "not found"."""
  try:
    submission = api_forms.get_submission(submission_id)
    recipients = api_forms.get_template(submission["form_id"])["notify_user_ids"]
  except FormProblem as problem:
    raise FormProblem("That form was not found.", not_found=True) from problem
  if user_id not in recipients:
    raise FormProblem("That form was not found.", not_found=True)
  return submission


def working_on_submission(user_id: int, submission_id: int) -> dict:
  """A form sent to the member, with its answers, as its sender sees it."""
  return _with_values(_sent_to_member(user_id, submission_id))


def working_on_pdf(user_id: int, submission_id: int) -> tuple[bytes, str]:
  """(the filled-in PDF, its file name) of a form sent to the member, as its sender sees it."""
  _sent_to_member(user_id, submission_id)
  return api_forms.filled_pdf(submission_id)


def _template_of(submission: dict) -> dict:
  """The form as it was when the submission was made: its own PDF and that PDF's fields, which a PDF uploaded since
  may not have."""
  template = api_forms.get_template(submission["form_id"])
  if template["file_name"] != submission["template_file"]:
    try:
      content = api_forms.template_path(submission["template_file"]).read_bytes()
    except OSError as problem:
      raise FormProblem("The form's file is missing on the server.", not_found=True) from problem
    template = template | {"file_name": submission["template_file"], "fields": api_forms.read_fields(content)[1]}
  if not template["fields"]:
    raise FormProblem("This form has no boxes to change.")
  return template


def _is_filled(value) -> bool:
  return value is True or (isinstance(value, str) and bool(value.strip()))


def _editable_layout(submission: dict, template: dict) -> list[dict]:
  """The form's fields for an edit. A required one its sender left empty does not stop the edit being saved."""
  return [field | {"required": field["required"] and _is_filled(submission["data"].get(field["name"]))}
          for field in _layout(template)]


def working_on_form(user_id: int, submission_id: int) -> dict:
  """A form sent to the member, to change on the site: like fields, with the version it is a change of."""
  submission = _sent_to_member(user_id, submission_id)
  template = _template_of(submission)
  return {"id": template["id"], "title": template["title"], "description": template["description"],
          "fields": _editable_layout(submission, template), "version": api_forms.version_of(submission)}


def working_on_edit_pdf(user_id: int, submission_id: int) -> tuple[bytes, str]:
  """(the PDF with its answers and every box open, its file name), shown on the page to be changed."""
  _template_of(_sent_to_member(user_id, submission_id))
  return api_forms.filled_pdf(submission_id, for_editing=True)


def _text(value) -> str:
  text = "" if value is None or isinstance(value, (bool, dict, list)) else str(value)
  return text.replace("\r\n", "\n").replace("\r", "\n")


def save_working_on(user_id: int, submission_id: int, data, version: str) -> dict:
  """Keeps a member's changes to a form sent to them: {title, changed}. Only the boxes that changed are checked and
  put in place; the submission stays its sender's, and nothing goes to Planning Center."""
  submission = _sent_to_member(user_id, submission_id)
  template = _template_of(submission)
  if not isinstance(data, dict):
    raise FormProblem("Please fill in the form.")
  if version != api_forms.version_of(submission):
    raise FormProblem(api_forms.CHANGED_MEANWHILE)
  kept = dict(submission["data"])
  changed = {}
  missing = []
  for field in _editable_layout(submission, template):
    name = field["name"]
    if name not in data:
      continue
    if field["type"] == "checkbox":
      value, before = data[name] is True, kept.get(name) is True
    else:
      value, before = _text(data[name]), _text(kept.get(name))
    if field["required"] and not _is_filled(value):
      missing.append(field["label"])
    if value == before:
      continue
    if field["type"] in ("radio", "choice") and not value:
      kept.pop(name, None)
      changed[name] = None
    else:
      changed[name] = value
  if missing:
    raise FormProblem("Please fill in: " + "; ".join(missing[:10]) + ("; and more." if len(missing) > 10 else "."))
  if not changed:
    return {"title": template["title"], "changed": False}
  new_values = {name: value for name, value in changed.items() if value is not None}
  if new_values:
    kept |= api_forms.check_data(template, new_values)
  api_forms.replace(submission_id, kept, _name(user_id), template=template, checks=False, seen_version=version)
  return {"title": template["title"], "changed": True}


def set_done(user_id: int, submission_id: int, is_done: bool) -> None:
  """Marks a form sent to the member as done, or to be worked on again, for everyone it is sent to."""
  _sent_to_member(user_id, submission_id)
  with connect() as connection:
    connection.execute(
      """UPDATE api_form_submissions SET done_at = CASE WHEN %s THEN COALESCE(done_at, now()) END,
      done_by = CASE WHEN %s THEN COALESCE(done_by, %s) END WHERE id = %s""",
      (is_done, is_done, _name(user_id).removesuffix(" (on My forms)"), submission_id),
    )
