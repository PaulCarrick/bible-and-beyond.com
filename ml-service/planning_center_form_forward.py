"""A PDF form's answers passed on to a Planning Center form (2026-12-21, the owner's request, for the Benevolence
Assistance Request). An administrator chooses the Planning Center form on the PDF form's Edit page; each new submission
of it, however it came in, is then sent to Planning Center in the background, once.

The site keeps and emails every submission as always, whatever happens here. The owner's rule: a form never makes a new
person in Planning Center. So a submission is sent only as a person Planning Center already has (person_id, never a name
and email address): the connected account it came from when that account has the name on the form, else the one person
with the form's first and last name and its email address. Nobody, or more than one: it is not sent. The name on the
form decides, not only the account, because a member may download a copy for someone else.

FORMS says which PDF field answers which Planning Center question, by Planning Center's numbers (it has no names for
them). A question changed there keeps its number; one deleted there and answered on the PDF stops the submission, with
its words in the note, rather than losing the answer. A form Planning Center calls closed cannot be filled in, so
nothing is sent to it. A submission sent in again in place of an earlier one (api_forms.replace) is not sent again:
Planning Center would have it twice.
"""

import logging
import os
import threading
from datetime import datetime

import planning_center
import planning_center_forms
from planning_center import PlanningCenterProblem
from planning_center_forms import FormsProblem
from search import connect

logger = logging.getLogger(__name__)

URGENT = ("request.is_urgent", "yes")
PAID_DIRECTLY = ("payment.pay_applicant_directly", "yes")
BILL_PAID = ("payment.pay_applicant_directly", "no")
# Each form: its name, the PDF fields naming the person, and its questions. A question has "from" (one PDF field),
# "ticks" (checkboxes: the option of each ticked field) or "address" (a PDF field for each part); "options" gives
# Planning Center's option for each PDF answer, OTHER the words of "other" (its "Include other option"); "when", the PDF
# answer that makes Planning Center ask the question at all.
OTHER = "other"
FORMS = {
  "1393401": {
    "name": "Benevolence Assistance Request",
    "person": ("first_name", "last_name", "email"),
    "questions": {
      "11173432": {"address": ("street_line_1", "city", "state", "zip")},
      "11173434": {"from": "phone"},
      "11173466": {"ticks": {
        "contact.preferred_method.phone_call": "12473698", "contact.preferred_method.text": "12473699",
        "contact.preferred_method.email": "12473700", "contact.preferred_method.in_person": "12473701",
      }},
      "11173828": {"from": "contact.may_leave_message", "options": {"yes": "12474172", "no": "12474173"},
                   "when": ("contact.preferred_method.phone_call", True)},
      "11173470": {"from": "contact.best_times"},
      "11173544": {"from": "contact.safety_notes"},
      "11173496": {"from": "household.adult_count"},
      "11173497": {"from": "household.dependent_count"},
      "11173515": {"from": "income.employment_status", "options": {
        "full_time": "12473731", "part_time": "12473732", "unemployed": "12473733", "retired": "12473734",
        "unable_to_work": "12473735", "student": "12473736", "other": OTHER,
      }, "other": "income.employment_status_other"},
      "11173520": {"from": "income.monthly_income"},
      "11173521": {"from": "income.monthly_expenses"},
      "11173526": {"ticks": {
        "request.need_type.groceries": "12473755", "request.need_type.rent": "12473756",
        "request.need_type.utilities": "12473757", "request.need_type.temporary_lodging": "12473758",
        "request.need_type.transportation": "12473759", "request.need_type.medical_expense": "12473760",
        "request.need_type.other": OTHER,
      }, "other": "request.need_type_other"},
      "11173528": {"from": "request.amount"},
      "11173535": {"from": "request.is_urgent"},
      "11173812": {"from": "request.urgent_reason", "when": URGENT},
      "11173538": {"from": "request.needed_by", "when": URGENT},
      "11173543": {"from": "request.circumstances"},
      "11173550": {"from": "request.fully_meets_need"},
      "11173558": {"from": "request.helped_before"},
      "11173560": {"from": "request.prior_assistance_date", "when": ("request.helped_before", "yes")},
      "11173630": {"from": "payment.pay_applicant_directly", "options": {"yes": "12473865", "no": "12473866"}},
      "11173615": {"from": "payment.direct_payment_reason", "when": PAID_DIRECTLY},
      "11173636": {"from": "payee.name", "when": BILL_PAID},
      "11173645": {"from": "payee.phone", "when": BILL_PAID},
      "11173655": {"from": "payee.reference_number", "when": BILL_PAID},
      "11173657": {"from": "payee.address", "when": BILL_PAID},
      "11173666": {"from": "permissions.contact_payee"},
      "11173670": {"from": "permissions.pastoral_follow_up"},
      "11173671": {"from": "permissions.referrals"},
      "11173673": {"from": "permissions.share_with_agencies"},
      "11173692": {"from": "permissions.prayer", "options": {
        "yes_privately_by_the_ministry_team": "12473985",
        "yes_and_it_may_be_shared_with_the_prayer_team": "12473986", "no_thank_you": "12473987",
      }},
      "11173709": {"from": "applicant_signature.signature"},
      "11173731": {"from": "applicant_signature.electronic_consent"},
      "11173713": {"from": "applicant_signature.printed_name"},
      "11173732": {"from": "applicant_signature.date"},
    },
  },
}
# How a PDF writes a date (its own format first).
DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%m-%d-%Y", "%B %d, %Y", "%b %d, %Y")
YES_OR_NO = {"yes": True, "true": True, "no": False, "false": False}
DUPLICATE = "The same answers came in shortly before; only that one goes to Planning Center."


