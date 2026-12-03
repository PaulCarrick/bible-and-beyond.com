"""Emails about new accounts (added 2026-12-03 at the owner's request): each account added, by a visitor's own
sign-up or by an administrator on the Drupal Site users page, is emailed to the Drupal users chosen at the top of
Site users (NewAccountRecipientsForm, kept in Drupal's configuration bible_admin.new_accounts), as the voicemail
emails are (voicemail.notify). The list is read from Drupal through drush when an account is added, with each
person's current name and address; only active users who may administer site users are emailed. A failure is logged
(never an address) and never touches the account."""

import json
import logging
import os
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

RECIPIENTS_PHP = r"""
$config = \Drupal::config('bible_admin.new_accounts');
$answer = [
  'url' => (string) $config->get('page_url'),
  'timezone' => (string) (\Drupal::config('system.date')->get('timezone.default') ?: 'UTC'),
  'recipients' => [],
];
$uids = array_map('intval', (array) $config->get('notify_uids'));
foreach ($uids ? \Drupal\user\Entity\User::loadMultiple($uids) : [] as $account) {
  if ($account->isActive() && $account->getEmail() && $account->hasPermission('administer site users')) {
    $answer['recipients'][] = ['name' => $account->getDisplayName(), 'email' => $account->getEmail()];
  }
}
echo json_encode($answer);
"""


class NoticeProblem(Exception):
  """Who to email could not be read."""


def recipients() -> dict:
  """{url, timezone, recipients: [{name, email}]}: who the Site users page says to email, read from Drupal now."""
  import contact

  drush = shlex.split(os.environ.get("DRUSH_COMMAND", "")) or [str(contact.DRUPAL_DIRECTORY / "vendor" / "bin" / "drush")]
  completed = subprocess.run(
    [*drush, "php:eval", RECIPIENTS_PHP], cwd=contact.DRUPAL_DIRECTORY, capture_output=True, text=True, timeout=60,
  )
  if completed.returncode != 0:
    raise NoticeProblem("drush could not read who to email about new accounts")
  return json.loads(completed.stdout.strip().splitlines()[-1])


def notice(user: dict, added_by: str, url: str, timezone: str, groups: dict | None = None) -> tuple[str, str]:
  """The subject and text of the email about one new account. added_by: the Drupal user who added it on Site
  users, or "" for a visitor's own sign-up."""
  import site_settings

  groups = groups or {}
  # Never the member's email address or phone (the owner's rule, 2026-12-03): only the name and any username.
  name = f"{user['first_name']} {user['last_name']}".strip() or "No name given"
  username = user.get("username") or ""
  try:
    zone = ZoneInfo(timezone or "UTC")
  except Exception:
    zone = ZoneInfo("UTC")
  when = datetime.fromisoformat(user["created_at"]).astimezone(zone).strftime("%a %b %-d, %Y %-I:%M %p")
  how = f"Added by {added_by} on the Site users page" if added_by else "Set up by the visitor on the site"
  title = site_settings.get_settings()["site_title"] or "the site"
  lines = [f"A new account was added on {title}.", "", f"Name: {name}"]
  if username:
    lines.append(f"Username: {username}")
  lines += [f"How: {how}", f"When: {when}"]
  # Groups (2026-12-03): the ones it is in (a contact with its confirmed address became it, groups.claim_contacts),
  # and the ones it joins once its address is confirmed.
  if groups.get("in"):
    lines.append("In the groups: " + ", ".join(groups["in"]))
  if groups.get("waiting"):
    lines.append("Joins once their email address is confirmed: " + ", ".join(groups["waiting"]))
  lines.append("")
  if url:
    base = url.rstrip("/")
    lines += [
      "Add them to a group:", f"{base}/{user['id']}/groups", "",
      "See or change the account on the Site users page:", f"{base}/{user['id']}/edit", "",
    ]
  lines += [
    "You get this email because you were chosen at the top of the Site users page. Anyone who may manage site",
    "users can change who gets these emails there.",
  ]
  return f"New account: {name}" + (f" ({username})" if username else ""), "\n".join(lines) + "\n"


def is_off() -> bool:
  """NEW_ACCOUNT_EMAILS=off stops these emails (the tests set it, so they never run drush or send)."""
  return os.environ.get("NEW_ACCOUNT_EMAILS", "on").strip().lower() == "off"


def notify(user_id: int, added_by: str = "") -> int:
  """Emails each chosen person about a new account. Returns how many emails went."""
  import contact
  from site_users import UserProblem, get_user

  if is_off():
    return 0
  try:
    chosen = recipients()
    user = get_user(user_id)
  except (NoticeProblem, UserProblem, OSError, subprocess.TimeoutExpired, ValueError, IndexError) as problem:
    logger.error("New account %s: no emails sent (%s).", user_id, type(problem).__name__)
    return 0
  if not chosen.get("recipients"):
    return 0
  import groups

  try:
    in_groups = groups.account_groups(user_id)
  except Exception as problem:
    logger.error("New account %s: its groups could not be read (%s).", user_id, type(problem).__name__)
    in_groups = {}
  subject, text = notice(user, added_by, chosen.get("url", ""), chosen.get("timezone", "UTC"), in_groups)
  sent = 0
  for person in chosen["recipients"]:
    try:
      contact.send_plain_message(person["email"], subject, text)
      sent += 1
    except Exception as problem:
      logger.error("New account %s: an email was not sent (%s).", user_id, type(problem).__name__)
  logger.info("New account %s: %s emails sent.", user_id, sent)
  return sent


def notify_later(user_id: int, added_by: str = "") -> None:
  """Starts notify in a process of its own, so the Site users form does not wait for drush and the mail server."""
  if is_off():
    return
  script = Path(__file__).resolve().parent / "scripts" / "manage_users.py"
  subprocess.Popen(
    [sys.executable, str(script), "notify-new", f"--id={user_id}", f"--by={added_by}"],
    cwd=Path(__file__).resolve().parent, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    stdin=subprocess.DEVNULL, start_new_session=True,
  )
