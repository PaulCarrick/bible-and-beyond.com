"""Planning Center sync (2026-12-05, the owner's request: "a background task that will sync them ... in batches (take
into account if planning center has a limit on the number of requests per minute). We want to go through the people
in planning center and if they are not already in freestudy.bible we want to create users for them. Don't set email
verified or phone verified but do import their schedules and appointments. You can set a random password (they will
reset it). No sms message by default. You can permit open ai queries, conversations, maps, sharing of lists and
login. You should record the id and connect the account to planning center and update their schedules and
appointments").

run() takes the next batch of people in Planning Center People, in the order of their ids, and for each one:

1. Finds their site account: the one connected to them (users.planning_center_person_id); else an account not yet
   connected with one of their email addresses or phones, when that address or phone is theirs alone in Planning
   Center, or is shared (a family) and the account's first name is theirs (as scripts/connect_all_to_planning_center.py
   decides), which is then connected to them.
2. Else makes one: their first and last name, their first email address no account has (main one first), or, with
   none free, their first cell phone no account logs in with (mobile ones first), which the account then logs in
   with. A random password (they set their own with Forgot password, which works for an account that has never
   logged in). Email and phone are not marked verified; texts are off (no welcome text); OpenAI questions,
   Conversations, maps, sharing lists and Login are on. Connected in the church's organization, and
   users.planning_center_sync_created_at says the sync made it. Nobody is emailed about it (not the person, not
   the administrators: a thousand New account emails would bury them).
3. Imports their coming Services schedule onto My schedule and their groups' events onto My appointments
   (planning_center_schedule.import_schedule, planning_center_group_events.import_events: new ones added, ones gone
   from Planning Center removed).

4. Keeps the account in line with Planning Center (the owner's request, 2026-12-05: "check the data to see if it
   changes during a sync, not just existence ... also emails and phones"): birthday, anniversary, postal address
   and (2026-12-16) membership
   for every account (planning_center_details.update: only what differs is written, a value removed there is
   removed here), and, for an account the sync made, its email address and phone (_update_contact). Each change is
   counted.

Left out, and counted: inactive people, children (Planning Center's child), people with no email address or cell
phone free, and a closed account (never reopened or given a second account).

Started by the Sync button on the admin page Sync with Planning Center (Site users), which runs
scripts/sync_planning_center.py start, or (since 2026-12-18, the owner's request) at the times of the schedule set
on that page (planning_center_sync_schedule.py, from the five-minute job); either way start_in_background() starts
`run` in its own process and answers at once; the page shows how far it has got (status()). One press
goes through everyone. It works in batches of BATCH people, saving where it has got to and the results so far in
planning_center_sync_state after each one (the page reads them), so a sync that stops part way (Planning Center
refusing, the server restarting) carries on from there at the next press; a press after a finished sync starts
again from the first person. Only one runs at a time (a database lock).

The limit: Planning Center allows about 100 requests every 20 seconds for the token, shared with the web pages (Find
in Planning Center, the members' Import buttons). The sync keeps to PACE_MOST every PACE_SECONDS (planning_center.
set_pace), waits out a 429 as Planning Center's Retry-After says (up to 6 tries), and keeps answers for the sync, so
a group's events are asked for once however many of its members there are. A person costs about 3 or 4 requests
(their schedule, their groups, each group's events the first time): about half an hour for the church's 1,500
active people.

Names are kept with the people left out (planning_center_sync_state.pass_result, for the admin page; the table is
left out of the public data), never logged: the log gets counts only. scripts/sync_planning_center.py preview
--show-names says at the terminal what a sync would do, changing nothing."""

import json
import logging
import secrets
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pii
import planning_center
import planning_center_details
import planning_center_group_events
import planning_center_login
import planning_center_schedule
from site_users import UserProblem, create_user, get_user, update_user
from sms import texting_number
from search import connect

log = logging.getLogger(__name__)

LOCK_NUMBER = 7281007
# People between saves of the progress (and of a fresh "now" for the imports): often enough for the page to move.
BATCH = 10
# 40 of Planning Center's 100 requests every 20 seconds: room left for the web pages.
PACE_MOST = 40
PACE_SECONDS = 20
# Answers are kept for the whole sync (a group's events, the church's time zone).
KEEP_SECONDS = 60 * 60
MOST_PEOPLE = 20000


ML_DIRECTORY = Path(__file__).resolve().parent
LOG_FILE = ML_DIRECTORY / "data" / "planning-center-sync.log"


