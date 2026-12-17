"""Tests for the emails about forms sent in (form_submission_emails.py). They use the real tables, only their own rows
(form ids starting api-test-, accounts at @form-emails-test.example), and fake Drupal and the mail server."""

import pytest

from tests import pii_sql

import api_forms
import contact
import form_submission_emails
import site_settings
from api_forms import FormProblem
from search import connect
from tests.test_external_api import form_pdf


def clean_up():
  with connect() as connection:
    connection.execute("DELETE FROM api_form_templates WHERE id LIKE 'api-test-%%'")
    pii_sql.delete_users(connection, "%@form-emails-test.example")


@pytest.fixture(autouse=True)
def own_rows():
  clean_up()
  yield
  clean_up()


def test_the_people_to_email_are_kept_with_the_form_and_left_alone_when_not_sent(tmp_path):
  template = api_forms.upload_template(
    "api-test-emails", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf",
    {"title": "Prayer request", "notify_uids": [12, "3", 12]}, "ruth",
  )
  assert template["notify_uids"] == [3, 12]
  assert api_forms.update_template("api-test-emails", {"title": "Prayer request"})["notify_uids"] == [3, 12]
  assert api_forms.update_template("api-test-emails", {"title": "Prayer request", "notify_uids": []})["notify_uids"] == []
  for bad in ([0], ["x"], [True], "12", list(range(1, 60))):
    with pytest.raises(FormProblem):
      api_forms.update_template("api-test-emails", {"title": "Prayer request", "notify_uids": bad})


def test_a_form_sent_in_is_emailed_to_the_chosen_people_without_its_answers(tmp_path, monkeypatch):
  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "on")
  started = []
  monkeypatch.setattr(form_submission_emails, "notify_later", lambda submission, uids, user_ids: started.append((submission, uids)))
  api_forms.upload_template(
    "api-test-emails", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf",
    {"title": "Prayer request", "notify_uids": [7]}, "ruth",
  )
  submission = api_forms.submit("api-test-emails", {"full_name": "Naomi Secret"}, "The public", source="public")
  assert started and started[0][1] == [7] and started[0][0]["id"] == submission["id"]

  asked = []

  def fake_recipients(uids):
    asked.append(uids)
    return {
      "url": "https://cms.example.org/admin/api-forms/submissions", "timezone": "America/Chicago",
      "recipients": [{"name": "Ruth", "email": "ruth@example.org"}, {"name": "Boaz", "email": "boaz@example.org"}],
    }

  sent = []
  monkeypatch.setattr(form_submission_emails, "recipients", fake_recipients)
  monkeypatch.setattr(contact, "send_plain_message", lambda to, subject, text: sent.append((to, subject, text)))
  monkeypatch.setattr(site_settings, "get_settings", lambda: {"site_title": "Free Study Bible"})
  assert form_submission_emails.notify(submission, [7]) == 2
  assert asked == [[7]]
  assert [each[0] for each in sent] == ["ruth@example.org", "boaz@example.org"]
  subject, text = sent[0][1], sent[0][2]
  assert subject == "Form sent in: Prayer request"
  assert f"https://cms.example.org/admin/api-forms/submissions/{submission['id']}" in text
  assert "PDF's own Submit button" in text and "Free Study Bible" in text
  assert "Naomi" not in text and "Secret" not in text


def test_no_one_chosen_or_turned_off_sends_nothing(tmp_path, monkeypatch):
  started = []
  monkeypatch.setattr(form_submission_emails.threading, "Thread", lambda **kwargs: started.append(kwargs))
  api_forms.upload_template("api-test-emails", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf", {"title": "Prayer request"}, "ruth")
  api_forms.submit("api-test-emails", {"full_name": "Naomi"}, "ruth")
  form_submission_emails.notify_later({"id": 1}, [7])
  assert started == []
  assert form_submission_emails.notify({"id": 1}, [7]) == 0

  def failing_recipients(uids):
    raise form_submission_emails.NoticeProblem("drush failed")

  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "on")
  monkeypatch.setattr(form_submission_emails, "recipients", failing_recipients)
  assert form_submission_emails.notify({"id": 1}, [7]) == 0


