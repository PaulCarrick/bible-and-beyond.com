"""Planning Center People forms filled in on the site (2026-12-17, the owner's request, starting with the Benevolence
Request): the church builds its forms in Planning Center, an administrator chooses on the Drupal Forms page which of
them the site offers and to which groups, and a logged-in member fills one in on My forms. The answers are sent
straight to Planning Center (POST people/v2/forms/{id}/form_submissions), where they start the form's own
notifications, workflows and profile updates, as a form filled in on Church Center does.

The site keeps no answers: only which forms it offers (planning_center_forms) and a record of each one a member sent
(planning_center_form_sends: the form, the account, Planning Center's submission id, a keyed fingerprint of the
answers to notice the same form sent twice, and when). "Forms you sent in" reads the answers back from Planning
Center.

Who it is from: the member's Planning Center person (users.planning_center_person_id). Only members whose account is
connected to Planning Center see or send these forms (2026-12-18, the owner's request: a form must never make a new
person in Planning Center, which a submission with only a name and email address would).

Planning Center's rules (People API, version 2026-06-04): the token's account needs People Editor or more and manage
rights on each form (the owner's token is a People Manager who can manage all of them). Forms can only be read, not
made or changed, through the API. A field's value is a string for text, a number or a date, "true"/"false" for a
yes-or-no box, an option id for a list, one value per ticked option for checkboxes, {number, location} for a phone
and {street, city, state, zip, country_code, location} for an address. The field types the site does not fill in
(files, gender, marital status, school, campus and the like) are left out when optional; a form that requires one is
refused on the Forms page.
"""

import datetime
import json
import re

import api_forms
import form_prefill
import formatted_text
import pii
import planning_center
from planning_center import PlanningCenterProblem
from search import connect

SENT_A_DAY = 20
MOST_SENDS_LISTED = 200
TEXT_LIMIT = 5000
LINE_LIMIT = 500
# Planning Center's field types, as the site shows them.
KINDS = {
  "string": "text", "text": "textarea", "note": "textarea", "medical": "textarea", "number": "number",
  "grade": "number", "date": "date", "birthday": "date", "anniversary": "date", "boolean": "boolean",
  "phone_number": "phone", "address": "address", "dropdown": "select", "workflow_dropdown": "select",
  "checkboxes": "checkboxes", "workflow_checkboxes": "checkboxes", "workflow_checkbox": "checkboxes",
  "heading": "heading",
}
ADDRESS_PARTS = ("street_line_1", "street_line_2", "city", "state", "zip", "country_code")
NUMBER = re.compile(r"-?\d+(\.\d+)?")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class FormsProblem(Exception):
  """Words fit to show; not_found for a form the member may not fill in, status for Planning Center's answer."""

  def __init__(self, message: str, not_found: bool = False, status: int | None = None):
    super().__init__(message)
    self.not_found = not_found
    self.status = status


def _ask(call, *arguments):
  try:
    return call(*arguments)
  except PlanningCenterProblem as problem:
    raise FormsProblem(str(problem), status=problem.status) from problem


# The forms and their fields, from Planning Center

def _description(value) -> dict:
  """A description from Planning Center, which keeps them as HTML: {"html": cleaned with the admin editors' allowlist,
  "text": its words}. Anything that cannot be cleaned is shown as its plain words."""
  raw = str(value or "").strip()
  if not raw:
    return {"html": "", "text": ""}
  try:
    return formatted_text.clean({"html": raw}, "description", False)
  except formatted_text.FormattedTextProblem:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", raw)).strip()
    return {"html": formatted_text.text_to_html(text), "text": text}


def _with_description(details: dict, value) -> dict:
  described = _description(value)
  return {**details, "description": described["text"], "description_html": described["html"]}


def _planning_center_forms() -> list[dict]:
  """The church's forms that are in use (not archived or deleted), by name."""
  items, _ = _ask(planning_center.get_all, "people/v2/forms")
  forms = []
  for item in items:
    if item.get("archived_at") or item.get("archived") or item.get("deleted_at") or item.get("active") is False:
      continue
    forms.append(_with_description({
      "id": str(item["id"]), "name": str(item.get("name") or "").strip() or f"Form {item['id']}",
      "public_url": item.get("public_url") or "",
    }, item.get("description")))
  return sorted(forms, key=lambda form: form["name"].casefold())


