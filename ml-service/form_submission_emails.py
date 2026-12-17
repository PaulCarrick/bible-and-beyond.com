"""Emails about forms sent in (added 2026-12-16 at the owner's request: "A way to add people that get emailed on a
successful form submission", like the other admin pages' choices of who to email). Each API form has its own list,
chosen under "Email these people when a form is sent in" on its Edit page (ApiFormForm). **Since 2026-12-17 they are
any of the site's accounts** (the owner: "pick any site user (again multiples are allowed)"; often office staff who
are not administrators), kept as their ids in api_form_templates.notify_user_ids. Forms saved before then may still
hold Drupal users in notify_uids; they keep getting the emails until the form is next saved, when the Edit page puts
them in the new list (matched by address) and clears the old one.

When a form is kept (api_forms.submit, from the API, the PDF's own Submit button or My forms), each chosen account
that is still open and has an email address gets a plain email: the form's title, how and when it came, and a link
to it on the admin site (useful only to those who may open it there). **The answers themselves are never put in the
email**, as they are likely to hold people's names, addresses and phone numbers; they are read on the admin site.
The site accounts' addresses are read (decrypted) when the form arrives; the admin site's address, its time zone and
any old Drupal users are read through drush, as for voicemail (voicemail.notify). Without drush the site accounts
still get the email, without the link. It runs in a thread of its own, so the sender is answered at once; a failure is logged (never an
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
  """[{name, email}]: the chosen site accounts that are still open and have an email address."""
  import pii
  from search import connect

  numbers = _whole_numbers(user_ids)
  if not numbers:
    return []
  with connect() as connection:
    rows = connection.execute(
      """SELECT COALESCE(NULLIF(trim(concat_ws(' ', first_name, last_name)), ''), ''), email FROM users
      WHERE id = ANY(%s) AND disabled_at IS NULL AND email IS NOT NULL ORDER BY id""",
      (numbers,),
    ).fetchall()
  people = [{"name": row[0], "email": pii.decrypt(row[1]) or ""} for row in rows]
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
    lines += [
      "If you may use the admin site, read them, or download the filled-in PDF, there:",
      f"{url.rstrip('/')}/{submission['id']}",
    ]
  else:
    lines.append("Those who may use the admin site can read them on its Forms sent in page.")
  lines += [
    "",
    "You get this email because an administrator chose you on this form's Edit page (API forms).",
    "Ask them if you should no longer get it.",
  ]
  return f"Form sent in: {title}", "\n".join(lines) + "\n"


def notify(submission: dict, uids: list[int], user_ids: list[int] | None = None) -> int:
  """Emails each chosen person about a form sent in: the site accounts (user_ids) and the Drupal users of an older
  choice (uids), once per address. Returns how many emails went."""
  import contact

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
  subject, text = notice(submission, chosen.get("url", ""), chosen.get("timezone", "UTC"))
  sent = 0
  for person in everyone:
    try:
      contact.send_plain_message(person["email"], subject, text)
      sent += 1
    except Exception as problem:
      logger.error("Form submission %s: an email was not sent (%s).", submission.get("id"), type(problem).__name__)
  logger.info("Form submission %s: %s emails sent.", submission.get("id"), sent)
  return sent


def notify_later(submission: dict, uids: list[int], user_ids: list[int] | None = None) -> None:
  """Starts notify in a thread of its own, so whoever sent the form is answered at once."""
  if is_off() or not (uids or user_ids):
    return
  # The answers stay behind: the email never uses them.
  without_answers = {key: value for key, value in submission.items() if key != "data"}
  threading.Thread(target=notify, args=(without_answers, list(uids or []), list(user_ids or [])), daemon=True).start()
