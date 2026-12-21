"""Form templates and their submissions for the external API (added 2026-12-16 at the owner's request).

An administrator uploads a PDF as a form template on the Drupal "API forms" page. Another application, with an API
token (api_tokens.py), fetches the template, sends in the data of a filled-in form, and fetches the result back as
JSON or as the template's PDF with the data written into it.

The PDF's own form fields (AcroForm), when it has them, are read with pypdf when it is uploaded and listed with the
template: a submission may then only name those fields, a checkbox takes true or false, a radio or choice one of its
options. A PDF without fields takes any field names; its filled-in copy is the template with a page listing the data
added at the end.

Files: data/api-forms/templates/<template id>-<random>.pdf (API_FORMS_FOLDER overrides data/api-forms; git- and
docker-ignored with data/, in the backup's Files part). A new upload is a new file: each submission records the file
it was made against, so its filled-in copy stays the same when the template is replaced, and an old file is deleted
once no submission and no template uses it. Submissions' data is kept encrypted (pii.encrypt), since it is likely to
hold people's names, addresses and phone numbers; it is never logged.
"""

import io
import json
import os
import re
import secrets
from pathlib import Path

import pii
from formatted_text import FormattedTextProblem, one_line
from search import connect

ID_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,48}[a-z0-9])$")
TITLE_LIMIT = 200
DESCRIPTION_LIMIT = 5000
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_TEMPLATES = 500
MAX_FIELDS = 500
MAX_VALUE_CHARACTERS = 10_000
MAX_DATA_CHARACTERS = 500_000
SUBMISSIONS_PER_PAGE = 50
DEFAULT_DOWNLOAD_DAYS = 7
MOST_DOWNLOAD_DAYS = 365
MOST_GROUPS = 100
MOST_NOTIFY_PEOPLE = 50
CHANGED_MEANWHILE = ("Someone else changed this form while you had it open. "
                     "Please open it again to see their changes.")

TEMPLATE_COLUMNS = (
  "t.id, t.title, t.description, t.file_name, t.original_name, t.file_size, t.page_count, t.fields, t.is_accepting, "
  "t.created_by, t.created_at, t.updated_at, (SELECT count(*) FROM api_form_submissions s WHERE s.template_id = t.id), "
  "t.is_public, t.download_days, t.group_ids, t.notify_uids, "
  "ARRAY(SELECT g.name FROM member_groups g WHERE g.id = ANY(t.group_ids) ORDER BY lower(g.name), g.id), "
  "t.link_name, ARRAY(SELECT o.link_name FROM api_form_old_link_names o WHERE o.template_id = t.id ORDER BY o.link_name), "
  "t.notify_user_ids, t.planning_center_form_id"
)
SUBMISSION_COLUMNS = (
  "s.id, s.template_id, t.title, s.template_file, s.data, s.submitted_by, s.submitted_at, s.token_id, s.source, s.user_id, "
  "s.updated_at, s.updated_by, s.planning_center_state, s.planning_center_note, s.planning_center_at, "
  "s.office_updated_at, s.done_at, s.done_by"
)


class FormProblem(FormattedTextProblem):
  """A template or submission cannot be kept or found; the text says why. not_found: it does not exist."""

  def __init__(self, message: str, not_found: bool = False):
    super().__init__(message)
    self.not_found = not_found


def folder() -> Path:
  return Path(os.environ.get("API_FORMS_FOLDER", Path(__file__).parent / "data" / "api-forms"))


def templates_folder() -> Path:
  return folder() / "templates"


def template_path(file_name: str) -> Path:
  if not re.fullmatch(r"[a-z0-9-]+-[0-9a-f]{16}\.pdf", file_name or ""):
    raise FormProblem("That form's file was not found.", not_found=True)
  return templates_folder() / file_name


# --- Reading a PDF's fields -------------------------------------------------------------------------------------

def _text(value) -> str:
  return str(value).lstrip("/") if value is not None else ""


def read_fields(data: bytes) -> tuple[int, list[dict]]:
  """(pages, fields) of a PDF. Each field: {name, type (text, checkbox, radio, choice), options, multiline}.
  A choice field's options are the values it saves and sends; when the PDF shows other words for them (a State list
  that saves "WA" and shows "Washington") those are in labels, in the same order. Signature fields and push buttons
  cannot be filled in by data and are left out."""
  from pypdf import PdfReader
  from pypdf.errors import PdfReadError

  try:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
      raise FormProblem("The PDF is locked with a password. Upload one without a password.")
    page_count = len(reader.pages)
    found = reader.get_fields() or {}
  except FormProblem:
    raise
  except (PdfReadError, ValueError, KeyError, TypeError, OSError) as error:
    raise FormProblem("The file could not be read as a PDF.") from error
  if page_count == 0:
    raise FormProblem("The PDF has no pages.")
  fields = []
  for name, field in found.items():
    kind = field.get("/FT")
    flags = int(field.get("/Ff") or 0)
    options: list[str] = []
    if kind == "/Tx":
      entry = {"name": name, "type": "text", "multiline": bool(flags & 4096)}
    elif kind == "/Btn":
      if flags & 65536:  # a push button
        continue
      states = [_text(state) for state in (field.get("/_States_") or []) if _text(state) != "Off"]
      if flags & 32768:
        entry = {"name": name, "type": "radio"}
        options = states
      else:
        entry = {"name": name, "type": "checkbox", "on_value": states[0] if states else "Yes"}
    elif kind == "/Ch":
      entry = {"name": name, "type": "choice", "editable": bool(flags & 262144)}
      labels = []
      for option in field.get("/Opt") or []:
        pair = isinstance(option, list) and len(option) >= 2
        options.append(_text(option[0] if pair else option[-1] if isinstance(option, list) else option))
        labels.append(_text(option[1] if pair else option[-1] if isinstance(option, list) else option))
      entry["labels"] = labels
    else:
      continue
    entry["options"] = options
    fields.append(entry)
    if len(fields) > MAX_FIELDS:
      raise FormProblem(f"The PDF has more than {MAX_FIELDS} fields.")
  return page_count, fields