def start_in_background() -> None:
  """Starts scripts/sync_planning_center.py run in a process of its own (its own session, so it carries on after the
  page's request, or the five-minute job, has ended), its output added to LOG_FILE (counts only)."""
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log_file:
    subprocess.Popen(
      [sys.executable, str(ML_DIRECTORY / "scripts" / "sync_planning_center.py"), "run"], cwd=str(ML_DIRECTORY),
      stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
    )


class Stopped(Exception):
  """Planning Center kept refusing (429) or stopped answering: the sync ends here and the next press carries on."""


def _first_names(person: dict) -> set[str]:
  return {
    (person.get(each) or "").strip().casefold() for each in ("first_name", "given_name", "nickname")
  } - {""}


def everyone() -> list[dict]:
  """Every person in People, in id order: id, first and last name, their first names (given name and nickname
  too), active, child, emails (main one first) and phones (main one, then mobile ones first)."""
  found, included = planning_center.get_all("people/v2/people", {"include": "emails,phone_numbers,addresses"}, MOST_PEOPLE)
  people = []
  for person in found:
    emails = [included.get(("Email", each), {}) for each in person["relationships"].get("emails") or []]
    phones = [included.get(("PhoneNumber", each), {}) for each in person["relationships"].get("phone_numbers") or []]
    emails.sort(key=lambda each: not each.get("primary"))
    phones.sort(key=lambda each: ((each.get("location") or "").casefold() != "mobile", not each.get("primary")))
    people.append({
      "id": str(person["id"]),
      "first_name": (person.get("first_name") or "").strip(),
      "last_name": (person.get("last_name") or "").strip(),
      "name": person.get("name") or "",
      "first_names": _first_names(person),
      "active": (person.get("status") or "active") == "active",
      "child": bool(person.get("child")),
      "emails": [each["address"].strip() for each in emails if (each.get("address") or "").strip()],
      "phones": [each["number"].strip() for each in phones if (each.get("number") or "").strip()],
      # Birthday, anniversary, postal address and membership (planning_center_details.py).
      "details": planning_center_details.from_person(
        person, [included.get(("Address", each), {}) for each in person["relationships"].get("addresses") or []],
      ),
    })
  people.sort(key=lambda each: int(each["id"]) if each["id"].isdigit() else 0)
  return people


def _index(people: list[dict]) -> tuple[dict, dict]:
  """The person ids for each email and phone fingerprint."""
  by_email, by_phone = {}, {}
  for person in people:
    for address in person["emails"]:
      by_email.setdefault(pii.email_lookup(address), set()).add(person["id"])
    for number in person["phones"]:
      by_phone.setdefault(pii.phone_lookup(number), set()).add(person["id"])
  return by_email, by_phone


def _whose(account: dict, people_by_id: dict, by_email: dict, by_phone: dict) -> str | None:
  """The person in Planning Center an account not yet connected belongs to: the one with its email address, else
  with one of its phones; when several share it, the one whose first name is the account's; else None."""
  candidates = set(by_email.get(account["email_lookup"], set())) if account["email_lookup"] else set()
  if not candidates:
    for fingerprint in account["phone_lookups"]:
      candidates |= by_phone.get(fingerprint, set())
  if len(candidates) == 1:
    return next(iter(candidates))
  wanted = (account["first_name"] or "").strip().casefold()
  named = {each for each in candidates if wanted and wanted in people_by_id.get(each, {}).get("first_names", set())}
  return next(iter(named)) if len(named) == 1 else None


def _accounts_with(connection, person: dict) -> list[dict]:
  """The site accounts with one of the person's email addresses or phones."""
  emails = [pii.email_lookup(each) for each in person["emails"]]
  phones = [pii.phone_lookup(each) for each in person["phones"]]
  if not emails and not phones:
    return []
  rows = connection.execute(
    """SELECT id, first_name, planning_center_person_id, disabled_at IS NOT NULL, email_lookup, login_phone_lookup,
      phone_lookup, sms_number_lookup
    FROM users
    WHERE email_lookup = ANY(%s) OR login_phone_lookup = ANY(%s) OR phone_lookup = ANY(%s)
      OR sms_number_lookup = ANY(%s)
    ORDER BY id""",
    (emails, phones, phones, phones),
  ).fetchall()
  return [
    {
      "id": row[0], "first_name": row[1] or "", "person_id": row[2], "closed": row[3], "email_lookup": row[4],
      "phone_lookups": [each for each in (row[5], row[6], row[7]) if each],
    }
    for row in rows
  ]


