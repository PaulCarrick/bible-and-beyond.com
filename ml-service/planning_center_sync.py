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
   with. With neither free (a husband and wife with one address and phone), the account is made with the shared one
   and users.shares_login: it logs in with a username made of the name, "TomTredwell" (site_users.username_for),
   until it has an address or cell phone of its own, from Site users or a later sync (_own_login). The owner's rules,
   2026-12-21: only a record that matches exactly, the name too, is left out, and of two people who share one the
   church member logs in with it (_login_for), also when it is the login of an account the sync made earlier that
   nobody has logged in with. A random password (they set their own with Forgot password, which works for an account
   that has never logged in). The phone is not marked verified (the email address is, see 5); texts are off (no welcome text); OpenAI questions,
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

5. Marks the email address of every connected account as confirmed (_confirm_emails; the owner's request, 2026-12-23,
   which replaces "Don't set email verified" above: Planning Center is taken to have confirmed it).

Left out, and counted: inactive people, children (Planning Center's child), people with no email address, no cell
phone and no name, people who match another account exactly (the same name with the same address or phone, or with
neither), and a closed account (never reopened or given a second account).

Started by the Sync button on the admin page Sync with Planning Center (under Planning Center in the menu), which runs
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
a group's events are asked for once however many of its members there are.

Only what changed (2026-12-18, the owner's request: "whenever possible only get the records from planning center
that have changed", "also check for new or deleted records"). People is still read whole each time (one request per
100 people), as that is how new people, people gone and shared addresses are found; but each person gets
fingerprints (planning_center_sync_people: SHA-256 of record ids and updated_at, never a name or address) of their
People record with its emails, phones and addresses, their Services schedule and their groups' events. Schedules and
groups are read once for the whole church (activity: service types, coming plans and their team members; groups,
their members and coming events), not per person. A person whose fingerprints are the same as last time is skipped
(counted unchanged); one whose People record changed has their details compared; their schedule or events are
imported again only when those changed. A new person has no fingerprints, so is done in full. An account connected
to a person no longer in People is disconnected and its coming imported items removed (_gone; the account and its
own data kept), unless more than GONE_MOST (or a tenth) went at once, which is taken for a fault and changes nothing.
Every FULL_EVERY, and with Sync everyone in full, everyone is done in full whatever the fingerprints say.

Names are kept with the people left out (planning_center_sync_state.pass_result, for the admin page; the table is
left out of the public data), never logged: the log gets counts only. scripts/sync_planning_center.py preview
--show-names says at the terminal what a sync would do, changing nothing."""

import hashlib
import json
import logging
import re
import secrets
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pii
import planning_center
import planning_center_details
import planning_center_group_events
import planning_center_groups
import planning_center_teams
import planning_center_login
import planning_center_photos
import planning_center_schedule
import planning_center_signups
import planning_center_songs
import planning_center_workflows
from groups import claim_contacts
from site_users import UserProblem, create_user, full_name, get_user, update_user, username_for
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
# Coming plans read for each service type (activity).
MOST_PLANS = 500
# Every FULL_EVERY a sync does everyone in full, whatever changed, as a safety net (a change Planning Center's
# record times do not show).
FULL_EVERY = timedelta(days=7)
# Accounts whose person is no longer in People are disconnected only when they are few: more than this many, and more
# than a tenth of the connected accounts, looks like a fault (a short answer from Planning Center), and nothing is done.
GONE_MOST = 10
# A membership with "member" in it that does not mean a member now ("Former Member", "Non-Member").
NOT_MEMBER_WORDS = {"non", "not", "former", "past", "inactive", "ex", "prospective", "potential"}


ML_DIRECTORY = Path(__file__).resolve().parent
LOG_FILE = ML_DIRECTORY / "data" / "planning-center-sync.log"


def start_in_background(full: bool = False) -> None:
  """Starts scripts/sync_planning_center.py run in a process of its own (its own session, so it carries on after the
  page's request, or the five-minute job, has ended), its output added to LOG_FILE (counts only). full: everyone in
  full, whatever changed."""
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log_file:
    subprocess.Popen(
      [sys.executable, str(ML_DIRECTORY / "scripts" / "sync_planning_center.py"), "run", *(["--full"] if full else [])],
      cwd=str(ML_DIRECTORY),
      stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT, start_new_session=True,
    )


class Stopped(Exception):
  """Planning Center kept refusing (429) or stopped answering: the sync ends here and the next press carries on."""


def _first_names(person: dict) -> set[str]:
  return {
    (person.get(each) or "").strip().casefold() for each in ("first_name", "given_name", "nickname")
  } - {""}


def _key(parts) -> str:
  """A fingerprint of what Planning Center says (record ids and change times, no names, addresses or numbers), kept
  to tell whether anything has changed since the last sync."""
  return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _people_key(person: dict, records: list[dict]) -> str | None:
  """The person's own change time with the ids and change times of their email addresses, phones and addresses
  (those are records of their own in Planning Center: changing one does not change the person's). One added or
  taken away changes the list. None when Planning Center gives no change time (then the person is always done)."""
  if not person.get("updated_at"):
    return None
  return _key([
    person["updated_at"],
    sorted([str(each.get("type") or ""), str(each.get("id") or ""), str(each.get("updated_at") or "")] for each in records),
  ])


def everyone() -> list[dict]:
  """Every person in People, in id order: id, first and last name, their first names (given name and nickname
  too), active, child, emails (main one first) and phones (main one, then mobile ones first), and key (_people_key).
  Everyone is read, not only those changed: the whole list is what tells who is new and who is gone, and whether an
  address or phone is shared; it is one request for each 100 people."""
  found, included = planning_center.get_all("people/v2/people", {"include": "emails,phone_numbers,addresses"}, MOST_PEOPLE)
  people = []
  for person in found:
    emails = [included.get(("Email", each), {}) for each in person["relationships"].get("emails") or []]
    phones = [included.get(("PhoneNumber", each), {}) for each in person["relationships"].get("phone_numbers") or []]
    addresses = [included.get(("Address", each), {}) for each in person["relationships"].get("addresses") or []]
    key = _people_key(person, emails + phones + addresses)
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
      "details": planning_center_details.from_person(person, addresses),
      # Their People photo (planning_center_photos.py), added once to a connected account that has no picture.
      "avatar": person.get("avatar") or "",
      # When they were added to Planning Center (planning_center_details.keep_created_at).
      "created_at": person.get("created_at") or "",
      "key": key,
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


def activity(now: datetime) -> dict:
  """Who is scheduled and who is in which group, read for the whole church at once instead of person by person
  (the owner's request, 2026-12-18: "in the sync whenever possible only get the records from planning center that
  have changed"): every service type's coming plans and their team members, and every group's members and coming
  events. A few hundred requests instead of several for each of 1,500 people. From them a fingerprint for each
  person (_key: the team member records with their change times and statuses; the groups with their events), so
  a person's schedule and events are imported again only when theirs changed, someone was added or taken off, or
  an event changed. Answers {services: {person id: key}, groups: {person id: [{id, name}]} or None,
  groups_keys: {person id: key} or None, events_by_group: {group id: [events]}}; groups None when the members
  could not be read (then each person's groups are asked for, as before)."""
  since = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
  scheduled: dict[str, list] = {}
  for service_type in planning_center.service_types():
    for plan in planning_center.upcoming_plans(service_type["id"], MOST_PLANS):
      for member in planning_center.plan_team_members(service_type["id"], plan["id"]):
        if member.get("person_id"):
          scheduled.setdefault(str(member["person_id"]), []).append(
            [str(plan["id"]), str(member.get("id") or ""), str(member.get("updated_at") or ""), member.get("status") or ""]
          )
  groups_of: dict[str, list] = {}
  events_by_group: dict[str, list] = {}
  group_keys: dict[str, str] = {}
  expected = 0
  for group in planning_center.groups():
    if group.get("archived"):
      continue
    group_id = str(group["id"])
    expected += group.get("members_count") or 0
    events_by_group[group_id] = planning_center.group_events(group_id, since)
    group_keys[group_id] = _key(events_by_group[group_id])
    for person_id in planning_center.group_member_ids(group_id):
      groups_of.setdefault(str(person_id), []).append({"id": group_id, "name": group.get("name") or ""})
  known = not (expected and not groups_of)
  if not known:
    log.warning("Planning Center sync: the groups' members could not be read; each person's groups are asked for.")
  return {
    "services": {person_id: _key(sorted(items)) for person_id, items in scheduled.items()},
    "groups": groups_of if known else None,
    "groups_keys": {
      person_id: _key(sorted([each["id"], group_keys[each["id"]]] for each in found)) for person_id, found in groups_of.items()
    } if known else None,
    "events_by_group": events_by_group,
  }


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
      phone_lookup, sms_number_lookup, last_name
    FROM users
    WHERE email_lookup = ANY(%s) OR login_phone_lookup = ANY(%s) OR phone_lookup = ANY(%s)
      OR sms_number_lookup = ANY(%s)
    ORDER BY id""",
    (emails, phones, phones, phones),
  ).fetchall()
  return [
    {
      "id": row[0], "first_name": row[1] or "", "person_id": row[2], "closed": row[3], "email_lookup": row[4],
      "name": full_name(row[1], row[8]),
      "phone_lookups": [each for each in (row[5], row[6], row[7]) if each],
    }
    for row in rows
  ]


def _name(person: dict) -> str:
  return full_name(person["first_name"], person["last_name"])


def is_member(person: dict | None) -> bool:
  """Whether Planning Center's membership says they are a member of the church ("Member", "Active Member"; not
  "Former Member", "Non-Member" or "Regular Attender")."""
  words = set(re.findall(r"[a-z]+", ((person or {}).get("details") or {}).get("membership", "").casefold()))
  return bool(words & {"member", "members"}) and not words & NOT_MEMBER_WORDS


def _login_holder(connection, column: str, fingerprint: str, except_id: int = 0) -> dict | None:
  """The account that logs in with this address (column email_lookup) or phone (login_phone_lookup), if any:
  accounts that only share it (users.shares_login) do not count. may_give_it_up: the sync made it, it is open and
  nobody has ever logged in with it."""
  row = connection.execute(
    f"""SELECT id, planning_center_person_id,
      planning_center_sync_created_at IS NOT NULL AND last_login_at IS NULL AND disabled_at IS NULL
    FROM users WHERE {column} = %s AND NOT shares_login AND id <> %s LIMIT 1""",
    (fingerprint, except_id),
  ).fetchone()
  return {"id": row[0], "person_id": row[1], "may_give_it_up": row[2]} if row else None


def _login_for(connection, person: dict, people_by_id: dict, used: list, except_id: int = 0) -> tuple[str, str, int | None]:
  """What the person can log in with: (email, phone, the account that gives it up). Their first address, else their
  first US or Canadian number, that no other account logs in with; ("", "", None) when there is none. A number that is
  also on an account with their address, or with their name, is not their own (everything is the same then).

  Of two people who share one, the church member is preferred (the owner's request, 2026-12-21): a member also gets
  one whose account belongs to someone who is not a member, as long as that account was made by the sync and nobody
  has ever logged in with it. used: the accounts a dry run would have made already."""
  emails = {pii.email_lookup(each) for each in person["emails"]}
  not_their_own = {
    phone for each in [*_accounts_with(connection, person), *used]
    if each["id"] != except_id and (each["email_lookup"] in emails or each["name"] == _name(person))
    for phone in each["phone_lookups"]
  }
  taken = {each["login"] for each in used}

  def available(column: str, fingerprint: str) -> tuple[bool, int | None]:
    if fingerprint in taken or (column == "login_phone_lookup" and fingerprint in not_their_own):
      return False, None
    holder = _login_holder(connection, column, fingerprint, except_id)
    if not holder:
      return True, None
    other = people_by_id.get(holder["person_id"] or "")
    # With the same name they are likely one person who is in Planning Center twice.
    same_name = other and _name(other) == _name(person)
    if holder["may_give_it_up"] and other and not same_name and is_member(person) and not is_member(other):
      return True, holder["id"]
    return False, None

  for lookup, column, choices in (
    (pii.email_lookup, "email_lookup", person["emails"]),
    (pii.phone_lookup, "login_phone_lookup", _cell_phones(person)),
  ):
    found = [(choice, *available(column, lookup(choice))) for choice in choices]
    # One nobody uses before one another account has to give up.
    for choice, is_available, giver in sorted(found, key=lambda each: each[2] is not None):
      if is_available:
        return (choice, "", giver) if column == "email_lookup" else ("", choice, giver)
  return "", "", None


def _cell_phones(person: dict) -> list[str]:
  """Their US and Canadian numbers, as an account logs in with them."""
  return [login for login in (texting_number(each) for each in person["phones"]) if login]


def _set_shares_login(user_id: int, shares: bool) -> None:
  """Its address or phone becomes another account's login, so this one logs in with its username (one is made when it
  has none), is logged out and its emailed links stop; or it gets it back."""
  with connect() as connection:
    connection.execute("UPDATE users SET shares_login = %s WHERE id = %s", (shares, user_id))
    if shares:
      username, first_name, last_name = connection.execute(
        "SELECT username, first_name, last_name FROM users WHERE id = %s", (user_id,)
      ).fetchone()
      if not username:
        connection.execute(
          "UPDATE users SET username = %s WHERE id = %s", (username_for(connection, first_name, last_name), user_id)
        )
      connection.execute("DELETE FROM user_sessions WHERE user_id = %s", (user_id,))
      connection.execute("DELETE FROM account_tokens WHERE user_id = %s", (user_id,))


@contextmanager
def _given_up(giver: int | None):
  """While the login of the account giver goes to another one. When that fails, giver keeps it."""
  if giver is None:
    yield
    return
  _set_shares_login(giver, True)
  try:
    yield
  except Exception:
    _set_shares_login(giver, False)
    raise


def _create(person: dict, email: str, login_phone: str, church: str, now: datetime) -> int:
  """The new account, connected (raises UserProblem when the site refuses it)."""
  password = secrets.token_urlsafe(24)
  username = ""
  if not email and not login_phone:
    with connect() as connection:
      username = username_for(connection, person["first_name"], person["last_name"])
  contact_phone = login_phone or next((each for each in person["phones"] if texting_number(each)), "")
  common = dict(
    first_name=person["first_name"][:100], last_name=person["last_name"][:100], use_conversations=True,
    use_maps=True, share_lists=True, texts=False, login=True, phone_verified=False,
    username=username,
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


def _account_for(person, people_by_id, by_email, by_phone, church, now, dry_run, used, counts=None) -> tuple[str, int | None]:
  """What became of the person's account: (outcome, account id). Outcomes: had (connected already), connected
  (an existing account), created, closed, several (more than one account seems theirs), same-name (another account
  has their address or phone and their name: likely the same person twice in Planning Center; or their name, and neither has any
  address or phone), no-address (no email address, cell phone or name at all). Someone with a name but no address or
  cell phone gets an account that logs in with a username (counted "username_only"). Someone who shares an address or phone with a person of another name is created too,
  but only one of them can log in with it (the owner's rule, 2026-12-21): the first, or the church member
  (_login_for); the other logs in with a username (users.shares_login). counts: "shared", "username_only"
  and "logins_moved" are added to."""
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
      # Accounts that share an address (users.shares_login): the one with their whole name, when only one has it.
      theirs = [each for each in theirs if each["name"] == _name(person)] or theirs
    if len(theirs) > 1:
      return "several", None
    if theirs:
      account = theirs[0]
      if account["closed"]:
        return "closed", account["id"]
      if not dry_run:
        planning_center_login.connect_account(account["id"], person["id"], church)
      return "connected", account["id"]
    email, login_phone, giver = _login_for(connection, person, people_by_id, used)
  shares = not email and not login_phone
  if shares:
    cell_phones = _cell_phones(person)
    if not person["emails"] and not cell_phones:
      return _account_with_a_username(person, church, now, dry_run, used, counts)
    fingerprints = {*map(pii.email_lookup, person["emails"]), *map(pii.phone_lookup, cell_phones)}
    found += [each for each in used if {each["email_lookup"], *each["phone_lookups"]} & fingerprints]
    if _name(person) in {each["name"] for each in found}:
      return "same-name", None
    email, login_phone = (person["emails"][0], "") if person["emails"] else ("", cell_phones[0])
  user_id = None
  if dry_run:
    # As the account _create would make: its address, or the phone it logs in with, and its contact phone.
    phone = login_phone or next(iter(_cell_phones(person)), "")
    used.append({
      "id": None, "name": _name(person), "email_lookup": pii.email_lookup(email),
      "phone_lookups": [pii.phone_lookup(phone)] if phone else [],
      "login": pii.email_lookup(email) or pii.phone_lookup(login_phone),
    })
  else:
    with _given_up(giver):
      user_id = _create(person, email, login_phone, church, now)
  if counts is not None:
    counts["shared"] += shares
    counts["logins_moved"] += giver is not None
  return "created", user_id


def _account_with_a_username(person, church, now, dry_run, used, counts) -> tuple[str, int | None]:
  """For someone with no email address or cell phone in Planning Center (the owner's request, 2026-12-21): an account
  that logs in with a username made of their name, unless another account with their name has neither too."""
  name = _name(person)
  if not name:
    return "no-address", None
  with connect() as connection:
    rows = connection.execute(
      "SELECT first_name, last_name FROM users WHERE email_lookup IS NULL AND login_phone_lookup IS NULL"
    ).fetchall()
  same = {full_name(*row) for row in rows} | {each["name"] for each in used if not each["login"]}
  if name in same:
    return "same-name", None
  user_id = None
  if dry_run:
    used.append({"id": None, "name": name, "email_lookup": None, "phone_lookups": [], "login": None})
  else:
    user_id = _create(person, "", "", church, now)
  if counts is not None:
    counts["username_only"] += 1
  return "created", user_id


def _made_by_sync(user_id: int) -> bool:
  with connect() as connection:
    row = connection.execute("SELECT planning_center_sync_created_at FROM users WHERE id = %s", (user_id,)).fetchone()
  return bool(row and row[0])


def _own_login(user_id: int, person: dict, people_by_id: dict, counts: dict) -> None:
  """An account that shares its address or phone (users.shares_login) and has one to log in with now: one of its own
  added in Planning Center, one the other account no longer has, or one a member gets (_login_for). A confirmed
  address is not given up for a phone, so the emails that reach it go on. An account with only a username gets the
  address or phone Planning Center has now in the same way, or shares it when someone else logs in with it."""
  account = get_user(user_id)
  username_only = not account["email"] and not account["login_phone"]
  if not account["shares_login"] and not username_only:
    return
  with connect() as connection:
    email, login_phone, giver = _login_for(connection, person, people_by_id, [], user_id)
  if not email and not login_phone and username_only:
    shared = {"email": person["emails"][0]} if person["emails"] else {"phone": next(iter(_cell_phones(person)), "")}
    try:
      if any(shared.values()):
        update_user(user_id, **shared)
        counts["email_changed" if "email" in shared else "phone_changed"] += 1
    except UserProblem:
      pass
    return
  if not email and (not login_phone or account["email_verified"]):
    return
  try:
    with _given_up(giver):
      if email:
        moved = email.strip().lower() != account["email"]
        update_user(user_id, email=email, email_verified=False if moved else None)
      else:
        update_user(user_id, email="", phone=login_phone)
  except UserProblem:
    return
  counts["logins_moved" if giver else "logins_given"] += 1


def _update_contact(user_id: int, person: dict, counts: dict) -> None:
  """An existing account's email address and phone, brought in line with Planning Center (the owner's request,
  2026-12-05: "also emails and phones"). The account's address is kept while it is still one of the person's in
  Planning Center; otherwise it becomes their first address no other account has (confirmed at the end of the sync, _confirm_emails), and is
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
          if account["shares_login"] or not _login_holder(connection, "email_lookup", pii.email_lookup(address), user_id)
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


def _confirm_emails(counts: dict) -> None:
  """Marks the email address of every account connected to Planning Center as confirmed (the owner's request,
  2026-12-23: "Let's assume that planning center has confirmed the email"), people skipped as unchanged included,
  and also when the account's address is not one Planning Center has for the person. As wherever an address becomes
  confirmed, a group's contact with it becomes the account (groups.claim_contacts). Nobody is told."""
  with connect() as connection:
    confirmed = connection.execute(
      """UPDATE users SET email_verified_at = now()
      WHERE planning_center_person_id IS NOT NULL AND email IS NOT NULL AND email_verified_at IS NULL RETURNING id"""
    ).fetchall()
    for (user_id,) in confirmed:
      claim_contacts(connection, user_id)
  counts["emails_confirmed"] += len(confirmed)


def _import(user_id: int, now: datetime, counts: dict, wanted=("schedule", "events"), groups=None, events_by_group=None) -> set:
  """The person's schedule and group events (those named in wanted); a 429 or Planning Center not answering stops
  the run. Answers the names done (a 404, someone not in Services or Groups, counts as done: nothing to import)."""
  done = set()
  for name, work in (
    ("schedule", lambda: planning_center_schedule.import_schedule(user_id)),
    ("events", lambda: planning_center_group_events.import_events(user_id, now, groups=groups, events_by_group=events_by_group)
      if groups is not None else planning_center_group_events.import_events(user_id, now)),
  ):
    if name not in wanted:
      continue
    try:
      result = work()
    except (planning_center_schedule.ImportProblem, planning_center_group_events.ImportProblem) as problem:
      cause = problem.__cause__
      if isinstance(cause, planning_center.PlanningCenterProblem) and (cause.status in (None, 429) or cause.status >= 500):
        raise Stopped(str(cause)) from problem
      if isinstance(cause, planning_center.PlanningCenterProblem) and cause.status == 404:
        # Planning Center answers 404 for someone not in Services or Groups: nothing to import.
        done.add(name)
        continue
      counts["import_failed"] += 1
      continue
    done.add(name)
    counts[f"{name}_added"] += result.get("added", 0)
    counts[f"{name}_removed"] += result.get("removed", 0)
  return done


def _known() -> dict:
  """What the last syncs saw of each person: {person id: {user_id, people_key, services_key, groups_key}}."""
  with connect() as connection:
    rows = connection.execute(
      "SELECT person_id, user_id, people_key, services_key, groups_key FROM planning_center_sync_people"
    ).fetchall()
  return {row[0]: {"user_id": row[1], "people_key": row[2], "services_key": row[3], "groups_key": row[4]} for row in rows}


def _remember(person_id: str, user_id: int, people_key, services_key, groups_key) -> None:
  """Keeps what was seen of the person (None: not known, so done again next time)."""
  with connect() as connection:
    connection.execute(
      """INSERT INTO planning_center_sync_people (person_id, user_id, people_key, services_key, groups_key, seen_at)
      VALUES (%s, %s, %s, %s, %s, now())
      ON CONFLICT (person_id) DO UPDATE SET user_id = EXCLUDED.user_id, people_key = EXCLUDED.people_key,
        services_key = EXCLUDED.services_key, groups_key = EXCLUDED.groups_key, seen_at = now()""",
      (person_id, user_id, people_key, services_key, groups_key),
    )


def _gone(present: set, church: str, now: datetime, dry_run: bool, result: dict) -> None:
  """Accounts connected to someone no longer in People (deleted there, or merged into another person; the owner's
  request, 2026-12-18: "also check for new or deleted records"): each is disconnected (so the person it was merged
  into can be connected to it again, by its address, in this same sync) and the coming schedule items and group
  events imported for it are taken off; the account itself is kept. Listed with the people not synced. When many
  are missing at once (GONE_MOST) it looks like a fault, so nothing is done and it is listed once."""
  with connect() as connection:
    rows = connection.execute(
      """SELECT id, planning_center_person_id, first_name, last_name FROM users
      WHERE planning_center_person_id IS NOT NULL AND planning_center_org_id = %s""",
      (church,),
    ).fetchall()
    gone = [row for row in rows if str(row[1]) not in present]
    if len(gone) > max(GONE_MOST, len(rows) // 10):
      result["problems"].append({"person_id": "", "name": f"{len(gone)} accounts", "reason": "gone-held"})
      return
    if not dry_run:
      connection.execute(
        "DELETE FROM planning_center_sync_people WHERE NOT (person_id = ANY(%s))", (sorted(present),),
      )
  for user_id, person_id, first_name, last_name in gone:
    result["counts"]["deleted"] += 1
    name = " ".join(part for part in (first_name, last_name) if part) or f"account {user_id}"
    result["problems"].append({"person_id": str(person_id), "name": name, "reason": "deleted"})
    if dry_run:
      continue
    planning_center_login.disconnect_account(user_id)
    with connect() as connection:
      connection.execute(
        "DELETE FROM planning_center_schedule_items WHERE user_id = %s AND on_date > %s", (user_id, now.date()),
      )
      connection.execute(
        "DELETE FROM planning_center_group_events WHERE user_id = %s AND starts_at >= %s", (user_id, now),
      )


COUNTS = (
  "looked_at", "had", "connected", "created", "closed", "several", "same-name", "no-address", "inactive", "child",
  # Accounts made that share their address or phone, so log in with a username; logins that went to the church member
  # of two who share one; and accounts that got one of their own.
  # username_only: made for people with no address or cell phone.
  "shared", "username_only", "logins_moved", "logins_given",
  "schedule_added", "schedule_removed", "events_added", "events_removed", "import_failed",
  "birthday_changed", "anniversary_changed", "address_changed", "email_changed", "phone_changed",
  "membership_changed", "unchanged", "deleted",
  # Connected accounts whose email address was marked confirmed (_confirm_emails).
  "emails_confirmed",
  # The groups imported at the end of a finished sync (planning_center_groups.py).
  "groups_created", "group_members_added", "teams_created", "team_members_added",
  # The open People workflow cards assigned to connected accounts (planning_center_workflows.py).
  "workflow_cards_added", "workflow_cards_updated", "workflow_cards_removed",
  # People photos made the head shot of a connected account that had none (planning_center_photos.py).
  "pictures_added",
  # Team sign-ups tried again at the end of each sync (planning_center_signups.py).
  "signups_sent", "signups_waiting", "signups_removed",
  # New songs and arrangements from Services' song library (planning_center_songs.py).
  "songs_added", "arrangements_added",
  # Tasks whose expected occurrences were set to the people Planning Center's coming plans need.
  "expected_updated",
)


def _state(connection) -> dict:
  connection.execute("INSERT INTO planning_center_sync_state (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
  row = connection.execute(
    """SELECT last_person_id, pass_started_at, pass_finished_at, pass_result, last_full_at
    FROM planning_center_sync_state WHERE id = 1"""
  ).fetchone()
  return {
    "last_person_id": row[0], "pass_started_at": row[1], "pass_finished_at": row[2], "pass_result": row[3] or {},
    "last_full_at": row[4],
  }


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


def run(dry_run: bool = False, now: datetime | None = None, full: bool = False) -> dict:
  """Goes through everyone in People: from where an unfinished sync stopped, else from the first person. Only what
  changed in Planning Center since the last sync is done (the owner's request, 2026-12-18): a person whose record,
  email addresses, phones and addresses are as they were is not compared again, and their schedule and group
  events are imported again only when those changed (activity). full: everyone in full, whatever changed (also
  done by itself every FULL_EVERY). dry_run: everyone from the first, nothing changed or saved and no schedule read;
  says what would be done. Answers {counts, problems [{person_id, reason, name}], finished, stopped, idle (why
  nothing was done), dry_run, full}."""
  fixed_now = now
  result = {
    "counts": dict.fromkeys(COUNTS, 0), "problems": [], "finished": False, "stopped": "", "idle": "",
    "dry_run": dry_run, "full": full,
  }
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
    "done": done, "full": result["full"],
  }
  with connect() as connection:
    connection.execute(
      """UPDATE planning_center_sync_state SET last_person_id = %s, pass_started_at = %s,
        pass_finished_at = CASE WHEN %s THEN now() ELSE NULL END, last_run_at = now(), pass_result = %s,
        last_full_at = CASE WHEN %s AND %s THEN %s ELSE last_full_at END
      WHERE id = 1""",
      (0 if finished else state_after, started_at, finished, json.dumps(saved), finished, result["full"], started_at),
    )


def _bring_up_to_date(
  person: dict, user_id: int, outcome: str, before: dict | None, sweep: dict | None, now: datetime, counts: dict,
  people_by_id: dict,
) -> None:
  """The account's details, address and phone, schedule and group events, each only when it changed in Planning
  Center since the last sync (before: what that sync saw; None the first time, in a full sync, or when nothing was
  kept) or the account is new to this person."""
  same = bool(before) and before["user_id"] == user_id and outcome == "had"
  people_key = person.get("key")
  people_changed = not (same and people_key and before["people_key"] == people_key)
  if people_changed:
    if outcome == "had" and _made_by_sync(user_id):
      _own_login(user_id, person, people_by_id, counts)
      _update_contact(user_id, person, counts)
    for changed in planning_center_details.update(user_id, person.get("details") or {}):
      counts[f"{changed}_changed"] += 1
  services_key = (sweep["services"].get(person["id"], "") if sweep else None)
  groups_key = (sweep["groups_keys"].get(person["id"], "") if sweep and sweep["groups_keys"] is not None else None)
  wanted = []
  if not (same and services_key is not None and before["services_key"] == services_key):
    wanted.append("schedule")
  if not (same and groups_key is not None and before["groups_key"] == groups_key):
    wanted.append("events")
  if not people_changed and not wanted:
    counts["unchanged"] += 1
  groups = sweep["groups"].get(person["id"], []) if sweep and sweep["groups"] is not None else None
  done = _import(user_id, now, counts, wanted, groups, sweep["events_by_group"] if sweep else None) if wanted else set()
  kept = before if same else {}
  _remember(
    person["id"], user_id, people_key,
    services_key if "schedule" in done else (kept.get("services_key") if "schedule" not in wanted else None),
    groups_key if "events" in done else (kept.get("groups_key") if "events" not in wanted else None),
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
    result["full"] = result["full"] or bool(earlier.get("full"))
  started_at = state["pass_started_at"] if carrying_on else (fixed_now or datetime.now(timezone.utc))
  last_full = state["last_full_at"]
  if dry_run or not last_full or (fixed_now or datetime.now(timezone.utc)) - last_full >= FULL_EVERY:
    result["full"] = True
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
  now = fixed_now or datetime.now(timezone.utc)
  if len(people) < MOST_PEOPLE:
    _gone(set(people_by_id), church, now, dry_run, result)
  seen = {}
  sweep = None
  if not dry_run:
    seen = {} if result["full"] else _known()
    try:
      sweep = activity(now)
    except planning_center.PlanningCenterProblem as problem:
      # Each person's schedule and groups are then asked for, as before.
      log.warning("Planning Center sync: the schedules and groups could not be read at once (%s).", problem)
  after = state["last_person_id"] if carrying_on else 0
  done = sum(1 for each in people if each["id"].isdigit() and int(each["id"]) <= after)
  waiting = [each for each in people if each["id"].isdigit() and int(each["id"]) > after]
  last_done, used, in_batch = after, [], 0
  if not dry_run:
    _save(after, started_at, False, result, len(people), done)
  for person in waiting:
    if not person["active"] or person["child"]:
      counts["inactive" if not person["active"] else "child"] += 1
    else:
      counts["looked_at"] += 1
      try:
        outcome, user_id = _account_for(person, people_by_id, by_email, by_phone, church, now, dry_run, used, counts)
        counts[outcome] += 1
        if outcome in ("closed", "several", "same-name", "no-address"):
          result["problems"].append({"person_id": person["id"], "reason": outcome, "name": person["name"]})
        elif user_id and not dry_run:
          if planning_center_photos.add_if_none(user_id, person.get("avatar")):
            counts["pictures_added"] += 1
          planning_center_details.keep_created_at(user_id, person.get("created_at"))
          _bring_up_to_date(person, user_id, outcome, seen.get(person["id"]), sweep, now, counts, people_by_id)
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
    _confirm_emails(counts)
  if result["finished"] and not dry_run:
    _import_groups(result)
    _import_teams(result)
    _update_expected(result)
    _import_workflow_cards(result)
    _import_songs(result)
  if not dry_run:
    _retry_signups(result)
    _save(last_done, started_at, result["finished"], result, len(people), done)
    log.info("Planning Center sync: %s", json.dumps({key: value for key, value in counts.items() if value}))


def _retry_signups(result: dict) -> None:
  """Team sign-ups that found no plan on their date yet, and removals Planning Center refused, tried again
  (planning_center_signups.py; the owner's request, 2026-12-18: "queue a retry on the next scheduled sync")."""
  try:
    done = planning_center_signups.retry()
  except Exception as problem:  # A sign-up left waiting is tried at the next sync; the sync itself has worked.
    result["problems"].append({"person_id": "", "reason": f"team sign-ups not tried again: {type(problem).__name__}", "name": ""})
    return
  counts = result["counts"]
  counts["signups_sent"] += done["sent"]
  counts["signups_waiting"] += done["waiting"]
  counts["signups_removed"] += done["removed"]


def _import_groups(result: dict) -> None:
  """Once everyone's account is made and connected: the church's groups and their members
  (planning_center_groups.py; the owner's request, 2026-12-18): members added, never taken off. New groups get the
  leader "Planning Center". Adding the site's members in Planning Center is only done by a group's Sync Group button."""
  try:
    imported = planning_center_groups.import_groups()
  except planning_center_groups.ImportProblem as problem:
    result["problems"].append({"person_id": "", "reason": f"groups not imported: {problem}", "name": ""})
    return
  counts = result["counts"]
  counts["groups_created"] += imported["counts"]["groups_created"]
  counts["group_members_added"] += imported["counts"]["members_added"]
  for problem in imported["problems"]:
    result["problems"].append({"person_id": "", "reason": f"group: {problem['reason']}", "name": problem["group"]})


def _import_teams(result: dict) -> None:
  """Once everyone's account is made and connected: the church's Services teams, their positions and members
  (planning_center_teams.py; the owner's request, 2026-12-18): added, never taken off. Giving the site's members
  positions in Planning Center is only done by a team's Sync Team button."""
  try:
    imported = planning_center_teams.import_teams()
  except planning_center_teams.ImportProblem as problem:
    result["problems"].append({"person_id": "", "reason": f"teams not imported: {problem}", "name": ""})
    return
  counts = result["counts"]
  counts["teams_created"] += imported["counts"]["teams_created"]
  counts["team_members_added"] += imported["counts"]["members_added"]
  for problem in imported["problems"]:
    result["problems"].append({"person_id": "", "reason": f"team: {problem['reason']}", "name": problem["group"]})


def _update_expected(result: dict) -> None:
  """Once the teams are imported: each task that stands for a Planning Center team position expects as many people as
  the coming plans need there at most (planning_center_signups.update_expected; the owner's request, 2026-12-19).
  Only reads from Planning Center."""
  try:
    done = planning_center_signups.update_expected()
  except Exception as problem:  # Tried again at the next sync; the sync itself has worked.
    result["problems"].append({"person_id": "", "reason": f"expected occurrences not updated: {type(problem).__name__}", "name": ""})
    return
  result["counts"]["expected_updated"] += done["updated"]


def _import_workflow_cards(result: dict) -> None:
  """Once everyone's account is made and connected: the open workflow cards assigned to them
  (planning_center_workflows.py; the owner's request, 2026-12-18)."""
  try:
    imported = planning_center_workflows.import_cards()
  except planning_center_workflows.ImportProblem as problem:
    result["problems"].append({"person_id": "", "reason": f"workflow cards not imported: {problem}", "name": ""})
    return
  counts = result["counts"]
  for name in ("added", "updated", "removed"):
    counts[f"workflow_cards_{name}"] += imported[name]


def _import_songs(result: dict) -> None:
  """Once the rest is done: the songs and arrangements of Services' song library the site has not got yet
  (planning_center_songs.py; the owner's request, 2026-12-19). Only adds; only reads from Planning Center."""
  try:
    imported = planning_center_songs.sync_songs()
  except planning_center_songs.SongsProblem as problem:
    result["problems"].append({"person_id": "", "reason": f"songs not imported: {problem}", "name": ""})
    return
  except Exception as problem:  # The songs are tried again at the next sync; the sync itself has worked.
    result["problems"].append({"person_id": "", "reason": f"songs not imported: {type(problem).__name__}", "name": ""})
    return
  result["counts"]["songs_added"] += imported["counts"]["songs_added"]
  result["counts"]["arrangements_added"] += imported["counts"]["arrangements_added"]


REASONS = {
  "closed": "their account is closed", "several": "more than one account seems to be theirs",
  "same-name": "matches another account exactly: the same name with the same email address or cell phone, or with neither (likely in Planning Center twice)",
  "no-address": "no email address, cell phone or name in Planning Center",
  "deleted": "no longer in Planning Center: the account was disconnected and its coming items taken off",
  "gone-held": "connected to people no longer in Planning Center, too many at once to be sure: left as they are",
}


def summary(result: dict, show_names: bool = False) -> str:
  """The result as lines for the terminal or the log (names only with show_names)."""
  if result["idle"]:
    return result["idle"]
  counts = result["counts"]
  verb = "would be " if result["dry_run"] else ""
  lines = [
    f"Looked at {counts['looked_at']} people: {counts['had']} already connected, {counts['connected']} existing accounts "
    f"{verb}connected, {counts['created']} accounts {verb}made ({counts['shared']} "
    f"sharing an email or cell phone and {counts['username_only']} with neither, so logging in with a username); left out {counts['closed']} closed, {counts['several']} "
    f"with several accounts, {counts['same-name']} that match another account exactly, {counts['no-address']} "
    f"with no email, cell phone or name; skipped {counts['inactive']} "
    f"inactive and {counts['child']} children.",
  ]
  if not result["dry_run"]:
    lines.append(
      f"{'A full sync: everyone was brought up to date.' if result.get('full') else str(counts['unchanged']) + ' unchanged since the last sync (skipped).'} "
      f"{counts['deleted']} accounts connected to people no longer in Planning Center were disconnected."
    )
  if not result["dry_run"]:
    lines.append(
      f"Schedules: {counts['schedule_added']} added, {counts['schedule_removed']} removed. Group events: "
      f"{counts['events_added']} added, {counts['events_removed']} removed. Imports that failed: {counts['import_failed']}. "
      f"Email addresses marked confirmed: {counts['emails_confirmed']}. "
      f"Pictures added from Planning Center: {counts['pictures_added']}. Workflow cards: "
      f"{counts['workflow_cards_added']} added, {counts['workflow_cards_updated']} brought up to date, "
      f"{counts['workflow_cards_removed']} removed. Team sign-ups: {counts['signups_sent']} put on a plan, "
      f"{counts['signups_waiting']} still waiting for a plan, {counts['signups_removed']} taken off. Tasks whose "
      f"expected occurrences were set from Planning Center's people needed: {counts['expected_updated']}. Songs: "
      f"{counts['songs_added']} new songs and {counts['arrangements_added']} new arrangements."
    )
  if result["stopped"]:
    lines.append(f"Stopped part way (Sync again carries on from there): {result['stopped']}")
  for problem in result["problems"]:
    who = f"{problem['name']} " if show_names else ""
    lines.append(f"  {who}(Planning Center {problem['person_id']}): {REASONS.get(problem['reason'], problem['reason'])}")
  return "\n".join(lines)