def _form(form_id: str) -> dict:
  if not re.fullmatch(r"\d{1,20}", str(form_id or "")):
    raise FormsProblem("That form was not found.", not_found=True)
  try:
    item = planning_center._flat(planning_center.get(f"people/v2/forms/{form_id}").get("data") or {})
  except PlanningCenterProblem as problem:
    if problem.status == 404:
      raise FormsProblem("That form was not found.", not_found=True) from problem
    raise FormsProblem(str(problem), status=problem.status) from problem
  return _with_description({
    "id": str(item.get("id") or form_id), "name": str(item.get("name") or "").strip() or f"Form {form_id}",
    "public_url": item.get("public_url") or "",
    "in_use": not (item.get("archived_at") or item.get("archived") or item.get("deleted_at")
                   or item.get("active") is False),
  }, item.get("description"))


def form_fields(form_id: str) -> list[dict]:
  """A form's fields in order: {id, type, kind (None when the site cannot fill it in), label, description, required,
  conditional, options [{id, label}], other (whether it takes {"other": words} beside its options)}. A field shown
  only on a condition is never required here."""
  items, included = _ask(
    planning_center.get_all, f"people/v2/forms/{form_id}/fields", {"include": "options,form_field_conditions"},
  )
  fields = []
  for item in sorted(items, key=lambda each: (each.get("sequence") or 0, str(each.get("id")))):
    option_ids = item["relationships"].get("options") or []
    options = [included.get(("FormFieldOption", each)) or {"id": each} for each in option_ids]
    options.sort(key=lambda option: (option.get("sequence") or 0, str(option.get("id"))))
    conditional = bool(item["relationships"].get("form_field_conditions"))
    field_type = str(item.get("field_type") or "")
    fields.append({
      "id": str(item["id"]), "type": field_type, "kind": KINDS.get(field_type),
      "label": str(item.get("label") or "").strip(), "description": _description(item.get("description"))["html"],
      "required": bool(item.get("required")) and not conditional, "conditional": conditional,
      "options": [{"id": str(option["id"]), "label": str(option.get("label") or "").strip()} for option in options],
      # Planning Center's "Include other option": any words, sent as {"other": "the words"}.
      "other": bool((item.get("settings") or {}).get("other")) if isinstance(item.get("settings"), dict) else False,
    })
  return fields


def _problems(fields: list[dict]) -> list[str]:
  """Why the site cannot offer a form: a required field it cannot fill in."""
  return [
    f"“{field['label'] or field['type']}” ({field['type'].replace('_', ' ')}) must be answered, and the site cannot "
    "fill in that kind of field." for field in fields if field["required"] and not field["kind"]
  ]


# What the site keeps about them

def _settings() -> dict[str, dict]:
  with connect() as connection:
    rows = connection.execute(
      """SELECT f.form_id, f.is_offered, f.group_ids, f.updated_by, f.updated_at,
      ARRAY(SELECT g.name FROM member_groups g WHERE g.id = ANY(f.group_ids) ORDER BY lower(g.name), g.id)
      FROM planning_center_forms f"""
    ).fetchall()
  return {row[0]: {"is_offered": row[1], "group_ids": list(row[2] or []), "updated_by": row[3],
                   "updated_at": row[4].isoformat(), "groups": list(row[5] or [])} for row in rows}


def _with_settings(form: dict, settings: dict) -> dict:
  kept = settings.get(form["id"]) or {}
  return {**form, "is_offered": bool(kept.get("is_offered")), "group_ids": kept.get("group_ids") or [],
          "groups": kept.get("groups") or [], "updated_by": kept.get("updated_by") or "",
          "updated_at": kept.get("updated_at")}


def list_forms() -> dict:
  """For the Forms page: the church's forms in use, each with whether the site offers it and to which groups."""
  settings = _settings()
  return {"forms": [_with_settings(form, settings) for form in _planning_center_forms()],
          "group_choices": api_forms.group_choices()}


def get_form(form_id: str) -> dict:
  """For the Edit page: the form, its settings, its fields and anything that stops the site offering it."""
  form = _with_settings(_form(form_id), _settings())
  fields = form_fields(form["id"])
  return {**form, "fields": [{key: field[key] for key in ("id", "type", "label", "required", "conditional")}
                             | {"supported": bool(field["kind"])} for field in fields],
          "problems": _problems(fields), "group_choices": api_forms.group_choices()}