def _free_login(connection, person: dict, used: set) -> tuple[str, str]:
  """(email, "") for the person's first address no account has, else ("", number) for their first US or Canadian
  number no account logs in with, else ("", "")."""
  for address in person["emails"]:
    fingerprint = pii.email_lookup(address)
    if fingerprint in used:
      continue
    if not connection.execute("SELECT 1 FROM users WHERE email_lookup = %s", (fingerprint,)).fetchone():
      return address, ""
  for number in person["phones"]:
    login = texting_number(number)
    if not login or pii.phone_lookup(login) in used:
      continue
    if not connection.execute("SELECT 1 FROM users WHERE login_phone_lookup = %s", (pii.phone_lookup(login),)).fetchone():
      return "", login
  return "", ""


def _create(person: dict, email: str, login_phone: str, church: str, now: datetime) -> int:
  """The new account, connected (raises UserProblem when the site refuses it)."""
  password = secrets.token_urlsafe(24)
  contact_phone = login_phone or next((each for each in person["phones"] if texting_number(each)), "")
  common = dict(
    first_name=person["first_name"][:100], last_name=person["last_name"][:100], use_conversations=True,
    use_maps=True, share_lists=True, texts=False, login=True, phone_verified=False,
  )
  try:
    user = create_user(email, password, False, True, phone=contact_phone, **common)
  except UserProblem:
    if not email or not contact_phone:
      raise
    # A phone the site will not take as a contact number does not stop an account with an email address.
    user = create_user(email, password, False, True, phone="", **common)
  with connect() as connection:
    connection.execute("UPDATE users SET planning_center_sync_created_at = %s WHERE id = %s", (now, user["id"]))
  planning_center_login.connect_account(user["id"], person["id"], church)
  return user["id"]


def _account_for(person, people_by_id, by_email, by_phone, church, now, dry_run, used) -> tuple[str, int | None]:
  """What became of the person's account: (outcome, account id). Outcomes: had (connected already), connected
  (an existing account), created, closed, several (more than one account seems theirs), no-address (no email
  address or cell phone free)."""
  with connect() as connection:
    row = connection.execute(
      "SELECT id, disabled_at IS NOT NULL FROM users WHERE planning_center_person_id = %s ORDER BY id LIMIT 1",
      (person["id"],),
    ).fetchone()
    if row:
      return ("closed" if row[1] else "had"), row[0]
    found = _accounts_with(connection, person)
    theirs = [
      each for each in found
      if not each["person_id"] and _whose(each, people_by_id, by_email, by_phone) == person["id"]
    ]
    if len(theirs) > 1:
      return "several", None
    if theirs:
      account = theirs[0]
      if account["closed"]:
        return "closed", account["id"]
      if not dry_run:
        planning_center_login.connect_account(account["id"], person["id"], church)
      return "connected", account["id"]
    email, login_phone = _free_login(connection, person, used)
  if not email and not login_phone:
    return "no-address", None
  used.add(pii.email_lookup(email) if email else pii.phone_lookup(login_phone))
  if dry_run:
    return "created", None
  return "created", _create(person, email, login_phone, church, now)


def _made_by_sync(user_id: int) -> bool:
  with connect() as connection:
    row = connection.execute("SELECT planning_center_sync_created_at FROM users WHERE id = %s", (user_id,)).fetchone()
  return bool(row and row[0])


def _update_contact(user_id: int, person: dict, counts: dict) -> None:
  """An existing account's email address and phone, brought in line with Planning Center (the owner's request,
  2026-12-05: "also emails and phones"). The account's address is kept while it is still one of the person's in
  Planning Center; otherwise it becomes their first address no other account has (marked not confirmed), and is
  kept when there is none, so nobody loses the address they log in with. The phone likewise: kept while it is one of
  theirs, else their first number, else cleared (the site's own rules then apply: texts to the old number stop).
  An account that logs in with its phone (no email address) keeps its phone, so it is never locked out. Only for
  accounts the sync made: a member's own account keeps the address and phone they chose (on My account)."""
  account = get_user(user_id)
  email_fingerprints = [pii.email_lookup(each) for each in person["emails"]]
  if account["email"] and pii.email_lookup(account["email"]) not in email_fingerprints:
    with connect() as connection:
      free = next(
        (
          address for address in person["emails"]
          if not connection.execute(
            "SELECT 1 FROM users WHERE email_lookup = %s AND id <> %s", (pii.email_lookup(address), user_id)
          ).fetchone()
        ),
        None,
      )
    if free:
      try:
        update_user(user_id, email=free, email_verified=False)
        counts["email_changed"] += 1
      except UserProblem:
        pass
  if not account["email"]:
    return
  phone_fingerprints = [pii.phone_lookup(each) for each in person["phones"]]
  if account["phone"] and pii.phone_lookup(account["phone"]) in phone_fingerprints:
    return
  if not account["phone"] and not person["phones"]:
    return
  for number in person["phones"] or [""]:
    try:
      update_user(user_id, phone=number)
      counts["phone_changed"] += 1
      return
    except UserProblem:
      continue


