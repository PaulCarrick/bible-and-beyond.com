"""Planning Center forms filled in on My forms (planning_center_forms.py). Planning Center is faked; the site's own
tables are real (their own form ids, test accounts and groups)."""

import httpx
import pytest

import pii
import planning_center
import planning_center_forms
from planning_center_forms import FormsProblem
from search import connect
from tests.test_public_forms import MEMBERS_DOMAIN, make_group, member_client, members  # noqa: F401 (a fixture)

ROOT = planning_center.API_ADDRESS
FORM_ID = "99000001"
HARD_FORM_ID = "99000002"


class Answer:
  def __init__(self, status, body=None):
    self.status_code = status
    self._body = body
    self.headers = {}

  def json(self):
    return self._body


def field(field_id, field_type, label, sequence, required=True, options=(), conditional=False):
  return {
    "type": "FormField", "id": field_id,
    "attributes": {"field_type": field_type, "label": label, "required": required, "sequence": sequence},
    "relationships": {
      "options": {"data": [{"type": "FormFieldOption", "id": each} for each in options]},
      "form_field_conditions": {"data": [{"type": "FormFieldCondition", "id": "c1"}] if conditional else []},
    },
  }


FIELDS = {
  FORM_ID: {
    "data": [
      field("1", "phone_number", "Phone", 1),
      field("2", "string", "What do you need?", 2),
      field("3", "number", "Amount", 3),
      field("4", "date", "Needed by", 4),
      field("5", "address", "Address", 5, required=False),
      field("6", "checkboxes", "Kind of need", 6, required=False, options=("o1", "o2")),
      field("7", "file", "A receipt", 7, required=False),
      field("8", "string", "Only if asked", 8, conditional=True),
    ],
    "included": [
      {"type": "FormFieldOption", "id": "o1", "attributes": {"label": "Rent", "sequence": 1}},
      {"type": "FormFieldOption", "id": "o2", "attributes": {"label": "Food", "sequence": 2}},
    ],
  },
  HARD_FORM_ID: {"data": [field("9", "file", "A receipt", 1)]},
}


@pytest.fixture
def pco(monkeypatch, members):  # noqa: F811
  """Planning Center faked: two forms, their fields, and the submissions posted to it (in `posted`)."""
  planning_center._cache.clear()
  monkeypatch.setenv("PLANNING_CENTER_APP_ID", "test-app")
  monkeypatch.setenv("PLANNING_CENTER_SECRET", "test-secret")
  posted = []

  def fake_get(address, params=None, auth=None, headers=None, timeout=None):
    path = address[len(ROOT) + 1:]
    if path == "people/v2/forms":
      return Answer(200, {"data": [
        {"type": "Form", "id": FORM_ID, "attributes": {"name": "Benevolence Request (test)"}},
        {"type": "Form", "id": HARD_FORM_ID, "attributes": {"name": "Receipts (test)"}},
        {"type": "Form", "id": "99000003", "attributes": {"name": "Old (test)", "archived_at": "2020-01-01"}},
      ]})
    for form_id, name in ((FORM_ID, "Benevolence Request (test)"), (HARD_FORM_ID, "Receipts (test)")):
      if path == f"people/v2/forms/{form_id}":
        return Answer(200, {"data": {"type": "Form", "id": form_id, "attributes": {"name": name}}})
      if path == f"people/v2/forms/{form_id}/fields":
        return Answer(200, FIELDS[form_id])
    if path == "people/v2":
      return Answer(200, {"data": {"type": "Organization", "id": "777", "attributes": {"name": "Test church"}}})
    if path.startswith(f"people/v2/forms/{FORM_ID}/form_submissions/") and path.endswith("/form_submission_values"):
      return Answer(200, {
        "data": [
          {"type": "FormSubmissionValue", "id": "v2", "attributes": {"display_value": "Food"},
           "relationships": {"form_field": {"data": {"type": "FormField", "id": "6"}}}},
          {"type": "FormSubmissionValue", "id": "v1", "attributes": {"display_value": "Rent"},
           "relationships": {"form_field": {"data": {"type": "FormField", "id": "6"}}}},
          {"type": "FormSubmissionValue", "id": "v0", "attributes": {"display_value": "Groceries"},
           "relationships": {"form_field": {"data": {"type": "FormField", "id": "2"}}}},
        ],
        "included": [
          {"type": "FormField", "id": "6", "attributes": {"label": "Kind of need", "sequence": 6}},
          {"type": "FormField", "id": "2", "attributes": {"label": "What do you need?", "sequence": 2}},
        ],
      })
    return Answer(404, {})

  def fake_post(address, json=None, auth=None, headers=None, timeout=None):
    posted.append((address[len(ROOT) + 1:], json))
    return Answer(201, {"data": {"type": "FormSubmission", "id": f"5{len(posted)}"}})

  monkeypatch.setattr(httpx, "get", fake_get)
  monkeypatch.setattr(httpx, "post", fake_post)

  def clean():
    with connect() as connection:
      connection.execute("DELETE FROM planning_center_form_sends WHERE form_id LIKE '990000%'")
      connection.execute("DELETE FROM planning_center_forms WHERE form_id LIKE '990000%'")

  clean()
  yield posted
  clean()
  planning_center._cache.clear()


