"""Questions others have asked: the questions members asked with "Ask your own question" on the FAQ page, each
with Gemini's answer, kept in the faq_asked_questions table (added 2026-12-11 at the owner's request).

The FAQ page lists the shown ones for everyone, newest asked first, and shows a question's answer when it is
chosen. The same question asked again (the same words in any case, with any spacing and closing punctuation) is
answered from here while the answer is less than a month old and was written with the instructions in use now, so
it costs no Gemini call. Who asked is never kept.

Administrators change the wording or the answer, hide and delete them on the Drupal page "FAQ asked questions"
(scripts/manage_faq_asked.py). An answer an administrator edited is kept: it is never replaced by a new one.
"""

import re
from datetime import datetime, timedelta, timezone

from search import connect

# How long a kept answer is given again before Gemini is asked afresh (as the listed questions' answers).
ANSWER_KEEP_DAYS = 30
# The most questions listed on the FAQ page (the newest asked).
MOST_LISTED = 500
QUESTION_LIMIT = 1500
ANSWER_LIMIT = 50_000
PREVIEW_LENGTH = 160

SPACES = re.compile(r"\s+")
CLOSING_PUNCTUATION = re.compile(r"[\s?.!]+$")


class AskedQuestionProblem(Exception):
  """A change to an asked question cannot be saved; the text says why and is fit to show the administrator."""


def question_key(question: str) -> str:
  """The question as it is matched: lower case, spaces squeezed, no closing question mark or full stop."""
  return CLOSING_PUNCTUATION.sub("", SPACES.sub(" ", question).strip()).lower()


def kept_answer(question: str, prompt_hash: str, now: datetime | None = None, count: bool = True) -> str | None:
  """The kept answer to this question when it may be given again: an administrator's own, or one written with
  these instructions less than ANSWER_KEEP_DAYS ago. Counts the question as asked once more when it is given,
  unless count is False (an account that does not share its questions: the list never shows its asking)."""
  current = now or datetime.now(timezone.utc)
  with connect() as connection:
    row = connection.execute(
      "SELECT id, answer, prompt_hash, answered_at, answer_edited_at FROM faq_asked_questions WHERE question_key = %s",
      (question_key(question),),
    ).fetchone()
    if row is None:
      return None
    question_id, answer, kept_hash, answered_at, edited_at = row
    if edited_at is None and (kept_hash != prompt_hash or current - answered_at >= timedelta(days=ANSWER_KEEP_DAYS)):
      return None
    if not count:
      return answer
    connection.execute(
      "UPDATE faq_asked_questions SET times_asked = times_asked + 1, last_asked_at = %s WHERE id = %s",
      (current, question_id),
    )
  return answer


def record(question: str, answer: str, prompt_hash: str, now: datetime | None = None) -> None:
  """Keeps a question with Gemini's answer. Asked before, it counts once more and takes the new answer, unless
  an administrator edited the answer (theirs is kept). A hidden question stays hidden."""
  current = now or datetime.now(timezone.utc)
  with connect() as connection:
    connection.execute(
      """
      INSERT INTO faq_asked_questions (question, question_key, answer, prompt_hash, first_asked_at, last_asked_at, answered_at, updated_at)
      VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
      ON CONFLICT (question_key) DO UPDATE SET
        times_asked = faq_asked_questions.times_asked + 1,
        last_asked_at = EXCLUDED.last_asked_at,
        answer = CASE WHEN faq_asked_questions.answer_edited_at IS NULL THEN EXCLUDED.answer ELSE faq_asked_questions.answer END,
        prompt_hash = CASE WHEN faq_asked_questions.answer_edited_at IS NULL THEN EXCLUDED.prompt_hash ELSE faq_asked_questions.prompt_hash END,
        answered_at = CASE WHEN faq_asked_questions.answer_edited_at IS NULL THEN EXCLUDED.answered_at ELSE faq_asked_questions.answered_at END
      """,
      (question.strip(), question_key(question), answer, prompt_hash, current, current, current, current),
    )


def list_shown() -> list[dict]:
  """The shown questions for the FAQ page, newest asked first: [{id, question}]."""
  with connect() as connection:
    rows = connection.execute(
      "SELECT id, question FROM faq_asked_questions WHERE is_shown ORDER BY last_asked_at DESC, id DESC LIMIT %s",
      (MOST_LISTED,),
    ).fetchall()
  return [{"id": question_id, "question": question} for question_id, question in rows]


