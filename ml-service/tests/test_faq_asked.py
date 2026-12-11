"""Tests for Questions others have asked (faq_asked.py): open questions kept with their answers, listed on the FAQ
page, answered again from what was kept, and changed, hidden and deleted by an administrator.

Gemini is faked. The tests use the real faq_asked_questions table and remove only their own questions, which all
start with "Asked test".
"""

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import faq
import faq_asked
from main import app
from search import connect

client = TestClient(app)
TOOL = Path(__file__).resolve().parent.parent / "scripts" / "manage_faq_asked.py"


class VerseLimits(dict):
  def get(self, key, default=None):
    return 40


@pytest.fixture(autouse=True)
def asked(monkeypatch):
  def clear():
    with connect() as connection:
      connection.execute("DELETE FROM faq_asked_questions WHERE question LIKE 'Asked test%%'")

  clear()
  faq.clear_cache()
  questions = []

  def fake_gemini(question, system_prompt=faq.SYSTEM_PROMPT):
    questions.append(question)
    return f"Answer {len(questions)}: read **John 3:16**."

  monkeypatch.setattr(faq, "ask_gemini", fake_gemini)
  monkeypatch.setattr(faq, "verse_limits", VerseLimits)
  yield questions
  clear()
  faq.clear_cache()


def kept_id(question):
  return next(entry["id"] for entry in faq_asked.list_shown() if entry["question"] == question)


def test_the_question_key_ignores_case_spacing_and_the_closing_mark():
  assert faq_asked.question_key("  Asked test:  Who  was Melchizedek?? ") == "asked test: who was melchizedek"


def test_an_asked_question_is_kept_listed_and_answered_again_without_gemini(asked):
  first = faq.ask_open_question(1, "<p>Asked test: who was <strong>Melchizedek</strong>?</p>")
  again = faq.ask_open_question(2, "<p>asked test:  Who was Melchizedek</p>")

  assert first["answer"] == again["answer"] == "Answer 1: read **John 3:16**."
  assert asked == ["Asked test: who was Melchizedek?"]
  assert (2, datetime.now().date()) not in faq._open_question_counts  # a kept answer costs nothing

  question_id = kept_id("Asked test: who was Melchizedek?")
  assert faq_asked.admin_get(question_id)["times_asked"] == 2
  listed = client.get("/faq/asked-questions").json()["questions"]
  assert {"id": question_id, "question": "Asked test: who was Melchizedek?"} in listed
  shown = client.get(f"/faq/asked-questions/{question_id}").json()
  assert shown["answer"] == "Answer 1: read **John 3:16**."
  assert shown["references"] == [{"text": "John 3:16", "book": 43, "chapter": 3, "verse": 16}]


def test_an_old_answer_or_new_instructions_ask_gemini_again(asked):
  long_ago = datetime.now(timezone.utc) - timedelta(days=faq_asked.ANSWER_KEEP_DAYS + 1)
  faq_asked.record("Asked test: why pray?", "Old answer.", "some hash", long_ago)
  with connect() as connection:
    connection.execute("UPDATE faq_asked_questions SET prompt_hash = 'other' WHERE question = 'Asked test: why pray?'")
  faq_asked.record("Asked test: why fast?", "Old answer.", "other hash")

  assert faq.ask_open_question(1, "<p>Asked test: why pray?</p>")["answer"] == "Answer 1: read **John 3:16**."
  assert faq.ask_open_question(1, "<p>Asked test: why fast?</p>")["answer"] == "Answer 2: read **John 3:16**."
  assert faq_asked.admin_get(kept_id("Asked test: why pray?"))["answer"] == "Answer 1: read **John 3:16**."


