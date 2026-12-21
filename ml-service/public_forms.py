"""Forms sent in from the PDF's own Submit button, with no API token (added 2026-12-16 at the owner's request).

A PDF reader's Submit action (Adobe Acrobat and Reader, and others that follow the PDF standard) cannot send JSON or
an Authorization header, so it cannot use the token-protected POST /v1/forms/{id}/submissions. A template marked
public on the Drupal "API forms" page takes them here instead, at

  POST /api/v1/public/forms/{form_id}/submissions

(api_forms.public_submit_url gives the full address, which goes in the Submit button's URL). The reader may send the
form as any of the four formats its Submit action offers: the whole PDF, XFDF, FDF or HTML (form encoding). Only the
template's own fields are kept; anything else the reader sends (buttons, fields added later) is left out.

There is no token, so the form must come from a copy downloaded from the site (added the same day at the owner's
request): GET /api/v1/public/forms/{form_id}/form.pdf stamps each copy with a hidden, read-only field (KEY_FIELD) holding
a random id, kept only as a SHA-256 in api_form_download_keys. A form sent in is taken only with the id of a copy of
that form, once, within the form's download_days of its download (set on its Edit page, 7 to start); the same data sent again with a used id is answered as received.
Anyone can still download a copy and send it, but each copy sends one form, and posting made-up data straight to the
address without a copy is refused. The Submit action must send every field (Acrobat's default), or at least KEY_FIELD.
Downloads are counted too (PER_VISITOR_DOWNLOADS an hour from one address for each form). Besides that:
  - only a template marked public, taking forms, with fields of its own; any other id answers "not found";
  - at most 20 MB a request (nginx too), and the usual limits on each value and on the whole data;
  - at most PER_VISITOR_SHORT forms in ten minutes and PER_VISITOR_DAY a day from one address, and PER_FORM_DAY a
    day for each form from everyone (kept in memory; a restart clears them; nginx adds 3 a minute per address);
  - nothing filled in is refused, and so is text with more than MOST_LINKS web addresses (link spam);
The sender's address is used only for the counts, as a keyed hash in memory; it is never stored or logged, and
neither is the data (which api_forms keeps encrypted).

The answer: a reader that sent the PDF, XFDF or FDF gets an FDF whose /Status message it shows in a box (Acrobat's
way of answering a Submit), with HTTP 200 even when the form was refused, since a reader shows nothing useful for an
error status. HTML form encoding gets a small HTML page with the real status.
"""

import hashlib
import hmac
import io
import re
import secrets
import threading
import time
from html import escape
from urllib.parse import parse_qs

import api_forms
import form_prefill
from api_forms import FormProblem

MAX_BODY_BYTES = 20 * 1024 * 1024
PER_VISITOR_SHORT = 5
SHORT_SECONDS = 10 * 60
PER_VISITOR_DAY = 20
PER_FORM_DAY = 500
DAY_SECONDS = 24 * 60 * 60
MOST_LINKS = 5
KEY_FIELD = "fsb_download_id"
PER_VISITOR_DOWNLOADS = 30
DOWNLOAD_SECONDS = 60 * 60
# How long a submission's filled-in PDF may be sent in again to replace it (replacing_copy).
REPLACING_DAYS = 90
NOT_A_COPY = "This copy of the form was not downloaded from our site, or it has expired. Please download the form again, fill it in and send it."
OUTDATED_COPY = ("Not saved: this form was changed since your copy of it was made, and your copy would overwrite the "
                 "changes. Please open the newest copy and make your changes in it.")
OFFICE_HAS_IT = ("Not saved: the church office is already working on this form, so it can't be changed by sending it "
                 "again. Please ask the office to change it.")
SUBMITTED_BY = "The public (the PDF's Submit button)"
LINK_PATTERN = re.compile(r"https?://|www\.", re.IGNORECASE)
OFF_VALUES = {"", "off", "no", "false", "0"}

_secret = secrets.token_bytes(32)
_lock = threading.Lock()
_visitor_times: dict[str, list[float]] = {}
_form_times: dict[str, list[float]] = {}
_download_times: dict[str, list[float]] = {}


class PublicFormProblem(Exception):
  """The form was not taken; the text says why, in words for the person who filled it in. status: the HTTP status
  for an HTML answer."""

  def __init__(self, message: str, status: int = 422, log_reason: str | None = None):
    super().__init__(message)
    self.status = status
    # What the log may say: the message, unless it could hold the person's answers.
    self.log_reason = message if log_reason is None else log_reason