# --- Templates --------------------------------------------------------------------------------------------------

def _describe_template(row) -> dict:
  return {
    "id": row[0], "title": row[1], "description": row[2], "file_name": row[3], "original_name": row[4],
    "file_size": row[5], "page_count": row[6], "fields": row[7], "is_accepting": row[8], "created_by": row[9],
    "created_at": row[10].isoformat(), "updated_at": row[11].isoformat(), "submission_count": row[12],
    "is_public": row[13], "link_name": row[18], "old_link_names": list(row[19] or []),
    "public_submit_url": public_submit_url(row[18]), "public_download_url": public_download_url(row[18]),
    "download_days": row[14],
    "group_ids": list(row[15] or []), "groups": list(row[17] or []), "notify_uids": list(row[16] or []),
    "notify_user_ids": list(row[20] or []), "planning_center_form_id": row[21],
  }


def public_submit_url(link_name: str) -> str:
  """The address to put in the PDF's Submit button (public_forms.py), by the form's link name. PUBLIC_API_URL when
  set (local development, where the API has its own port), else the site's address with /api."""
  import sms

  base = os.environ.get("PUBLIC_API_URL") or sms.site_address("/api")
  return f"{base.rstrip('/')}/v1/public/forms/{link_name}/submissions"


def public_download_url(link_name: str) -> str:
  """The address where the public downloads a copy stamped with its own hidden id (public_forms.download). Only a
  form sent from such a copy is taken."""
  return public_submit_url(link_name).rsplit("/", 1)[0] + "/form.pdf"


def _link_name(details: dict) -> str | None:
  """The link name asked for, or None when not given (it is then kept)."""
  value = details.get("link_name")
  if value is None or value == "":
    return None
  if not isinstance(value, str) or not ID_PATTERN.match(value.strip()):
    raise FormProblem("The name in the address must be 3 to 50 lowercase letters, digits and hyphens, such as "
                      "prayer-request.")
  return value.strip()


def _link_name_taken(connection, link_name: str, template_id: str) -> bool:
  """Whether another form answers to this name: its link name, its id, or a name it had before."""
  return connection.execute(
    """SELECT EXISTS (SELECT 1 FROM api_form_templates WHERE (link_name = %s OR id = %s) AND id <> %s)
    OR EXISTS (SELECT 1 FROM api_form_old_link_names WHERE link_name = %s AND template_id <> %s)""",
    (link_name, link_name, template_id, link_name, template_id),
  ).fetchone()[0]


def _set_link_name(connection, template_id: str, link_name: str) -> None:
  """Gives the form a new link name; the old one is kept so its addresses still work."""
  if _link_name_taken(connection, link_name, template_id):
    raise FormProblem("Another form already answers to that name in its address. Choose another.")
  row = connection.execute("SELECT link_name FROM api_form_templates WHERE id = %s", (template_id,)).fetchone()
  if row is None or row[0] == link_name:
    return
  connection.execute(
    """INSERT INTO api_form_old_link_names (link_name, template_id) VALUES (%s, %s)
    ON CONFLICT (link_name) DO UPDATE SET template_id = EXCLUDED.template_id, replaced_at = now()""",
    (row[0], template_id),
  )
  connection.execute("DELETE FROM api_form_old_link_names WHERE link_name = %s", (link_name,))
  connection.execute("UPDATE api_form_templates SET link_name = %s WHERE id = %s", (link_name, template_id))


def find_by_link_name(name: str) -> dict:
  """The template a public address names: by its link name, else a link name it had before, else its id (the
  addresses before link names). FormProblem (not found) otherwise."""
  if not isinstance(name, str) or not ID_PATTERN.match(name):
    raise FormProblem("That form was not found.", not_found=True)
  with connect() as connection:
    row = connection.execute(
      """SELECT id FROM api_form_templates WHERE link_name = %s
      UNION ALL SELECT template_id FROM api_form_old_link_names WHERE link_name = %s
      UNION ALL SELECT id FROM api_form_templates WHERE id = %s LIMIT 1""",
      (name, name, name),
    ).fetchone()
  if row is None:
    raise FormProblem("That form was not found.", not_found=True)
  return get_template(row[0])


def _flag(details: dict, name: str) -> bool | None:
  value = details.get(name)
  return None if value is None else value not in (False, 0, "0", "", "false", "no")