def save_form(form_id: str, details: dict, saved_by: str) -> dict:
  """Offers a form (or stops offering it) to all members or to members of some groups."""
  if not isinstance(details, dict):
    raise FormsProblem("The form's details could not be read.")
  form = _form(form_id)
  offered = bool(details.get("is_offered"))
  try:
    group_ids = api_forms._group_ids({"group_ids": details.get("group_ids") or []}) or []
  except api_forms.FormProblem as problem:
    raise FormsProblem(str(problem)) from problem
  if offered:
    if not form["in_use"]:
      raise FormsProblem("That form is archived in Planning Center.")
    problems = _problems(form_fields(form["id"]))
    if problems:
      raise FormsProblem("The site cannot offer this form: " + " ".join(problems))
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_forms (form_id, name, is_offered, group_ids, updated_by)
      VALUES (%s, %s, %s, %s, %s) ON CONFLICT (form_id) DO UPDATE SET name = EXCLUDED.name,
      is_offered = EXCLUDED.is_offered, group_ids = EXCLUDED.group_ids, updated_by = EXCLUDED.updated_by,
      updated_at = now()""",
      (form["id"], form["name"], offered, group_ids, str(saved_by or "")[:200]),
    )
  return get_form(form["id"])


# A member's side

def _offered_settings() -> dict[str, dict]:
  return {form_id: kept for form_id, kept in _settings().items() if kept["is_offered"]}


def offered(user_id: int) -> list[dict]:
  """The Planning Center forms this member may fill in, by name. Planning Center is asked only when some form is
  offered; when it cannot be reached, none are listed."""
  if not _person_id(user_id):
    return []
  chosen = {form_id: kept for form_id, kept in _offered_settings().items()
            if api_forms.may_download({"group_ids": kept["group_ids"]}, user_id)}
  if not chosen:
    return []
  forms = []
  for form_id in chosen:
    try:
      form = _form(form_id)
    except FormsProblem:
      continue
    if form["in_use"]:
      forms.append({"id": form["id"], "title": form["name"], "description": form["description"],
                    "description_html": form["description_html"]})
  return sorted(forms, key=lambda form: form["title"].casefold())


def _person_id(user_id: int) -> str:
  """The Planning Center person an open account is connected to, else ""."""
  with connect() as connection:
    row = connection.execute(
      "SELECT planning_center_person_id FROM users WHERE id = %s AND disabled_at IS NULL", (user_id,),
    ).fetchone()
  return str(row[0]) if row and row[0] else ""


def _offered_form(user_id: int, form_id: str) -> dict:
  kept = _offered_settings().get(str(form_id))
  if not kept or not _person_id(user_id) or not api_forms.may_download({"group_ids": kept["group_ids"]}, user_id):
    raise FormsProblem("That form was not found.", not_found=True)
  form = _form(form_id)
  if not form["in_use"]:
    raise FormsProblem("That form was not found.", not_found=True)
  return form


def _prefill(fields: list[dict], values: dict[str, str]) -> dict:
  """The member's own details for the fields that ask for them."""
  prefill = {}
  for field in fields:
    if field["type"] == "phone_number" and values.get("phone"):
      prefill[field["id"]] = values["phone"]
    elif field["type"] in ("birthday", "anniversary") and values.get(field["type"]):
      prefill[field["id"]] = values[field["type"]]
    elif field["type"] == "address" and values.get("street_line_1"):
      prefill[field["id"]] = {part: values.get(part, "") for part in ADDRESS_PARTS}
  return prefill


def fields(user_id: int, form_id: str) -> dict:
  """A form offered to the member, to fill in on the site: {id, title, description, fields, prefill}."""
  form = _offered_form(user_id, form_id)
  shown = [field for field in form_fields(form["id"]) if field["kind"]]
  return {"id": form["id"], "title": form["name"], "description": form["description"],
          "description_html": form["description_html"],
          "fields": [{key: field[key] for key in ("id", "kind", "label", "description", "required", "options")}
                     for field in shown],
          "prefill": _prefill(shown, form_prefill.member_values(user_id))}


def _text(value, label: str, limit: int) -> str:
  if value is None:
    return ""
  if not isinstance(value, (str, int, float)) or isinstance(value, bool):
    raise FormsProblem(f"“{label}” could not be read.")
  text = str(value).replace("\r\n", "\n").strip()
  if len(text) > limit:
    raise FormsProblem(f"“{label}” is too long ({limit} characters at most).")
  return text