def test_an_administrator_changes_hides_and_deletes_a_question_and_their_answer_is_kept(asked):
  faq.ask_open_question(1, "<p>Asked test: is God good?</p>")
  question_id = kept_id("Asked test: is God good?")

  changed = faq_asked.admin_update(question_id, "Asked test:  Is God good?", "Yes. Read *Psalm 34:8*.", True)
  assert changed["question"] == "Asked test: Is God good?" and changed["answer_edited_at"] is not None
  # Asked again later, even with new instructions, the administrator's answer stays.
  assert faq.ask_open_question(1, "<p>Asked test: is god good</p>")["answer"] == "Yes. Read *Psalm 34:8*."
  faq_asked.record("Asked test: Is God good?", "A new answer.", "new hash")
  assert faq_asked.admin_get(question_id)["answer"] == "Yes. Read *Psalm 34:8*."

  faq_asked.admin_update(question_id, "Asked test: Is God good?", "Yes. Read *Psalm 34:8*.", False)
  assert question_id not in [entry["id"] for entry in client.get("/faq/asked-questions").json()["questions"]]
  assert client.get(f"/faq/asked-questions/{question_id}").status_code == 404

  with pytest.raises(faq_asked.AskedQuestionProblem):
    faq_asked.admin_update(question_id, " ", "Yes.", True)
  faq_asked.admin_delete(question_id)
  with pytest.raises(faq_asked.AskedQuestionProblem):
    faq_asked.admin_get(question_id)


def test_two_questions_cannot_be_given_the_same_words():
  faq_asked.record("Asked test: one?", "One.", "hash")
  faq_asked.record("Asked test: two?", "Two.", "hash")
  with pytest.raises(faq_asked.AskedQuestionProblem, match="same words"):
    faq_asked.admin_update(kept_id("Asked test: two?"), "asked test: ONE", "Two.", True)


def test_the_tool_lists_changes_and_deletes():
  faq_asked.record("Asked test: the tool?", "An answer.", "hash")
  question_id = kept_id("Asked test: the tool?")

  def tool(*arguments, given=None):
    finished = subprocess.run(
      [sys.executable, str(TOOL), *arguments], input=given, capture_output=True, text=True, check=False
    )
    return json.loads(finished.stdout)

  assert any(entry["id"] == question_id for entry in tool("list")["questions"])
  changed = tool("update", f"--id={question_id}", given=json.dumps({"question": "Asked test: the tool?", "answer": "Changed.", "is_shown": False}))
  assert changed["ok"] and changed["question"]["is_shown"] is False
  assert tool("update", f"--id={question_id}", given="{}") == {"ok": False, "error": "The change could not be read."}
  assert tool("delete", f"--id={question_id}")["ok"]
  assert tool("get", f"--id={question_id}")["ok"] is False


def test_a_question_from_an_account_that_does_not_share_is_answered_but_not_kept_or_counted(asked):
  private = faq.ask_open_question(3, "<p>Asked test: what is a covenant?</p>", share=False)
  assert private["answer"] == "Answer 1: read **John 3:16**."
  assert not [entry for entry in faq_asked.list_shown() if entry["question"].startswith("Asked test: what is a covenant")]

  faq.ask_open_question(4, "<p>Asked test: what is a covenant?</p>")
  question_id = kept_id("Asked test: what is a covenant?")
  again = faq.ask_open_question(3, "<p>Asked test: what is a covenant?</p>", share=False)
  assert again["answer"] == "Answer 2: read **John 3:16**."  # the kept answer, without asking Gemini
  assert len(asked) == 2
  assert faq_asked.admin_get(question_id)["times_asked"] == 1  # not counted for the account that does not share


def test_share_my_faq_questions_is_on_to_start_and_changed_by_the_member_or_an_administrator():
  import accounts
  import site_users
  from pii_sql import delete_users, insert_user

  with connect() as connection:
    delete_users(connection, "%@faq-asked-test.example")
    user_id = insert_user(connection, email="member@faq-asked-test.example", password_hash="x", open_ai_queries=True)
  try:
    assert site_users.get_user(user_id)["share_faq_questions"] is True
    assert accounts.set_share_faq_questions(user_id, False)["share_faq_questions"] is False
    assert site_users.update_user(user_id, share_faq_questions=True)["share_faq_questions"] is True
    assert site_users.update_user(user_id, open_ai_queries=False)["share_faq_questions"] is True  # left alone
  finally:
    with connect() as connection:
      delete_users(connection, "%@faq-asked-test.example")
