"""Groups, their members and their messages (groups.py). Used by the Drupal "Groups" page.

Every command prints one JSON object. On success it has "ok": true. On failure it has "ok": false and an
"error" written for the leader, and the exit status is not 0. Details (names, addresses, words) go on the
tool's standard input as JSON, never as arguments, so they never show in the server's process list.

    manage_groups.py list [--owner=UID] [--kind=group|team]   every group (and team), or one leader's; only groups or teams
    manage_groups.py get --group=ID                    a group with its members and latest messages
    manage_groups.py sent-copy --group=ID --message=ID the copy kept of one sent email (to, bcc, subject, html, text)
    manage_groups.py save [--group=ID] --owner=UID [--set-owner]   input {name, description, owner_name, owner_email, birthday_reminders, hide_from_tasks, leader_timezone, ...}
                                                       (--set-owner: the group moves to that leader)
    manage_groups.py delete --group=ID
    manage_groups.py add-member --group=ID             input {email, name, phone}
    manage_groups.py restart-schedules --group=ID --member=ID   the member's stopped scheduled emails start again
    manage_groups.py candidates --group=ID             the site's accounts not in the group yet
    manage_groups.py add-position --group=ID           input {name}: a position of the site's own on a team
    manage_groups.py update-position --group=ID --position=ID   input {name}: renames one of the site's own
    manage_groups.py delete-position --group=ID --position=ID   deletes one of the site's own
    manage_groups.py member-positions --group=ID --member=ID    input {position_ids}: the member's positions on the team
    manage_groups.py all-positions --group=ID          gives every member of the team every one of its positions
    manage_groups.py add-accounts --group=ID           input {user_ids: [...], position_ids: [...]}: those accounts
                                                       (on a team, each given those positions)
    manage_groups.py memberships                       the Planning Center memberships the site's accounts have
    manage_groups.py import --group=ID                 input {memberships: [...]}: every open account with one of
                                                       those memberships, skipping those already in the group (never removes)
    manage_groups.py sync-planning-center --group=N   input {started_by}: starts Sync Group (Sync Team for a team) for
                                                       that one only in the background (planning_center_groups.py,
                                                       planning_center_teams.py: both ways, adds only)
    manage_groups.py planning-center-sync-status --group=N   how that group's Sync Group is going or how it went
    manage_groups.py run-planning-center-sync --group=N   (started by sync-planning-center) the run itself
    manage_groups.py update-member --group=ID --member=ID   input {email, name, phone}
    manage_groups.py remove-member --group=ID --member=ID
    manage_groups.py email-member --group=ID --member=ID    input {subject, html or text, signature_id, sent_by}: an email to that member only;
                                                       with {on_date, send_time, timezone} it is kept to send then
    manage_groups.py preview-verse                     a random verse card (its name, picture and verse)
    manage_groups.py preview-picture                   input {text}: the words on a random picture
    manage_groups.py send --group=ID --kind=message|verse|picture   input {subject, text, card, verse, sent_by}
    manage_groups.py add-schedule --group=ID           input {kind, subject, text, repeat, on_date, day_of_month,
                                                       weekday, week_of_month, send_time, timezone, created_by}
    manage_groups.py get-schedule --group=ID --schedule=ID
    manage_groups.py update-schedule --group=ID --schedule=ID   input as add-schedule
    manage_groups.py remove-schedule --group=ID --schedule=ID
    manage_groups.py skip-schedule --group=ID --schedule=ID --count=N   skip its next N sends (0: none), then go on
    manage_groups.py test-schedule --group=ID --schedule=ID     send it now to the group's leader only
"""

import argparse
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import email_copies  # noqa: E402
import group_schedules  # noqa: E402
import groups  # noqa: E402
import planning_center_groups  # noqa: E402
import planning_center_teams  # noqa: E402
from groups import GroupProblem  # noqa: E402


