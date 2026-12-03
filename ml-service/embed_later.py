"""Makes the AI search's embeddings of one item in the background, right after it is uploaded or changed (added
2026-12-03 at the owner's request, after songs uploaded since the last hand run of scripts/embed_passages.py were not
found by the AI search, How are you? included).

The Drupal tools (manage_music.py, manage_library.py, a library Refresh) call start(kind, id) once an item is saved;
it starts scripts/embed_passages.py for that one item in a process of its own, so the admin page does not wait.
Pieces whose text has not changed are skipped (passage_embeddings.update_embeddings), so a change of details costs
little; a new text costs a few cents at most. Nothing is started without a Gemini key, or with
EMBED_AUTOMATICALLY=off (the tests set it). What each run did is in data/embeddings/<kind>-<id>.log."""

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import service_settings

logger = logging.getLogger("embed_later")

FOLDER = Path(__file__).resolve().parent
LOG_FOLDER = FOLDER / "data" / "embeddings"
# The library's kinds and their kind in passage_embeddings (Other books are embedded with the devotionals).
KINDS = {"commentary": "commentary", "devotional": "devotional", "book": "devotional", "music": "music"}


def start(kind: str, source_id: str) -> bool:
  """Starts embedding one item in the background. Returns whether it was started; never raises."""
  try:
    if os.environ.get("EMBED_AUTOMATICALLY", "on").strip().lower() == "off":
      return False
    embedding_kind = KINDS.get(kind)
    if embedding_kind is None or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", source_id or ""):
      return False
    if not service_settings.get_setting("gemini_api_key"):
      return False
    LOG_FOLDER.mkdir(parents=True, exist_ok=True)
    log = open(LOG_FOLDER / f"{embedding_kind}-{source_id}.log", "w")
    subprocess.Popen(
      [sys.executable, str(FOLDER / "scripts" / "embed_passages.py"), embedding_kind, f"--source={source_id}"],
      cwd=FOLDER, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True,
    )
    return True
  except Exception as problem:  # The upload itself has worked; a missing embedding is logged, never an error.
    logger.warning("The AI search's embeddings of %s %s were not started: %s", kind, source_id, type(problem).__name__)
    return False