def forget_counts() -> None:
  with _lock:
    _visitor_times.clear()
    _form_times.clear()
    _download_times.clear()


# --- Reading what the reader sent -------------------------------------------------------------------------------

def _value_text(value) -> str | list[str]:
  """A field's value as text (a name such as /Yes without its slash), or a list of them for a list box."""
  if value is None:
    return ""
  if isinstance(value, (list, tuple)):
    return [_value_text(item) for item in value]
  text = str(value)
  return text[1:] if text.startswith("/") else text


def _read_pdf(body: bytes) -> dict:
  from pypdf import PdfReader
  from pypdf.errors import PdfReadError

  try:
    reader = PdfReader(io.BytesIO(body), strict=False)
    if reader.is_encrypted and not reader.decrypt(""):
      raise PublicFormProblem("The PDF that was sent is locked with a password.")
    fields = reader.get_fields() or {}
  except PublicFormProblem:
    raise
  except (PdfReadError, ValueError, KeyError, TypeError, OSError, RecursionError) as error:
    raise PublicFormProblem("The PDF that was sent could not be read.") from error
  return {name: _value_text(field.get("/V")) for name, field in fields.items() if field.get("/V") is not None}


class _FdfObjects:
  """Just enough of a PDF reader for pypdf's read_object to resolve the references inside an FDF."""

  def __init__(self, body: bytes):
    from pypdf.generic import read_object

    self.objects = {}
    for match in re.finditer(rb"(\d+)\s+(\d+)\s+obj\b", body):
      position = match.end()
      while body[position:position + 1] in (b" ", b"\r", b"\n", b"\t", b"\x0c"):
        position += 1
      stream = io.BytesIO(body)
      stream.seek(position)
      self.objects[int(match.group(1))] = read_object(stream, self)

  def get_object(self, reference):
    return self.objects.get(reference if isinstance(reference, int) else reference.idnum)


def _read_fdf(body: bytes) -> dict:
  from pypdf.errors import PdfReadError

  try:
    objects = _FdfObjects(body)
    trailer = re.search(rb"/Root\s+(\d+)\s+\d+\s+R", body)
    root = objects.get_object(int(trailer.group(1))) if trailer else objects.get_object(1)
    fields = root["/FDF"]["/Fields"]
  except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, OSError, RecursionError) as error:
    raise PublicFormProblem("The FDF that was sent could not be read.") from error
  values: dict = {}

  def walk(items, prefix: str, depth: int) -> None:
    if depth > 20:
      return
    for item in items or []:
      item = item.get_object() if hasattr(item, "get_object") else item
      if item is None or not hasattr(item, "get"):
        continue
      name = str(item.get("/T", ""))
      full_name = f"{prefix}.{name}" if prefix and name else (name or prefix)
      if item.get("/Kids"):
        walk(item.get("/Kids"), full_name, depth + 1)
      elif full_name and item.get("/V") is not None:
        values[full_name] = _value_text(item.get("/V"))

  walk(fields, "", 0)
  return values


def _read_xfdf(body: bytes) -> dict:
  from defusedxml import ElementTree
  from defusedxml.common import DefusedXmlException

  try:
    root = ElementTree.fromstring(body)
  except (ElementTree.ParseError, DefusedXmlException, ValueError) as error:
    raise PublicFormProblem("The XFDF that was sent could not be read.") from error

  def local(tag) -> str:
    return str(tag).rsplit("}", 1)[-1]

  values: dict = {}

  def walk(element, prefix: str, depth: int) -> None:
    if depth > 20:
      return
    for child in element:
      if local(child.tag) == "fields":
        walk(child, prefix, depth + 1)
      elif local(child.tag) == "field":
        name = child.get("name") or ""
        full_name = f"{prefix}.{name}" if prefix and name else (name or prefix)
        found = [(value.text or "") for value in child if local(value.tag) == "value"]
        if found:
          values[full_name] = found[0] if len(found) == 1 else found
        walk(child, full_name, depth + 1)

  walk(root, "", 0)
  return values


def _read_html_form(body: bytes) -> dict:
  try:
    parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=2000, strict_parsing=False)
  except (UnicodeDecodeError, ValueError) as error:
    raise PublicFormProblem("The form that was sent could not be read.") from error
  return {name: (found[0] if len(found) == 1 else found) for name, found in parsed.items()}