def _import(user_id: int, now: datetime, counts: dict) -> None:
  """The person's schedule and group events; a 429 or Planning Center not answering stops the run."""
  for name, work in (
    ("schedule", lambda: planning_center_schedule.import_schedule(user_id)),
    ("events", lambda: planning_center_group_events.import_events(user_id, now)),
  ):
    try:
      result = work()
    except (planning_center_schedule.ImportProblem, planning_center_group_events.ImportProblem) as problem:
      cause = problem.__cause__
      if isinstance(cause, planning_center.PlanningCenterProblem) and (cause.status in (None, 429) or cause.status >= 500):
        raise Stopped(str(cause)) from problem
      if isinstance(cause, planning_center.PlanningCenterProblem) and cause.status == 404:
        # Planning Center answers 404 for someone not in Services or Groups: nothing to import.
        continue
      counts["import_failed"] += 1
      continue
    counts[f"{name}_added"] += result.get("added", 0)
    counts[f"{name}_removed"] += result.get("removed", 0)


COUNTS = (
  "looked_at", "had", "connected", "created", "closed", "several", "no-address", "inactive", "child",
  "schedule_added", "schedule_removed", "events_added", "events_removed", "import_failed",
  "birthday_changed", "anniversary_changed", "address_changed", "email_changed", "phone_changed",
  "membership_changed",
)


def _state(connection) -> dict:
  connection.execute("INSERT INTO planning_center_sync_state (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
  row = connection.execute(
    """SELECT last_person_id, pass_started_at, pass_finished_at, pass_result
    FROM planning_center_sync_state WHERE id = 1"""
  ).fetchone()
  return {"last_person_id": row[0], "pass_started_at": row[1], "pass_finished_at": row[2], "pass_result": row[3] or {}}


def is_running() -> bool:
  """A sync holds the lock now."""
  with connect() as connection:
    free = connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]
    if free:
      connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return not free


def status() -> dict:
  """For the admin page: running, when the sync began and ended, and its result so far ({counts, problems
  [{person_id, name, reason}], stopped, total, done})."""
  with connect() as connection:
    state = _state(connection)
  started, finished = state["pass_started_at"], state["pass_finished_at"]
  return {
    "running": is_running(),
    "started_at": started.isoformat() if started else "",
    "finished_at": finished.isoformat() if finished and (not started or finished >= started) else "",
    "result": state["pass_result"],
  }


def run(dry_run: bool = False, now: datetime | None = None) -> dict:
  """Goes through everyone in People: from where an unfinished sync stopped, else from the first person. dry_run:
  everyone from the first, nothing changed or saved and no schedule read; says what would be done. Answers
  {counts, problems [{person_id, reason, name}], finished, stopped, idle (why nothing was done), dry_run}."""
  fixed_now = now
  result = {"counts": dict.fromkeys(COUNTS, 0), "problems": [], "finished": False, "stopped": "", "idle": "", "dry_run": dry_run}
  if not planning_center.is_configured():
    result["idle"] = "Planning Center is not set up (Site settings)."
    return result
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      result["idle"] = "A sync is running already."
      return result
    try:
      _run(dry_run, fixed_now, result)
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return result


def _save(state_after: int, started_at, finished: bool, result: dict, total: int, done: int) -> None:
  saved = {
    "counts": result["counts"], "problems": result["problems"], "stopped": result["stopped"], "total": total,
    "done": done,
  }
  with connect() as connection:
    connection.execute(
      """UPDATE planning_center_sync_state SET last_person_id = %s, pass_started_at = %s,
        pass_finished_at = CASE WHEN %s THEN now() ELSE NULL END, last_run_at = now(), pass_result = %s
      WHERE id = 1""",
      (0 if finished else state_after, started_at, finished, json.dumps(saved)),
    )


