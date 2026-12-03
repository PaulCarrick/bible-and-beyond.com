"""Checks the YouVersion App Key (Site settings): lists the Bibles the app can use and fetches John 3:16 from
the first one, printing what happened. Run: ml-service/.venv/bin/python ml-service/scripts/check_youversion.py
[--language=en]. Makes a few requests to YouVersion; never prints the key."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import youversion  # noqa: E402


def main() -> int:
  parser = argparse.ArgumentParser()
  parser.add_argument("--language", default="en")
  arguments = parser.parse_args()
  if not youversion.is_configured():
    print("No YouVersion App Key is set. Enter it on the Drupal Site settings screen (YouVersion).")
    return 1
  try:
    bibles = youversion.list_bibles(arguments.language)
  except youversion.YouVersionProblem as problem:
    print(f"The key did not work: {problem}")
    return 1
  print(f"The key works. {len(bibles)} Bibles in '{arguments.language}':")
  for bible in bibles[:40]:
    print(f"  {bible['id']:>6}  {bible['abbreviation'] or '':<10} {bible['title']}")
  if not bibles:
    return 0
  for bible in bibles:
    try:
      found = youversion.passage(bible["id"], "JHN.3.16")
    except youversion.YouVersionProblem as problem:
      print(f"John 3:16 in {bible['abbreviation']}: {problem}")
      continue
    print(f"\n{found['reference']} ({bible['abbreviation']}): {found['content'].strip()[:300]}")
    print(f"Copyright to show with it: {found['copyright'][:300]}")
    break
  return 0


if __name__ == "__main__":
  sys.exit(main())