def _other_words(field: dict, value, label: str) -> dict | None:
  """{"other": words} for a question with Planning Center's "Include other option", else None."""
  if not (field.get("other") and isinstance(value, dict) and set(value) == {"other"}):
    return None
  words = _text(value["other"], label, LINE_LIMIT).replace("\n", " ")
  return {"other": words} if words else None


def _answer(field: dict, value) -> object | None:
  """A field's answer as Planning Center takes it, or None for no answer. Refuses one that is not right."""
  label, kind = field["label"] or "A field", field["kind"]
  options = {option["id"] for option in field["options"]}
  if kind == "boolean":
    if value in (None, ""):
      return None
    if not isinstance(value, bool):
      raise FormsProblem(f"“{label}” could not be read.")
    return "true" if value else "false"
  if kind == "checkboxes":
    chosen = value or []
    if not isinstance(chosen, list):
      raise FormsProblem(f"“{label}” has a choice that is not on the form.")
    others = [other for other in (_other_words(field, each, label) for each in chosen) if other]
    listed = [each for each in chosen if not _other_words(field, each, label)]
    if len(others) > 1 or any(str(each) not in options for each in listed):
      raise FormsProblem(f"“{label}” has a choice that is not on the form.")
    return (sorted({str(each) for each in listed}) + others) or None
  if kind == "address":
    if value in (None, ""):
      return None
    if not isinstance(value, dict):
      raise FormsProblem(f"“{label}” could not be read.")
    parts = {part: _text(value.get(part), label, LINE_LIMIT).replace("\n", " ") for part in ADDRESS_PARTS}
    if not any(parts.values()):
      return None
    country = (parts["country_code"] or "US").upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
      raise FormsProblem(f"“{label}”: the country must be a two-letter code, such as US.")
    missing = [name for name, part in (("street", "street_line_1"), ("city", "city"), ("state", "state"),
                                       ("ZIP code", "zip")) if not parts[part]]
    if missing:
      raise FormsProblem(f"“{label}” needs its {', '.join(missing)}.")
    street = parts["street_line_1"] + (f"\n{parts['street_line_2']}" if parts["street_line_2"] else "")
    return {"location": "Home", "street": street, "city": parts["city"], "state": parts["state"],
            "zip": parts["zip"], "country_code": country}
  if kind == "select" and _other_words(field, value, label):
    return _other_words(field, value, label)
  text = _text(value, label, TEXT_LIMIT if kind == "textarea" else LINE_LIMIT)
  if not text:
    return None
  if kind == "text" or kind == "textarea":
    return text if kind == "textarea" else text.replace("\n", " ")
  if kind == "number":
    number = text.replace(",", "").replace("$", "").strip()
    if not NUMBER.fullmatch(number):
      raise FormsProblem(f"“{label}” must be a number.")
    return number
  if kind == "date":
    try:
      if not DATE.fullmatch(text):
        raise ValueError
      datetime.date.fromisoformat(text)
    except ValueError as error:
      raise FormsProblem(f"“{label}” must be a date.") from error
    return text
  if kind == "phone":
    if len(re.sub(r"\D", "", text)) < 7:
      raise FormsProblem(f"“{label}” must be a phone number.")
    return {"number": text, "location": "Mobile"}
  if kind == "select":
    if text not in options:
      raise FormsProblem(f"“{label}” has a choice that is not on the form.")
    return text
  return None


def check_answers(form_fields_shown: list[dict], data) -> dict:
  """{field id: answer} for the fields answered; refuses a missing required answer or a field not on the form."""
  if not isinstance(data, dict):
    raise FormsProblem("The answers could not be read.")
  known = {field["id"]: field for field in form_fields_shown if field["kind"] and field["kind"] != "heading"}
  unknown = [name for name in data if str(name) not in known]
  if unknown:
    raise FormsProblem("The answers name a question that is not on the form.")
  answers, missing = {}, []
  for field_id, field in known.items():
    answer = _answer(field, data.get(field_id))
    if answer is None:
      if field["required"]:
        missing.append(field["label"] or "A question")
      continue
    answers[field_id] = answer
  if missing:
    raise FormsProblem("Please answer: " + "; ".join(missing) + ".")
  return answers


