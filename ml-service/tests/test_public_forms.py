"""Tests for forms sent in from the PDF's own Submit button (public_forms.py, POST /v1/public/forms/{id}/submissions).
They use the real tables, only their own rows (form ids starting api-test-)."""

import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

import api_forms
import public_forms
from main import app
from search import connect
from tests.test_external_api import form_pdf, plain_pdf

client = TestClient(app)
ADDRESS = "/v1/public/forms/api-test-public/submissions"


def clean_up():
  with connect() as connection:
    connection.execute("DELETE FROM api_form_templates WHERE id LIKE 'api-test-%%'")


@pytest.fixture(autouse=True)
def own_rows():
  clean_up()
  public_forms.forget_counts()
  yield
  clean_up()
  public_forms.forget_counts()


def public_form(tmp_path, **details) -> dict:
  return api_forms.upload_template(
    "api-test-public", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf",
    {"title": "Prayer request", "is_public": True, **details}, "ruth",
  )


def filled_pdf_bytes(tmp_path, values: dict) -> bytes:
  writer = PdfWriter(clone_from=PdfReader(str(form_pdf(tmp_path / "blank.pdf"))))
  writer.update_page_form_field_values(writer.pages[0], values, auto_regenerate=False)
  output = io.BytesIO()
  writer.write(output)
  return output.getvalue()


def submissions() -> list[dict]:
  return [api_forms.get_submission(row["id"]) for row in api_forms.list_submissions("api-test-public")["submissions"]]


def test_only_a_form_marked_public_takes_them_and_the_address_is_given(tmp_path):
  template = api_forms.upload_template("api-test-public", form_pdf(tmp_path / "p.pdf"), "p.pdf", {"title": "Prayer"}, "ruth")
  assert template["is_public"] is False
  assert template["public_submit_url"].endswith("/v1/public/forms/api-test-public/submissions")
  answer = client.post(ADDRESS, content=b"full_name=Ruth", headers={"Content-Type": "application/x-www-form-urlencoded"})
  assert answer.status_code == 404
  assert client.post("/v1/public/forms/api-test-missing/submissions", content=b"a=b").status_code == 404

  assert api_forms.update_template("api-test-public", {"title": "Prayer", "is_public": True})["is_public"] is True
  assert client.get(ADDRESS).status_code == 200
  # A form without fields of its own cannot be sent from a Submit button.
  api_forms.upload_template("api-test-plain", plain_pdf(tmp_path / "plain.pdf"), "plain.pdf", {"title": "Plain", "is_public": True}, "ruth")
  assert client.post("/v1/public/forms/api-test-plain/submissions", content=b"a=b").status_code == 404
  # Not taking forms.
  api_forms.update_template("api-test-public", {"title": "Prayer", "is_accepting": False})
  assert client.post(ADDRESS, content=b"full_name=Ruth").status_code == 409


def test_an_html_submit_is_kept_with_only_the_forms_fields(tmp_path):
  public_form(tmp_path)
  answer = client.post(
    ADDRESS, content=b"full_name=Ruth+of+Moab&share=Yes&kind=Family&reply=phone&Submit=&extra=1",
    headers={"Content-Type": "application/x-www-form-urlencoded"},
  )
  assert answer.status_code == 201
  assert "received" in answer.text and answer.headers["api-version"] == "1.0"
  [kept] = submissions()
  assert kept["data"] == {"full_name": "Ruth of Moab", "share": True, "kind": "Family", "reply": "phone"}
  assert kept["source"] == "public" and kept["submitted_by"] == public_forms.SUBMITTED_BY and kept["token_id"] is None
  # The same again within a day is answered and not kept twice.
  again = client.post(ADDRESS, content=b"full_name=Ruth+of+Moab&share=Yes&kind=Family&reply=phone")
  assert again.status_code == 200 and "already" in again.text
  assert len(submissions()) == 1


def test_the_pdf_xfdf_and_fdf_a_reader_sends_are_read_and_answered_with_fdf(tmp_path):
  public_form(tmp_path)
  pdf = filled_pdf_bytes(tmp_path, {"full_name": "Naomi", "kind": "Healing"})
  answer = client.post(ADDRESS, content=pdf, headers={"Content-Type": "application/pdf"})
  assert answer.status_code == 200 and answer.headers["content-type"] == "application/vnd.fdf"
  assert answer.content.startswith(b"%FDF-1.2") and b"/Status (Thank you." in answer.content

  xfdf = (
    b'<?xml version="1.0" encoding="UTF-8"?><xfdf xmlns="http://ns.adobe.com/xfdf/" xml:space="preserve">'
    b'<fields><field name="full_name"><value>Boaz</value></field><field name="share"><value>Off</value></field>'
    b'<field name="reply"><value>email</value></field></fields></xfdf>'
  )
  assert b"Thank you" in client.post(ADDRESS, content=xfdf, headers={"Content-Type": "application/vnd.adobe.xfdf"}).content

  fdf = (
    b"%FDF-1.2\n1 0 obj\n<< /FDF << /Fields [ << /T (full_name) /V (Obed \\(son\\)) >> << /T (share) /V /Yes >> ] "
    b"/F (prayer.pdf) >> >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
  )
  assert b"Thank you" in client.post(ADDRESS, content=fdf, headers={"Content-Type": "application/vnd.fdf"}).content

  kept = {submission["data"]["full_name"]: submission["data"] for submission in submissions()}
  assert kept["Naomi"]["kind"] == "Healing" and kept["Naomi"]["share"] is False
  assert kept["Boaz"] == {"full_name": "Boaz", "share": False, "reply": "email"}
  assert kept["Obed (son)"] == {"full_name": "Obed (son)", "share": True}


def test_empty_spammy_and_wrong_forms_are_refused_and_shown_to_the_reader(tmp_path):
  public_form(tmp_path)
  assert client.post(ADDRESS, content=b"full_name=&share=Off").status_code == 422
  links = "+".join(f"https://spam{number}.example" for number in range(6)).encode()
  assert client.post(ADDRESS, content=b"full_name=" + links).status_code == 422
  assert client.post(ADDRESS, content=b"full_name=Ruth&kind=Nothing+like+it").status_code == 422
  # A reader gets the reason in the FDF's Status, with 200 so it shows it.
  refused = client.post(ADDRESS, content=b"%FDF-1.2\nnot really", headers={"Content-Type": "application/vnd.fdf"})
  assert refused.status_code == 200 and b"/Status (" in refused.content and b"could not be read" in refused.content
  assert submissions() == []


def test_too_many_from_one_address_are_refused(tmp_path):
  public_form(tmp_path)
  for number in range(public_forms.PER_VISITOR_SHORT):
    assert client.post(ADDRESS, content=f"full_name=Person+{number}".encode()).status_code == 201
  assert client.post(ADDRESS, content=b"full_name=One+more").status_code == 429
  # Another address may still send it (the last X-Forwarded-For entry is nginx's).
  other = client.post(ADDRESS, content=b"full_name=Elsewhere", headers={"X-Forwarded-For": "203.0.113.9, 198.51.100.7"})
  assert other.status_code == 201
  # Ten minutes on, the first address may send again.
  public_forms.forget_counts()
  assert client.post(ADDRESS, content=b"full_name=Later").status_code == 201


def test_the_answer_to_a_reader_is_plain_ascii_with_its_brackets_escaped():
  answer = public_forms.fdf_answer("Thank you. “Prayer (urgent)” was received\\.")
  assert b"(Thank you. \"Prayer \\(urgent\\)\" was received\\\\.)" in answer
  assert answer.decode("ascii")