def test_any_site_user_can_be_chosen_and_is_emailed_without_drupal(tmp_path, monkeypatch):
  """2026-12-17, the owner's request: any site user (office staff), several at once, not only administrators."""
  with connect() as connection:
    naomi = pii_sql.insert_user(connection, email="naomi@form-emails-test.example", password_hash="x", first_name="Naomi", last_name="Office")
    orpah = pii_sql.insert_user(connection, email="orpah@form-emails-test.example", password_hash="x", first_name="Orpah", last_name="Staff")
    closed = pii_sql.insert_user(connection, email="closed@form-emails-test.example", password_hash="x", first_name="Gone")
    connection.execute("UPDATE users SET disabled_at = now() WHERE id = %s", (closed,))
  offered = {person["id"]: person for person in api_forms.notify_choices()}
  assert naomi in offered and orpah in offered and closed not in offered
  assert offered[naomi]["name"] == "Naomi Office" and offered[naomi]["email"] == "naomi@form-emails-test.example"

  started = []
  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "on")
  monkeypatch.setattr(
    form_submission_emails, "notify_later", lambda submission, uids, user_ids: started.append((uids, user_ids)),
  )
  template = api_forms.upload_template(
    "api-test-emails", form_pdf(tmp_path / "prayer.pdf"), "prayer.pdf",
    {"title": "Prayer request", "notify_user_ids": [orpah, naomi, closed]}, "ruth",
  )
  assert template["notify_user_ids"] == sorted([naomi, orpah, closed])
  with pytest.raises(FormProblem):
    api_forms.update_template("api-test-emails", {"title": "Prayer request", "notify_user_ids": [999_999_999]})
  submission = api_forms.submit("api-test-emails", {"full_name": "Secret Person"}, "The public", source="public")
  assert started == [([], sorted([naomi, orpah, closed]))]

  def failing_recipients(uids):
    raise form_submission_emails.NoticeProblem("no drush here")

  sent = []
  monkeypatch.setattr(form_submission_emails, "recipients", failing_recipients)
  monkeypatch.setattr(contact, "send_plain_message", lambda to, subject, text: sent.append((to, subject, text)))
  monkeypatch.setattr(site_settings, "get_settings", lambda: {"site_title": "Free Study Bible"})
  assert form_submission_emails.notify(submission, [], [naomi, orpah, closed]) == 2
  assert sorted(each[0] for each in sent) == ["naomi@form-emails-test.example", "orpah@form-emails-test.example"]
  assert "Secret" not in sent[0][2]


def test_an_older_choice_of_drupal_users_still_gets_the_email_once_per_address(monkeypatch):
  with connect() as connection:
    naomi = pii_sql.insert_user(connection, email="naomi@form-emails-test.example", password_hash="x", first_name="Naomi")
  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "on")
  monkeypatch.setattr(form_submission_emails, "recipients", lambda uids: {
    "url": "https://cms.example.org/admin/api-forms/submissions", "timezone": "UTC",
    "recipients": [{"name": "Naomi", "email": "NAOMI@form-emails-test.example"}, {"name": "Boaz", "email": "boaz@example.org"}],
  })
  sent = []
  monkeypatch.setattr(contact, "send_plain_message", lambda to, subject, text: sent.append(to))
  monkeypatch.setattr(site_settings, "get_settings", lambda: {"site_title": "Free Study Bible"})
  submission = {"id": 5, "form_title": "Prayer request", "submitted_at": "2026-12-17T15:00:00+00:00", "source": "public"}
  assert form_submission_emails.notify(submission, [4], [naomi]) == 2
  assert sent == ["naomi@form-emails-test.example", "boaz@example.org"]


def test_the_pdf_is_attached_encrypted_with_each_persons_own_password(monkeypatch):
  """2026-12-17, the owner's choice: each person sets an encryption password on My account; without one they get
  the notice alone, asking them to set one."""
  import io

  import accounts
  from accounts import AccountProblem
  from pypdf import PdfReader
  from reportlab.pdfgen import canvas

  with connect() as connection:
    naomi = pii_sql.insert_user(connection, email="naomi@form-emails-test.example", password_hash=accounts.hash_password("login password"), first_name="Naomi")
    orpah = pii_sql.insert_user(connection, email="orpah@form-emails-test.example", password_hash="x", first_name="Orpah")
  with pytest.raises(AccountProblem):
    accounts.set_encryption_password(naomi, "short", "short")
  with pytest.raises(AccountProblem):
    accounts.set_encryption_password(naomi, "Forms only 123", "Forms only 124")
  with pytest.raises(AccountProblem):
    accounts.set_encryption_password(naomi, "login password", "login password")
  user = accounts.set_encryption_password(naomi, "Forms only 123", "Forms only 123")
  assert user["encryption_password_set"] is True and "Forms only" not in str(user)
  with connect() as connection:
    stored = connection.execute("SELECT form_encryption_password FROM users WHERE id = %s", (naomi,)).fetchone()[0]
  assert "Forms only" not in stored

  page = io.BytesIO()
  drawing = canvas.Canvas(page)
  drawing.drawString(100, 700, "Secret answers")
  drawing.save()
  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "on")
  monkeypatch.setattr(form_submission_emails, "filled_pdf", lambda submission: (page.getvalue(), "prayer-5.pdf"))
  monkeypatch.setattr(form_submission_emails, "recipients", lambda uids: {"url": "", "timezone": "UTC", "recipients": []})
  monkeypatch.setattr(site_settings, "get_settings", lambda: {"site_title": "Free Study Bible"})
  sent = []
  monkeypatch.setattr(form_submission_emails, "send", lambda to, subject, text, attachment: sent.append((to, text, attachment)))
  submission = {"id": 5, "form_title": "Prayer request", "submitted_at": "2026-12-17T15:00:00+00:00", "source": "public"}
  assert form_submission_emails.notify(submission, [], [naomi, orpah]) == 2
  by_address = {each[0]: each for each in sent}
  _, text, attachment = by_address["naomi@form-emails-test.example"]
  assert attachment[1] == "prayer-5.pdf" and b"Secret answers" not in attachment[0]
  reader = PdfReader(io.BytesIO(attachment[0]))
  assert reader.is_encrypted and not reader.decrypt("wrong password") and reader.decrypt("Forms only 123")
  assert "Secret answers" in reader.pages[0].extract_text()
  assert "encrypted" in text and "Forms only" not in text
  _, text, attachment = by_address["orpah@form-emails-test.example"]
  assert attachment is None and "set an encryption password" in text

  assert accounts.set_encryption_password(naomi, "", "")["encryption_password_set"] is False