def _who(user_id: int) -> dict:
  """Who the form is from, as Planning Center takes it: the connected person, in the church's organization. Never a
  name and email address alone, which would let Planning Center make a new person (the owner's rule, 2026-12-18)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT planning_center_person_id, planning_center_org_id FROM users WHERE id = %s AND disabled_at IS NULL",
      (user_id,),
    ).fetchone()
  if row is None:
    raise FormsProblem("That form was not found.", not_found=True)
  if not row[0]:
    raise FormsProblem("Your account is not connected to Planning Center, so this form cannot be sent. Please ask "
                       "the church office.")
  church = str(_ask(planning_center.organization).get("id") or "")
  if row[1] and church and str(row[1]) != church:
    raise FormsProblem("Your account is connected to another church's Planning Center, so this form cannot be sent. "
                       "Please ask the church office.")
  return {"person_id": str(row[0])}


def submission_body(who: dict, answers: dict) -> dict:
  included = []
  for field_id, answer in answers.items():
    for value in (answer if isinstance(answer, list) else [answer]):
      included.append({"type": "FormSubmissionValue", "attributes": {"form_field_id": field_id, "value": value}})
  return {"data": {"type": "FormSubmission", "attributes": who}, "included": included}


def send(user_id: int, form_id: str, data) -> dict:
  """Sends the member's answers to Planning Center. {received (false when the same answers came within a day and
  were not sent again), send}."""
  form = _offered_form(user_id, form_id)
  answers = check_answers(form_fields(form["id"]), data)
  fingerprint = pii._fingerprint("planning-center-form", form["id"] + "\n" + json.dumps(answers, sort_keys=True))
  with connect() as connection:
    row = connection.execute(
      """SELECT count(*), max(id) FILTER (WHERE form_id = %s AND data_fingerprint = %s)
      FROM planning_center_form_sends WHERE user_id = %s AND sent_at > now() - interval '1 day'""",
      (form["id"], fingerprint, user_id),
    ).fetchone()
  if row[1]:
    return {"received": False, "send": _describe_send(row[1])}
  if row[0] >= SENT_A_DAY:
    raise FormsProblem(f"You have sent {SENT_A_DAY} forms today. Please try again tomorrow.")
  answer = _ask(planning_center.post, f"people/v2/forms/{form['id']}/form_submissions",
                submission_body(_who(user_id), answers))
  submission_id = str((answer.get("data") or {}).get("id") or "")
  with connect() as connection:
    send_id = connection.execute(
      """INSERT INTO planning_center_form_sends (form_id, form_name, user_id, submission_id, data_fingerprint)
      VALUES (%s, %s, %s, %s, %s) RETURNING id""",
      (form["id"], form["name"], user_id, submission_id, fingerprint),
    ).fetchone()[0]
  return {"received": True, "send": _describe_send(send_id)}


def _describe_send(send_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(
      "SELECT id, form_id, form_name, sent_at FROM planning_center_form_sends WHERE id = %s", (send_id,)
    ).fetchone()
  return {"id": row[0], "form_id": row[1], "form_title": row[2], "submitted_at": row[3].isoformat()}


def sends(user_id: int) -> list[dict]:
  """The Planning Center forms the member sent from the site, newest first."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, form_id, form_name, sent_at FROM planning_center_form_sends WHERE user_id = %s
      ORDER BY sent_at DESC, id DESC LIMIT %s""",
      (user_id, MOST_SENDS_LISTED),
    ).fetchall()
  return [{"id": row[0], "form_id": row[1], "form_title": row[2], "submitted_at": row[3].isoformat()}
          for row in rows]


def _answers(form_id: str, submission_id: str) -> list[dict]:
  """A submission's answers as Planning Center now has them, in the form's order: [{name, value}]. Only reads."""
  items, included = _ask(
    planning_center.get_all, f"people/v2/forms/{form_id}/form_submissions/{submission_id}/form_submission_values",
    {"include": "form_field"},
  )
  fields_by_id = {key[1]: value for key, value in included.items() if key[0] == "FormField"}
  values = []
  for item in items:
    field = fields_by_id.get(item["relationships"].get("form_field")) or {}
    values.append({"sequence": field.get("sequence") or 0, "name": str(field.get("label") or "").strip(),
                   "value": str(item.get("display_value") or "").strip()})
  values.sort(key=lambda value: value["sequence"])
  joined = []
  for value in values:
    if joined and joined[-1]["name"] == value["name"]:
      joined[-1]["value"] += f", {value['value']}"
    else:
      joined.append({"name": value["name"], "value": value["value"]})
  return joined


def sent_answers(user_id: int, send_id: int) -> dict:
  """One of the member's own sends with its answers as Planning Center now has them, in the form's order."""
  with connect() as connection:
    row = connection.execute(
      """SELECT id, form_id, form_name, submission_id, sent_at FROM planning_center_form_sends
      WHERE id = %s AND user_id = %s""",
      (send_id, user_id),
    ).fetchone()
  if row is None or not row[3]:
    raise FormsProblem("That form was not found.", not_found=True)
  return {"id": row[0], "form_id": row[1], "form_title": row[2], "submitted_at": row[4].isoformat(),
          "values": _answers(row[1], row[3])}


# The Drupal admin's list of forms members sent to Planning Center from the site (2026-12-17, the owner's request:
# "the same way as the FSB forms ... we can delete them", no editing). Deleting removes only the site's record: the
# submission stays in Planning Center, which is the church's record of it, and nothing is ever sent there from here.
ADMIN_PER_PAGE = 50
_ADMIN_COLUMNS = """s.id, s.form_id, s.form_name, s.submission_id, s.sent_at, s.user_id,
  u.first_name, u.last_name, u.username"""


def _admin_describe(row) -> dict:
  name = " ".join(part for part in ((row[6] or "").strip(), (row[7] or "").strip()) if part)
  if row[5] is None:
    sent_by = "(an account since deleted)"
  else:
    sent_by = name or (row[8] or "").strip() or f"Account {row[5]}"
  return {"id": row[0], "form_id": row[1], "form_title": row[2], "submission_id": row[3],
          "submitted_at": row[4].isoformat(), "user_id": row[5], "submitted_by": sent_by}


def admin_sends(form_id: str | None = None, page: int = 1) -> dict:
  """Every send, newest first, ADMIN_PER_PAGE a page, optionally one form's: {sends, total, page, per_page, forms}."""
  page = max(1, int(page))
  where, parameters = ("WHERE s.form_id = %s", [form_id]) if form_id else ("", [])
  with connect() as connection:
    total = connection.execute(f"SELECT count(*) FROM planning_center_form_sends s {where}", parameters).fetchone()[0]
    rows = connection.execute(
      f"""SELECT {_ADMIN_COLUMNS} FROM planning_center_form_sends s LEFT JOIN users u ON u.id = s.user_id {where}
      ORDER BY s.sent_at DESC, s.id DESC LIMIT %s OFFSET %s""",
      [*parameters, ADMIN_PER_PAGE, (page - 1) * ADMIN_PER_PAGE],
    ).fetchall()
    forms = connection.execute(
      """SELECT form_id, (array_agg(form_name ORDER BY sent_at DESC))[1] FROM planning_center_form_sends
      GROUP BY form_id ORDER BY 2"""
    ).fetchall()
  return {"sends": [_admin_describe(row) for row in rows], "total": total, "page": page,
          "per_page": ADMIN_PER_PAGE, "forms": [{"id": form[0], "title": form[1]} for form in forms]}


