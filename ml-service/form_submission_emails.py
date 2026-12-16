"""Emails about forms sent in (added 2026-12-16 at the owner's request: "A way to add people that get emailed on a
successful form submission", like the other admin pages' choices of who to email). Each API form has its own list,
the Drupal users chosen under "Email these people when a form is sent in" on its Edit page (ApiFormForm), kept as
their Drupal user ids in api_form_templates.notify_uids.

When a form is kept (api_forms.submit, from the API, the PDF's own Submit button or My forms), each chosen person who
is still active, has an email address and may use the API (so may open the forms sent in) gets a plain email: the
form's title, how and when it came, and a link to it on the admin site. **The answers themselves are never put in
the email**, as they are likely to hold people's names, addresses and phone numbers; they are read on the admin
site. The names and addresses are read from Drupal through drush when the form arrives, as for voicemail
(voicemail.notify). It runs in a thread of its own, so the sender is answered at once; a failure is logged (never an
address) and never touches the submission. FORM_SUBMISSION_EMAILS=off stops these emails (the tests set it).
"""

import json
import logging
import os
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
$uids = array_map('intval', json_decode('{uids}', TRUE) ?: []);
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


def recipients(uids: list[int]) -> dict:
  """{url, timezone, recipients: [{name, email}]}: the chosen people who may still have the emails, read from
  Drupal now. url: the admin site's "Forms sent in" page, kept when an API form is saved."""
  import contact

  numbers = [int(uid) for uid in uids if isinstance(uid, int) and not isinstance(uid, bool) and uid > 0]
  if not numbers:
    return {"url": "", "timezone": "UTC", "recipients": []}
  drush = shlex.split(os.environ.get("DRUSH_COMMAND", "")) or [str(contact.DRUPAL_DIRECTORY / "vendor" / "bin" / "drush")]
  completed = subprocess.run(
    [*drush, "php:eval", RECIPIENTS_PHP.replace("{uids}", json.dumps(numbers))],
    cwd=contact.DRUPAL_DIRECTORY, capture_output=True, text=True, timeout=60,
  )
  if completed.returncode != 0:
    raise NoticeProblem("drush could not read who to email about the form")
  return json.loads(completed.stdout.strip().splitlines()[-1])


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
  return f"Through the API, by {submission.get('submitted_by') or 'an application'}"


def notice(submission: dict, url: str, timezone: str) -> tuple[str, str]:
  """The subject and text of the email about one form sent in. Never its answers."""
  import site_settings

  try:
    zone = ZoneInfo(timezone or "UTC")
  except Exception:
    zone = ZoneInfo("UTC")
  when = datetime.fromisoformat(submission["submitted_at"]).astimezone(zone).strftime("%a %b %-d, %Y %-I:%M %p")
  title = submission.get("form_title") or submission.get("form_id") or "A form"
  site = site_settings.get_settings()["site_title"] or "the site"
  lines = [
    f"A form was sent in on {site}.", "",
    f"Form: {title}", f"How: {how_it_came(submission)}", f"When: {when}", "",
    "The answers are not in this email, to keep them private.",
  ]
  if url:
    lines += ["Read them, or download the filled-in PDF, on the admin site:", f"{url.rstrip('/')}/{submission['id']}"]
  else:
    lines.append("Read them on the Forms sent in page of the admin site.")
  lines += [
    "",
    "You get this email because you were chosen on this form's Edit page (API forms). Anyone who may use the API",
    "can change who gets these emails there.",
  ]
  return f"Form sent in: {title}", "\n".join(lines) + "\n"


def notify(submission: dict, uids: list[int]) -> int:
  """Emails each chosen person about a form sent in. Returns how many emails went."""
  import contact

  if is_off():
    return 0
  try:
    chosen = recipients(uids)
  except (NoticeProblem, OSError, subprocess.TimeoutExpired, ValueError, IndexError) as problem:
    logger.error("Form submission %s: no emails sent (%s).", submission.get("id"), type(problem).__name__)
    return 0
  if not chosen.get("recipients"):
    return 0
  subject, text = notice(submission, chosen.get("url", ""), chosen.get("timezone", "UTC"))
  sent = 0
  for person in chosen["recipients"]:
    try:
      contact.send_plain_message(person["email"], subject, text)
      sent += 1
    except Exception as problem:
      logger.error("Form submission %s: an email was not sent (%s).", submission.get("id"), type(problem).__name__)
  logger.info("Form submission %s: %s emails sent.", submission.get("id"), sent)
  return sent


def notify_later(submission: dict, uids: list[int]) -> None:
  """Starts notify in a thread of its own, so whoever sent the form is answered at once."""
  if is_off() or not uids:
    return
  # The answers stay behind: the email never uses them.
  without_answers = {key: value for key, value in submission.items() if key != "data"}
  threading.Thread(target=notify, args=(without_answers, list(uids)), daemon=True).start()
