"""Planning Center sync (planning_center_sync.py): makes, connects and fills in a site account for each person in
Planning Center People, one batch a run. A systemd timer runs it every 15 minutes; it does nothing while Site
settings, Planning Center, "People synced each run" is 0.

    .venv/bin/python scripts/sync_planning_center.py                       (the next batch, as the timer does)
    .venv/bin/python scripts/sync_planning_center.py --dry-run --all --show-names
                                                   (everyone, changing nothing: what it would do, with names)
    .venv/bin/python scripts/sync_planning_center.py --batch=20            (a batch of 20 now, whatever the setting)

Without --show-names it prints only counts and Planning Center person ids (the journal is a log; names are
personal)."""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import planning_center_sync  # noqa: E402


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("--dry-run", action="store_true", help="change nothing; say what would be done")
  parser.add_argument("--all", action="store_true", help="everyone in People from the start (where the pass is, is kept)")
  parser.add_argument("--batch", type=int, help="this many people instead of the Site settings number")
  parser.add_argument("--show-names", action="store_true", help="name the people left out (for the terminal only)")
  arguments = parser.parse_args()
  logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
  result = planning_center_sync.run(batch=arguments.batch, dry_run=arguments.dry_run, everybody=arguments.all)
  print(planning_center_sync.summary(result, show_names=arguments.show_names))
  return 1 if result["stopped"] else 0


if __name__ == "__main__":
  sys.exit(main())