def _admin_row(send_id: int):
  with connect() as connection:
    row = connection.execute(
      f"""SELECT {_ADMIN_COLUMNS} FROM planning_center_form_sends s LEFT JOIN users u ON u.id = s.user_id
      WHERE s.id = %s""",
      (send_id,),
    ).fetchone()
  if row is None:
    raise FormsProblem("That form sent to Planning Center was not found.", not_found=True)
  return row


def admin_send(send_id: int, with_answers: bool = True) -> dict:
  """One send with its answers read back from Planning Center (only read). When Planning Center cannot be asked, or
  no longer has it, the send is still given, with answers_problem saying why."""
  send = _admin_describe(_admin_row(send_id))
  send["values"], send["answers_problem"] = [], ""
  if with_answers:
    if not send["submission_id"]:
      send["answers_problem"] = "Planning Center gave no number for this submission, so its answers cannot be read."
    else:
      try:
        send["values"] = _answers(send["form_id"], send["submission_id"])
      except FormsProblem as problem:
        send["answers_problem"] = str(problem)
  return send


def delete_send(send_id: int) -> dict:
  """Deletes the site's record of a send (never anything in Planning Center). Returns what it was."""
  send = _admin_describe(_admin_row(send_id))
  with connect() as connection:
    connection.execute("DELETE FROM planning_center_form_sends WHERE id = %s", (send_id,))
  return send
