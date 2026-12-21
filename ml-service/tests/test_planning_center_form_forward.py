"""A PDF form's answers passed on to a Planning Center form (planning_center_form_forward.py). Planning Center is faked
and nothing is ever sent to it; the site's own tables are real (form ids starting api-test-, test accounts)."""

from types import SimpleNamespace

import httpx
import pytest

import api_forms
import form_submission_emails
import planning_center
import planning_center_form_forward as forwarding
from formatted_text import FormattedTextProblem
from pypdf import PdfReader
from tests.test_planning_center_forms import ROOT, Answer, _user_id, connect_member
from tests.test_public_forms import member_client, members, own_rows  # noqa: F401 (fixtures)

FORM_ID = "1393401"
# The questions of the real form (its field map, read 2026-12-21): kind, required, conditional.
TEXT = {"11173470", "11173812", "11173543", "11173544", "11173560", "11173615", "11173636", "11173645", "11173655",
        "11173657", "11173709", "11173713"}
NUMBERS = {"11173496", "11173497", "11173520", "11173521", "11173528"}
BOOLEANS = {"11173535", "11173550", "11173558", "11173666", "11173670", "11173671", "11173673", "11173731"}
OTHER_KINDS = {"11173432": "address", "11173434": "phone_number", "11173466": "checkboxes", "11173526": "checkboxes",
               "11173538": "date", "11173732": "date", "11173828": "dropdown", "11173515": "dropdown",
               "11173630": "dropdown", "11173692": "dropdown"}
REQUIRED = {"11173432", "11173434", "11173466", "11173496", "11173515", "11173526", "11173528", "11173630", "11173709",
            "11173731", "11173713", "11173732"}
WITH_OTHER = {"11173515", "11173526"}

ANSWERS = {
  "first_name": "Ada", "last_name": "Tester", "email": "ada@example.org", "phone": "(360) 555-1234",
  "street_line_1": "1 Main St", "city": "Eastsound", "state": "WA", "zip": "98245",
  "contact.preferred_method.email": True, "contact.preferred_method.phone_call": True, "contact.may_leave_message": "yes",
  "household.adult_count": "2", "income.employment_status": "other", "income.employment_status_other": "Seasonal work",
  "request.need_type.rent": True, "request.need_type.other": True, "request.need_type_other": "Firewood",
  "request.amount": "$1,250.50", "request.is_urgent": "yes", "request.urgent_reason": "Eviction",
  "request.needed_by": "12/31/2026", "request.helped_before": "no", "request.prior_assistance_date": "left over",
  "payment.pay_applicant_directly": "no", "payee.name": "A Landlord", "payee.phone": "(360) 555-9999",
  "permissions.prayer": "no_thank_you", "applicant_signature.signature": "Ada Tester",
  "applicant_signature.printed_name": "Ada Tester", "applicant_signature.electronic_consent": True,
  "applicant_signature.date": "12/21/2026",
}


def questions() -> dict:
  kinds = {**dict.fromkeys(TEXT, "string"), **dict.fromkeys(NUMBERS, "number"), **dict.fromkeys(BOOLEANS, "boolean"),
           **OTHER_KINDS}
  data, included = [], []
  for sequence, (field_id, question) in enumerate(forwarding.FORMS[FORM_ID]["questions"].items(), 1):
    options = [option for option in {**question.get("options", {}), **question.get("ticks", {})}.values()
               if option != forwarding.OTHER]
    included += [{"type": "FormFieldOption", "id": option, "attributes": {"label": option, "sequence": 1}} for option in options]
    data.append({
      "type": "FormField", "id": field_id,
      "attributes": {"field_type": kinds[field_id], "label": f"Question {field_id}", "required": field_id in REQUIRED,
                     "sequence": sequence, "settings": {"other": True} if field_id in WITH_OTHER else {}},
      "relationships": {"options": {"data": [{"type": "FormFieldOption", "id": option} for option in options]},
                        "form_field_conditions": {"data": []}},
    })
  return {"data": data, "included": included}


class AtOnce:
  """A thread that runs when it is started."""

  def __init__(self, target):
    self.start = target


