"""Planning Center Songs (planning_center_songs.py), for the Drupal page "Planning Center Songs" under Contents.
Prints one JSON object for each command but run-sync; "ok": false with an "error" for the administrator on failure.

    manage_planning_center_songs.py list          ({"ok", "lists": {kind: {name, items: [{id, label, cached}]}},
                                                  "songs", "arrangements", "plan_files": [{id "pN", label, cached}],
                                                  "plan_links": [{label, url}], "sync": the Sync songs status})
    manage_planning_center_songs.py start-sync    (input {started_by}: starts Sync songs in the background)
    manage_planning_center_songs.py status        (how Sync songs is going or how it went)
    manage_planning_center_songs.py run-sync      (started by start-sync: the run itself)
    manage_planning_center_songs.py sync          (the sync in the foreground, as the main sync runs it)
    manage_planning_center_songs.py download      (input {item_ids}: song item ids, and plan files as "pN"; one
                                                  as its own file or several in a zip, from the cache or fetched;
                                                  answers {"ok", "path", "name", "content_type", "keep", "items",
                                                  "cached", "fetched", "problems"})"""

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
import planning_center_songs  # noqa: E402


def _input() -> dict:
  try:
    found = json.loads(sys.stdin.read() or "{}")
  except json.JSONDecodeError:
    return {}
  return found if isinstance(found, dict) else {}


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("command", choices=["list", "start-sync", "status", "run-sync", "sync", "download"])
  arguments = parser.parse_args()
  if arguments.command == "run-sync":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    planning_center_songs.run_in_background(str(_input().get("started_by") or ""))
    return 0
  try:
    if arguments.command == "list":
      answer = {"ok": True, **planning_center_songs.choices(), "sync": planning_center_songs.status()}
    elif arguments.command == "start-sync":
      answer = {"ok": True, "sync": planning_center_songs.start_in_background(str(_input().get("started_by") or ""))}
    elif arguments.command == "status":
      answer = {"ok": True, "sync": planning_center_songs.status()}
    elif arguments.command == "sync":
      logging.getLogger("httpx").setLevel(logging.WARNING)
      planning_center.set_pace(40, 20)
      answer = {"ok": True, **planning_center_songs.sync_songs()}
    else:
      answer = {"ok": True, **planning_center_songs.download(_input().get("item_ids") or [])}
  except planning_center_songs.SongsProblem as problem:
    answer = {"ok": False, "error": str(problem)}
  except Exception as error:  # Never leak a stack trace to the web page; keep it in the log.
    traceback.print_exc(file=sys.stderr)
    answer = {"ok": False, "error": f"Unexpected error: {type(error).__name__}"}
  print(json.dumps(answer))
  return 0 if answer["ok"] else 1


if __name__ == "__main__":
  sys.exit(main())