def kind_of(body: bytes, content_type: str) -> str:
  """pdf, fdf, xfdf or html: what the reader sent, by its first bytes (the Content-Type is only a hint)."""
  start = body.lstrip(b"\x00\t\r\n \xef\xbb\xbf")[:200]
  if start.startswith(b"%PDF-"):
    return "pdf"
  if start.startswith(b"%FDF-"):
    return "fdf"
  if start.startswith(b"<") and (b"xfdf" in start.lower() or "xfdf" in (content_type or "").lower()):
    return "xfdf"
  return "html"


def read(body: bytes, content_type: str) -> tuple[str, dict]:
  kind = kind_of(body, content_type)
  readers = {"pdf": _read_pdf, "fdf": _read_fdf, "xfdf": _read_xfdf, "html": _read_html_form}
  return kind, readers[kind](body)


# --- Turning it into the template's data ------------------------------------------------------------------------

def to_data(template: dict, values: dict) -> dict:
  """Only the template's fields: a checkbox ticked or not (one not sent is unticked, as a reader leaves it out),
  a radio or choice its value ("Off" for none), text as text."""
  data = {}
  for field in template["fields"]:
    name = field["name"]
    value = values.get(name)
    if field["type"] == "checkbox":
      data[name] = value is not None and not isinstance(value, list) and value.strip().lower() not in OFF_VALUES
      continue
    if value is None:
      continue
    if isinstance(value, list):
      value = ", ".join(item for item in value if isinstance(item, str))
    if field["type"] in ("radio", "choice") and value.strip().lower() == "off":
      value = ""
    data[name] = value.replace("\r\n", "\n").replace("\r", "\n")
  return data


_presets: dict[str, dict] = {}


def _template_presets(template: dict) -> dict:
  """The values the template PDF itself has filled in already (a choice or radio set in advance),
  read once for each template file."""
  file_name = template.get("file_name")
  if not file_name:
    return {}
  with _lock:
    if file_name in _presets:
      return _presets[file_name]
  try:
    presets = to_data(template, _read_pdf(api_forms.template_path(file_name).read_bytes()))
  except (PublicFormProblem, OSError):
    presets = {}
  with _lock:
    _presets[file_name] = presets
  return presets


def _is_empty(data: dict, presets: dict | None = None) -> bool:
  """True when nothing was filled in: no value, or only the values the template came with."""
  presets = presets or {}

  def filled(name: str, value) -> bool:
    if value is True:
      return presets.get(name) is not True
    if isinstance(value, str) and value.strip():
      preset = presets.get(name)
      return not (isinstance(preset, str) and preset.strip() == value.strip())
    return False

  return not any(filled(name, value) for name, value in data.items())


# --- The counts ---------------------------------------------------------------------------------------------------

def _visitor_key(address: str, form_id: str) -> str:
  return hmac.new(_secret, f"{form_id}\n{address}".encode("utf-8"), hashlib.sha256).hexdigest()


def _count(form_id: str, address: str, now: float) -> None:
  """Counts this form from this address, or refuses when there were too many."""
  key = _visitor_key(address, form_id)
  with _lock:
    for times in list(_visitor_times.values()) + list(_form_times.values()):
      times[:] = [moment for moment in times if now - moment < DAY_SECONDS]
    for stale in [key for key, times in _visitor_times.items() if not times]:
      del _visitor_times[stale]
    visitor = _visitor_times.setdefault(key, [])
    form = _form_times.setdefault(form_id, [])
    if sum(1 for moment in visitor if now - moment < SHORT_SECONDS) >= PER_VISITOR_SHORT or len(visitor) >= PER_VISITOR_DAY:
      raise PublicFormProblem("Too many forms were sent from here. Please try again later.", status=429)
    if len(form) >= PER_FORM_DAY:
      raise PublicFormProblem("This form has had as many as it can take today. Please try again tomorrow.", status=429)
    visitor.append(now)
    form.append(now)


def _count_download(form_id: str, address: str, now: float) -> None:
  key = _visitor_key(address, "download\n" + form_id)
  with _lock:
    for stale in [key for key, times in _download_times.items() if not [moment for moment in times if now - moment < DOWNLOAD_SECONDS]]:
      del _download_times[stale]
    times = _download_times.setdefault(key, [])
    times[:] = [moment for moment in times if now - moment < DOWNLOAD_SECONDS]
    if len(times) >= PER_VISITOR_DOWNLOADS:
      raise PublicFormProblem("Too many copies were downloaded from here. Please try again later.", status=429)
    times.append(now)