class Church:
  """A made-up Planning Center: its people {id: (first, last, [addresses])}, the form, and what was posted."""

  def __init__(self):
    self.people = {"501": ("Ada", "Tester", ["ada@example.org"])}
    self.active, self.refuses, self.questions, self.posted = True, False, questions(), []

  def get(self, address, params=None, auth=None, headers=None, timeout=None):
    path = address[len(ROOT) + 1:]
    if path == f"people/v2/forms/{FORM_ID}":
      return Answer(200, {"data": {"type": "Form", "id": FORM_ID, "attributes": {"name": "Benevolence", "active": self.active}}})
    if path == f"people/v2/forms/{FORM_ID}/fields":
      return Answer(200, self.questions)
    if path == "people/v2":
      return Answer(200, {"data": {"type": "Organization", "id": "777", "attributes": {"name": "Test church"}}})
    if path == "people/v2/people":
      return Answer(200, {"data": [
        {"type": "Person", "id": person_id, "attributes": {"first_name": first, "last_name": last, "name": f"{first} {last}"}}
        for person_id, (first, last, _) in self.people.items()
      ]})
    if path.startswith("people/v2/people/") and path.endswith("/emails"):
      return Answer(200, {"data": [{"type": "Email", "id": "1", "attributes": {"address": each}}
                                   for each in self.people[path.split("/")[3]][2]]})
    return Answer(404, {})

  def post(self, address, json=None, auth=None, headers=None, timeout=None):
    if self.refuses:
      return Answer(403, {"errors": [{"detail": "Form is closed"}]})
    self.posted.append((address[len(ROOT) + 1:], json))
    return Answer(201, {"data": {"type": "FormSubmission", "id": "9001"}})


@pytest.fixture
def church(monkeypatch, members):  # noqa: F811
  planning_center._cache.clear()
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  monkeypatch.setenv("PLANNING_CENTER_FORM_FORWARDING", "on")
  fake = Church()
  monkeypatch.setattr(httpx, "get", fake.get)
  monkeypatch.setattr(httpx, "post", fake.post)
  # In the same thread, so a test sees how it went.
  monkeypatch.setattr(forwarding, "threading", SimpleNamespace(Thread=AtOnce))
  yield fake
  planning_center._cache.clear()


def field_pdf(path, names):
  from reportlab.pdfgen import canvas

  page = canvas.Canvas(str(path))
  page.drawString(50, 820, "Help")
  for number, name in enumerate(sorted(names)):
    page.acroForm.textfield(name=name, x=50, y=800 - 15 * number, width=200, height=12, tooltip=name)
  page.save()
  return path


@pytest.fixture
def form(tmp_path, church):
  return api_forms.upload_template(
    "api-test-help", field_pdf(tmp_path / "help.pdf", forwarding.pdf_fields(FORM_ID)), "help.pdf",
    {"title": "Help", "is_public": True, "planning_center_form_id": FORM_ID}, "ruth",
  )


def sent_in(user_id=None, **changes) -> dict:
  data = {name: value for name, value in {**ANSWERS, **changes}.items() if value is not None}
  submission = api_forms.submit("api-test-help", data, "a test", source="public", user_id=user_id, checks=False)
  return api_forms.get_submission(submission["id"])


def values(posted) -> dict:
  found = {}
  for each in posted[1]["included"]:
    found.setdefault(each["attributes"]["form_field_id"], []).append(each["attributes"]["value"])
  return found