class NotSent(Exception):
  """Why a submission does not go to Planning Center, in words fit to show and with nothing of the answers in them."""


def is_off() -> bool:
  return os.environ.get("PLANNING_CENTER_FORM_FORWARDING", "on").strip().lower() == "off"


def choices() -> list[dict]:
  """The Planning Center forms a PDF form's answers can go to: those FORMS knows, by name."""
  return sorted(({"id": form_id, "name": form["name"]} for form_id, form in FORMS.items()),
                key=lambda form: form["name"].casefold())


def pdf_fields(form_id: str) -> set[str]:
  """Every PDF field a Planning Center form's answers are read from."""
  names = set(FORMS[form_id]["person"])
  for question in FORMS[form_id]["questions"].values():
    names.update(question.get("ticks") or ())
    names.update(question.get("address") or ())
    names.update(question[key] for key in ("from", "other") if question.get(key))
  return names


# The answers

def _words(data: dict, name: str) -> str:
  value = data.get(name)
  return "" if value is None or isinstance(value, bool) else str(value).strip()


def _other(data: dict, question: dict) -> dict:
  return {"other": _words(data, question.get("other", "")) or "Other"}


def _iso_date(text: str) -> str:
  for date_format in DATE_FORMATS:
    try:
      return datetime.strptime(text, date_format).date().isoformat()
    except ValueError:
      continue
  return text  # not a date: check_answers says so


def _value(data: dict, question: dict, kind: str | None):
  """A question's answer as planning_center_forms.check_answers takes it, or None for no answer."""
  if "when" in question and data.get(question["when"][0]) != question["when"][1]:
    return None
  if "address" in question:
    address = dict(zip(("street_line_1", "city", "state", "zip"),
                       (_words(data, name) for name in question["address"])))
    return address if any(address.values()) else None
  if "ticks" in question:
    return [_other(data, question) if option == OTHER else option
            for name, option in question["ticks"].items() if data.get(name) is True] or None
  value = data.get(question["from"])
  if value in (None, ""):
    return None
  if "options" in question:
    option = question["options"].get(str(value))
    # An answer the list does not have goes on as it is, for check_answers to refuse by the question's name.
    return _other(data, question) if option == OTHER else option or str(value)
  if kind == "boolean":
    return value if isinstance(value, bool) else YES_OR_NO.get(str(value).strip().lower(), str(value))
  if kind == "date":
    return _iso_date(str(value).strip())
  return value


def answers_for(form_id: str, data: dict, fields: list[dict]) -> dict:
  """{Planning Center question: answer} for a submission's data, checked against the form's questions as they are now."""
  known = {field["id"]: field for field in fields}
  given = {}
  for field_id, question in FORMS[form_id]["questions"].items():
    field = known.get(field_id)
    value = _value(data, question, field["kind"] if field else None)
    if value is None:
      continue
    if field is None:
      name = question.get("from") or "/".join(question.get("address") or list(question["ticks"])[:1])
      raise NotSent(f"The question that “{name}” on the PDF answers is no longer on the form in Planning Center.")
    given[field_id] = value
  return planning_center_forms.check_answers(fields, given)


# The person

def _account_person(user_id: int | None, first_name: str, last_name: str) -> str:
  """The Planning Center person of the account a form came from, when that account has the name on the form."""
  if not user_id:
    return ""
  with connect() as connection:
    row = connection.execute(
      "SELECT first_name, last_name FROM users WHERE id = %s AND disabled_at IS NULL", (user_id,),
    ).fetchone()
  if row is None or (
    planning_center._name_key(f"{row[0] or ''} {row[1] or ''}") != planning_center._name_key(f"{first_name} {last_name}")
  ):
    return ""
  try:
    return planning_center_forms._who(user_id)["person_id"]
  except FormsProblem as problem:
    if problem.status:
      raise
    return ""  # not connected, or to another church