# --- The hidden id of each copy downloaded ----------------------------------------------------------------------

def _key_hash(key: str) -> str:
  return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _stamp(path, key: str, values: dict[str, str] | None = None, need_appearances: bool = True) -> bytes:
  """The template's PDF (path, or the bytes of a PDF) with a hidden, read-only text field KEY_FIELD holding key, and
  its fields named in values filled in with them (the member's own details, form_prefill.py), leaving out read-only
  ones. need_appearances False keeps the PDF's own pictures of its answers (a filled-in copy, api_forms.filled_pdf)."""
  from pypdf import PdfReader, PdfWriter
  from pypdf.generic import ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

  reader = PdfReader(io.BytesIO(path) if isinstance(path, bytes) else str(path))
  writer = PdfWriter(clone_from=reader)
  if values:
    found = reader.get_fields() or {}
    values = {name: form_prefill.fitted(name, value, found[name].get("/MaxLen")) for name, value in values.items()
              if name in found and not int(found[name].get("/Ff") or 0) & 1}
    api_forms.fill_fields(writer, values)
  api_forms.button_values_as_names(writer)
  page = writer.pages[0]
  field = DictionaryObject({
    NameObject("/FT"): NameObject("/Tx"),
    NameObject("/T"): TextStringObject(KEY_FIELD),
    NameObject("/V"): TextStringObject(key),
    NameObject("/Ff"): NumberObject(1),  # read-only
    NameObject("/Type"): NameObject("/Annot"),
    NameObject("/Subtype"): NameObject("/Widget"),
    NameObject("/Rect"): ArrayObject([FloatObject(0), FloatObject(0), FloatObject(0), FloatObject(0)]),
    NameObject("/F"): NumberObject(2 | 32),  # hidden, not viewable
    NameObject("/P"): page.indirect_reference,
  })
  reference = writer._add_object(field)
  annotations = page.get("/Annots")
  annotations = annotations.get_object() if annotations is not None else None
  if annotations is None:
    annotations = ArrayObject()
    page[NameObject("/Annots")] = annotations
  annotations.append(reference)
  root = writer._root_object
  if "/AcroForm" not in root:
    root[NameObject("/AcroForm")] = DictionaryObject({NameObject("/Fields"): ArrayObject()})
  form = root["/AcroForm"].get_object()
  if "/Fields" not in form:
    form[NameObject("/Fields")] = ArrayObject()
  form["/Fields"].get_object().append(reference)
  form[NameObject("/NeedAppearances")] = BooleanObject(need_appearances)
  output = io.BytesIO()
  writer.write(output)
  return output.getvalue()


def visitor(session_token: str | None) -> int | None:
  """The id of the account logged in with the site's session cookie, or None when nobody is."""
  import accounts

  user = accounts.user_for_token(session_token) if session_token else None
  return user["id"] if user else None


def download(form_id: str, address: str, now: float | None = None, session_token: str | None = None) -> tuple[bytes, str]:
  """(the PDF, its file name): a copy of a public form stamped with a new hidden id, good for the form's
  download_days. A form kept to some groups goes only to a visitor logged in on the site who is in one of them. A
  logged-in visitor is recorded with the copy, so the form they send in shows on their My forms (my_forms.py)."""
  template = public_template(form_id)
  form_id = template["id"]
  user_id = visitor(session_token)
  if template["group_ids"]:
    if user_id is None:
      raise PublicFormProblem("This form is for members of the church only. Please log in on the site, then "
                              "download it again.", status=403)
    if not api_forms.may_download(template, user_id):
      raise PublicFormProblem("This form is not offered to your account. Please ask the church office.", status=403)
  _count_download(form_id, address or "unknown", time.time() if now is None else now)
  key = secrets.token_urlsafe(24)
  # A member logged in gets a copy with their own details filled in (form_prefill.py; 2026-12-17).
  prefill = form_prefill.for_member(template["fields"], user_id) if user_id is not None else {}
  content = _stamp(api_forms.template_path(template["file_name"]), key, prefill)
  with api_forms.connect() as connection:
    connection.execute("DELETE FROM api_form_download_keys WHERE expires_at < now() - interval '30 days'")
    connection.execute(
      """INSERT INTO api_form_download_keys (template_id, key_hash, expires_at, user_id)
      VALUES (%s, %s, now() + make_interval(days => %s), %s)""",
      (form_id, _key_hash(key), template["download_days"], user_id),
    )
  return content, f"{template['link_name']}.pdf"