def test_the_answers_go_to_the_person_planning_center_already_has(church, form):
  assert form["planning_center_form_id"] == FORM_ID
  submission = sent_in()
  assert (submission["planning_center_state"], submission["planning_center_note"]) == ("sent", "")
  [(path, body)] = church.posted
  assert path == f"people/v2/forms/{FORM_ID}/form_submissions"
  # Only ever a person it has: never a name and address it could make a new one from.
  assert body["data"]["attributes"] == {"person_id": "501"}
  answers = values(church.posted[0])
  assert answers["11173432"] == [{"location": "Home", "street": "1 Main St", "city": "Eastsound", "state": "WA",
                                  "zip": "98245", "country_code": "US"}]
  assert answers["11173466"] == ["12473698", "12473700"]
  assert answers["11173828"] == ["12474172"]
  assert answers["11173515"] == [{"other": "Seasonal work"}]
  assert answers["11173526"] == ["12473756", {"other": "Firewood"}]
  assert answers["11173535"] == ["true"] and answers["11173558"] == ["false"] and answers["11173731"] == ["true"]
  assert answers["11173538"] == ["2026-12-31"] and answers["11173732"] == ["2026-12-21"]
  assert answers["11173630"] == ["12473866"] and answers["11173645"] == ["(360) 555-9999"]
  assert answers["11173692"] == ["12473987"]
  # Not helped before, so what was left in the box about when is not sent.
  assert "11173560" not in answers


def test_no_one_or_more_than_one_match_is_kept_but_not_sent(church, form):
  # The name alone is not enough, nor the address alone; any of a person's addresses counts.
  for people, note in (
    ({"501": ("Ada", "Tester", ["other@example.org"])}, "No one in Planning Center"),
    ({"501": ("Bob", "Tester", ["ada@example.org"])}, "No one in Planning Center"),
    ({"501": ("Ada", "Tester", ["ada@example.org"]), "502": ("ada", "tester", ["x@example.org", "ADA@example.org"])}, "More than one"),
  ):
    planning_center._cache.clear()
    church.people = people
    submission = sent_in(**{"request.circumstances": note + str(people)})
    assert submission["planning_center_state"] == "not_sent" and submission["planning_center_note"].startswith(note)
    assert submission["data"]["first_name"] == "Ada"
  assert church.posted == []


def test_a_connected_account_is_used_only_for_its_own_name(church, form):
  member_client("ada")
  connect_member("ada", "700", "Ada", "Tester")
  sent_in(_user_id("ada"), email="new-address@example.org")
  assert church.posted[0][1]["data"]["attributes"] == {"person_id": "700"}
  # A helper's copy, filled in for someone else, never goes in the helper's name.
  connect_member("ada", "700", "Helen", "Helper")
  sent_in(_user_id("ada"))
  assert church.posted[1][1]["data"]["attributes"] == {"person_id": "501"}


def test_a_closed_form_a_refusal_and_a_changed_form_lose_nothing(church, form):
  church.active = False
  closed = sent_in()
  assert closed["planning_center_note"] == "The form is closed in Planning Center." and church.posted == []
  church.active, church.refuses = True, True
  planning_center._cache.clear()
  refused = sent_in()
  assert refused["planning_center_state"] == "not_sent" and refused["planning_center_note"]
  assert refused["data"]["request.amount"] == "$1,250.50"
  church.refuses = False
  missing = sent_in(phone=None)
  assert missing["planning_center_note"] == "Please answer: Question 11173434."
  planning_center._cache.clear()
  church.questions["data"] = [each for each in church.questions["data"] if each["id"] != "11173528"]
  changed = sent_in()
  assert "“request.amount”" in changed["planning_center_note"] and church.posted == []


def test_the_same_answers_and_a_replacement_are_sent_once(church, form):
  first = sent_in()
  assert sent_in()["planning_center_note"] == forwarding.DUPLICATE
  api_forms.replace(first["id"], {**ANSWERS, "request.amount": "900"}, "staff")
  assert len(church.posted) == 1
  assert api_forms.get_submission(first["id"])["planning_center_state"] == "sent"


def test_the_email_says_how_it_went(church, form, monkeypatch):
  told = []
  monkeypatch.setattr(form_submission_emails, "notify", lambda submission, uids, user_ids: told.append(submission))
  api_forms.update_template("api-test-help", {"title": "Help", "notify_uids": [1]})
  sent_in()
  church.people = {}
  planning_center._cache.clear()
  sent_in(**{"request.amount": "10"})
  assert [each["planning_center_state"] for each in told] == ["sent", "not_sent"] and "data" not in told[0]
  assert "Planning Center: Sent." in form_submission_emails.notice(told[0], "", "UTC")[1]
  words = form_submission_emails.notice(told[1], "", "UTC")[1]
  assert "Planning Center: Not sent. No one in Planning Center has this name and email address." in words
  assert "Ada" not in words


