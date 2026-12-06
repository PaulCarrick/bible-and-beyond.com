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

Left out, and counted: inactive people, children (Planning Center's child), people with no email address or cell
phone free, and a closed account (never reopened or given a second account).

Batches: the number of people a run takes is Site settings, Planning Center, "People synced each run"
(planning_center_sync_batch; 0, the default, turns the sync off). A systemd timer runs scripts/sync_planning_center.py
every 15 minutes (deploy/systemd/bible-and-beyond-planning-center-sync.*). Where the pass has got to is kept in
planning_center_sync_state; when it reaches the last person it waits a day (PASS_EVERY) before starting again.

The limit: Planning Center allows about 100 requests every 20 seconds for the token, shared with the web pages (Find
in Planning Center, the members' Import buttons). The sync keeps to PACE_MOST every PACE_SECONDS (planning_center.
set_pace), waits out a 429 as Planning Center's Retry-After says, and keeps answers for the run, so a group's
events are asked for once a run however many of its members are in the batch. A run stops after RUN_SECONDS and
the next one carries on. A person costs about 3 or 4 requests (their schedule, their groups, each group's events
the first time), so a batch of 100 takes a few minutes. The People list itself (100 people a page) is read at the
start of each run.

Names, addresses and phones are never logged or printed by the timer: a run's result says only counts and Planning
Center person ids with the reason each was left out (scripts/sync_planning_center.py --show-names adds names for
an administrator at the terminal)."""

import json
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone

import pii
import planning_center
import planning_center_group_events
import planning_center_login
import planning_center_schedule
from service_settings import get_setting
from site_users import UserProblem, create_user
from sms import texting_number
from search import connect

log = logging.getLogger(__name__)

LOCK_NUMBER = 7281007
PASS_EVERY = timedelta(days=1)
# 40 of Planning Center's 100 requests every 20 seconds: room left for the web pages.
PACE_MOST = 40
PACE_SECONDS = 20
# Answers are kept for the whole run (a group's events, the church's time zone).
KEEP_SECONDS = 30 * 60
RUN_SECONDS = 12 * 60
BATCH_LIMIT = 2000
MOST_PEOPLE = 20000


class Stopped(Exception):
  """Planning Center kept refusing (429) or stopped answering: the run ends here and the next one carries on."""


def batch_size() -> int:
  """People synced each run (Site settings); 0 is off."""
  value = str(get_setting("planning_center_sync_batch") or "0").strip()
  return min(int(value), BATCH_LIMIT) if value.isdigit() else 0


def _first_names(person: dict) -> set[str]:
  return {
    (person.get(each) or "").strip().casefold() for each in ("first_name", "given_name", "nickname")
  } - {""}


def everyone() -> list[dict]:
  """Every person in People, in id order: id, first and last name, their first names (given name and nickname
  too), active, child, emails (main one first) and phones (main one, then mobile ones first)."""
  found, included = planning_center.get_all("people/v2/people", {"include": "emails,phone_numbers"}, MOST_PEOPLE)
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
      counts["import_failed"] += 1
      continue
    counts[f"{name}_added"] += result.get("added", 0)
    counts[f"{name}_removed"] += result.get("removed", 0)


def _state(connection) -> dict:
  connection.execute("INSERT INTO planning_center_sync_state (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
  row = connection.execute(
    "SELECT last_person_id, pass_started_at, pass_finished_at FROM planning_center_sync_state WHERE id = 1"
  ).fetchone()
  return {"last_person_id": row[0], "pass_started_at": row[1], "pass_finished_at": row[2]}


def run(batch: int | None = None, dry_run: bool = False, everybody: bool = False, now: datetime | None = None) -> dict:
  """One batch (Site settings' size unless `batch` is given). dry_run: nothing is changed and no schedule is read;
  says what would be done. everybody: the whole of People from the start, ignoring and keeping where the pass is.
  Answers the counts, "problems" ([{person_id, reason, name}]; the caller leaves names out of any log) and, when
  nothing was done, "idle" with why."""
  now = now or datetime.now(timezone.utc)
  batch = batch_size() if batch is None else batch
  counts = {
    key: 0 for key in (
      "looked_at", "had", "connected", "created", "closed", "several", "no-address", "inactive", "child",
      "schedule_added", "schedule_removed", "events_added", "events_removed", "import_failed",
    )
  }
  result = {"counts": counts, "problems": [], "finished_pass": False, "stopped": "", "idle": "", "dry_run": dry_run}
  if not planning_center.is_configured():
    result["idle"] = "Planning Center is not set up (Site settings)."
    return result
  if batch <= 0 and not everybody:
    result["idle"] = "The sync is off (Site settings, Planning Center, People synced each run is 0)."
    return result
  with connect() as lock_connection:
    if not lock_connection.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_NUMBER,)).fetchone()[0]:
      result["idle"] = "Another sync is running."
      return result
    try:
      with connect() as connection:
        state = _state(connection)
      if not everybody and state["last_person_id"] == 0 and state["pass_finished_at"] and (
        now - state["pass_finished_at"] < PASS_EVERY
      ):
        result["idle"] = f"The last pass ended {state['pass_finished_at']:%Y-%m-%d %H:%M} UTC; the next begins a day after."
        return result
      _run(batch, dry_run, everybody, now, state, result)
    finally:
      lock_connection.execute("SELECT pg_advisory_unlock(%s)", (LOCK_NUMBER,))
  return result


def _run(batch, dry_run, everybody, now, state, result) -> None:
  counts = result["counts"]
  planning_center.set_pace(PACE_MOST, PACE_SECONDS, keep=KEEP_SECONDS)
  started = time.monotonic()
  church = planning_center_login._church_id()
  if not church:
    result["idle"] = "Planning Center did not answer (the church's organization)."
    return
  try:
    people = everyone()
  except planning_center.PlanningCenterProblem as problem:
    result["stopped"] = str(problem)
    return
  people_by_id = {each["id"]: each for each in people}
  by_email, by_phone = _index(people)
  after = 0 if everybody else state["last_person_id"]
  waiting = [each for each in people if each["id"].isdigit() and int(each["id"]) > after]
  last_done, used, taken = after, set(), 0
  for person in waiting:
    if (not everybody and taken >= batch) or time.monotonic() - started > RUN_SECONDS:
      break
    if not person["active"] or person["child"]:
      counts["inactive" if not person["active"] else "child"] += 1
      last_done = int(person["id"])
      continue
    taken += 1
    counts["looked_at"] += 1
    try:
      outcome, user_id = _account_for(person, people_by_id, by_email, by_phone, church, now, dry_run, used)
      counts[outcome] += 1
      if outcome in ("closed", "several", "no-address"):
        result["problems"].append({"person_id": person["id"], "reason": outcome, "name": person["name"]})
      elif user_id and not dry_run:
        _import(user_id, now, counts)
    except Stopped as stop:
      result["stopped"] = str(stop)
      break
    except (UserProblem, planning_center_login.PlanningCenterLoginProblem) as problem:
      result["problems"].append({"person_id": person["id"], "reason": f"not made: {problem}", "name": person["name"]})
    last_done = int(person["id"])
  else:
    result["finished_pass"] = True
  if dry_run or everybody:
    return
  finished = result["finished_pass"]
  with connect() as connection:
    connection.execute(
      """UPDATE planning_center_sync_state SET last_person_id = %s,
        pass_started_at = CASE WHEN %s = 0 THEN %s ELSE pass_started_at END,
        pass_finished_at = CASE WHEN %s THEN %s ELSE pass_finished_at END,
        last_run_at = %s, last_run = %s WHERE id = 1""",
      (
        0 if finished else last_done, state["last_person_id"], now, finished, now, now,
        json.dumps({
          "counts": counts, "stopped": result["stopped"],
          "problems": [{"person_id": each["person_id"], "reason": each["reason"]} for each in result["problems"]],
        }),
      ),
    )
  log.info("Planning Center sync: %s", json.dumps({key: value for key, value in counts.items() if value}))


def summary(result: dict, show_names: bool = False) -> str:
  """The run's result as lines for the terminal or the journal (names only with show_names)."""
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
    lines.append(f"Stopped early (the next run carries on): {result['stopped']}")
  if result["finished_pass"]:
    lines.append("Reached the last person in Planning Center." + ("" if result["dry_run"] else " The next pass begins in a day."))
  reasons = {
    "closed": "their account is closed", "several": "more than one account seems to be theirs",
    "no-address": "no email address or cell phone that another account does not already use",
  }
  for problem in result["problems"]:
    who = f"{problem['name']} " if show_names else ""
    lines.append(f"  {who}(Planning Center {problem['person_id']}): {reasons.get(problem['reason'], problem['reason'])}")
  return "\n".join(lines)