def _claim(form_id: str, key, fingerprint: str) -> tuple[int | None, bool, int | None, dict | None]:
  """(the key's row id, False, the member who downloaded the copy or None, None) once claimed for this form; (None,
  True, None, None) when it was used already for the same data; (the key's row id, False, its member, {id: the
  submission to replace, fingerprint: the answers this copy was made from or last sent, is_sender}) when a copy that was sent in already, or a submission's filled-in PDF, is sent with other answers and
  has not expired (the owner's rule, 2026-12-17: a form sent in again replaces the earlier one); else a
  PublicFormProblem."""
  if not isinstance(key, str) or not key.strip():
    raise PublicFormProblem(NOT_A_COPY, status=403)
  with api_forms.connect() as connection:
    row = connection.execute(
      """UPDATE api_form_download_keys SET used_at = now(), data_fingerprint = %s
      WHERE key_hash = %s AND template_id = %s AND used_at IS NULL AND expires_at > now() RETURNING id, user_id""",
      (fingerprint, _key_hash(key.strip()), form_id),
    ).fetchone()
    if row:
      return row[0], False, row[1], None
    used = connection.execute(
      """SELECT id, data_fingerprint, submission_id, user_id, expires_at > now(), is_sender FROM api_form_download_keys
      WHERE key_hash = %s AND template_id = %s AND used_at IS NOT NULL""",
      (_key_hash(key.strip()), form_id),
    ).fetchone()
  if used and used[1] == fingerprint:
    return None, True, None, None
  if used and used[2] is not None and used[4]:
    return used[0], False, used[3], {"id": used[2], "fingerprint": used[1], "is_sender": used[5]}
  if used:
    raise PublicFormProblem("This copy of the form was sent in already. Please download the form again to send another.", status=403)
  raise PublicFormProblem(NOT_A_COPY, status=403)


def replacing_copy(submission: dict, content: bytes, is_sender: bool = False) -> bytes:
  """A submission's filled-in PDF (content) with a hidden id that lets its Submit button send it in again in place of
  that submission, for REPLACING_DAYS (staff fill in the ministry part and press Submit; 2026-12-17). Only for a
  form whose Submit button the site takes (marked public); else the PDF as it is. Whoever has the copy may replace
  the submission: it comes encrypted to the people chosen to get it, or from the admin site. Only a copy with the submission's
  latest answers may (_replace). is_sender: the copy is for the person who sent the form in."""
  try:
    template = api_forms.get_template(submission["form_id"])
  except FormProblem:
    return content
  if not template.get("is_public"):
    return content
  key = secrets.token_urlsafe(24)
  stamped = _stamp(content, key, need_appearances=False)
  with api_forms.connect() as connection:
    connection.execute(
      """INSERT INTO api_form_download_keys (template_id, key_hash, expires_at, user_id, used_at, submission_id,
      data_fingerprint, is_sender) VALUES (%s, %s, now() + make_interval(days => %s), %s, now(), %s, %s, %s)""",
      (submission["form_id"], _key_hash(key), REPLACING_DAYS, submission.get("user_id") if is_sender else None,
       submission["id"],
       api_forms.data_fingerprint(submission["form_id"], submission["data"]), is_sender),
    )
  return stamped


def _release(key_id: int) -> None:
  with api_forms.connect() as connection:
    connection.execute("UPDATE api_form_download_keys SET used_at = NULL, data_fingerprint = NULL WHERE id = %s", (key_id,))


def _record(key_id: int, submission_id: int) -> None:
  with api_forms.connect() as connection:
    connection.execute("UPDATE api_form_download_keys SET submission_id = %s WHERE id = %s", (submission_id, key_id))


# --- Taking a form ------------------------------------------------------------------------------------------------

