"""Planning Center sync (planning_center_sync.py): makes, connects and fills in a site account for each person in
Planning Center People. Started by hand only: the Sync button on the admin page Sync with Planning Center (Site
users) runs "start". Prints one JSON object for start and status, like the other tools Drupal runs.

    sync_planning_center.py start      (starts the sync in the background and answers at once: {"ok", "started"})
    sync_planning_center.py status     ({"ok", "running", "started_at", "finished_at", "result"})
    sync_planning_center.py run        (the sync itself, in the foreground; prints counts only)
    sync_planning_center.py preview [--show-names]
                                       (everyone, changing nothing: what a sync would do)

The background sync writes its counts (no names) to data/planning-center-sync.log."""

import argparse
import json
import logging
import subprocess
import sys
import traceback
from pathlib import Path

ML_DIRECTORY = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ML_DIRECTORY))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ML_DIRECTORY / ".env")

import planning_center  # noqa: E402
import planning_center_sync  # noqa: E402

LOG_FILE = ML_DIRECTORY / "data" / "planning-center-sync.log"


def start() -> dict:
  if not planning_center.is_configured():
    return {"ok": False, "error": "Planning Center is not set up (Site settings, Planning Center)."}
  if planning_center_sync.is_running():
    return {"ok": False, "error": "A sync is running already."}
  LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
  with open(LOG_FILE, "a") as log:
    # Its own session, so it carries on after the page's request (and this tool) has ended.
    subprocess.Popen(
      [sys.executable, str(Path(__file__).resolve()), "run"], cwd=str(ML_DIRECTORY), stdin=subprocess.DEVNULL,
      stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
    )
  return {"ok": True, "started": True}


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  commands = parser.add_subparsers(dest="command", required=True)
  commands.add_parser("start")
  commands.add_parser("status")
  commands.add_parser("run")
  preview = commands.add_parser("preview")
  preview.add_argument("--show-names", action="store_true", help="name the people left out (for the terminal only)")
  arguments = parser.parse_args()
  if arguments.command in ("run", "preview"):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Not a line for every request (thousands a sync).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    result = planning_center_sync.run(dry_run=arguments.command == "preview")
    print(planning_center_sync.summary(result, show_names=getattr(arguments, "show_names", False)), flush=True)
    return 1 if result["stopped"] else 0
  try:
    answer = start() if arguments.command == "start" else {"ok": True, **planning_center_sync.status()}
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    answer = {"ok": False, "error": f"Unexpected error: {type(error).__name__}"}
  print(json.dumps(answer))
  return 0 if answer["ok"] else 1


if __name__ == "__main__":
  sys.exit(main())
