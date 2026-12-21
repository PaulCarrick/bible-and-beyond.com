"""Emails about forms sent in (added 2026-12-16 at the owner's request: "A way to add people that get emailed on a
successful form submission", like the other admin pages' choices of who to email). Each API form has its own list,
chosen under "Email these people when a form is sent in" on its Edit page (ApiFormForm). **Since 2026-12-17 they are
any of the site's accounts** (the owner: "pick any site user (again multiples are allowed)"; often office staff who
are not administrators), kept as their ids in api_form_templates.notify_user_ids. Forms saved before then may still
hold Drupal users in notify_uids; they keep getting the emails until the form is next saved, when the Edit page puts
them in the new list (matched by address) and clears the old one.

When a form is kept (api_forms.submit, from the API, the PDF's own Submit button or My forms), each chosen account
that is still open and has an email address gets a plain email: the form's title, how and when it came
(no admin link: most who get it are not administrators). **The answers are never in the email's own
words**, as they are likely to hold people's names, addresses and phone numbers. **The filled-in PDF is attached
only encrypted** (AES-256) with the person's own encryption password, set on My account (accounts.
set_encryption_password; the owner's choice, 2026-12-17: nothing secret travels with the email). Someone without
one gets the notice alone, with a line asking them to set one (the owner's choice the same day). The Drupal users
of an older choice get the notice alone.
The site accounts' addresses are read (decrypted) when the form arrives; the admin site's address, its time zone and
any old Drupal users are read through drush, as for voicemail (voicemail.notify). Without drush the site accounts
still get the email, without the link. It runs in a thread of its own, so the sender is answered at once; a failure is logged (never an
address) and never touches the submission. FORM_SUBMISSION_EMAILS=off stops these emails (the tests set it).
"""

import io
import json
import logging
import os
import secrets
import shlex
import subprocess
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

# {uids} is replaced with a JSON list of whole numbers (checked below), never with anything typed.
RECIPIENTS_PHP = r"""
$answer = [
  'url' => (string) \Drupal::config('bible_admin.api_forms')->get('submissions_url'),
  'timezone' => (string) (\Drupal::config('system.date')->get('timezone.default') ?: 'UTC'),
  'recipients' => [],
];
$uids = array_values(array_filter(array_map('intval', json_decode('{uids}', TRUE) ?: [])));
foreach ($uids ? \Drupal\user\Entity\User::loadMultiple($uids) : [] as $account) {
  if ($account->isActive() && $account->getEmail() && $account->hasPermission('use the api')) {
    $answer['recipients'][] = ['name' => $account->getDisplayName(), 'email' => $account->getEmail()];
  }
}
echo json_encode($answer);
"""


class NoticeProblem(Exception):
  """Who to email could not be read."""


def is_off() -> bool:
  return os.environ.get("FORM_SUBMISSION_EMAILS", "on").strip().lower() == "off"


def _whole_numbers(values) -> list[int]:
  return [int(value) for value in values or [] if isinstance(value, int) and not isinstance(value, bool) and value > 0]


def recipients(uids: list[int]) -> dict:
  """{url, timezone, recipients: [{name, email}]}, read from Drupal now: url, the admin site's "Forms sent in" page
  (kept when an API form is saved), the site's time zone, and the Drupal users of an older choice (uids) who may
  still have the emails."""
  import contact

  numbers = _whole_numbers(uids)
  drush = shlex.split(os.environ.get("DRUSH_COMMAND", "")) or [str(contact.DRUPAL_DIRECTORY / "vendor" / "bin" / "drush")]
  completed = subprocess.run(
    [*drush, "php:eval", RECIPIENTS_PHP.replace("{uids}", json.dumps(numbers))],
    cwd=contact.DRUPAL_DIRECTORY, capture_output=True, text=True, timeout=60,
  )
  if completed.returncode != 0:
    raise NoticeProblem("drush could not read who to email about the form")
  return json.loads(completed.stdout.strip().splitlines()[-1])