def get_shown(question_id: int) -> dict | None:
  """One shown question with its answer ({id, question, answer}), or None when there is none or it is hidden."""
  with connect() as connection:
    row = connection.execute(
      "SELECT id, question, answer FROM faq_asked_questions WHERE id = %s AND is_shown", (question_id,)
    ).fetchone()
  if row is None:
    return None
  return {"id": row[0], "question": row[1], "answer": row[2]}


ADMIN_COLUMNS = "id, question, answer, is_shown, times_asked, first_asked_at, last_asked_at, answered_at, answer_edited_at"


def _describe(row) -> dict:
  answer = row[2]
  preview = SPACES.sub(" ", re.sub(r"[*#_`>]+", "", answer)).strip()
  return {
    "id": row[0],
    "question": row[1],
    "answer": answer,
    "preview": preview if len(preview) <= PREVIEW_LENGTH else preview[:PREVIEW_LENGTH].rstrip() + "…",
    "is_shown": row[3],
    "times_asked": row[4],
    "first_asked_at": row[5].isoformat(),
    "last_asked_at": row[6].isoformat(),
    "answered_at": row[7].isoformat(),
    "answer_edited_at": row[8].isoformat() if row[8] else None,
  }


def admin_list() -> list[dict]:
  """Every kept question, shown or hidden, newest asked first (the Drupal page)."""
  with connect() as connection:
    rows = connection.execute(
      f"SELECT {ADMIN_COLUMNS} FROM faq_asked_questions ORDER BY last_asked_at DESC, id DESC"
    ).fetchall()
  return [_describe(row) for row in rows]


def admin_get(question_id: int) -> dict:
  with connect() as connection:
    row = connection.execute(f"SELECT {ADMIN_COLUMNS} FROM faq_asked_questions WHERE id = %s", (question_id,)).fetchone()
  if row is None:
    raise AskedQuestionProblem("That question is not there any more.")
  return _describe(row)


def _one_line(question: str) -> str:
  question = SPACES.sub(" ", question).strip()
  if not question:
    raise AskedQuestionProblem("Please write the question.")
  if len(question) > QUESTION_LIMIT:
    raise AskedQuestionProblem(f"The question can be up to {QUESTION_LIMIT} characters.")
  return question


def admin_update(question_id: int, question: str, answer: str, is_shown: bool, now: datetime | None = None) -> dict:
  """Changes the wording, the answer (Markdown, as Gemini writes it) and whether it is shown. An answer that is
  changed here is marked as the administrator's, so Gemini never replaces it."""
  question = _one_line(question)
  answer = answer.replace("\r\n", "\n").strip()
  if not answer:
    raise AskedQuestionProblem("Please write the answer.")
  if len(answer) > ANSWER_LIMIT:
    raise AskedQuestionProblem(f"The answer can be up to {ANSWER_LIMIT:,} characters.")
  current = now or datetime.now(timezone.utc)
  key = question_key(question)
  with connect() as connection:
    old = connection.execute("SELECT answer FROM faq_asked_questions WHERE id = %s", (question_id,)).fetchone()
    if old is None:
      raise AskedQuestionProblem("That question is not there any more.")
    taken = connection.execute(
      "SELECT 1 FROM faq_asked_questions WHERE question_key = %s AND id <> %s", (key, question_id)
    ).fetchone()
    if taken:
      raise AskedQuestionProblem("Another kept question has the same words. Change or delete that one instead.")
    connection.execute(
      """
      UPDATE faq_asked_questions SET question = %s, question_key = %s, answer = %s, is_shown = %s, updated_at = %s,
        answer_edited_at = CASE WHEN answer <> %s THEN %s ELSE answer_edited_at END
      WHERE id = %s
      """,
      (question, key, answer, is_shown, current, answer, current, question_id),
    )
  return admin_get(question_id)


def admin_delete(question_id: int) -> dict:
  """Deletes a kept question and its answer. Asked again, it is kept again."""
  question = admin_get(question_id)
  with connect() as connection:
    connection.execute("DELETE FROM faq_asked_questions WHERE id = %s", (question_id,))
  return question