def public_template(form_id: str) -> dict:
  """The template named in a public address (its link name, a link name it had before, or its id), if the public
  may send it in; else "not found" (whether it exists is not given away)."""
  try:
    template = api_forms.find_by_link_name(form_id)
  except FormProblem as problem:
    raise PublicFormProblem("This form was not found.", status=404) from problem
  if not template["is_public"] or not template["fields"]:
    raise PublicFormProblem("This form was not found.", status=404)
  if not template["is_accepting"]:
    raise PublicFormProblem("This form is not taking submissions now.", status=409)
  return template


def _key_owner(form_id: str, key) -> int | None:
  """The member who downloaded the copy with this hidden id, if any; none for a copy made for the office."""
  if not isinstance(key, str) or not key.strip():
    return None
  with api_forms.connect() as connection:
    row = connection.execute(
      "SELECT user_id FROM api_form_download_keys WHERE key_hash = %s AND template_id = %s AND is_sender",
      (_key_hash(key.strip()), form_id),
    ).fetchone()
  return row[0] if row else None


def take(form_id: str, body: bytes, content_type: str, address: str, now: float | None = None,
         source: str = "public", submitted_by: str = SUBMITTED_BY) -> tuple[str, dict]:
  """(kind sent, {submission_id or None, duplicate, title, user_id}) for a form sent in from a PDF's Submit button
  (source "public"), or a PublicFormProblem. (Members no longer upload copies on My forms: since 2026-12-17 only
  administrators do, through admin_upload.)

  The member the form belongs to (whoever downloaded the copy while logged in) is sent a note that it came in
  (form_receipts.py). A copy sent from its Submit button and refused tells them too, with the reason, since the PDF
  reader may have hidden the site's reply."""
  if len(body) > MAX_BODY_BYTES:
    raise PublicFormProblem("What was sent is too large.", status=413)
  if not body:
    raise PublicFormProblem("Nothing was sent.")
  template = public_template(form_id)
  form_id = template["id"]
  kind, values = read(body, content_type)
  try:
    result = _take(template, values, address, now, source, submitted_by)
  except PublicFormProblem as problem:
    if source == "public" and problem.status in (403, 409, 422):
      import form_receipts

      form_receipts.tell_later(_key_owner(form_id, values.get(KEY_FIELD)), template["title"], False, str(problem))
    raise
  if not result["duplicate"] and not result.get("replaced"):
    import form_receipts

    form_receipts.tell_later(result["user_id"], template["title"], True)
  return kind, result


def _replace(replacing: dict, checked: dict, submitted_by: str, template: dict) -> dict:
  """Puts the answers of a copy sent in again in place of its submission's, unless the submission was changed since
  the copy was made or last sent (the owner's rule, 2026-12-21: an older copy never overwrites newer answers)."""
  try:
    submission = api_forms.get_submission(replacing["id"])
    if api_forms.data_fingerprint(submission["form_id"], submission["data"]) != replacing["fingerprint"]:
      by_office = replacing["is_sender"] and submission["office_updated_at"] is not None
      raise PublicFormProblem(OFFICE_HAS_IT if by_office else OUTDATED_COPY, status=409)
    return api_forms.replace(replacing["id"], checked, submitted_by, template,
                             seen_version=api_forms.version_of(submission), from_sender=replacing["is_sender"])
  except FormProblem as problem:
    if str(problem) == api_forms.CHANGED_MEANWHILE:
      raise PublicFormProblem(OUTDATED_COPY, status=409) from problem
    raise PublicFormProblem(str(problem), log_reason="The form could not be saved.") from problem


def _take(template: dict, values: dict, address: str, now: float | None, source: str, submitted_by: str) -> dict:
  form_id = template["id"]
  data = to_data(template, values)
  if _is_empty(data, _template_presets(template)):
    raise PublicFormProblem("Nothing was filled in. Please fill in the form and send it again.")
  links = sum(len(LINK_PATTERN.findall(value)) for value in data.values() if isinstance(value, str))
  if links > MOST_LINKS:
    raise PublicFormProblem("The form has too many web addresses in it to be taken.")
  try:
    checked = api_forms.check_data(template, data)
  except FormProblem as problem:
    raise PublicFormProblem(str(problem), log_reason="The answers did not pass the form's checks.") from problem
  _count(form_id, address or "unknown", time.time() if now is None else now)
  fingerprint = api_forms.data_fingerprint(form_id, checked)
  key_id, used_already, user_id, replacing = _claim(form_id, values.get(KEY_FIELD), fingerprint)
  if used_already:
    return {"submission_id": None, "duplicate": True, "title": template["title"], "user_id": user_id}
  if replacing is not None:
    submission = _replace(replacing, checked, submitted_by, template)
    with api_forms.connect() as connection:
      connection.execute("UPDATE api_form_download_keys SET data_fingerprint = %s WHERE id = %s", (fingerprint, key_id))
    return {"submission_id": submission["id"], "duplicate": False, "replaced": True, "title": template["title"],
            "user_id": user_id}
  try:
    submission = api_forms.submit(form_id, checked, submitted_by, None, source=source, template=template,
                                  user_id=user_id)
  except FormProblem as problem:
    _release(key_id)
    raise PublicFormProblem(str(problem), log_reason="The form could not be saved.") from problem
  except Exception:
    _release(key_id)
    raise
  _record(key_id, submission["id"])
  return {"submission_id": submission["id"], "duplicate": False, "title": template["title"], "user_id": user_id}


