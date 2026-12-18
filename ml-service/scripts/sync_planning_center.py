"""Planning Center sync (planning_center_sync.py): makes, connects and fills in a site account for each person in
Planning Center People. The Sync button on the admin page Sync with Planning Center (under Planning Center in the menu) runs "start"; the
schedule set on that page (planning_center_sync_schedule.py) starts it at its times. Prints one JSON object for each
command but run and preview, like the other tools Drupal runs.

    sync_planning_center.py start [--full]
                                       (starts the sync in the background and answers at once: {"ok", "started"};
                                       --full: everyone in full, not only what changed in Planning Center)
    sync_planning_center.py status     ({"ok", "running", "started_at", "finished_at", "result", "schedule"})
    sync_planning_center.py set-schedule --by=NAME
                                       (the schedule as JSON on the standard input: repeat (daily, weekly,
                                       monthly_day, monthly_weekday), interval_count, weekdays, weeks_of_month,
                                       day_of_month, first_date, run_time, timezone; answers {"ok", "schedule"})
    sync_planning_center.py remove-schedule  ({"ok", "removed"})
    sync_planning_center.py run [--full]  (the sync itself, in the foreground; prints counts only)
    sync_planning_center.py preview [--show-names]
                                       (everyone, changing nothing: what a sync would do)
    sync_planning_center.py signups [--retry]
                                       (team sign-ups: the new ones put on their plans and removed ones taken off,
                                       planning_center_signups.py; --retry also the waiting ones, as each sync does;
                                       started by the site right after a sign-up)

The background sync writes its counts (no names) to data/planning-center-sync.log."""

import argparse
import json
import logging
import sys
import traceback
from pathlib import Path

ML_DIRECTORY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ML_DIRECTORY))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ML_DIRECTORY / ".env")

import planning_center  # noqa: E402
import planning_center_signups  # noqa: E402
import planning_center_sync  # noqa: E402
import planning_center_sync_schedule  # noqa: E402
import planning_center_workflows  # noqa: E402


def start(full: bool = False) -> dict:
  if not planning_center.is_configured():
    return {"ok": False, "error": "Planning Center is not set up (Site settings, Planning Center)."}
  if planning_center_sync.is_running():
    return {"ok": False, "error": "A sync is running already."}
  planning_center_sync.start_in_background(full)
  return {"ok": True, "started": True}


def set_schedule(set_by: str) -> dict:
  try:
    details = json.loads(sys.stdin.read() or "{}")
  except json.JSONDecodeError:
    return {"ok": False, "error": "The schedule could not be read."}
  try:
    return {"ok": True, "schedule": planning_center_sync_schedule.save(details if isinstance(details, dict) else {}, set_by)}
  except planning_center_sync_schedule.ScheduleProblem as problem:
    return {"ok": False, "error": str(problem)}


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  start_parser = commands.add_parser("start")
  start_parser.add_argument("--full", action="store_true", help="everyone in full, not only what changed")
  commands.add_parser("status")
  schedule = commands.add_parser("set-schedule")
  schedule.add_argument("--by", default="")
  commands.add_parser("remove-schedule")
  run_parser = commands.add_parser("run")
  run_parser.add_argument("--full", action="store_true", help="everyone in full, not only what changed")
  signups = commands.add_parser("signups", help="send the new team sign-ups to Planning Center")
  signups.add_argument("--retry", action="store_true", help="also the waiting ones and refused removals")
  commands.add_parser("import-workflows", help="only the open workflow cards assigned to connected accounts")
  preview = commands.add_parser("preview")
  preview.add_argument("--show-names", action="store_true", help="name the people left out (for the terminal only)")
  arguments = parser.parse_args()
  if arguments.command in ("run", "preview"):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Not a line for every request (thousands a sync).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    result = planning_center_sync.run(dry_run=arguments.command == "preview", full=getattr(arguments, "full", False))
    print(planning_center_sync.summary(result, show_names=getattr(arguments, "show_names", False)), flush=True)
    return 1 if result["stopped"] else 0
  try:
    if arguments.command == "start":
      answer = start(arguments.full)
    elif arguments.command == "set-schedule":
      answer = set_schedule(arguments.by)
    elif arguments.command == "signups":
      logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
      logging.getLogger("httpx").setLevel(logging.WARNING)
      answer = {"ok": True, **planning_center_signups.process(retrying=arguments.retry)}
    elif arguments.command == "import-workflows":
      try:
        answer = {"ok": True, **planning_center_workflows.import_cards()}
      except planning_center_workflows.ImportProblem as problem:
        answer = {"ok": False, "error": str(problem)}
    elif arguments.command == "remove-schedule":
      answer = {"ok": True, "removed": planning_center_sync_schedule.remove()}
    else:
      answer = {"ok": True, **planning_center_sync.status(), "schedule": planning_center_sync_schedule.get()}
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    answer = {"ok": False, "error": f"Unexpected error: {type(error).__name__}"}
  print(json.dumps(answer))
  return 0 if answer["ok"] else 1


if __name__ == "__main__":
  sys.exit(main())