GOOD = {"1": "(360) 555-1234", "2": "Groceries", "3": "$1,250.50", "4": "2026-12-31", "6": ["o2", "o1"]}


def connect_member(name, person_id, first_name="", last_name=""):
  """Connects a test member's account to a made-up Planning Center person of the fake church ("777")."""
  with connect() as connection:
    connection.execute(
      "UPDATE users SET planning_center_person_id = %s, planning_center_org_id = '777', "
      "first_name = COALESCE(NULLIF(%s, ''), first_name), last_name = COALESCE(NULLIF(%s, ''), last_name) "
      "WHERE email_lookup = %s",
      (person_id, first_name, last_name, pii.email_lookup(name + "@" + MEMBERS_DOMAIN)),
    )


def _user_id(name):
  with connect() as connection:
    return connection.execute("SELECT id FROM users WHERE email_lookup = %s",
                              (pii.email_lookup(name + "@" + MEMBERS_DOMAIN),)).fetchone()[0]


def shown_fields():
  return planning_center_forms.form_fields(FORM_ID)


def test_answers_are_checked_and_put_as_planning_center_takes_them(pco):
  fields = shown_fields()
  assert [each["kind"] for each in fields] == ["phone", "text", "number", "date", "address", "checkboxes", None, "text"]
  assert fields[7]["required"] is False  # shown only on a condition

  answers = planning_center_forms.check_answers(fields, {
    **GOOD, "5": {"street_line_1": "1 Main St", "street_line_2": "Apt 2", "city": "Eastsound", "state": "WA",
                  "zip": "98245", "country_code": ""},
  })
  assert answers["1"] == {"number": "(360) 555-1234", "location": "Mobile"}
  assert answers["3"] == "1250.50"
  assert answers["5"] == {"location": "Home", "street": "1 Main St\nApt 2", "city": "Eastsound", "state": "WA",
                          "zip": "98245", "country_code": "US"}
  assert answers["6"] == ["o1", "o2"]

  body = planning_center_forms.submission_body({"person_id": "42"}, answers)
  assert body["data"] == {"type": "FormSubmission", "attributes": {"person_id": "42"}}
  assert [each["attributes"]["form_field_id"] for each in body["included"]].count("6") == 2

  with pytest.raises(FormsProblem, match="Please answer: What do you need"):
    planning_center_forms.check_answers(fields, {**GOOD, "2": "  "})
  with pytest.raises(FormsProblem, match="must be a number"):
    planning_center_forms.check_answers(fields, {**GOOD, "3": "a lot"})
  with pytest.raises(FormsProblem, match="must be a date"):
    planning_center_forms.check_answers(fields, {**GOOD, "4": "2026-02-30"})
  with pytest.raises(FormsProblem, match="not on the form"):
    planning_center_forms.check_answers(fields, {**GOOD, "6": ["o9"]})
  with pytest.raises(FormsProblem, match="not on the form"):
    planning_center_forms.check_answers(fields, {**GOOD, "7": "a file"})
  with pytest.raises(FormsProblem, match="needs its city"):
    planning_center_forms.check_answers(fields, {**GOOD, "5": {"street_line_1": "1 Main St", "state": "WA", "zip": "1"}})


def test_a_form_the_site_cannot_fill_in_is_not_offered_and_offered_ones_go_by_group(pco):
  listed = planning_center_forms.list_forms()["forms"]
  assert [each["id"] for each in listed if each["id"].startswith("990000")] == [FORM_ID, HARD_FORM_ID]
  assert planning_center_forms.get_form(HARD_FORM_ID)["problems"]
  with pytest.raises(FormsProblem, match="cannot offer"):
    planning_center_forms.save_form(HARD_FORM_ID, {"is_offered": True}, "Tests")

  greeters = make_group("Greeters")
  ruth, sam, ann = member_client("ruth", (greeters,)), member_client("sam"), member_client("ann", (greeters,))
  connect_member("ruth", "41")
  connect_member("sam", "43")
  kept = planning_center_forms.save_form(FORM_ID, {"is_offered": True, "group_ids": [greeters]}, "Tests")
  assert kept["is_offered"] and kept["group_ids"] == [greeters]

  def offered(client):
    return [each["id"] for each in client.get("/my-forms").json()["planning_center_forms"]]

  assert offered(ruth) == [FORM_ID]
  assert offered(sam) == []
  assert offered(ann) == []  # in the group, but not connected to Planning Center
  assert ann.get(f"/my-forms/planning-center/{FORM_ID}/fields").status_code == 404
  assert sam.get(f"/my-forms/planning-center/{FORM_ID}/fields").status_code == 404
  shown = ruth.get(f"/my-forms/planning-center/{FORM_ID}/fields").json()
  assert [each["id"] for each in shown["fields"]] == ["1", "2", "3", "4", "5", "6", "8"]


