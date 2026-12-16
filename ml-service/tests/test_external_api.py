"""Tests for the external API, version 1 (external_api/v1.py, api_tokens.py, api_forms.py). They use the real tables,
only their own rows (form ids starting api-test-, tokens of Drupal users 990001 and up), and fake Drupal's check of
the token's user."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.pdfgen import canvas

import api_forms
import api_tokens
from api_forms import FormProblem
from main import app
from search import connect

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "manage_api.py"
ALLOWED_UID = 990001
REMOVED_UID = 990002
client = TestClient(app)


def form_pdf(path: Path) -> Path:
  """A one-page PDF with a text field, a checkbox, a choice list and two radio buttons."""
  page = canvas.Canvas(str(path))
  page.drawString(50, 800, "Prayer request")
  page.acroForm.textfield(name="full_name", x=100, y=760, width=200, height=20)
  page.acroForm.checkbox(name="share", x=100, y=720)
  page.acroForm.choice(name="kind", options=["Healing", "Family"], value="Healing", x=100, y=680, width=100, height=20)
  page.acroForm.radio(name="reply", value="email", selected=True, x=100, y=640)
  page.acroForm.radio(name="reply", value="phone", x=150, y=640)
  page.save()
  return path


def plain_pdf(path: Path) -> Path:
  page = canvas.Canvas(str(path))
  page.drawString(50, 800, "A form with no fields")
  page.save()
  return path


def clean_up():
  with connect() as connection:
    connection.execute("DELETE FROM api_form_templates WHERE id LIKE 'api-test-%%'")
    connection.execute("DELETE FROM api_tokens WHERE drupal_uid >= 990001 AND drupal_uid < 991000")


@pytest.fixture(autouse=True)
def own_rows(monkeypatch):
  clean_up()
  api_tokens.forget_checks()
  calls = []

  def fake_check(drupal_uid):
    calls.append(drupal_uid)
    allowed = drupal_uid == ALLOWED_UID
    return {"active": True, "allowed": allowed, "name": "Ruth Admin" if allowed else "Former Admin"}

  monkeypatch.setattr(api_tokens, "drupal_check", fake_check)
  yield calls
  clean_up()
  api_tokens.forget_checks()


def bearer(token: str) -> dict:
  return {"Authorization": f"Bearer {token}"}


def test_a_token_is_needed_and_kept_only_as_its_hash(own_rows):
  assert client.get("/v1/forms").status_code == 401
  assert client.get("/v1/forms", headers={"Authorization": "Basic abc"}).status_code == 401
  assert client.get("/v1/forms", headers=bearer("fsb_not-a-token")).status_code == 401

  made = api_tokens.create_token(ALLOWED_UID, "ruth", "Church app", 90)
  assert made["token"].startswith("fsb_") and made["status"] == "active" and made["expires_at"]
  with connect() as connection:
    stored = connection.execute("SELECT token_hash, token_start FROM api_tokens WHERE id = %s", (made["id"],)).fetchone()
  assert made["token"] not in stored and made["token"].startswith(stored[1])
  assert "token" not in api_tokens.list_tokens(ALLOWED_UID)[0]

  answer = client.get("/v1/me", headers=bearer(made["token"]))
  assert answer.status_code == 200 and answer.headers["API-Version"] == "1.0"
  assert answer.json() == {"api_version": "1.0", "name": "Ruth Admin", "drupal_uid": ALLOWED_UID}
  client.get("/v1/me", headers=bearer(made["token"]))
  assert own_rows == [ALLOWED_UID]  # Drupal was asked once; the answer is kept a while

  api_tokens.revoke_token(made["id"], ALLOWED_UID)
  assert client.get("/v1/me", headers=bearer(made["token"])).status_code == 401
  with pytest.raises(api_tokens.TokenProblem):
    api_tokens.revoke_token(made["id"], REMOVED_UID)  # someone else's token


def test_a_user_who_lost_the_permission_is_refused_and_expired_tokens_stop():
  former = api_tokens.create_token(REMOVED_UID, "former", "Old app")
  assert client.get("/v1/forms", headers=bearer(former["token"])).status_code == 403
  expiring = api_tokens.create_token(ALLOWED_UID, "ruth", "Short")
  with connect() as connection:
    connection.execute("UPDATE api_tokens SET expires_at = now() - interval '1 minute' WHERE id = %s", (expiring["id"],))
  answer = client.get("/v1/forms", headers=bearer(expiring["token"]))
  assert answer.status_code == 401 and "expired" in answer.json()["detail"]
  with pytest.raises(api_tokens.TokenProblem):
    api_tokens.create_token(ALLOWED_UID, "ruth", "Never", 7)  # not one of the choices


def test_a_template_is_listed_with_its_fields_and_served(tmp_path):
  template = api_forms.upload_template(
    "api-test-prayer", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf", {"title": "Prayer request"}, "ruth",
  )
  fields = {field["name"]: field for field in template["fields"]}
  assert fields["full_name"]["type"] == "text"
  assert fields["share"]["type"] == "checkbox"
  assert fields["kind"] == {"name": "kind", "type": "choice", "editable": False, "options": ["Healing", "Family"], "labels": ["Healing", "Family"]}
  assert fields["reply"]["type"] == "radio" and fields["reply"]["options"] == ["email", "phone"]

  token = api_tokens.create_token(ALLOWED_UID, "ruth", "App")["token"]
  listed = client.get("/v1/forms", headers=bearer(token)).json()["forms"]
  assert [form["id"] for form in listed if form["id"].startswith("api-test-")] == ["api-test-prayer"]
  assert "file_name" not in listed[0] and "created_by" not in listed[0]
  pdf = client.get("/v1/forms/api-test-prayer/template", headers=bearer(token))
  assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF-")
  assert client.get("/v1/forms/api-test-none", headers=bearer(token)).status_code == 404

  for bad_id in ("A", "has space", "-start"):
    with pytest.raises(FormProblem):
      api_forms.upload_template(bad_id, tmp_path / "prayer.pdf", "x.pdf", {"title": "x"}, "ruth")
  (tmp_path / "not.pdf").write_bytes(b"hello")
  with pytest.raises(FormProblem, match="not a PDF"):
    api_forms.upload_template("api-test-bad", tmp_path / "not.pdf", "not.pdf", {"title": "x"}, "ruth")

  api_forms.update_template("api-test-prayer", {"title": "Prayer request", "is_accepting": False})
  assert not [form for form in client.get("/v1/forms", headers=bearer(token)).json()["forms"] if form["id"] == "api-test-prayer"]


def test_a_submission_is_checked_kept_encrypted_and_filled_into_the_pdf(tmp_path):
  api_forms.upload_template("api-test-prayer", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf", {"title": "Prayer request"}, "ruth")
  made = api_tokens.create_token(ALLOWED_UID, "ruth", "App")
  headers = bearer(made["token"])
  url = "/v1/forms/api-test-prayer/submissions"

  assert client.post(url, headers=headers, json={"data": {"nickname": "Ruth"}}).status_code == 422
  assert client.post(url, headers=headers, json={"data": {"share": "yes"}}).status_code == 422
  assert client.post(url, headers=headers, json={"data": {"kind": "Work"}}).status_code == 422
  assert client.post(url, headers=headers, json={"data": {}}).status_code == 422

  sent = {"full_name": "Ruth Lee", "share": True, "kind": "Family", "reply": "phone"}
  answer = client.post(url, headers=headers, json={"data": sent})
  assert answer.status_code == 201 and answer.headers["API-Version"] == "1.0"
  submission = answer.json()
  assert submission["data"] == sent and submission["submitted_by"] == "Ruth Admin"
  with connect() as connection:
    stored = connection.execute("SELECT data, token_id FROM api_form_submissions WHERE id = %s", (submission["id"],)).fetchone()
  assert "Ruth Lee" not in stored[0] and stored[1] == made["id"]

  assert client.get(f"/v1/submissions/{submission['id']}", headers=headers).json()["data"] == sent
  listed = client.get("/v1/forms/api-test-prayer/submissions", headers=headers).json()
  assert listed["total"] == 1 and "data" not in listed["submissions"][0]

  filled = client.get(f"/v1/submissions/{submission['id']}/pdf", headers=headers)
  assert filled.status_code == 200 and filled.headers["content-type"] == "application/pdf"
  values = {name: field.get("/V") for name, field in PdfReader(io.BytesIO(filled.content)).get_fields().items()}
  assert values["full_name"] == "Ruth Lee" and values["share"] == "/Yes" and values["kind"] == "Family" and values["reply"] == "/phone"

  # A new PDF for the template: the old submission keeps the file it was made with.
  first_file = api_forms.get_submission(submission["id"])["template_file"]
  api_forms.upload_template("api-test-prayer", plain_pdf(tmp_path / "new.pdf"), "new.pdf", {"title": "Prayer request"}, "ruth")
  assert api_forms.template_path(first_file).is_file()
  assert client.get(f"/v1/submissions/{submission['id']}/pdf", headers=headers).status_code == 200

  api_forms.delete_template("api-test-prayer")
  assert not api_forms.template_path(first_file).is_file()
  assert client.get(f"/v1/submissions/{submission['id']}", headers=headers).status_code == 404


def test_a_form_without_fields_takes_any_data_and_adds_a_page_listing_it(tmp_path):
  api_forms.upload_template("api-test-plain", plain_pdf(tmp_path / "plain.pdf"), "plain.pdf", {"title": "Sign-in sheet"}, "ruth")
  submission = api_forms.submit("api-test-plain", {"Name": "Daniel", "Count": 3}, "Ruth Admin")
  assert submission["data"] == {"Name": "Daniel", "Count": "3"}
  content, file_name = api_forms.filled_pdf(submission["id"])
  reader = PdfReader(io.BytesIO(content))
  assert len(reader.pages) == 2 and "Daniel" in reader.pages[1].extract_text()
  assert file_name == f"api-test-plain-{submission['id']}.pdf"


def test_the_tool(tmp_path):
  def run(*arguments, details=None):
    completed = subprocess.run([sys.executable, str(SCRIPT), *arguments], input=json.dumps(details or {}),
                               capture_output=True, text=True)
    return json.loads(completed.stdout)

  made = run("create-token", f"--uid={ALLOWED_UID}", details={"name": "Tool", "expires_in_days": 30, "drupal_name": "ruth"})
  assert made["ok"] and made["token"]["token"].startswith("fsb_")
  assert [token["name"] for token in run("tokens", f"--uid={ALLOWED_UID}")["tokens"]] == ["Tool"]
  assert run("revoke-token", f"--id={made['token']['id']}", f"--uid={ALLOWED_UID}")["token"]["status"] == "revoked"

  uploaded = run("upload", str(form_pdf(tmp_path / "f.pdf")), "--name=f.pdf", "--id=api-test-tool", details={"title": "Tool form", "created_by": "ruth"})
  assert uploaded["ok"] and uploaded["form"]["created_by"] == "ruth"
  assert run("form", "--id=api-test-missing") == {"ok": False, "error": "That form was not found."}
  submission = api_forms.submit("api-test-tool", {"full_name": "Ruth"}, "ruth")
  assert run("submissions", "--form=api-test-tool")["total"] == 1
  output = tmp_path / "filled.pdf"
  assert run("filled", f"--id={submission['id']}", f"--output={output}")["ok"] and output.read_bytes().startswith(b"%PDF-")
  assert run("delete-submission", f"--id={submission['id']}")["ok"]
  assert run("delete-form", "--id=api-test-tool")["ok"]