def site_recipients(user_ids: list[int]) -> list[dict]:
  """[{name, email, password}]: the chosen site accounts that are still open and have an email address, with their
  encryption password (None when they have not set one)."""
  import pii
  from search import connect

  numbers = _whole_numbers(user_ids)
  if not numbers:
    return []
  with connect() as connection:
    rows = connection.execute(
      """SELECT COALESCE(NULLIF(trim(concat_ws(' ', first_name, last_name)), ''), ''), email,
      form_encryption_password FROM users
      WHERE id = ANY(%s) AND disabled_at IS NULL AND email IS NOT NULL ORDER BY id""",
      (numbers,),
    ).fetchall()
  people = [{"name": row[0], "email": pii.decrypt(row[1]) or "", "password": pii.decrypt(row[2])} for row in rows]
  return [person for person in people if person["email"]]


def how_it_came(submission: dict) -> str:
  """How the form arrived, in words, without naming anyone who filled it in."""
  if submission.get("source") == "upload":
    return "Uploaded as a filled-in PDF on My forms by a member"
  if submission.get("source") == "site":
    return "Filled in on the site, on My forms, by a member"
  if submission.get("source") == "admin":
    return "Uploaded as a filled-in PDF by " + (submission.get("submitted_by") or "an administrator")
  if submission.get("source") == "public":
    if submission.get("user_id"):
      return "From the PDF's own Submit button, on a copy a member downloaded while logged in (see My forms)"
    return "From the PDF's own Submit button"
  return f"Sent in by another program, for {submission.get('submitted_by') or 'an administrator'}"


def encrypted_pdf(pdf: bytes, password: str) -> bytes:
  """The PDF encrypted with AES-256: it opens only with this password (Acrobat, Preview and phone readers can)."""
  from pypdf import PdfReader, PdfWriter

  writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
  # The owner password is random and never kept, so the PDF's permissions cannot be lifted with it.
  writer.encrypt(user_password=password, owner_password=secrets.token_urlsafe(24), algorithm="AES-256")
  output = io.BytesIO()
  writer.write(output)
  return output.getvalue()


def attachment_words(attached: bool | None) -> list[str]:
  """What the email says about the PDF: attached (True), not attached until a password is set (False), or nothing
  (None: a Drupal user of an older choice, or the PDF could not be made)."""
  import site_settings

  if attached:
    return [
      "The filled-in form is attached as a PDF. It is encrypted: open it with the encryption password you set",
      "under Account settings on the site. Please do not forward it or save it where others can read it.",
    ]
  if attached is False:
    site_url = (os.environ.get("SITE_URL") or "https://freestudy.bible").rstrip("/")
    site = site_settings.get_settings()["site_title"] or "the site"
    return [
      "To get the filled-in form attached to these emails, as an encrypted PDF, set an encryption password under",
      f"Account settings on {site}: {site_url}/account",
    ]
  return []


def notice(submission: dict, url: str, timezone: str, attached: bool | None = None) -> tuple[str, str]:
  """The subject and text of the email about one form sent in. Never its answers in its words."""
  import site_settings

  try:
    zone = ZoneInfo(timezone or "UTC")
  except Exception:
    zone = ZoneInfo("UTC")
  updated = bool(submission.get("updated_at"))
  moment = submission["updated_at"] if updated else submission["submitted_at"]
  when = datetime.fromisoformat(moment).astimezone(zone).strftime("%a %b %-d, %Y %-I:%M %p")
  title = submission.get("form_title") or submission.get("form_id") or "A form"
  site = site_settings.get_settings()["site_title"] or "the site"
  lines = [
    # A form sent in again from its filled-in PDF replaces the earlier one (public_forms.py; 2026-12-17).
    f"A form was updated on {site}: it was sent in again in place of the earlier one." if updated
    else f"A form was sent in on {site}.", "",
    f"Form: {title}", f"How: {submission['updated_by'] if updated else how_it_came(submission)}", f"When: {when}", "",
    "The answers are not in the words of this email, to keep them private.",
  ]
  # Whether it went on to Planning Center too (planning_center_form_forward.py; the reason never has an answer in it).
  if submission.get("planning_center_state") and not updated:
    import planning_center_form_forward

    lines.insert(-2, "Planning Center: " + planning_center_form_forward.describe(
      submission["planning_center_state"], submission.get("planning_center_note") or ""))
  if attachment_words(attached):
    lines += ["", *attachment_words(attached), ""]
  # No link to the admin site (Paul, 2026-12-17): most who get this are office staff, not administrators, and the
  # link only confused them. url is still read and passed, so a link can come back without touching the callers.
  return f"{'Form updated' if updated else 'Form sent in'}: {title}", "\n".join(lines) + "\n"