def _download_days(details: dict) -> int | None:
  """How many days a downloaded copy may be sent in (public_forms), or None to leave it as it is."""
  value = details.get("download_days")
  if value is None or value == "":
    return None
  try:
    days = int(value)
  except (TypeError, ValueError) as error:
    raise FormProblem("The days a downloaded copy may be sent in must be a whole number.") from error
  if not 1 <= days <= MOST_DOWNLOAD_DAYS:
    raise FormProblem(f"The days a downloaded copy may be sent in must be from 1 to {MOST_DOWNLOAD_DAYS}.")
  return days


def _group_ids(details: dict) -> list[int] | None:
  """The groups whose members may download the form ([] for everyone), or None to leave them as they are. Each
  must be a group on the site."""
  value = details.get("group_ids")
  if value is None:
    return None
  if not isinstance(value, list) or len(value) > MOST_GROUPS:
    raise FormProblem("The groups could not be read.")
  chosen = []
  for each in value:
    if isinstance(each, bool) or not isinstance(each, (int, str)) or not str(each).isdigit() or int(each) < 1:
      raise FormProblem("The groups could not be read.")
    if int(each) not in chosen:
      chosen.append(int(each))
  if chosen:
    with connect() as connection:
      found = {row[0] for row in connection.execute(
        "SELECT id FROM member_groups WHERE id = ANY(%s)", (chosen,)
      ).fetchall()}
    if set(chosen) - found:
      raise FormProblem("One of the groups chosen is no longer on the site.")
  return sorted(chosen)


def _notify_uids(details: dict, name: str = "notify_uids") -> list[int] | None:
  """The people to email when a form is sent in ([] for no one), or None to leave them as they are: Drupal users
  (notify_uids, the old choice) or site accounts (notify_user_ids)."""
  value = details.get(name)
  if value is None:
    return None
  if not isinstance(value, list) or len(value) > MOST_NOTIFY_PEOPLE:
    raise FormProblem("The people to email could not be read.")
  chosen = []
  for each in value:
    if isinstance(each, bool) or not isinstance(each, (int, str)) or not str(each).isdigit() or int(each) < 1:
      raise FormProblem("The people to email could not be read.")
    if int(each) not in chosen:
      chosen.append(int(each))
  return sorted(chosen)


def _planning_center_form_id(details: dict, fields: list[dict]) -> str | None:
  """The Planning Center form the answers go on to: "" for none, None when left out (kept as it is). Refused when the
  PDF lacks a field that form's answers are read from."""
  form_id = details.get("planning_center_form_id")
  if form_id is None:
    return None
  form_id = str(form_id).strip()
  if not form_id:
    return ""
  import planning_center_form_forward

  if form_id not in planning_center_form_forward.FORMS:
    raise FormProblem("That Planning Center form cannot take this form's answers.")
  missing = sorted(planning_center_form_forward.pdf_fields(form_id) - {field["name"] for field in fields})
  if missing:
    raise FormProblem("The answers cannot go to that Planning Center form: this PDF has no field "
                      + ", ".join(f"“{name}”" for name in missing[:10]) + ". Upload its latest version first.")
  return form_id


def notify_choices() -> list[dict]:
  """The site's open accounts with an email address, to offer as the people emailed when a form is sent in
  ({id, name, email, confirmed, drupal_uid}), by name, else address."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, COALESCE(NULLIF(trim(concat_ws(' ', first_name, last_name)), ''), ''), email,
      email_verified_at IS NOT NULL, drupal_uid FROM users WHERE disabled_at IS NULL AND email IS NOT NULL"""
    ).fetchall()
  people = [
    {"id": row[0], "name": row[1], "email": pii.decrypt(row[2]) or "", "confirmed": row[3], "drupal_uid": row[4]}
    for row in rows
  ]
  people = [person for person in people if person["email"]]
  return sorted(people, key=lambda person: ((person["name"] or person["email"]).lower(), person["id"]))


def _check_notify_user_ids(connection, chosen: list[int] | None) -> None:
  """Refuses a site account that is not on the site."""
  if chosen:
    found = {row[0] for row in connection.execute("SELECT id FROM users WHERE id = ANY(%s)", (chosen,)).fetchall()}
    if set(chosen) - found:
      raise FormProblem("One of the people chosen to be emailed is no longer on the site.")


def group_choices() -> list[dict]:
  """The site's groups and teams to offer on the Edit page ({id, name, kind}), A to Z."""
  from groups import shown_name

  with connect() as connection:
    rows = connection.execute(
      f"SELECT id, {shown_name('member_groups')}, kind FROM member_groups ORDER BY lower(name), id"
    ).fetchall()
  # kind: 'group' or 'team' (migration 135); the Edit page lists the teams under their own heading.
  return [{"id": row[0], "name": row[1], "kind": row[2]} for row in rows]


def may_download(template: dict, user_id: int | None) -> bool:
  """Whether this account (None when nobody is logged in) may have the form: anyone when it is kept to no group,
  else an open account that is a member of one of its groups. A group deleted since leaves no one in it."""
  if not template.get("group_ids"):
    return True
  if user_id is None:
    return False
  with connect() as connection:
    row = connection.execute(
      """SELECT EXISTS (SELECT 1 FROM group_members m JOIN users u ON u.id = m.user_id
      WHERE m.user_id = %s AND m.group_id = ANY(%s) AND u.disabled_at IS NULL)""",
      (user_id, list(template["group_ids"])),
    ).fetchone()
  return bool(row and row[0])