def test_a_member_sends_a_form_once_and_reads_the_answers_back(pco):
  planning_center_forms.save_form(FORM_ID, {"is_offered": True}, "Tests")
  ruth = member_client("ruth")
  connect_member("ruth", "41", "Ruth", "Moab")

  sent = ruth.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD})
  assert sent.status_code == 200, sent.text
  assert sent.json()["received"] is True
  path, body = pco[0]
  assert path == f"people/v2/forms/{FORM_ID}/form_submissions"
  assert body["data"]["attributes"] == {"person_id": "41"}

  again = ruth.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD})
  assert again.json()["received"] is False
  assert len(pco) == 1

  missing = ruth.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": {**GOOD, "2": ""}})
  assert missing.status_code == 422

  listed = ruth.get("/my-forms").json()["planning_center_sent"]
  assert [each["form_title"] for each in listed] == ["Benevolence Request (test)"]
  answers = ruth.get(f"/my-forms/planning-center/sent/{listed[0]['id']}").json()
  assert answers["values"] == [{"name": "What do you need?", "value": "Groceries"},
                               {"name": "Kind of need", "value": "Food, Rent"}]
  assert member_client("sam").get(f"/my-forms/planning-center/sent/{listed[0]['id']}").status_code == 404


def test_only_a_connected_member_sends_so_no_new_person_is_ever_made_and_the_daily_limit_holds(pco, monkeypatch):
  planning_center_forms.save_form(FORM_ID, {"is_offered": True}, "Tests")
  ann = member_client("ann")
  with connect() as connection:
    connection.execute("UPDATE users SET first_name = 'Ann', last_name = 'Lee' WHERE email_lookup = %s",
                       (pii.email_lookup("ann@" + MEMBERS_DOMAIN),))
  refused = ann.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD})
  assert refused.status_code == 404
  with pytest.raises(FormsProblem, match="not connected"):
    planning_center_forms._who(_user_id("ann"))
  assert pco == []

  # Connected to another church's Planning Center: refused too.
  connect_member("ann", "42")
  with connect() as connection:
    connection.execute("UPDATE users SET planning_center_org_id = '888' WHERE email_lookup = %s",
                       (pii.email_lookup("ann@" + MEMBERS_DOMAIN),))
  other = ann.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD})
  assert other.status_code == 422 and "another church" in other.json()["detail"]
  assert pco == []

  connect_member("ann", "42")
  assert ann.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD}).json()["received"]
  assert pco[0][1]["data"]["attributes"] == {"person_id": "42"}

  monkeypatch.setattr(planning_center_forms, "SENT_A_DAY", 1)
  over = ann.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": {**GOOD, "2": "Rent"}})
  assert over.status_code == 422 and "tomorrow" in over.json()["detail"]


def test_planning_centers_html_descriptions_are_cleaned_and_kept_as_html():
  described = planning_center_forms._description(
    '<div><em>Benevolence: noun<br>1. Goodwill</em><script>alert(1)</script></div>'
  )
  assert described["html"] == "<em>Benevolence: noun<br>1. Goodwill</em>"
  assert described["text"] == "Benevolence: noun\n1. Goodwill"
  assert planning_center_forms._description(None) == {"html": "", "text": ""}


def test_the_admin_lists_reads_and_deletes_only_the_sites_record_of_a_send(pco, monkeypatch):
  planning_center_forms.save_form(FORM_ID, {"is_offered": True}, "Tests")
  ruth = member_client("ruth")
  connect_member("ruth", "41", "Ruth", "Moab")
  assert ruth.post(f"/my-forms/planning-center/{FORM_ID}/send", json={"data": GOOD}).json()["received"]

  listed = planning_center_forms.admin_sends(FORM_ID)
  assert listed["total"] == 1 and {"id": FORM_ID, "title": "Benevolence Request (test)"} in listed["forms"]
  send = listed["sends"][0]
  assert (send["form_title"], send["submitted_by"]) == ("Benevolence Request (test)", "Ruth Moab")

  shown = planning_center_forms.admin_send(send["id"])
  assert shown["values"][0] == {"name": "What do you need?", "value": "Groceries"} and shown["answers_problem"] == ""

  # Planning Center not answering still shows the record, with words saying why.
  monkeypatch.setattr(httpx, "get", lambda *arguments, **keywords: Answer(500, {}))
  planning_center._cache.clear()
  failed = planning_center_forms.admin_send(send["id"])
  assert failed["values"] == [] and failed["answers_problem"]

  posted_before = len(pco)
  assert planning_center_forms.delete_send(send["id"])["id"] == send["id"]
  assert len(pco) == posted_before  # nothing was sent to Planning Center
  assert planning_center_forms.admin_sends(FORM_ID)["total"] == 0
  with pytest.raises(FormsProblem):
    planning_center_forms.admin_send(send["id"])