def test_nothing_goes_without_a_planning_center_token_or_a_chosen_form(church, form, monkeypatch):
  monkeypatch.delenv("PLANNING_CENTER_APP_ID")
  assert sent_in()["planning_center_state"] == ""
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  assert api_forms.update_template("api-test-help", {"title": "Help"})["planning_center_form_id"] == FORM_ID
  assert api_forms.update_template("api-test-help", {"title": "Help", "planning_center_form_id": ""})["planning_center_form_id"] == ""
  assert sent_in()["planning_center_state"] == "" and church.posted == []


def test_a_pdf_without_the_forms_fields_cannot_be_tied_to_it(tmp_path, church):
  details = {"title": "Help", "planning_center_form_id": FORM_ID}
  names = forwarding.pdf_fields(FORM_ID) - {"last_name"}
  with pytest.raises(FormattedTextProblem, match="“last_name”"):
    api_forms.upload_template("api-test-help", field_pdf(tmp_path / "old.pdf", names), "old.pdf", details, "ruth")
  with pytest.raises(FormattedTextProblem, match="cannot take"):
    api_forms.upload_template("api-test-help", field_pdf(tmp_path / "old.pdf", names), "old.pdf",
                              {"title": "Help", "planning_center_form_id": "5"}, "ruth")


def test_a_field_is_filled_only_by_its_whole_name(tmp_path):
  """2026-12-21: "phone" filled in "payee.phone" too, so a member's own number stood as the payee's."""
  import io

  import public_forms

  path = field_pdf(tmp_path / "two.pdf", ["phone", "email"])
  from pypdf import PdfWriter
  from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

  # payee.phone: a box named phone under a parent named payee, as Acrobat keeps it.
  writer = PdfWriter(clone_from=PdfReader(str(path)))
  page, form = writer.pages[0], writer._root_object["/AcroForm"].get_object()
  own = next(each for each in page["/Annots"] if each.get_object()["/T"] == "phone").get_object()
  parent = writer._add_object(DictionaryObject({NameObject("/T"): TextStringObject("payee"), NameObject("/Kids"): ArrayObject()}))
  child = DictionaryObject(own)
  child[NameObject("/Parent")] = parent
  child = writer._add_object(child)
  parent.get_object()["/Kids"].append(child)
  page["/Annots"].append(child)
  form["/Fields"].append(parent)
  writer.write(str(path))

  stamped = PdfReader(io.BytesIO(public_forms._stamp(path, "a-key", {"phone": "360-555-1234"})))
  fields = stamped.get_fields()
  assert fields["phone"]["/V"] == "360-555-1234" and not fields["payee.phone"].get("/V")
  assert len(stamped.pages[0]["/Annots"]) == 4  # the three boxes and the hidden id


def test_someone_with_no_account_downloads_and_submits_without_logging_in(church, form):
  import io
  from urllib.parse import urlencode

  from fastapi.testclient import TestClient

  import public_forms
  from main import app

  visitor = TestClient(app)
  copy = visitor.get("/v1/public/forms/api-test-help/form.pdf")
  assert copy.status_code == 200
  key = PdfReader(io.BytesIO(copy.content)).get_fields()[public_forms.KEY_FIELD]["/V"]
  # Every box of this test's PDF is a text box, so only its words are sent; Planning Center then misses answers.
  words = {name: value for name, value in ANSWERS.items() if isinstance(value, str)}
  answer = visitor.post("/v1/public/forms/api-test-help/submissions", content=urlencode({**words, public_forms.KEY_FIELD: key}),
                        headers={"content-type": "application/x-www-form-urlencoded"})
  # Taken all the same, with no word of Planning Center to the person who sent it.
  assert answer.status_code == 201 and "Planning Center" not in answer.text
  [kept] = api_forms.list_submissions("api-test-help")["submissions"]
  assert kept["planning_center_state"] == "not_sent" and kept["planning_center_note"].startswith("Please answer")