def parse_arguments(arguments=None):
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  listing = commands.add_parser("list")
  listing.add_argument("--owner", type=int)
  listing.add_argument("--kind", choices=groups.GROUP_KINDS)
  commands.add_parser("memberships")
  # The Planning Center groups a site group can be linked to (the group form's drop-down; migration 133).
  commands.add_parser("planning-center-links").add_argument("--kind", choices=groups.GROUP_KINDS, default="group")
  commands.add_parser("sync-planning-center").add_argument("--group", type=int, required=True)
  commands.add_parser("planning-center-sync-status").add_argument("--group", type=int, required=True)
  commands.add_parser("run-planning-center-sync").add_argument("--group", type=int, required=True)
  # The groups a site account is in (the Add to groups page; 2026-12-03).
  commands.add_parser("user-groups").add_argument("--user", type=int, required=True)
  for name in ("get", "delete", "add-member", "add-schedule", "candidates", "add-accounts", "import", "add-position", "all-positions"):
    commands.add_parser(name).add_argument("--group", type=int, required=True)
  save = commands.add_parser("save")
  save.add_argument("--group", type=int)
  save.add_argument("--owner", type=int, required=True)
  save.add_argument("--set-owner", action="store_true")
  notice = commands.add_parser("send-notice")
  notice.add_argument("--group", type=int, required=True)
  for name in ("update-position", "delete-position"):
    position = commands.add_parser(name)
    position.add_argument("--group", type=int, required=True)
    position.add_argument("--position", type=int, required=True)
  for name in ("update-member", "remove-member", "email-member", "restart-schedules", "notes", "add-note", "delete-note", "member-positions"):
    member = commands.add_parser(name)
    member.add_argument("--group", type=int, required=True)
    member.add_argument("--member", type=int, required=True)
    member.add_argument("--note", type=int)
  for name in ("get-schedule", "update-schedule", "remove-schedule", "test-schedule", "skip-schedule"):
    schedule = commands.add_parser(name)
    schedule.add_argument("--group", type=int, required=True)
    schedule.add_argument("--schedule", type=int, required=True)
    if name == "skip-schedule":
      schedule.add_argument("--count", required=True)
  sent_copy = commands.add_parser("sent-copy")
  sent_copy.add_argument("--group", type=int, required=True)
  sent_copy.add_argument("--message", type=int, required=True)
  # The administrator's own saved verse cards (saved_cards.admin_cards), to attach one to a message.
  my_cards = commands.add_parser("my-cards")
  my_cards.add_argument("--drupal-uid", type=int, required=True)
  my_cards.add_argument("--email", default="")
  commands.add_parser("all-notes").add_argument("--group", type=int, required=True)
  commands.add_parser("preview-verse")
  commands.add_parser("preview-picture")
  send = commands.add_parser("send")
  send.add_argument("--group", type=int, required=True)
  send.add_argument("--kind", required=True, choices=groups.KINDS)
  return parser.parse_args(arguments)


def read_input() -> dict:
  text = sys.stdin.read()
  if not text.strip():
    return {}
  try:
    details = json.loads(text)
  except ValueError as error:
    raise GroupProblem("The details could not be read.") from error
  if not isinstance(details, dict):
    raise GroupProblem("The details could not be read.")
  # A saved card's account is found from the sender ("admin"), never given by the caller (groups.card_owner).
  details.pop("card_user_id", None)
  return details


def _kind(group_id: int) -> str:
  """'group' or 'team' (raises GroupProblem when there is no such group)."""
  return groups.get_group(group_id)["kind"]