def _check_details(details: dict) -> tuple[str, str, bool | None, bool | None, int | None]:
  if not isinstance(details, dict):
    raise FormProblem("The form's details could not be read.")
  try:
    title = one_line(details.get("title"), "title", TITLE_LIMIT)
  except FormattedTextProblem as problem:
    raise FormProblem(str(problem)) from problem
  description = details.get("description") or ""
  if not isinstance(description, str):
    raise FormProblem("The description could not be read.")
  description = description.replace("\r\n", "\n").strip()
  if len(description) > DESCRIPTION_LIMIT:
    raise FormProblem(f"The description can be at most {DESCRIPTION_LIMIT} characters.")
  if any(ord(character) < 32 and character not in "\n\t" for character in description):
    raise FormProblem("The description has characters that cannot be kept.")
  return title, description, _flag(details, "is_accepting"), _flag(details, "is_public"), _download_days(details)


def check_id(template_id) -> str:
  if not isinstance(template_id, str) or not ID_PATTERN.match(template_id):
    raise FormProblem("The id must be 3 to 50 lowercase letters, digits and hyphens, such as prayer-request.")
  return template_id


def _read_upload(path: Path) -> bytes:
  if not path.is_file():
    raise FormProblem("The uploaded file was not found.")
  if path.stat().st_size > MAX_FILE_BYTES:
    raise FormProblem(f"The PDF is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
  data = path.read_bytes()
  if not data.lstrip(b"\x00\t\r\n ")[:5] == b"%PDF-":
    raise FormProblem("The file is not a PDF.")
  return data


def _store(template_id: str, data: bytes) -> str:
  templates_folder().mkdir(parents=True, exist_ok=True)
  file_name = f"{template_id}-{secrets.token_hex(8)}.pdf"
  temporary = templates_folder() / (file_name + ".part")
  temporary.write_bytes(data)
  temporary.replace(templates_folder() / file_name)
  return file_name


def _remove_unused(connection, file_names: set[str]) -> None:
  """Deletes the files no template and no submission uses any more."""
  for file_name in file_names:
    used = connection.execute(
      "SELECT EXISTS (SELECT 1 FROM api_form_templates WHERE file_name = %s) OR "
      "EXISTS (SELECT 1 FROM api_form_submissions WHERE template_file = %s)",
      (file_name, file_name),
    ).fetchone()[0]
    if not used:
      try:
        template_path(file_name).unlink(missing_ok=True)
      except FormProblem:
        pass


def list_templates(accepting_only: bool = False) -> list[dict]:
  with connect() as connection:
    rows = connection.execute(
      f"SELECT {TEMPLATE_COLUMNS} FROM api_form_templates t {'WHERE t.is_accepting' if accepting_only else ''} "
      "ORDER BY lower(t.title), t.id"
    ).fetchall()
  return [_describe_template(row) for row in rows]


def get_template(template_id: str) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {TEMPLATE_COLUMNS} FROM api_form_templates t WHERE t.id = %s", (template_id,)).fetchone()
  if row is None:
    raise FormProblem("That form was not found.", not_found=True)
  return _describe_template(row)


def template_file(template_id: str) -> Path:
  path = template_path(get_template(template_id)["file_name"])
  if not path.is_file():
    raise FormProblem("That form's file is missing on the server.", not_found=True)
  return path


def upload_template(template_id, upload: Path, original_name: str, details: dict, created_by: str) -> dict:
  """Adds a template, or gives an existing one a new PDF (and its details). Its submissions keep the file they
  were made with."""
  template_id = check_id(template_id)
  title, description, accepting, public, days = _check_details(details)
  group_ids = _group_ids(details)
  notify_uids = _notify_uids(details)
  notify_user_ids = _notify_uids(details, "notify_user_ids")
  link_name = _link_name(details)
  data = _read_upload(upload)
  page_count, fields = read_fields(data)
  planning_center_form_id = _planning_center_form_id(details, fields)
  original_name = " ".join(Path(original_name or "").name.split())[:200]
  file_name = _store(template_id, data)
  try:
    with connect() as connection:
      old = connection.execute("SELECT file_name FROM api_form_templates WHERE id = %s", (template_id,)).fetchone()
      if old is None and connection.execute("SELECT count(*) FROM api_form_templates").fetchone()[0] >= MAX_TEMPLATES:
        raise FormProblem(f"There can be up to {MAX_TEMPLATES} form templates. Delete one first.")
      if old is None and _link_name_taken(connection, template_id, template_id):
        raise FormProblem("Another form already answers to that id in its address. Choose another id.")
      _check_notify_user_ids(connection, notify_user_ids)
      connection.execute(
        """INSERT INTO api_form_templates (id, title, description, file_name, original_name, file_size, page_count, fields,
        is_accepting, is_public, download_days, group_ids, notify_uids, notify_user_ids, created_by, link_name,
        planning_center_form_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, description = EXCLUDED.description,
        file_name = EXCLUDED.file_name, original_name = EXCLUDED.original_name, file_size = EXCLUDED.file_size,
        page_count = EXCLUDED.page_count, fields = EXCLUDED.fields,
        is_accepting = coalesce(%s, api_form_templates.is_accepting),
        is_public = coalesce(%s, api_form_templates.is_public),
        download_days = coalesce(%s, api_form_templates.download_days),
        group_ids = coalesce(%s, api_form_templates.group_ids),
        notify_uids = coalesce(%s, api_form_templates.notify_uids),
        notify_user_ids = coalesce(%s, api_form_templates.notify_user_ids),
        planning_center_form_id = coalesce(%s, api_form_templates.planning_center_form_id), updated_at = now()""",
        (template_id, title, description, file_name, original_name, len(data), page_count, json.dumps(fields),
         True if accepting is None else accepting, bool(public), days or DEFAULT_DOWNLOAD_DAYS, group_ids or [],
         notify_uids or [], notify_user_ids or [], " ".join((created_by or "").split())[:200], template_id,
         planning_center_form_id or "", accepting, public, days, group_ids, notify_uids, notify_user_ids,
         planning_center_form_id),
      )
      if link_name is not None:
        _set_link_name(connection, template_id, link_name)
      if old is not None:
        _remove_unused(connection, {old[0]})
  except Exception:
    (templates_folder() / file_name).unlink(missing_ok=True)
    raise
  return get_template(template_id)


def update_template(template_id: str, details: dict) -> dict:
  """Changes a template's title, description, whether it takes submissions, whether the public may send it in
  from its PDF's Submit button, for how many days a downloaded copy may be sent, which groups may download
  it, who is emailed when one is sent in, the name in its public addresses and the Planning Center form its
  answers go on to; never its file."""
  title, description, accepting, public, days = _check_details(details)
  group_ids = _group_ids(details)
  notify_uids = _notify_uids(details)
  notify_user_ids = _notify_uids(details, "notify_user_ids")
  link_name = _link_name(details)
  planning_center_form_id = None
  if details.get("planning_center_form_id") is not None:
    planning_center_form_id = _planning_center_form_id(details, _current_fields(get_template(template_id)))
  with connect() as connection:
    _check_notify_user_ids(connection, notify_user_ids)
    row = connection.execute(
      """UPDATE api_form_templates SET title = %s, description = %s, is_accepting = coalesce(%s, is_accepting),
      is_public = coalesce(%s, is_public), download_days = coalesce(%s, download_days),
      group_ids = coalesce(%s, group_ids), notify_uids = coalesce(%s, notify_uids),
      notify_user_ids = coalesce(%s, notify_user_ids),
      planning_center_form_id = coalesce(%s, planning_center_form_id), updated_at = now()
      WHERE id = %s RETURNING id""",
      (title, description, accepting, public, days, group_ids, notify_uids, notify_user_ids,
       planning_center_form_id, template_id),
    ).fetchone()
    if row is None:
      raise FormProblem("That form was not found.", not_found=True)
    if link_name is not None:
      _set_link_name(connection, template_id, link_name)
  return get_template(template_id)


def delete_template(template_id: str) -> dict:
  """Deletes a template with all its submissions and files."""
  template = get_template(template_id)
  with connect() as connection:
    files = {row[0] for row in connection.execute(
      "SELECT DISTINCT template_file FROM api_form_submissions WHERE template_id = %s", (template_id,),
    ).fetchall()} | {template["file_name"]}
    connection.execute("DELETE FROM api_form_templates WHERE id = %s", (template_id,))
    _remove_unused(connection, files)
  return template


# --- Submissions ------------------------------------------------------------------------------------------------

def _check_value(field: dict | None, name: str, value):
  """The value as kept: text, or true/false for a checkbox."""
  if field is not None and field["type"] == "checkbox":
    if not isinstance(value, bool):
      raise FormProblem(f"The field “{name}” is a checkbox: send true or false.")
    return value
  if value is None:
    return ""
  if isinstance(value, bool):
    value = "Yes" if value else "No"
  if isinstance(value, (int, float)):
    value = str(value)
  if not isinstance(value, str):
    raise FormProblem(f"The field “{name}” must be text, a number or true/false.")
  if len(value) > MAX_VALUE_CHARACTERS:
    raise FormProblem(f"The field “{name}” can be at most {MAX_VALUE_CHARACTERS} characters.")
  if any(ord(character) < 32 and character not in "\n\t\r" for character in value):
    raise FormProblem(f"The field “{name}” has characters that cannot be kept.")
  if field is not None and field["type"] in ("radio", "choice") and value and field["options"]:
    labels = field.get("labels") or []
    if value not in field["options"] and value in labels:
      value = field["options"][labels.index(value)]
    if value not in field["options"] and not field.get("editable"):
      raise FormProblem(f"The field “{name}” must be one of: " + ", ".join(labels or field["options"]) + ".")
  return value


def _current_fields(template: dict) -> list[dict]:
  """The template's fields; read again from its PDF when they were kept before choice fields had labels (before
  2026-12-16 a list such as State kept only the words shown, "Washington", and refused the "WA" it sends)."""
  fields = template.get("fields") or []
  if any(field.get("type") == "choice" and "labels" not in field for field in fields) and template.get("file_name"):
    try:
      return read_fields(template_path(template["file_name"]).read_bytes())[1]
    except (FormProblem, OSError):
      return fields
  return fields


def check_data(template: dict, data) -> dict:
  """The submitted data, checked against the template's fields (any names when the PDF has none)."""
  if not isinstance(data, dict) or not data:
    raise FormProblem("Send the form's data as an object of field names and values, such as {\"data\": {\"name\": \"Ruth\"}}.")
  fields = {field["name"]: field for field in _current_fields(template)}
  if fields:
    unknown = [name for name in data if name not in fields]
    if unknown:
      raise FormProblem("This form has no field " + ", ".join(f"“{name}”" for name in unknown[:10]) + ". "
                        "Its fields are listed with the form.")
  elif len(data) > MAX_FIELDS:
    raise FormProblem(f"A form can have at most {MAX_FIELDS} fields.")
  checked = {}
  for name, value in data.items():
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
      raise FormProblem("Each field name must be text of up to 200 characters.")
    checked[name] = _check_value(fields.get(name), name, value)
  if len(json.dumps(checked)) > MAX_DATA_CHARACTERS:
    raise FormProblem("The form's data is too large.")
  return checked


def _describe_submission(row) -> dict:
  return {
    "id": row[0], "form_id": row[1], "form_title": row[2], "template_file": row[3],
    "data": json.loads(pii.decrypt(row[4])), "submitted_by": row[5], "submitted_at": row[6].isoformat(),
    "token_id": row[7], "source": row[8], "user_id": row[9],
    "updated_at": row[10].isoformat() if row[10] else None, "updated_by": row[11],
    # Whether it was passed on to a Planning Center form (planning_center_form_forward.py): "" when never meant to be.
    "planning_center_state": row[12], "planning_center_note": row[13],
    "planning_center_at": row[14].isoformat() if row[14] else None,
    # When someone it is sent to last changed it, and whether they are done with it (my_forms.py).
    "office_updated_at": row[15].isoformat() if row[15] else None,
    "done_at": row[16].isoformat() if row[16] else None, "done_by": row[17] or "",
  }


def data_fingerprint(template_id: str, data: dict) -> str:
  """A keyed fingerprint of checked data (pii's lookup key), to find the same form sent in twice without keeping
  the data in the clear."""
  return pii._fingerprint("api-form", template_id + "\n" + json.dumps(data, sort_keys=True))


def submit(template_id: str, data, submitted_by: str, token_id: int | None = None, source: str = "api",
           template: dict | None = None, user_id: int | None = None, checks: bool = True) -> dict:
  """Keeps a submission. user_id: the site account it came from (a copy a logged-in member downloaded), for My forms.
  checks False (an administrator's upload) keeps the data as given, even when the form is not taking submissions.
  The people chosen on the form's Edit page are then emailed about it, in the background
  (form_submission_emails.notify_later)."""
  template = template or get_template(template_id)
  if checks and not template["is_accepting"]:
    raise FormProblem("This form is not taking submissions now.")
  checked = check_data(template, data) if checks else data
  with connect() as connection:
    row = connection.execute(
      """INSERT INTO api_form_submissions (template_id, template_file, data, token_id, submitted_by, source,
      data_fingerprint, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
      (template_id, template["file_name"], pii.encrypt(json.dumps(checked)), token_id,
       " ".join((submitted_by or "").split())[:200], source, data_fingerprint(template_id, checked), user_id),
    ).fetchone()
  submission = get_submission(row[0])
  if template.get("planning_center_form_id"):
    import planning_center_form_forward

    if planning_center_form_forward.will_forward(template):
      # The emails go once Planning Center has answered, since they say whether it took the form.
      planning_center_form_forward.start(
        submission, template["planning_center_form_id"],
        lambda: _email_about(get_submission(submission["id"]), template, wait=True),
      )
      return get_submission(submission["id"])
  _email_about(submission, template)
  return submission


def _email_about(submission: dict, template: dict, wait: bool = False) -> None:
  """Emails the people chosen on the form's Edit page about a submission, in the background unless wait."""
  uids, user_ids = template.get("notify_uids") or [], template.get("notify_user_ids") or []
  if not (uids or user_ids):
    return
  import form_submission_emails

  if wait:
    form_submission_emails.notify({key: value for key, value in submission.items() if key != "data"}, uids, user_ids)
  else:
    form_submission_emails.notify_later(submission, uids, user_ids)


def version_of(submission: dict) -> str:
  """When a submission was last changed, to notice that someone else changed it meanwhile (replace)."""
  return submission["updated_at"] or submission["submitted_at"]


def replace(submission_id: int, data: dict, updated_by: str, template: dict | None = None, checks: bool = True,
            seen_version: str | None = None, from_sender: bool = False) -> dict:
  """Puts checked data in place of a submission's (a form sent in again from its filled-in PDF, public_forms.py, or
  edited on My forms by someone it is sent to, my_forms.py) and emails the people chosen on the form's Edit page that
  it was updated. It is not passed on to Planning Center again, which would then have it twice. checks False takes the
  data as given (checked already). seen_version (version_of) refuses the change when the submission was changed since.
  from_sender: its sender sends it again; any other change is the office's, and the answers as sent are kept beside it
  for the sender to see. A form that was done is to be worked on again."""
  submission = get_submission(submission_id)
  template = template or get_template(submission["form_id"])
  checked = check_data(template, data) if checks else data
  with connect() as connection:
    changed = connection.execute(
      """UPDATE api_form_submissions SET data = %s, data_fingerprint = %s, updated_at = now(), updated_by = %s,
      sent_data = CASE WHEN %s OR office_updated_at IS NOT NULL THEN sent_data ELSE data END,
      office_updated_at = CASE WHEN %s THEN office_updated_at ELSE now() END, done_at = NULL, done_by = NULL
      WHERE id = %s AND (%s::timestamptz IS NULL OR COALESCE(updated_at, submitted_at) = %s::timestamptz)""",
      (pii.encrypt(json.dumps(checked)), data_fingerprint(submission["form_id"], checked),
       " ".join((updated_by or "").split())[:200], from_sender, from_sender, submission_id, seen_version, seen_version),
    ).rowcount
  if not changed:
    raise FormProblem(CHANGED_MEANWHILE)
  submission = get_submission(submission_id)
  _email_about(submission, template)
  return submission


def as_sent(submission: dict) -> dict:
  """A submission as its sender sees it: with the answers they sent, not what the office wrote in it since."""
  if submission["office_updated_at"] is None:
    return submission
  with connect() as connection:
    row = connection.execute("SELECT sent_data FROM api_form_submissions WHERE id = %s", (submission["id"],)).fetchone()
  if row is None or row[0] is None:
    raise FormProblem("The church office has worked on this form since you sent it, so it can't be shown here. "
                      "Please ask the office about it.")
  return submission | {"data": json.loads(pii.decrypt(row[0]))}


def sent_lately(template_id: str, fingerprint: str, hours: int = 24) -> bool:
  """Whether the same data was sent in for this form in the last hours."""
  with connect() as connection:
    return connection.execute(
      """SELECT EXISTS (SELECT 1 FROM api_form_submissions WHERE template_id = %s AND data_fingerprint = %s
      AND submitted_at > now() - make_interval(hours => %s))""",
      (template_id, fingerprint, hours),
    ).fetchone()[0]


def get_submission(submission_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(
      f"SELECT {SUBMISSION_COLUMNS} FROM api_form_submissions s JOIN api_form_templates t ON t.id = s.template_id WHERE s.id = %s",
      (submission_id,),
    ).fetchone()
  if row is None:
    raise FormProblem("That submission was not found.", not_found=True)
  return _describe_submission(row)


def list_submissions(template_id: str | None = None, page: int = 1, per_page: int = SUBMISSIONS_PER_PAGE) -> dict:
  """Newest first, one form's or every form's: {submissions (without their data), total, page, per_page}."""
  per_page = max(1, min(int(per_page), 200))
  page = max(1, int(page))
  where = "WHERE s.template_id = %s" if template_id else ""
  parameters = (template_id,) if template_id else ()
  with connect() as connection:
    total = connection.execute(f"SELECT count(*) FROM api_form_submissions s {where}", parameters).fetchone()[0]
    rows = connection.execute(
      f"""SELECT {SUBMISSION_COLUMNS} FROM api_form_submissions s JOIN api_form_templates t ON t.id = s.template_id
      {where} ORDER BY s.submitted_at DESC, s.id DESC LIMIT %s OFFSET %s""",
      (*parameters, per_page, (page - 1) * per_page),
    ).fetchall()
  submissions = []
  for row in rows:
    submission = _describe_submission(row)
    del submission["data"]
    submissions.append(submission)
  return {"submissions": submissions, "total": total, "page": page, "per_page": per_page}


def delete_submission(submission_id: int) -> dict:
  submission = get_submission(submission_id)
  with connect() as connection:
    connection.execute("DELETE FROM api_form_submissions WHERE id = %s", (submission_id,))
    _remove_unused(connection, {submission["template_file"]})
  return submission


# --- The filled-in PDF ------------------------------------------------------------------------------------------

def _data_page(title: str, data: dict) -> bytes:
  """A page (or more) listing the data, for a template whose PDF has no fields."""
  from reportlab.lib.pagesizes import letter
  from reportlab.lib.styles import getSampleStyleSheet
  from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
  from xml.sax.saxutils import escape

  styles = getSampleStyleSheet()
  output = io.BytesIO()
  rows = [[Paragraph(f"<b>{escape(name)}</b>", styles["BodyText"]),
           Paragraph(escape(str(value)).replace("\n", "<br/>"), styles["BodyText"])] for name, value in data.items()]
  table = Table(rows, colWidths=[160, 340])
  table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.25, "#999999")]))
  SimpleDocTemplate(output, pagesize=letter, title=title).build(
    [Paragraph(escape(title), styles["Heading2"]), Spacer(1, 8), table]
  )
  return output.getvalue()


