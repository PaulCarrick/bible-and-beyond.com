"""New accounts are connected to their person in Planning Center by themselves (2026-12-05, the owner's request:
"When an account is created check and connect it if it exists. One caveat, though, we want a verify the match, so
once the lookup has been done by name, verify that the email matches the email entered when they set up the
account.").

try_connect(user_id) looks the account's first and last name up in Planning Center People (everyone with exactly
that full name, planning_center.find_matches), then keeps only those of them one of whose email addresses (any of
them, not only the main one) is the account's own. Exactly one such person, not already connected to another
account, is connected in the church's organization (planning_center_login.connect_account); anything else (no
name, no email address, no one or several matching, the person taken, Planning Center not set up or not answering)
leaves the account as it is, without a word to the member. Undo it by unticking Connected to Planning Center on the
account's Edit page.

When it runs: for an account a visitor sets up, once its email address is confirmed (the link in the email,
accounts.verify_email): until then nothing shows the address is theirs, and someone could otherwise sign up with
another person's name and address to see their Planning Center schedule. For an account an administrator makes on
Site users (scripts/manage_users.py create), at once. The log says only the account id and the outcome (names and
addresses are personal)."""

import logging

import pii
import planning_center
import planning_center_login
from search import connect

log = logging.getLogger(__name__)


def try_connect(user_id: int) -> str:
  """Connects the account if exactly one person in Planning Center has its full name and its email address. Answers
  what happened, one word: connected, already, not-set-up, no-name, no-email, no-match, several, taken or failed."""
  outcome = _try(user_id)
  log.info("Planning Center automatic connect of account %s: %s", user_id, outcome)
  return outcome


def _try(user_id: int) -> str:
  if not planning_center.is_configured():
    return "not-set-up"
  with connect() as connection:
    row = connection.execute(
      "SELECT first_name, last_name, email, planning_center_person_id, disabled_at FROM users WHERE id = %s",
      (user_id,),
    ).fetchone()
  if not row or row[4] is not None:
    return "failed"
  first_name, last_name, sealed_email, person_id = (row[0] or "").strip(), (row[1] or "").strip(), row[2], row[3]
  if person_id:
    return "already"
  if not first_name or not last_name:
    return "no-name"
  email = (pii.decrypt(sealed_email) or "").strip().lower()
  if not email:
    return "no-email"
  try:
    found = planning_center.find_matches(f"{first_name} {last_name}")
    if not found.get("exact"):
      return "no-match"
    # The name gives the candidates; the email address entered at sign-up must be one of theirs.
    matching = [
      each for each in found["people"]
      if (each.get("email") or "").strip().lower() == email or planning_center._has_address(each["id"], email)
    ]
    if not matching:
      return "no-match"
    if len(matching) > 1:
      return "several"
    church = planning_center_login._church_id()
    if not church:
      return "not-set-up"
    planning_center_login.connect_account(user_id, matching[0]["id"], church)
  except planning_center.NoOneByThatName:
    return "no-match"
  except planning_center_login.PlanningCenterLoginProblem as problem:
    return "taken" if str(problem) == "taken" else "failed"
  except planning_center.PlanningCenterProblem:
    return "failed"
  return "connected"