# --- The answers ----------------------------------------------------------------------------------------------------

def _pdf_string(text: str) -> str:
  """Text for an FDF string: plain ASCII (readers differ on anything else), with \\, ( and ) escaped."""
  text = (text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
          .replace("\u2013", "-").replace("\u2014", "-"))
  text = text.encode("ascii", "replace").decode("ascii")
  return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\r", " ").replace("\n", " ")


def fdf_answer(message: str) -> bytes:
  """An FDF whose /Status the reader shows in a box."""
  return (
    "%FDF-1.2\n1 0 obj\n<< /FDF << /Status (" + _pdf_string(message) + ") >> >>\nendobj\n"
    "trailer\n<< /Root 1 0 R >>\n%%EOF\n"
  ).encode("ascii")


def html_answer(title: str, message: str) -> str:
  return (
    "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"robots\" content=\"noindex\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    f"<title>{escape(title)}</title><style>body{{font-family:Georgia,serif;max-width:36rem;margin:3rem auto;"
    "padding:0 1rem;line-height:1.5}}</style></head>"
    f"<body><h1>{escape(title)}</h1><p>{escape(message)}</p></body></html>"
  )


def thanks(result: dict) -> str:
  if result["duplicate"]:
    return f"Thank you. “{result['title']}” was received already."
  if result.get("replaced"):
    return f"Thank you. “{result['title']}” was updated."
  return f"Thank you. “{result['title']}” was received."


# --- An administrator's upload ------------------------------------------------------------------------------------

def admin_upload(form_id: str, body: bytes, uploaded_by: str) -> dict:
  """Keeps a filled-in PDF an administrator uploaded on the API forms page (one a person saved but could not send):
  only the form's fields, with none of the checks a copy from the public meets (hidden id, expiry, counts, empty,
  links, the form's own checks, taking forms). A hidden id of this form, if the copy has one, ties it to the member
  who downloaded it (My forms) and marks that copy as sent in. Refused only when it is not a PDF or holds none of the
  form's fields (the wrong form)."""
  template = api_forms.get_template(form_id)
  if len(body) > MAX_BODY_BYTES:
    raise PublicFormProblem("The file is too large.", status=413)
  if kind_of(body, "application/pdf") != "pdf":
    raise PublicFormProblem("That file is not a PDF. Please choose the filled-in PDF of the form.")
  values = _read_pdf(body)
  names = {field["name"] for field in template["fields"]}
  if names and not names & set(values):
    raise PublicFormProblem("This PDF has none of the form's fields. Is it a copy of another form?")
  data = to_data(template, values)
  key = values.get(KEY_FIELD)
  user_id = _key_owner(form_id, key)
  submission = api_forms.submit(form_id, data, f"{' '.join((uploaded_by or 'an administrator').split())} (uploaded on the Forms page)",
                                source="admin", template=template, user_id=user_id, checks=False)
  if isinstance(key, str) and key.strip():
    with api_forms.connect() as connection:
      connection.execute(
        """UPDATE api_form_download_keys SET used_at = COALESCE(used_at, now()),
        data_fingerprint = CASE WHEN submission_id IS NULL THEN %s ELSE data_fingerprint END,
        submission_id = COALESCE(submission_id, %s) WHERE key_hash = %s AND template_id = %s""",
        (api_forms.data_fingerprint(form_id, submission["data"]), submission["id"], _key_hash(key.strip()), form_id),
      )
  if user_id:
    import form_receipts

    form_receipts.tell_later(user_id, template["title"], True)
  return submission