def fill_fields(writer, values: dict[str, str]) -> None:
  """Fills in the PDF's fields named in values, each only by its whole name. pypdf's update_page_form_field_values also
  takes a name for any field that ends in it, so "phone" filled in "payee.phone" too (2026-12-21: a member's own number
  stood as the payee's on the Benevolence form). It is therefore shown one field's boxes at a time."""
  from pypdf.generic import ArrayObject, NameObject

  for page in writer.pages:
    annotations = page.get("/Annots")
    if annotations is None:
      continue
    widgets = {}
    for reference in annotations.get_object():
      widget = reference.get_object()
      if widget.get("/Subtype") == "/Widget":
        widgets.setdefault(_full_name(widget), []).append(reference)
    kept = page.raw_get("/Annots")
    try:
      for name, value in values.items():
        if name in widgets:
          page[NameObject("/Annots")] = ArrayObject(widgets[name])
          writer.update_page_form_field_values(page, {name: value}, auto_regenerate=False)
    finally:
      page[NameObject("/Annots")] = kept


def _full_name(widget) -> str:
  """A box's field name with those of its parents, as pypdf's get_fields gives it: payee.phone."""
  names = []
  while widget is not None:
    if widget.get("/T"):
      names.append(str(widget["/T"]))
    parent = widget.get("/Parent")
    widget = parent.get_object() if parent is not None else None
  return ".".join(reversed(names))


