"""Connects every site account to its person in Planning Center People (2026-12-05, the owner's request: "a script
that goes through all existing site users and connects them to planning center. If one can't be connected continue
but give me a list of those that couldn't be connected").

    connect_all_to_planning_center.py            (a dry run: says what it would do, changes nothing)
    connect_all_to_planning_center.py --apply    (connects them)

Every open account not yet connected is matched with People by its email address, else by its phones (login,
contact and texting numbers), against every address and number each person has in People, not only the main one.
When an address is shared (a family), the person whose first name is the account's is chosen. An account is left
alone, and listed with the reason, when no one matches, when several people still match, or when the person is
already connected to another account. Connecting is planning_center_login.connect_account in the church's
organization, as Find in Planning Center's Connect does. Undo one by unticking Connected to Planning Center on the
account's Edit page.

The list is printed for the administrator running it and is never written to a log (names are personal)."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pii  # noqa: E402
import planning_center  # noqa: E402
import planning_center_login  # noqa: E402
from search import connect  # noqa: E402


def people_index() -> tuple[dict, dict, dict, dict]:
  """Every person in People: their first names by id, their full names by id, and the person ids for each email
  and phone fingerprint."""
  found, included = planning_center.get_all("people/v2/people", {"include": "emails,phone_numbers"}, most=20000)
  first_names, names, by_email, by_phone = {}, {}, {}, {}
  for person in found:
    names[person["id"]] = person.get("name") or " ".join(
      part for part in (person.get("first_name"), person.get("last_name")) if part
    )
    first_names[person["id"]] = {
      (person.get("first_name") or "").strip().casefold(), (person.get("given_name") or "").strip().casefold(),
      (person.get("nickname") or "").strip().casefold(),
    } - {""}
    for email_id in person["relationships"].get("emails") or []:
      address = included.get(("Email", email_id), {}).get("address") or ""
      if address.strip():
        by_email.setdefault(pii.email_lookup(address), set()).add(person["id"])
    for phone_id in person["relationships"].get("phone_numbers") or []:
      number = included.get(("PhoneNumber", phone_id), {}).get("number") or ""
      if number.strip():
        by_phone.setdefault(pii.phone_lookup(number), set()).add(person["id"])
  return first_names, names, by_email, by_phone


def choose(candidates: set, first_name: str, first_names: dict) -> tuple[str | None, str]:
  """One person, or None and why not."""
  if len(candidates) == 1:
    return next(iter(candidates)), ""
  wanted = (first_name or "").strip().casefold()
  named = {each for each in candidates if wanted and wanted in first_names.get(each, set())}
  if len(named) == 1:
    return next(iter(named)), ""
  return None, f"{len(candidates)} people in Planning Center share its email address or phone"


def main():
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--apply", action="store_true", help="connect them (without it, nothing is changed)")
  arguments = parser.parse_args()

  church = planning_center_login._church_id()
  if not church:
    sys.exit("Planning Center is not set up (Site settings) or did not answer; nothing was done.")
  first_names, names, by_email, by_phone = people_index()
  print(f"People in Planning Center: {len(first_names)}")

  with connect() as connection:
    accounts = connection.execute(
      """SELECT id, first_name, last_name, username, email, email_lookup, phone_lookup, login_phone_lookup,
        sms_number_lookup, planning_center_person_id, disabled_at IS NOT NULL
      FROM users ORDER BY id"""
    ).fetchall()
    taken = {row[9] for row in accounts if row[9]}

  already = closed = 0
  connected, not_connected = [], []
  for (user_id, first, last, username, email, email_fp, phone_fp, login_fp, sms_fp, person_id, is_closed) in accounts:
    label = " ".join(part for part in (first, last) if part) or username or pii.decrypt(email) or "(no name)"
    if person_id:
      already += 1
      continue
    if is_closed:
      closed += 1
      continue
    candidates = set(by_email.get(email_fp, set())) if email_fp else set()
    if not candidates:
      for fingerprint in (login_fp, phone_fp, sms_fp):
        if fingerprint:
          candidates |= by_phone.get(fingerprint, set())
    if not candidates:
      not_connected.append((user_id, label, "no one in Planning Center has its email address or phone"))
      continue
    chosen, why = choose(candidates, first or "", first_names)
    if not chosen:
      not_connected.append((user_id, label, why))
      continue
    if chosen in taken:
      not_connected.append((user_id, label, f"its person in Planning Center ({chosen}) is already connected to another account"))
      continue
    if arguments.apply:
      try:
        planning_center_login.connect_account(user_id, chosen, church)
      except planning_center_login.PlanningCenterLoginProblem as problem:
        not_connected.append((user_id, label, f"could not be connected ({problem})"))
        continue
    taken.add(chosen)
    connected.append((user_id, label, chosen))

  verb = "Connected" if arguments.apply else "Would connect"
  print(f"{verb}: {len(connected)}. Already connected: {already}. Closed accounts left alone: {closed}.")
  for user_id, label, chosen in connected:
    # The names are shown side by side so a wrong match stands out; "(name differs)" marks the ones to look at.
    differs = label.casefold().split()[-1:] != (names.get(chosen) or "").casefold().split()[-1:]
    print(f"  {verb.lower()} #{user_id} {label} -> {names.get(chosen) or '?'} ({chosen}){' (name differs)' if differs else ''}")
  print(f"Could not be connected: {len(not_connected)}")
  for user_id, label, why in not_connected:
    print(f"  #{user_id} {label}: {why}")
  if not arguments.apply:
    print("This was a dry run; nothing was changed. Run again with --apply to connect them.")


if __name__ == "__main__":
  main()
