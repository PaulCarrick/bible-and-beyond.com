"""Audio books of the Other books and commentaries (audio_books.py, the tool's set-audio, remove-audio and
import --audio, GET /audio-book/<kind>/<id>). Real database, their own items (ids starting test-audio-); the
audio books folder is a temporary one (conftest.py)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import audio_books
import library_admin
from commentaries import list_commentaries
from devotionals import list_books
from library_upload import import_file
from main import app
from search import connect

client = TestClient(app)
TOOL = Path(__file__).resolve().parent.parent / "scripts" / "manage_library.py"
BOOK = {"id": "test-audio-book", "name": "Test Audio Book", "author": "A. Writer", "kind": "chapters", "source_name": "A test source"}
COMMENTARY = {"id": "test-audio-notes", "name": "Test Audio Notes", "short_name": "Audio Notes", "source_name": "A test source"}
COMMENTARY_FILE = "book\tchapter\tverse\tend_verse\ttext\nJohn\t3\t16\t\tGod so loved the world.\n"


@pytest.fixture(autouse=True)
def clean():
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM commentaries WHERE id LIKE 'test-audio-%'")
      connection.execute("DELETE FROM devotionals WHERE id LIKE 'test-audio-%'")
  clear()
  yield
  clear()


def mp3(tmp_path, name="reading.mp3", size=4096):
  path = tmp_path / name
  path.write_bytes(b"ID3" + bytes(size))
  return path


def wav(tmp_path, name="reading.wav"):
  path = tmp_path / name
  path.write_bytes(b"RIFF" + bytes(4) + b"WAVE" + bytes(2048))
  return path


def make_book(tmp_path):
  text = tmp_path / "book.txt"
  text.write_text("Chapter one\nIn the beginning was a story.\n", encoding="utf-8")
  import_file("book", text, BOOK)
  library_admin.set_published("book", BOOK["id"], True)


def test_an_other_book_gets_an_audio_book_played_beside_read(tmp_path):
  make_book(tmp_path)
  assert next(book for book in list_books() if book["id"] == BOOK["id"])["audio"] is None
  kept = audio_books.set_audio("book", BOOK["id"], mp3(tmp_path), "reading.mp3")
  assert kept["name"] == "book-test-audio-book.mp3" and (audio_books.folder() / kept["name"]).is_file()
  address = next(book for book in list_books() if book["id"] == BOOK["id"])["audio"]
  assert address == kept["address"] and address.startswith("/audio-book/book/test-audio-book?v=")
  answer = client.get(address)
  assert answer.status_code == 200 and answer.headers["content-type"] == "audio/mpeg" and answer.content.startswith(b"ID3")
  # Replaced by a WAV: the MP3 goes, the version changes.
  again = audio_books.set_audio("book", BOOK["id"], wav(tmp_path), "reading.wav")
  assert again["address"] != address and not (audio_books.folder() / "book-test-audio-book.mp3").exists()
  # Hidden: not served.
  library_admin.set_published("book", BOOK["id"], False)
  assert client.get(again["address"]).status_code == 404
  library_admin.set_published("book", BOOK["id"], True)
  # Wrong files are refused, and nothing changes.
  fake = tmp_path / "fake.mp3"
  fake.write_bytes(b"not a sound at all")
  for path, name in ((fake, "fake.mp3"), (mp3(tmp_path, "talk.mp4"), "talk.mp4")):
    with pytest.raises(audio_books.AudioBookProblem):
      audio_books.set_audio("book", BOOK["id"], path, name)
  assert audio_books.details("book", BOOK["id"])["name"] == "book-test-audio-book.wav"
  with pytest.raises(audio_books.AudioBookProblem):
    audio_books.set_audio("devotional", BOOK["id"], mp3(tmp_path), "reading.mp3")
  # Removed, then deleted with its book.
  audio_books.remove_audio("book", BOOK["id"])
  assert next(book for book in list_books() if book["id"] == BOOK["id"])["audio"] is None
  audio_books.set_audio("book", BOOK["id"], mp3(tmp_path), "reading.mp3")
  library_admin.delete("book", BOOK["id"])
  assert not list(audio_books.folder().glob("book-test-audio-book.*"))


def test_a_commentary_can_be_uploaded_with_its_audio_book_by_the_tool(tmp_path):
  text = tmp_path / "notes.txt"
  text.write_text(COMMENTARY_FILE, encoding="utf-8")
  arguments = [sys.executable, str(TOOL), "import", str(text), "--kind=commentary", f"--id={COMMENTARY['id']}", f"--name={COMMENTARY['name']}",
               f"--short-name={COMMENTARY['short_name']}", f"--source-name={COMMENTARY['source_name']}"]
  # A wrong audio file stops the upload before the text is imported.
  bad = tmp_path / "bad.mp3"
  bad.write_bytes(b"nothing")
  refused = subprocess.run(arguments + [f"--audio={bad}", "--audio-name=bad.mp3"], capture_output=True, text=True)
  assert refused.returncode == 1 and "MP3" in json.loads(refused.stdout)["error"]
  with connect() as connection:
    assert connection.execute("SELECT count(*) FROM commentaries WHERE id = %s", (COMMENTARY["id"],)).fetchone()[0] == 0
  answer = subprocess.run(arguments + [f"--audio={mp3(tmp_path)}", "--audio-name=Notes read aloud.mp3"], capture_output=True, text=True, check=True)
  assert json.loads(answer.stdout)["audio"]["name"] == "commentary-test-audio-notes.mp3"
  library_admin.set_published("commentary", COMMENTARY["id"], True)
  assert next(item for item in list_commentaries() if item["id"] == COMMENTARY["id"])["audio"].startswith("/audio-book/commentary/test-audio-notes?v=")
  got = subprocess.run([sys.executable, str(TOOL), "get", "--kind=commentary", f"--id={COMMENTARY['id']}"], capture_output=True, text=True, check=True)
  assert json.loads(got.stdout)["item"]["audio"]["media_type"] == "audio/mpeg"
  subprocess.run([sys.executable, str(TOOL), "remove-audio", "--kind=commentary", f"--id={COMMENTARY['id']}"], capture_output=True, text=True, check=True)
  assert audio_books.details("commentary", COMMENTARY["id"]) is None