def button_values_as_names(writer) -> None:
  """Every checkbox and radio group's value written as a PDF name (/yes), as the PDF standard asks. pypdf's
  update_page_form_field_values with auto_regenerate=False stores a radio group's "/yes" as text; Acrobat then finds
  no button for it, and any script reading that field's value stops with "InvalidGetError: Get not possible" (2026-12-17:
  the Benevolence form's Submit buttons did nothing on a filled-in copy)."""
  from pypdf.generic import NameObject

  for page in writer.pages:
    for reference in page.get("/Annots") or []:
      widget = reference.get_object()
      parent = widget.get("/Parent")
      field = parent.get_object() if parent is not None and "/T" not in widget else widget
      value = field.get("/V")
      if field.get("/FT") == "/Btn" and value is not None and not isinstance(value, NameObject):
        field[NameObject("/V")] = NameObject("/" + str(value).lstrip("/"))


def _unlock_fields(writer) -> None:
  """Takes the read-only mark off the PDF's boxes: a form may keep its office part locked for the person sending it in,
  opened by the PDF's own script, which the site does not run."""
  from pypdf.generic import NameObject, NumberObject

  for page in writer.pages:
    annotations = page.get("/Annots")
    for reference in annotations.get_object() if annotations is not None else []:
      box = reference.get_object()
      if box.get("/Subtype") != "/Widget":
        continue
      box[NameObject("/F")] = NumberObject(int(box.get("/F") or 0) & ~64)
      while box is not None:
        if "/Ff" in box:
          box[NameObject("/Ff")] = NumberObject(int(box["/Ff"]) & ~1)
        parent = box.get("/Parent")
        box = parent.get_object() if parent is not None else None


