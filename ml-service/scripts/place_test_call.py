"""Places one test call, to check the Telnyx voice setup (voice.py).

  ml-service/.venv/bin/python ml-service/scripts/place_test_call.py +12065550123 [--words "..."]

It prints the call's row id, then how the call went after it ends (it waits up to two minutes).
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import voice  # noqa: E402


def main() -> int:
  parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  parser.add_argument("number")
  parser.add_argument("--words", default="This is a test call. If you hear this, voice calls are working.")
  arguments = parser.parse_args()
  try:
    call_id = voice.place_call(arguments.number, arguments.words, purpose="test")
  except voice.CallNotPlaced as problem:
    print(f"Not placed: {problem}")
    return 1
  print(f"Placed call {call_id}; waiting for it to end...")
  for _ in range(60):
    time.sleep(2)
    result = voice.call_result(call_id)
    if result and result["ended_at"]:
      print(result)
      return 0
  print(voice.call_result(call_id))
  print("It has not ended yet (or its webhooks are not reaching the site).")
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