def run(arguments) -> dict:
  command = arguments.command
  if command == "list":
    return {"ok": True, "groups": groups.list_groups(arguments.owner, arguments.kind)}
  if command == "user-groups":
    return {"ok": True, "group_ids": groups.user_group_ids(arguments.user)}
  if command == "get":
    group = groups.get_group(arguments.group)
    group["sent"] = groups.list_sent(arguments.group)
    group["schedules"] = group_schedules.list_schedules(arguments.group)
    return {"ok": True, "group": group}
  if command == "sent-copy":
    return {"ok": True, "copy": groups.get_copy(arguments.group, arguments.message)}
  if command == "planning-center-links":
    return {"ok": True, **groups.planning_center_link_choices(arguments.kind)}
  if command == "save":
    details = read_input()
    group = groups.save_group(
      arguments.group, details, arguments.owner, str(details.get("owner_name", "")), str(details.get("owner_email", "")),
      set_owner=arguments.set_owner,
    )
    return {"ok": True, "group": group}
  if command == "delete":
    return {"ok": True, "group": groups.delete_group(arguments.group)}
  if command == "add-member":
    return {"ok": True, "member": groups.add_member(arguments.group, read_input())}
  if command == "update-member":
    return {"ok": True, "member": groups.update_member(arguments.group, arguments.member, read_input())}
  if command == "remove-member":
    return {"ok": True, "member": groups.remove_member(arguments.group, arguments.member)}
  if command == "email-member":
    details = read_input()
    html = details.get("html")
    if details.get("on_date"):
      # "Send at" a later time: kept as a one-time scheduled email to that member (group_schedules.py).
      schedule = group_schedules.schedule_member_email(arguments.group, arguments.member, details, str(details.get("sent_by", "")))
      member = next(each for each in groups.get_group(arguments.group)["members"] if each["id"] == arguments.member)
      return {"ok": True, "member": {"id": member["id"], "name": member["name"]}, "schedule": schedule}
    signature_id = groups.leader_signature(groups.get_group(arguments.group), details.get("signature_id"))
    member = groups.email_member(
      arguments.group, arguments.member, str(details.get("text", "")), str(details.get("sent_by", "")),
      html=str(html) if html is not None else None, subject=str(details.get("subject") or ""),
      signature=groups.signature_words(signature_id), card=groups._saved_card(details),
      copy_to=[address for address in [email_copies.wanted(details)] if address],
    )
    return {"ok": True, "member": member}
  if command == "all-notes":
    return {"ok": True, "people": groups.all_member_notes(arguments.group)}
  if command == "send-notice":
    details = read_input()
    message = {"html": details["html"]} if details.get("html") is not None else {"text": str(details.get("text", ""))}
    return {"ok": True, **groups.send_notice(arguments.group, message, str(details.get("level", "notification")), str(details.get("sent_by", "")), details)}
  # Notes on one member of this group (per person per group), newest first.
  if command == "notes":
    return {"ok": True, "notes": groups.list_member_notes(arguments.group, arguments.member)}
  if command == "add-note":
    details = read_input()
    return {"ok": True, "note": groups.add_member_note(arguments.group, arguments.member, str(details.get("text", "")), str(details.get("written_by", "")))}
  if command == "delete-note":
    if not arguments.note:
      raise GroupProblem("Which note?")
    return {"ok": True, "note": groups.delete_member_note(arguments.group, arguments.member, arguments.note)}
  if command == "restart-schedules":
    return {"ok": True, "member": groups.restart_schedules(arguments.group, arguments.member)}
  if command == "candidates":
    return {"ok": True, "accounts": groups.list_candidates(arguments.group)}
  if command == "add-accounts":
    details = read_input()
    return {"ok": True, "members": groups.add_accounts(arguments.group, details.get("user_ids") or [], details.get("position_ids"))}
  if command == "add-position":
    return {"ok": True, "position": groups.save_position(arguments.group, None, str(read_input().get("name", "")))}
  if command == "update-position":
    return {"ok": True, "position": groups.save_position(arguments.group, arguments.position, str(read_input().get("name", "")))}
  if command == "delete-position":
    return {"ok": True, "position": groups.delete_position(arguments.group, arguments.position)}
  if command == "all-positions":
    return {"ok": True, **groups.give_every_position(arguments.group)}
  if command == "member-positions":
    return {"ok": True, "member": groups.set_member_positions(arguments.group, arguments.member, read_input().get("position_ids") or [])}
  if command in ("sync-planning-center", "planning-center-sync-status", "run-planning-center-sync"):
    # A team's Sync Team works on its Planning Center team (planning_center_teams.py), a group's on its group.
    sync = planning_center_teams if _kind(arguments.group) == "team" else planning_center_groups
    if command == "planning-center-sync-status":
      return {"ok": True, "status": sync.status(arguments.group)}
    details = read_input()
    if command == "run-planning-center-sync":
      sync.run_in_background(arguments.group, str(details.get("started_by", "")))
      return {"ok": True}
    try:
      started = sync.start_in_background(arguments.group, str(details.get("started_by", "")))
    except sync.ImportProblem as problem:
      raise GroupProblem(str(problem)) from problem
    return {"ok": True, "status": started}
  if command == "memberships":
    return {"ok": True, "memberships": groups.membership_choices()}
  if command == "import":
    return {"ok": True, **groups.import_members(arguments.group, read_input())}
  if command == "add-schedule":
    details = read_input()
    return {"ok": True, "schedule": group_schedules.add_schedule(arguments.group, details, str(details.get("created_by", "")))}
  if command == "get-schedule":
    return {"ok": True, "schedule": group_schedules.get_schedule(arguments.group, arguments.schedule)}
  if command == "update-schedule":
    return {"ok": True, "schedule": group_schedules.update_schedule(arguments.group, arguments.schedule, read_input())}
  if command == "remove-schedule":
    return {"ok": True, "schedule": group_schedules.remove_schedule(arguments.group, arguments.schedule)}
  if command == "skip-schedule":
    return {"ok": True, "schedule": group_schedules.skip_sends(arguments.group, arguments.schedule, arguments.count)}
  if command == "test-schedule":
    return {"ok": True, **group_schedules.send_test(arguments.group, arguments.schedule)}
  if command == "my-cards":
    import saved_cards

    return {"ok": True, **saved_cards.admin_cards(arguments.drupal_uid, arguments.email)}
  if command == "preview-verse":
    return {"ok": True, "preview": groups.preview_verse()}
  if command == "preview-picture":
    return {"ok": True, "preview": groups.preview_picture(str(read_input().get("text", "")))}
  details = read_input()
  # "Send me a copy", unless the sender leads the group: the leader has a copy already.
  is_leader = str((details.get("copy_to") or {}).get("uid") or "") == str(groups.get_group(arguments.group)["owner_uid"])
  copy_address = "" if is_leader else email_copies.wanted(details)
  counts = groups.send(
    arguments.group, arguments.kind, details, str(details.get("sent_by", "")), copy_to=[copy_address] if copy_address else None,
  )
  return {"ok": True, "counts": counts}


def main():
  arguments = parse_arguments()
  try:
    result = run(arguments)
  except GroupProblem as problem:
    print(json.dumps({"ok": False, "error": str(problem)}))
    sys.exit(1)
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    print(json.dumps({"ok": False, "error": f"Unexpected error: {type(error).__name__}"}))
    sys.exit(2)
  print(json.dumps(result))


if __name__ == "__main__":
  main()