def filled_pdf(submission_id: int, for_editing: bool = False, for_sender: bool = False) -> tuple[bytes, str]:
  """(PDF bytes, file name) of a submission: the template it was made with, its fields filled in. for_editing: to be
  changed on My forms (my_forms.py), so every box is open and it has no hidden id to be sent in by its own button.
  for_sender: the sender's copy, with only what they sent (as_sent)."""
  from pypdf import PdfReader, PdfWriter
  from pypdf.generic import NameObject, BooleanObject

  submission = get_submission(submission_id)
  if for_sender:
    submission = as_sent(submission)
  path = template_path(submission["template_file"])
  if not path.is_file():
    raise FormProblem("The form's file is missing on the server.", not_found=True)
  reader = PdfReader(str(path))
  if reader.is_encrypted:
    reader.decrypt("")
  writer = PdfWriter(clone_from=reader)
  fields = reader.get_fields() or {}
  data = submission["data"]
  if fields:
    values = {}
    for name, value in data.items():
      field = fields.get(name)
      if field is None:
        continue
      if isinstance(value, bool):
        states = [str(state) for state in (field.get("/_States_") or []) if str(state) != "/Off"]
        values[name] = (states[0] if states else "/Yes") if value else "/Off"
      elif field.get("/FT") == "/Btn":
        values[name] = "/" + str(value) if value else "/Off"
      else:
        values[name] = str(value)
    fill_fields(writer, values)
    button_values_as_names(writer)
    # The fields' own pictures are used, not redrawn by the viewer: pypdf draws each text box it fills, and the
    # buttons have their ticked pictures. With NeedAppearances on (the Benevolence form had it), some viewers drew no
    # radio answer at all (2026-12-17: "No, thank you" did not show), so it is turned off even when the form sets it.
    writer._root_object["/AcroForm"][NameObject("/NeedAppearances")] = BooleanObject(False)
    if for_editing:
      _unlock_fields(writer)
  else:
    for page in PdfReader(io.BytesIO(_data_page(submission["form_title"], data))).pages:
      writer.add_page(page)
  output = io.BytesIO()
  writer.write(output)
  content = output.getvalue()
  if fields and not for_editing:
    # Its Submit button sends it in again in place of this submission (public_forms.replacing_copy; 2026-12-17).
    import public_forms

    content = public_forms.replacing_copy(submission, content, is_sender=for_sender)
  return content, f"{submission['form_id']}-{submission['id']}.pdf"
