"""Tests for sending a form in from My forms (an uploaded copy, or filled in on the site), the layout of a form's
fields for the site (form_layout.py) and the note to the member when a form comes in or is refused
(form_receipts.py). They use the real tables, only their own rows (form ids starting api-test-)."""

import io

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

import api_forms
import form_layout
import form_receipts
import public_forms
from tests.test_external_api import form_pdf
from tests.test_public_forms import (  # noqa: F401 (the fixtures are used by name)
  ADDRESS, DOWNLOAD, MEMBERS_DOMAIN, client, make_group, member_client, members, own_rows, public_form, submissions,
)


def labelled_pdf(path):
  """A form whose words are printed beside its fields, one with a tooltip and one marked required."""
  page = canvas.Canvas(str(path))
  page.drawString(50, 800, "Help request")
  page.drawString(50, 765, "Your name*:")
  page.acroForm.textfield(name="applicant.full_name", x=130, y=760, width=200, height=20)
  page.drawString(50, 725, "Amount:")
  page.acroForm.textfield(name="request.amount", x=130, y=720, width=100, height=20, tooltip="How much is needed")
  page.acroForm.checkbox(name="request.urgent", x=50, y=680, size=14, fieldFlags="")
  page.drawString(70, 683, "It is urgent")
  page.acroForm.textfield(name="request.reason", x=130, y=640, width=200, height=20, fieldFlags="required")
  page.drawString(50, 645, "Why:")
  page.save()
  return path


def copy_of(member, values: dict) -> bytes:
  """A copy the member downloads and fills in."""
  copy = member.get(DOWNLOAD)
  assert copy.status_code == 200
  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(copy.content)))
  writer.update_page_form_field_values(writer.pages[0], values, auto_regenerate=False)
  output = io.BytesIO()
  writer.write(output)
  return output.getvalue()


@pytest.fixture
def notes(monkeypatch):
  """The notes the members would be sent, instead of sending them."""
  sent = []
  monkeypatch.setattr(form_receipts, "tell_later", lambda user_id, title, received, reason="": sent.append(
    (user_id, title, received, reason)) if user_id else None)
  return sent


def test_the_fields_are_laid_out_with_the_words_beside_them(tmp_path):
  data = labelled_pdf(tmp_path / "help.pdf").read_bytes()
  _, fields = api_forms.read_fields(data)
  laid_out = form_layout.layout(data, fields)
  assert [field["name"] for field in laid_out] == [
    "applicant.full_name", "request.amount", "request.urgent", "request.reason",
  ]
  by_name = {field["name"]: field for field in laid_out}
  assert by_name["applicant.full_name"]["label"] == "Your name" and by_name["applicant.full_name"]["required"]
  assert by_name["applicant.full_name"]["section"] == "Applicant"
  assert by_name["request.amount"]["label"] == "How much is needed" and not by_name["request.amount"]["required"]
  assert by_name["request.urgent"]["label"] == "It is urgent" and not by_name["request.urgent"]["required"]
  assert by_name["request.reason"]["label"] == "Why" and by_name["request.reason"]["required"]
  assert form_layout.readable("contactPayee") == "Contact payee"
  assert form_layout.readable("full_name") == "Full name"


def test_a_read_only_box_is_never_required_even_when_its_words_end_in_a_star(tmp_path):
  page = canvas.Canvas(str(tmp_path / "office.pdf"))
  page.drawString(50, 765, "Your name*:")
  page.acroForm.textfield(name="applicant.full_name", x=130, y=760, width=200, height=20)
  page.drawString(50, 725, "Case number*:")
  page.acroForm.textfield(name="office.case_number", x=130, y=720, width=100, height=20, fieldFlags="readOnly")
  page.save()
  data = (tmp_path / "office.pdf").read_bytes()
  _, fields = api_forms.read_fields(data)
  by_name = {field["name"]: field for field in form_layout.layout(data, fields)}
  assert by_name["applicant.full_name"]["required"]
  assert by_name["office.case_number"]["label"] == "Case number"
  assert not by_name["office.case_number"]["required"]