def person_for(form_id: str, data: dict, user_id: int | None) -> str:
  """The id of the person in Planning Center a submission is from. Never makes one: NotSent when none is certain."""
  first_name, last_name, email = (_words(data, name) for name in FORMS[form_id]["person"])
  if not first_name or not last_name:
    raise NotSent("The form has no first and last name.")
  person_id = _account_person(user_id, first_name, last_name)
  if person_id:
    return person_id
  if not email:
    raise NotSent("The form has no email address, so the person could not be found in Planning Center.")
  wanted = email.lower()
  matching = {
    str(person["id"]) for person in planning_center._exact(f"{first_name} {last_name}")
    if (person.get("email") or "").strip().lower() == wanted or planning_center._has_address(person["id"], wanted)
  }
  if not matching:
    raise NotSent("No one in Planning Center has this name and email address.")
  if len(matching) > 1:
    raise NotSent("More than one person in Planning Center has this name and email address.")
  return matching.pop()


# Sending

def _set(submission_id: int, state: str, note: str = "", planning_center_submission_id: str = "") -> None:
  with connect() as connection:
    connection.execute(
      """UPDATE api_form_submissions SET planning_center_state = %s, planning_center_note = %s,
      planning_center_submission_id = %s, planning_center_at = now() WHERE id = %s""",
      (state, note[:500], planning_center_submission_id, submission_id),
    )


def _already_sent(submission: dict) -> bool:
  """Whether another submission of the form with the same answers was sent, or is being sent, within a day."""
  with connect() as connection:
    return connection.execute(
      """SELECT EXISTS (SELECT 1 FROM api_form_submissions other JOIN api_form_submissions this
      ON this.template_id = other.template_id AND this.data_fingerprint = other.data_fingerprint
      WHERE this.id = %s AND other.id < this.id AND other.planning_center_state IN ('waiting', 'sent')
      AND other.submitted_at > now() - interval '1 day')""",
      (submission["id"],),
    ).fetchone()[0]


def _post(submission: dict, form_id: str) -> str:
  if _already_sent(submission):
    raise NotSent(DUPLICATE)
  form = planning_center_forms._form(form_id)
  if not form["in_use"]:
    raise NotSent("The form is closed in Planning Center.")
  answers = answers_for(form_id, submission["data"], planning_center_forms.form_fields(form_id))
  person_id = person_for(form_id, submission["data"], submission.get("user_id"))
  answer = planning_center.post(f"people/v2/forms/{form_id}/form_submissions",
                                planning_center_forms.submission_body({"person_id": person_id}, answers))
  return str((answer.get("data") or {}).get("id") or "")


def forward(submission: dict, form_id: str) -> str:
  """Sends one submission (api_forms.get_submission's, with its data) and keeps how it went. Returns the state. Never
  raises, and never tried again by itself: Planning Center may have taken one it did not answer."""
  state, note, sent_id = "not_sent", "", ""
  try:
    sent_id = _post(submission, form_id)
    state = "sent"
  except (NotSent, FormsProblem, PlanningCenterProblem) as problem:
    note = str(problem)
  except Exception as problem:
    note = "Something went wrong on the site."
    logger.exception("Form submission %s: passing it on to Planning Center failed (%s).", submission["id"], type(problem).__name__)
  try:
    _set(submission["id"], state, note, sent_id)
  except Exception as problem:
    logger.error("Form submission %s: its Planning Center state was not kept (%s).", submission["id"], type(problem).__name__)
  logger.warning("Form submission %s: %s Planning Center form %s.", submission["id"],
                 "sent to" if state == "sent" else "not sent to", form_id)
  return state


def will_forward(template: dict) -> bool:
  return bool(template.get("planning_center_form_id") in FORMS and not is_off() and planning_center.is_configured())


def start(submission: dict, form_id: str, afterwards=None) -> threading.Thread:
  """Sends a new submission in a thread of its own, so whoever sent the form in is answered at once, then calls
  afterwards (the emails about it, which say how this went). Not a daemon thread: the command-line tool an
  administrator's upload runs in waits for it."""
  _set(submission["id"], "waiting")

  def run():
    forward(submission, form_id)
    if afterwards:
      afterwards()

  thread = threading.Thread(target=run)
  thread.start()
  return thread


def describe(state: str, note: str) -> str:
  """How a submission's sending went, in words: "" when it was never meant to go."""
  return {"waiting": "Not finished yet.", "sent": "Sent.", "not_sent": f"Not sent. {note}".strip()}.get(state, "")
