"""Tests for filling in a form with the member's own details (form_prefill.py): on My forms and in a copy
downloaded while logged in. They use the real tables, only their own rows (form ids starting api-test-, accounts at
form-groups-test.example)."""

import io

from pypdf import PdfReader
from reportlab.pdfgen import canvas

import api_forms
import form_prefill
import planning_center_details
from search import connect
from tests.test_public_forms import (  # noqa: F401 (the fixtures are used by name)
  MEMBERS_DOMAIN, client, member_client, members, own_rows,
)

DOWNLOAD = "/v1/public/forms/api-test-prefill/form.pdf"


def member_pdf(path):
  """A form with fields named after a member's details, one read only, one a checkbox, and one that is not."""
  page = canvas.Canvas(str(path))
  page.drawString(50, 800, "Intake")
  for line, name in enumerate(("first_name", "Last_Name", "full_name", "birthday", "street_line_1", "city", "zip")):
    page.acroForm.textfield(name=name, x=150, y=760 - line * 30, width=200, height=20)
  page.acroForm.textfield(name="email", x=150, y=520, width=200, height=20, fieldFlags="readOnly")
  page.acroForm.checkbox(name="phone", x=150, y=490, fieldFlags="")
  page.acroForm.choice(name="state", options=["WA", "OR"], value="OR", x=150, y=460, width=100, height=20)
  page.acroForm.textfield(name="membership", x=150, y=430, width=200, height=20)
  page.acroForm.textfield(name="reason", x=150, y=400, width=200, height=20)
  page.save()
  return path


def test_the_values_go_only_in_text_boxes_and_lists_that_name_a_detail():
  fields = [
    {"name": "first_name", "type": "text"},
    {"name": "City", "type": "text"},
    {"name": "applicant.city", "type": "text"},
    {"name": "phone", "type": "checkbox"},
    {"name": "email", "type": "text"},
    {"name": "state", "type": "choice", "options": ["WA", "OR"], "labels": ["Washington", "Oregon"]},
    {"name": "country_code", "type": "choice", "options": ["CA", "MX"]},
    {"name": "zip", "type": "text"},
  ]
  member = {"first_name": "Ruth", "city": "Eastsound", "phone": "+1 (206) 555-0100", "email": "ruth@example.org",
            "state": "washington", "country_code": "US", "zip": ""}
  assert form_prefill.values_for(fields, member, {"email"}) == {"first_name": "Ruth", "City": "Eastsound", "state": "WA"}


def test_the_member_finds_their_details_filled_in_on_my_forms_and_in_a_downloaded_copy(tmp_path, members):
  api_forms.upload_template("api-test-prefill", member_pdf(tmp_path / "intake.pdf"), "intake.pdf",
                            {"title": "Intake", "is_public": True}, "ruth")
  ruth = member_client("ruth")
  import pii_sql

  with connect() as connection:
    user_id = pii_sql.user_id(connection, f"ruth@{MEMBERS_DOMAIN}")
    connection.execute("UPDATE users SET first_name = 'Ruth', last_name = 'Moab' WHERE id = %s", (user_id,))
  planning_center_details.set_by_hand(user_id, "1960-04-02", "", {
    "street_line_1": "12 Main St", "city": "Eastsound", "state": "WA", "zip": "98245", "country_code": "US",
  })
  member = form_prefill.member_values(user_id)
  assert member["full_name"] == "Ruth Moab" and member["email"] == f"ruth@{MEMBERS_DOMAIN}"

  shown = ruth.get("/my-forms/api-test-prefill/fields").json()
  assert shown["prefill"] == {
    "first_name": "Ruth", "Last_Name": "Moab", "full_name": "Ruth Moab", "birthday": "1960-04-02",
    "street_line_1": "12 Main St", "city": "Eastsound", "zip": "98245", "state": "WA",
  }
  assert [field["name"] for field in shown["fields"] if field["read_only"]] == ["email"]

  # A copy downloaded while logged in has them filled in; one downloaded logged out has none.
  values = {name: field.get("/V") for name, field in PdfReader(io.BytesIO(ruth.get(DOWNLOAD).content)).get_fields().items()}
  assert values["full_name"] == "Ruth Moab" and values["city"] == "Eastsound" and values["state"] == "WA"
  assert not values.get("email") and not values.get("membership") and not values.get("reason")
  anonymous = PdfReader(io.BytesIO(client.get(DOWNLOAD).content)).get_fields()
  assert not anonymous["full_name"].get("/V") and anonymous["state"].get("/V") == "OR"


def test_a_phone_number_is_written_shorter_for_a_box_that_takes_fewer_characters():
  member = {"phone": "+1 (360) 555-1234", "city": "Eastsound"}
  fields = [{"name": "phone", "type": "text"}, {"name": "city", "type": "text"}]
  assert form_prefill.values_for(fields, member, max_lengths={"phone": 14, "city": 5}) == {
    "phone": "(360) 555-1234", "city": "Eastsound"}
  assert form_prefill.fitted("phone", "+1 (360) 555-1234", 12) == "360-555-1234"
  assert form_prefill.fitted("phone", "+1 (360) 555-1234", 10) == "3605551234"
  assert form_prefill.fitted("phone", "+1 (360) 555-1234", None) == "+1 (360) 555-1234"
  assert form_prefill.fitted("Phone", "+1 (360) 555-1234", 20) == "+1 (360) 555-1234"