def test_a_list_that_sends_short_values_takes_them_and_the_words_it_shows(tmp_path, monkeypatch):
  page = canvas.Canvas(str(tmp_path / "state.pdf"))
  page.drawString(50, 705, "State*:")
  page.acroForm.choice(name="applicant.state", x=100, y=700, width=150, height=20,
                       options=[("Alabama", "AL"), ("Washington", "WA")], value="WA")
  page.save()
  data = (tmp_path / "state.pdf").read_bytes()
  _, fields = api_forms.read_fields(data)
  assert fields[0]["options"] == ["AL", "WA"] and fields[0]["labels"] == ["Alabama", "Washington"]
  template = {"fields": fields}
  assert api_forms.check_data(template, {"applicant.state": "WA"}) == {"applicant.state": "WA"}
  assert api_forms.check_data(template, {"applicant.state": "Washington"}) == {"applicant.state": "WA"}
  with pytest.raises(api_forms.FormProblem, match="Alabama, Washington"):
    api_forms.check_data(template, {"applicant.state": "XX"})
  # A template kept before the labels were read is read again from its PDF.
  monkeypatch.setattr(api_forms, "template_path", lambda file_name: tmp_path / file_name)
  older = {"file_name": "state.pdf", "fields": [
    {"name": "applicant.state", "type": "choice", "editable": False, "options": ["Alabama", "Washington"]}]}
  assert api_forms.check_data(older, {"applicant.state": "WA"}) == {"applicant.state": "WA"}


def test_members_cannot_upload_a_filled_in_copy_on_my_forms(tmp_path, members, notes):
  # Only administrators upload a filled-in PDF (the API forms page); the owner's rule, 2026-12-17.
  public_form(tmp_path)
  ruth = member_client("ruth")
  sent = ruth.post("/my-forms/upload", content=copy_of(ruth, {"full_name": "Ruth of Moab", "kind": "Family"}),
                   headers={"Content-Type": "application/pdf"})
  assert sent.status_code in (404, 405)
  assert submissions() == [] and notes == []


def test_a_form_filled_in_on_the_site_is_kept_as_the_members(tmp_path, members, notes):
  api_forms.upload_template("api-test-help", labelled_pdf(tmp_path / "help.pdf"), "help.pdf",
                            {"title": "Help request", "is_public": True}, "ruth")
  greeters = make_group("Greeters")
  public_form(tmp_path, group_ids=[greeters])
  ruth, sam = member_client("ruth"), member_client("sam")

  assert client.get("/my-forms/api-test-help/fields").status_code == 401
  shown = ruth.get("/my-forms/api-test-help/fields").json()
  assert shown["title"] == "Help request"
  assert public_forms.KEY_FIELD not in [field["name"] for field in shown["fields"]]
  # A form not offered to the member is not found.
  assert ruth.get("/my-forms/api-test-public/fields").status_code == 404
  assert ruth.post("/my-forms/api-test-public/fill", json={"data": {"full_name": "Ruth"}}).status_code == 404
  # The PDF itself, to be shown and filled in on the page, with no hidden id; only for a form offered to the member.
  assert client.get("/my-forms/api-test-help/pdf").status_code == 401
  shown_pdf = ruth.get("/my-forms/api-test-help/pdf")
  assert shown_pdf.status_code == 200 and shown_pdf.headers["content-type"] == "application/pdf"
  assert shown_pdf.content == (tmp_path / "help.pdf").read_bytes()
  assert public_forms.KEY_FIELD.encode() not in shown_pdf.content
  assert ruth.get("/my-forms/api-test-public/pdf").status_code == 404

  missing = ruth.post("/my-forms/api-test-help/fill", json={"data": {"request.amount": "40"}})
  assert missing.status_code == 422 and "Your name" in missing.json()["detail"] and "Why" in missing.json()["detail"]

  filled = {"applicant.full_name": "Ruth", "request.reason": "Rent", "request.urgent": True, "not.a.field": "x"}
  sent = ruth.post("/my-forms/api-test-help/fill", json={"data": filled})
  assert sent.status_code == 200, sent.text
  assert sent.json()["duplicate"] is False
  [kept] = [api_forms.get_submission(row["id"]) for row in api_forms.list_submissions("api-test-help")["submissions"]]
  assert kept["source"] == "site" and kept["data"]["request.urgent"] is True and "not.a.field" not in kept["data"]
  assert kept["submitted_by"].endswith("(on My forms)")
  assert [found["id"] for found in ruth.get("/my-forms").json()["submissions"]] == [kept["id"]]
  assert sam.get("/my-forms").json()["submissions"] == []
  assert notes[-1][1:] == ("Help request", True, "")
  # The same again is answered and not kept twice.
  assert ruth.post("/my-forms/api-test-help/fill", json={"data": filled}).json()["duplicate"] is True
  assert len(api_forms.list_submissions("api-test-help")["submissions"]) == 1


