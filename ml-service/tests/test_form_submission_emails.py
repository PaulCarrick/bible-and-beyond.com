"""Tests for the emails about forms sent in (form_submission_emails.py). They use the real tables, only their own rows
(form ids starting api-test-), and fake Drupal (who to email) and the mail server."""

import pytest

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
  monkeypatch.setattr(form_submission_emails, "notify_later", lambda submission, uids: started.append((submission, uids)))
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