def _run(dry_run: bool, fixed_now: datetime | None, result: dict) -> None:
  counts = result["counts"]
  planning_center.set_pace(PACE_MOST, PACE_SECONDS, keep=KEEP_SECONDS)
  with connect() as connection:
    state = _state(connection)
  carrying_on = not dry_run and state["last_person_id"] > 0
  if carrying_on:
    # The results of the part done before it stopped are added to.
    earlier = state["pass_result"]
    counts.update({key: value for key, value in (earlier.get("counts") or {}).items() if key in counts})
    result["problems"] = list(earlier.get("problems") or [])
  started_at = state["pass_started_at"] if carrying_on else (fixed_now or datetime.now(timezone.utc))
  church = planning_center_login._church_id()
  if not church:
    result["stopped"] = "Planning Center did not answer (the church's organization)."
    return
  try:
    people = everyone()
  except planning_center.PlanningCenterProblem as problem:
    result["stopped"] = str(problem)
    return
  people_by_id = {each["id"]: each for each in people}
  by_email, by_phone = _index(people)
  after = state["last_person_id"] if carrying_on else 0
  done = sum(1 for each in people if each["id"].isdigit() and int(each["id"]) <= after)
  waiting = [each for each in people if each["id"].isdigit() and int(each["id"]) > after]
  last_done, used, in_batch = after, set(), 0
  now = fixed_now or datetime.now(timezone.utc)
  if not dry_run:
    _save(after, started_at, False, result, len(people), done)
  for person in waiting:
    if not person["active"] or person["child"]:
      counts["inactive" if not person["active"] else "child"] += 1
    else:
      counts["looked_at"] += 1
      try:
        outcome, user_id = _account_for(person, people_by_id, by_email, by_phone, church, now, dry_run, used)
        counts[outcome] += 1
        if outcome in ("closed", "several", "no-address"):
          result["problems"].append({"person_id": person["id"], "reason": outcome, "name": person["name"]})
        elif user_id and not dry_run:
          if outcome == "had" and _made_by_sync(user_id):
            _update_contact(user_id, person, counts)
          for changed in planning_center_details.update(user_id, person.get("details") or {}):
            counts[f"{changed}_changed"] += 1
          _import(user_id, now, counts)
      except Stopped as stop:
        result["stopped"] = str(stop)
        break
      except (UserProblem, planning_center_login.PlanningCenterLoginProblem) as problem:
        result["problems"].append({"person_id": person["id"], "reason": f"not made: {problem}", "name": person["name"]})
    last_done, done, in_batch = int(person["id"]), done + 1, in_batch + 1
    if in_batch >= BATCH:
      in_batch = 0
      now = fixed_now or datetime.now(timezone.utc)
      if not dry_run:
        _save(last_done, started_at, False, result, len(people), done)
  else:
    result["finished"] = True
  if not dry_run:
    _save(last_done, started_at, result["finished"], result, len(people), done)
    log.info("Planning Center sync: %s", json.dumps({key: value for key, value in counts.items() if value}))


REASONS = {
  "closed": "their account is closed", "several": "more than one account seems to be theirs",
  "no-address": "no email address or cell phone that another account does not already use",
}


def summary(result: dict, show_names: bool = False) -> str:
  """The result as lines for the terminal or the log (names only with show_names)."""
  if result["idle"]:
    return result["idle"]
  counts = result["counts"]
  verb = "would be " if result["dry_run"] else ""
  lines = [
    f"Looked at {counts['looked_at']} people: {counts['had']} already connected, {counts['connected']} existing accounts "
    f"{verb}connected, {counts['created']} accounts {verb}made; left out {counts['closed']} closed, {counts['several']} "
    f"with several accounts, {counts['no-address']} with no email or cell phone free; skipped {counts['inactive']} "
    f"inactive and {counts['child']} children.",
  ]
  if not result["dry_run"]:
    lines.append(
      f"Schedules: {counts['schedule_added']} added, {counts['schedule_removed']} removed. Group events: "
      f"{counts['events_added']} added, {counts['events_removed']} removed. Imports that failed: {counts['import_failed']}."
    )
  if result["stopped"]:
    lines.append(f"Stopped part way (Sync again carries on from there): {result['stopped']}")
  for problem in result["problems"]:
    who = f"{problem['name']} " if show_names else ""
    lines.append(f"  {who}(Planning Center {problem['person_id']}): {REASONS.get(problem['reason'], problem['reason'])}")
  return "\n".join(lines)