def test_the_member_hears_when_a_copy_sent_from_its_submit_button_comes_in_or_is_refused(tmp_path, members, notes):
  public_form(tmp_path)
  ruth = member_client("ruth")
  copy = copy_of(ruth, {"full_name": "Ruth"})
  assert client.post(ADDRESS, content=copy, headers={"Content-Type": "application/pdf"}).status_code == 200
  assert len(notes) == 1 and notes[0][2] is True
  # The same copy with other answers replaces her form; the reader says so, and no second note is sent.
  other = copy_of(ruth, {"full_name": "Ruth"})
  key = PdfReader(io.BytesIO(copy)).get_fields()[public_forms.KEY_FIELD]["/V"]
  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(other)))
  writer.update_page_form_field_values(writer.pages[0], {"full_name": "Someone else", public_forms.KEY_FIELD: key},
                                       auto_regenerate=False)
  output = io.BytesIO()
  writer.write(output)
  replaced = client.post(ADDRESS, content=output.getvalue(), headers={"Content-Type": "application/pdf"})
  assert replaced.status_code == 200 and b"updated" in replaced.content
  [kept] = api_forms.list_submissions("api-test-public")["submissions"]
  assert api_forms.get_submission(kept["id"])["data"]["full_name"] == "Someone else"
  assert len(notes) == 1
  # A copy downloaded logged out belongs to nobody, so nobody is told.
  client.post(ADDRESS, content=b"full_name=Nobody", headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert len(notes) == 1


def test_the_note_goes_the_members_way_and_never_holds_the_answers(members, monkeypatch):
  member_client("ruth")
  from search import connect
  import pii_sql

  with connect() as connection:
    [user_id] = pii_sql.user_ids(connection, email_like=f"ruth@{MEMBERS_DOMAIN}")
  delivered = []
  monkeypatch.setattr(form_receipts.sms, "deliver", lambda user, send, words, link: (
    delivered.append((user, words, link)), send(), {"email": True, "text": False})[-1])
  monkeypatch.setattr(form_receipts, "load_mail_settings", lambda: {"from_address": "site@example.org"})
  emails = []
  monkeypatch.setattr(form_receipts, "send_email", lambda settings, email: emails.append(email))
  assert form_receipts.tell(user_id, "Prayer request", True) is True
  assert delivered[0][2].endswith("/my-forms") and "received" in delivered[0][1]
  assert emails[0]["Subject"] == "We received your form “Prayer request”"
  assert emails[0]["To"].startswith("ruth@")
  subject, lines, words = form_receipts.compose("Prayer request", False, "It has expired.")
  assert "not received" in subject and "It has expired." in words


def test_an_administrator_uploads_a_filled_in_copy_with_none_of_the_checks(tmp_path, members, notes):
  public_form(tmp_path)
  ruth = member_client("ruth")
  saved = copy_of(ruth, {"full_name": "Ruth of Moab", "kind": "Family"})
  # The form stopped taking submissions since she saved it; an administrator's upload is kept anyway.
  api_forms.update_template("api-test-public", {"title": "Prayer request", "is_accepting": False})
  kept = public_forms.admin_upload("api-test-public", saved, "boaz")
  assert kept["source"] == "admin" and kept["data"]["full_name"] == "Ruth of Moab"
  assert kept["submitted_by"] == "boaz (uploaded on the Forms page)"
  assert ruth.get("/my-forms").json()["submissions"][0]["id"] == kept["id"]
  assert notes[-1][1:] == ("Prayer request", True, "")
  # Her copy now counts as sent in, so its Submit button cannot send it a second time.
  api_forms.update_template("api-test-public", {"title": "Prayer request", "is_accepting": True})
  client.post("/v1/public/forms/api-test-public/submissions", content=saved, headers={"Content-Type": "application/pdf"})
  assert len(submissions()) == 1

  # A copy nobody filled in, or one without a hidden id, is kept too; not a PDF or another form's PDF is refused.
  blank = public_forms.admin_upload("api-test-public", form_pdf(tmp_path / "blank.pdf").read_bytes(), "boaz")
  assert blank["user_id"] is None and len(submissions()) == 2
  with pytest.raises(public_forms.PublicFormProblem):
    public_forms.admin_upload("api-test-public", b"full_name=Ruth", "boaz")
  with pytest.raises(public_forms.PublicFormProblem, match="none of the form's fields"):
    public_forms.admin_upload("api-test-public", labelled_pdf(tmp_path / "help.pdf").read_bytes(), "boaz")
  assert len(submissions()) == 2