def notify(submission: dict, uids: list[int], user_ids: list[int] | None = None) -> int:
  """Emails each chosen person about a form sent in: the site accounts (user_ids) and the Drupal users of an older
  choice (uids), once per address. Returns how many emails went."""
  if is_off():
    return 0
  people = []
  try:
    people = site_recipients(user_ids or [])
  except Exception as problem:
    logger.error("Form submission %s: the site accounts to email could not be read (%s).", submission.get("id"), type(problem).__name__)
  try:
    chosen = recipients(uids)
  except (NoticeProblem, OSError, subprocess.TimeoutExpired, ValueError, IndexError) as problem:
    logger.error("Form submission %s: the admin site could not be read (%s).", submission.get("id"), type(problem).__name__)
    chosen = {"url": "", "timezone": "UTC", "recipients": []}
  seen = set()
  everyone = []
  for person in people + list(chosen.get("recipients") or []):
    if person["email"].lower() not in seen:
      seen.add(person["email"].lower())
      everyone.append(person)
  if not everyone:
    return 0
  pdf = None
  if any(person.get("password") for person in everyone):
    try:
      pdf = filled_pdf(submission)
    except Exception as problem:
      logger.error("Form submission %s: the PDF could not be made (%s).", submission.get("id"), type(problem).__name__)
  sent = 0
  with_pdf = 0
  for person in everyone:
    attachment = None
    if "password" not in person:
      attached = None
    elif not person["password"]:
      attached = False
    elif pdf is None:
      attached = None
    else:
      try:
        attachment = (encrypted_pdf(pdf[0], person["password"]), pdf[1])
        attached = True
      except Exception as problem:
        logger.error("Form submission %s: the PDF could not be encrypted (%s).", submission.get("id"), type(problem).__name__)
        attached = None
    subject, text = notice(submission, chosen.get("url", ""), chosen.get("timezone", "UTC"), attached)
    try:
      send(person["email"], subject, text, attachment)
      sent += 1
      with_pdf += 1 if attachment else 0
    except Exception as problem:
      logger.error("Form submission %s: an email was not sent (%s).", submission.get("id"), type(problem).__name__)
  # A warning, not info, so the live service's journal keeps it: it is how anyone can tell the emails went (counts only,
  # never addresses).
  logger.warning(
    "Form submission %s: %s of %s emails sent, %s with the encrypted PDF.", submission.get("id"), sent, len(everyone), with_pdf
  )
  return sent


def filled_pdf(submission: dict) -> tuple[bytes, str]:
  import api_forms

  return api_forms.filled_pdf(submission["id"])


def send(to_address: str, subject: str, text: str, attachment: tuple[bytes, str] | None) -> None:
  """One plain email from the site's address, with the encrypted PDF when there is one."""
  import contact
  from email.message import EmailMessage

  if attachment is None:
    contact.send_plain_message(to_address, subject, text)
    return
  settings = contact.load_mail_settings()
  email = EmailMessage()
  email["Subject"] = subject
  email["From"] = settings["from_address"]
  email["To"] = to_address
  email.set_content(text)
  email.add_attachment(attachment[0], maintype="application", subtype="pdf", filename=attachment[1])
  contact.send_email(settings, email)


def notify_later(submission: dict, uids: list[int], user_ids: list[int] | None = None) -> None:
  """Starts notify in a thread of its own, so whoever sent the form is answered at once."""
  if is_off() or not (uids or user_ids):
    return
  # The answers stay behind: the email never uses them.
  without_answers = {key: value for key, value in submission.items() if key != "data"}
  threading.Thread(target=notify, args=(without_answers, list(uids or []), list(user_ids or [])), daemon=True).start()
