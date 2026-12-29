import json
import logging
import os
import time
from datetime import date, datetime
from typing import Literal

import psycopg
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from accounts import (
  AccountProblem,
  SESSION_DAYS,
  change_password,
  create_account,
  close_account,
  confirm_phone,
  log_in,
  log_out,
  reset_password,
  send_goodbye_email,
  send_phone_code,
  send_reset_text,
  send_reset_email,
  send_verification_email,
  start_password_reset,
  start_phone_code,
  start_verification,
  update_phone,
  user_for_token,
  verify_email,
)
import custom_cards
import card_pictures
import card_songs
import card_videos
from card_text import VerseStyle
import saved_cards
import my_forms
import team_songs
import planning_center_forms
import api_forms
import member_task_requests
import appointments
import site_help_chat
import verse_text
import outside_bibles
import scheduled_cards
import scheduled_tasks
import groups_and_teams
import led_schedule
import day_cards
import message_cards
import saved_lists
import sms
import voice
import day_notices
import member_messages
import new_account_emails
import service_settings
import youversion_reader
import verse_a_day
from api_bible import API_BIBLES, ApiBibleError, list_copyrights, search_api_bible
from bible_reader import get_chapter as get_bible_chapter
from bible_reader import get_contents as get_bible_contents
from devotionals import get_contents as get_devotional_contents
from devotionals import get_unit as get_devotional_unit
from devotionals import list_books as list_other_books
from devotionals import search_books
from devotionals import search_library
import site_search
import audio_books
from site_search import search_everything, search_everything_with_ai
from devotionals import list_devotionals
from commentaries import (
  get_chapter_notes,
  get_commentaries,
  get_contents,
  list_commentaries,
  search_commentaries,
)
from contact import (
  ContactProblem,
  MailUnavailable,
  administrator_address,
  check_message,
  get_recaptcha_site_key,
  send_contact_message,
  verify_recaptcha,
)
import faq_asked
from faq import FaqProblem, FaqUnavailable, UnknownQuestion, ask_open_question, get_answer, list_questions, list_references
from ai_search import AiSearchProblem, find_verses
import passage_embeddings
from passage_embeddings import PassageSearchProblem
from faq_notes import owner_note_or_nothing
from internet_archive import ArchiveProblem, search_archive
from music import list_songs, search_music, song_file, song_words_file
from maps import list_maps, map_file, search_maps
import external_sites
import connecting
import church_finder
from map_marks import MarkProblem, create_mark, delete_mark, list_marks, update_mark
from context import get_chapter, get_context, get_parallel, get_related
from subscriptions import (
  SubscriptionProblem,
  check_timezone,
  parse_time,
  delete_subscription,
  list_subscriptions,
  save_subscription,
  unsubscribe,
)
import prayer_list
from conversations import (
  notify_group_post,
  ConversationProblem,
  check_recipients,
  create_post,
  create_reply,
  delete_post,
  delete_reply,
  list_posts,
  my_groups,
  send_new_post_emails,
  send_new_reply_emails,
  send_reply_email,
  send_shared_request,
  set_answered,
  share_is_due,
  update_post,
  update_reply,
)
from notes import NoteProblem, create_note, delete_note, list_notes, update_note
from playlists import (
  PlaylistProblem,
  copy_public_playlist,
  delete_playlist,
  get_public_playlist,
  list_playlists,
  list_public_playlists,
  save_playlist,
  share_playlist,
)
from original_words import get_lexicon_entry, get_original_words
import search
from search import (
  FIRST_BOOK_NUMBER,
  LAST_BOOK_NUMBER,
  list_books,
  list_translations,
  parse_strong_query,
  search_verses,
)
import document_import
import editor_images
import direct_posts
import accounts
import group_cards
import head_shots
import two_step
import planning_center
import planning_center_login
import planning_center_auto_connect
import planning_center_group_events
import planning_center_details
import planning_center_prayers
import planning_center_schedule
import message_files
import kindle_books
import site_brands
import site_icons
import external_api
from site_settings import get_public_settings, get_settings, is_login_required

# Comma-separated list. The live site calls /api on its own domain, so it needs no entry.
ALLOWED_ORIGINS = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")

app = FastAPI(title="Bible and Beyond ML Service")

# No query of the web service may run longer than this (a search for nothing but very common words is the
# slowest, about 3 s on the server); one that does is stopped and the visitor asked to narrow it.
search.STATEMENT_TIMEOUT_MILLISECONDS = 10_000


@app.exception_handler(psycopg.errors.QueryCanceled)
def query_took_too_long(_request: Request, _error: psycopg.errors.QueryCanceled):
  return JSONResponse(
    status_code=503,
    content={"detail": "That took too long. Please try more specific words, or try again in a moment."},
  )

# "Login required" (Site settings): while it is on, only these work for a visitor who is not logged in: the
# sign-in and account pages, what the page frame needs (the title, the icons), the links in our emails and
# Telnyx's webhook. Everything else answers 401. The setting is read at most every few seconds.
OPEN_WITHOUT_LOGIN = {"/health", "/site-settings", "/contact-settings", "/subscriptions/unsubscribe", "/sms/webhook", "/voice/webhook", "/message-request", "/appointment-answer", "/appointment-proposal", "/appointment-file", "/appointment-calendar"}
# The external API (/v1/...) checks its own API tokens (external_api), so Login required does not apply to it.
OPEN_PREFIXES_WITHOUT_LOGIN = ("/account/", "/site-icon/", "/editor-image/", "/message-file/", "/card-video/", "/v1/")
LOGIN_SETTING_SECONDS = 5
_login_setting = {"value": False, "read_at": None}


def login_is_required():
  now = time.monotonic()
  if _login_setting["read_at"] is None or now - _login_setting["read_at"] > LOGIN_SETTING_SECONDS:
    try:
      _login_setting["value"] = is_login_required()
    except Exception:  # The database being down must not open a closed site; keep the last answer.
      if _login_setting["read_at"] is None:
        raise
    _login_setting["read_at"] = now
  return _login_setting["value"]


def is_open_without_login(path):
  return path in OPEN_WITHOUT_LOGIN or path.startswith(OPEN_PREFIXES_WITHOUT_LOGIN)


@app.middleware("http")
async def require_login(request: Request, call_next):
  if request.method == "OPTIONS" or is_open_without_login(request.url.path):
    return await call_next(request)
  if await run_in_threadpool(login_is_required) and await run_in_threadpool(
    user_for_token, request.cookies.get(SESSION_COOKIE)
  ) is None:
    return JSONResponse(status_code=401, content={"detail": "Please log in to use this site.", "login_required": True})
  return await call_next(request)


app.add_middleware(
  CORSMiddleware,
  allow_origins=ALLOWED_ORIGINS,
  allow_credentials=True,
  allow_methods=["*"],
  allow_headers=["*"],
)


# The external API, one router per version (external_api/__init__.py): /v1/... now, /v2/... beside it later.
for external_api_router in external_api.ROUTERS:
  app.include_router(external_api_router)


@app.get("/health")
def health():
  return {"status": "ok"}


class FaqAnswerRequest(BaseModel):
  question_id: int


@app.get("/faq")
def faq_questions():
  """The FAQ questions grouped by heading, and whether answers can be had (a Gemini key is set)."""
  return list_questions()


@app.post("/faq/answer")
def faq_answer(request: FaqAnswerRequest):
  """Gemini's answer to one of the listed questions (by number only, never free text), kept for a month, with
  the site owner's note on that question (cleaned HTML, '' when it has none)."""
  try:
    answer = get_answer(request.question_id)
  except UnknownQuestion as problem:
    raise HTTPException(status_code=404, detail=str(problem)) from problem
  except FaqUnavailable as problem:
    raise HTTPException(
      status_code=503,
      detail="The FAQ answers are not available right now. Please try again later.",
    ) from problem
  return {**answer, "owner_note": owner_note_or_nothing(answer["question"])}


class OpenQuestionRequest(BaseModel):
  # What the visitor wrote, as the editor (Quill) makes it: a little HTML. Only its plain text is sent to Gemini.
  question: str


@app.post("/faq/ask")
def faq_ask(body: OpenQuestionRequest, request: Request):
  """Gemini's answer to the visitor's own question. Only for a logged-in account an administrator allowed."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  if user is None:
    raise HTTPException(status_code=401, detail="Please log in to ask your own question.")
  if not user["open_ai_queries"]:
    raise HTTPException(status_code=403, detail="Your account cannot ask its own questions.")
  try:
    return ask_open_question(user["id"], body.question, share=user["share_faq_questions"])
  except FaqProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem)) from problem
  except FaqUnavailable as problem:
    raise HTTPException(
      status_code=503,
      detail="The answer could not be written just now. Please try again in a minute.",
    ) from problem


@app.get("/faq/asked-questions")
def faq_asked_questions():
  """Questions others have asked (faq_asked.py): the shown ones, newest asked first, without their answers."""
  try:
    return {"questions": faq_asked.list_shown()}
  except Exception as error:  # Without the table the FAQ page still works; the list is just empty.
    logging.getLogger("faq").warning("Questions others have asked not read: %s", error)
    return {"questions": []}


@app.get("/faq/asked-questions/{question_id}")
def faq_asked_answer(question_id: int):
  """One of the questions others have asked, with its kept answer and the Scripture references in it."""
  asked = faq_asked.get_shown(question_id)
  if asked is None:
    raise HTTPException(status_code=404, detail="That question is not listed any more.")
  return {**asked, "references": list_references(asked["answer"])}


@app.get("/translations")
def translations():
  # An API.Bible Bible the administrators hid on the Bibles admin page is left out (outside_bibles.py).
  hidden = outside_bibles.hidden_codes()
  api_bibles = [
    {"code": code, "name": bible["name"], "source": "api_bible"}
    for code, bible in API_BIBLES.items() if code.upper() not in hidden
  ]
  return [*list_translations(), *api_bibles]


@app.get("/copyrights")
def copyrights():
  try:
    return list_copyrights()
  except ApiBibleError as error:
    raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/books")
def books():
  return list_books()


@app.get("/search")
def search(
  request: Request,
  query: str = Query(min_length=1),
  # "ai": Gemini suggests the verses (only for an account an administrator allowed, as for the FAQ's own questions).
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  whole_words: bool = False,
  translations: list[str] = Query(default=["BSB"]),
  book_start: int = Query(default=FIRST_BOOK_NUMBER, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  book_end: int = Query(default=LAST_BOOK_NUMBER, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  book: int | None = Query(default=None, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  page: int = Query(default=1, ge=1),
  per_page: int = Query(default=25, ge=1, le=100),
  sort_by: Literal["verse", "text"] = "verse",
  sort_direction: Literal["asc", "desc"] = "asc",
):
  if book_start > book_end:
    raise HTTPException(status_code=422, detail="book_start must not come after book_end.")
  api_codes = [code for code in translations if code in API_BIBLES]
  hidden = [code for code in api_codes if outside_bibles.is_hidden(code)]
  if hidden:
    raise HTTPException(status_code=404, detail=f"{', '.join(hidden)} is not available on this site.")
  if match_mode == "ai":
    return search_with_ai(
      request, query, translations, api_codes, book_start, book_end, book, page, per_page, sort_by, sort_direction,
    )
  if api_codes and parse_strong_query(query):
    raise HTTPException(
      status_code=422,
      detail=f"Searching by Strong's number is not available for {', '.join(api_codes)}.",
    )
  if api_codes:
    if len(translations) > 1:
      raise HTTPException(
        status_code=422,
        detail=f"{', '.join(api_codes)} can only be searched on its own, not with other Bibles.",
      )
    try:
      return search_api_bible(
        code=api_codes[0],
        query=query,
        match_mode=match_mode,
        whole_words=whole_words,
        book_start=book_start,
        book_end=book_end,
        book=book,
        page=page,
        per_page=per_page,
        sort_by=sort_by,
        sort_direction=sort_direction,
      )
    except ValueError as error:
      raise HTTPException(status_code=422, detail=str(error)) from error
    except ApiBibleError as error:
      raise HTTPException(status_code=503, detail=str(error)) from error

  try:
    return search_verses(
      query=query,
      match_mode=match_mode,
      whole_words=whole_words,
      translation_codes=translations,
      book_start=book_start,
      book_end=book_end,
      book=book,
      page=page,
      per_page=per_page,
      sort_by=sort_by,
      sort_direction=sort_direction,
    )
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/context")
def context(
  translation: str = Query(min_length=1),
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"Show in Context is not available for {code}.")
  settings = get_settings()
  if youversion_reader.is_youversion_code(code):
    # A YouVersion Bible (verse_text.py; the owner's request, 2026-12-04): within the verse's chapter.
    try:
      found = verse_text.youversion_context(
        code, book, chapter, verse, settings["context_verses_before"], settings["context_verses_after"], False
      )
    except verse_text.PassageProblem as problem:
      raise HTTPException(status_code=problem.status_code, detail=str(problem))
    if found is None:
      raise HTTPException(status_code=404, detail="That verse was not found.")
    return found
  result = get_context(
    code, book, chapter, verse, settings["context_verses_before"], settings["context_verses_after"]
  )
  if result is None:
    raise HTTPException(status_code=404, detail="That verse was not found.")
  return result


@app.get("/chapter")
def chapter_of_verse(
  translation: str = Query(min_length=1),
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"Full Chapter is not available for {code}.")
  if youversion_reader.is_youversion_code(code):
    try:
      found = verse_text.youversion_context(code, book, chapter, verse, 0, 0, True)
    except verse_text.PassageProblem as problem:
      raise HTTPException(status_code=problem.status_code, detail=str(problem))
    if found is None:
      raise HTTPException(status_code=404, detail="That verse was not found.")
    return found
  result = get_chapter(code, book, chapter, verse)
  if result is None:
    raise HTTPException(status_code=404, detail="That verse was not found.")
  return result


@app.get("/parallel")
def parallel(
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
):
  result = get_parallel(book, chapter, verse)
  if result is None:
    raise HTTPException(status_code=404, detail="That verse was not found.")
  return result


@app.get("/parallel-youversion")
def parallel_youversion(
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
):
  """The verse in each YouVersion Bible offered, with each one's copyright line (Other Translations asks for it on
  demand; added 2026-12-04 at the owner's request)."""
  return {"translations": verse_text.youversion_parallel(book, chapter, verse)}


@app.get("/related")
def related(
  translation: str = Query(min_length=1),
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
  direction: Literal["from", "to"] = "from",
):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"Related Verses is not available for {code}.")
  result = get_related(code, book, chapter, verse, get_settings()["related_verses_limit"], direction)
  if result is None:
    raise HTTPException(status_code=404, detail="That verse was not found.")
  return result


@app.get("/original-words")
def original_words(
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
):
  result = get_original_words(book, chapter, verse)
  if result is None:
    raise HTTPException(status_code=404, detail="No Hebrew or Greek words were found for that verse.")
  return result


MAXIMUM_LEXICON_VERSES = 30


@app.get("/lexicon")
def lexicon(
  translation: str = Query(min_length=1),
  strong_code: str = Query(pattern=r"^[GHgh]\d{4}[A-Za-z]?$"),
):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"Word studies are not available for {code}.")
  normalized = strong_code.upper()
  result = get_lexicon_entry(code, normalized, MAXIMUM_LEXICON_VERSES)
  if result is None:
    raise HTTPException(status_code=404, detail="That word was not found.")
  return result


@app.get("/commentaries")
def commentaries(
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
  verse: int = Query(ge=1),
  commentary: str | None = Query(default=None, max_length=60),
):
  result = get_commentaries(book, chapter, verse, commentary)
  if result is None:
    raise HTTPException(status_code=404, detail="No commentary has notes on that verse.")
  return result


@app.get("/commentary-list")
def commentary_list():
  return list_commentaries()


def ai_search_account(request: Request) -> dict:
  """The logged-in account, if an administrator allowed it AI searches (open_ai_queries); else 401 or 403."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  if user is None:
    raise HTTPException(status_code=401, detail="Please log in to search with AI.")
  if not user["open_ai_queries"]:
    raise HTTPException(status_code=403, detail="Your account cannot search with AI.")
  return user


def ai_query_vector(request: Request, query: str) -> list[float]:
  """The embedding of the query for a search by meaning (passage_embeddings.py), for an allowed account."""
  user = ai_search_account(request)
  try:
    return passage_embeddings.query_vector(user["id"], query)
  except PassageSearchProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem)) from problem


def search_with_ai(
  request: Request,
  query: str,
  translations: list[str],
  api_codes: list[str],
  book_start: int,
  book_end: int,
  book: int | None,
  page: int,
  per_page: int,
  sort_by: str,
  sort_direction: str,
) -> dict:
  """The verses Gemini suggests for the query, listed from the chosen Bibles on this site like any search."""
  user = ai_search_account(request)
  if api_codes:
    # Their text may never go near an AI, and they cannot be listed by verse anyway.
    raise HTTPException(
      status_code=422,
      detail=f"AI search uses only the Bibles on this site, not {', '.join(api_codes)}.",
    )
  try:
    references = find_verses(user["id"], query)
  except AiSearchProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem)) from problem
  except FaqUnavailable as problem:
    raise HTTPException(
      status_code=503,
      detail="The AI search is not available just now. Please try again in a minute.",
    ) from problem
  try:
    response = search_verses(
      query=query,
      match_mode="all",
      whole_words=False,
      translation_codes=translations,
      book_start=book_start,
      book_end=book_end,
      book=book,
      page=page,
      per_page=per_page,
      sort_by=sort_by,
      sort_direction=sort_direction,
      references=references,
    )
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error
  # How many verses the AI named (some may be outside the books chosen).
  return {**response, "ai": True, "ai_verse_count": len(references)}


@app.get("/search-commentaries")
def search_commentary_text(
  request: Request,
  query: str = Query(min_length=1),
  # "ai": the notes nearest in meaning (only for an account allowed AI searches).
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  commentary: str | None = Query(default=None, max_length=60),
  book_start: int = Query(default=FIRST_BOOK_NUMBER, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  book_end: int = Query(default=LAST_BOOK_NUMBER, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  book: int | None = Query(default=None, ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  page: int = Query(default=1, ge=1),
  per_page: int = Query(default=25, ge=1, le=100),
  sort_by: Literal["verse"] | None = None,
  sort_direction: Literal["asc", "desc"] = "asc",
):
  if book_start > book_end:
    raise HTTPException(status_code=422, detail="book_start must not come after book_end.")
  if match_mode == "ai":
    vector = ai_query_vector(request, query)
    return passage_embeddings.search_commentaries(vector, commentary, book, page, per_page, sort_by, sort_direction)
  try:
    return search_commentaries(
      query, match_mode, commentary, book_start, book_end, book, page, per_page, sort_by, sort_direction
    )
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/search-other-books")
def search_other_books(
  request: Request,
  query: str = Query(min_length=1, max_length=500),
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  book: str | None = Query(default=None, max_length=60),
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=25, ge=1, le=100),
  sort_by: Literal["order"] | None = None,
):
  if match_mode == "ai":
    return passage_embeddings.search_library(ai_query_vector(request, query), "books", book, page, per_page)
  try:
    return search_books(query, match_mode, book, page, per_page, sort_by)
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/search-devotionals")
def search_devotionals(
  request: Request,
  query: str = Query(min_length=1, max_length=500),
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  devotional: str | None = Query(default=None, max_length=60),
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=25, ge=1, le=100),
  sort_by: Literal["order"] | None = None,
):
  """Search the published devotionals (added 2026-12-04 at the owner's request), as /search-other-books searches
  the Other resources: the same matching, answer and AI choice."""
  if match_mode == "ai":
    return passage_embeddings.search_library(ai_query_vector(request, query), "devotionals", devotional, page, per_page)
  try:
    return search_library(query, match_mode, "devotionals", devotional, page, per_page, sort_by)
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/search-internet-archive")
def search_the_internet_archive(
  query: str = Query(min_length=1, max_length=500),
  # "texts": books, found inside their text (lending books too); "audio": recordings.
  kind: Literal["texts", "audio"] = "texts",
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=10, ge=1, le=50),
):
  try:
    return search_archive(query, kind, page, per_page)
  except ArchiveProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem)) from problem


@app.get("/search-everything")
def search_everything_on_the_site(
  request: Request,
  query: str = Query(min_length=1, max_length=500),
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  kind: Literal["bible", "commentary", "devotional", "book", "music", "map", "faq"] | None = None,
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=5, ge=1, le=25),
):
  if match_mode == "ai":
    # The How are you? page's feelings are searched with AI for anyone (site_search.FEELINGS).
    user_id = site_search.FEELINGS_ACCOUNT if site_search.is_feeling(query) else ai_search_account(request)["id"]
    try:
      return search_everything_with_ai(user_id, query.strip(), kind, page, per_page)
    except (AiSearchProblem, PassageSearchProblem) as problem:
      raise HTTPException(status_code=problem.status_code, detail=str(problem)) from problem
  try:
    return search_everything(query, match_mode, kind, page, per_page)
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/commentary-contents")
def commentary_contents(commentary: str = Query(min_length=1, max_length=60)):
  result = get_contents(commentary)
  if result is None:
    raise HTTPException(status_code=404, detail="That commentary was not found.")
  return result


@app.get("/commentary-chapter")
def commentary_chapter(
  commentary: str = Query(min_length=1, max_length=60),
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
):
  result = get_chapter_notes(commentary, book, chapter)
  if result is None:
    raise HTTPException(status_code=404, detail="That commentary has no notes on that chapter.")
  return result


@app.get("/youversion-bibles")
def youversion_bibles():
  """The YouVersion Bibles the reader offers (youversion_reader.reader_bibles): those licensed to this site's app
  that the site does not hold itself. Empty without an App Key."""
  return {"bibles": youversion_reader.reader_bibles()}


@app.get("/bible-contents")
def bible_contents(translation: str = Query(min_length=1, max_length=20)):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"{code} cannot be read a chapter at a time.")
  if youversion_reader.is_youversion_code(code):
    # A Bible read through the YouVersion Platform (youversion_reader.py).
    try:
      return youversion_reader.get_contents(code)
    except youversion_reader.ReaderProblem as problem:
      raise HTTPException(status_code=503, detail=str(problem))
  result = get_bible_contents(code)
  if result is None:
    raise HTTPException(status_code=404, detail="That Bible was not found.")
  return result


@app.get("/bible-chapter")
def bible_chapter(
  translation: str = Query(min_length=1, max_length=20),
  book: int = Query(ge=FIRST_BOOK_NUMBER, le=LAST_BOOK_NUMBER),
  chapter: int = Query(ge=1),
):
  code = translation.upper()
  if code in API_BIBLES:
    raise HTTPException(status_code=422, detail=f"{code} cannot be read a chapter at a time.")
  if youversion_reader.is_youversion_code(code):
    try:
      result = youversion_reader.get_chapter(code, book, chapter)
    except youversion_reader.ReaderProblem as problem:
      raise HTTPException(status_code=503, detail=str(problem))
    if result is None:
      raise HTTPException(status_code=404, detail="That chapter was not found.")
    return result
  result = get_bible_chapter(code, book, chapter)
  if result is None:
    raise HTTPException(status_code=404, detail="That chapter was not found.")
  return result


@app.get("/devotionals")
def devotionals():
  return list_devotionals()


@app.get("/other-books")
def other_books():
  """The published Other books (read a chapter at a time). Their chapters come from /devotional-contents and
  /devotional-unit, like a devotional's."""
  return list_other_books()


@app.get("/audio-book/{kind}/{item_id}")
def audio_book(kind: str, item_id: str):
  """A published Other book's or commentary's audio book (MP3 or WAV; audio_books.py). The player asks for parts of
  it (Range requests), so it can seek. Cached a month: the address carries ?v= with its version."""
  found = audio_books.audio_file(kind, item_id)
  if found is None:
    raise HTTPException(status_code=404, detail="That audio book was not found.")
  path, media_type = found
  return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=2592000"})


@app.get("/music")
def music():
  """The published songs of the Christian music section, by title, with their words."""
  return list_songs()


@app.get("/music/{song_id}/file")
def music_file(song_id: str):
  """A published song's MP3, WAV or MP4. The player asks for parts of it (Range requests), so it can seek.
  Cached for a month: the page adds ?v= with the song's version, which changes when the file is replaced."""
  found = song_file(song_id)
  if found is None:
    raise HTTPException(status_code=404, detail="That song was not found.")
  path, media_type = found
  return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=2592000"})


@app.get("/music/{song_id}/words")
def music_words_file(song_id: str):
  """A published song's words as a PDF or picture, shown on the music page in place of the typed words."""
  found = song_words_file(song_id)
  if found is None:
    raise HTTPException(status_code=404, detail="That song has no words file.")
  path, media_type = found
  return FileResponse(
    path, media_type=media_type,
    headers={"Cache-Control": "public, max-age=2592000", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/search-music")
def search_the_music(
  request: Request,
  query: str = Query(min_length=1, max_length=500),
  match_mode: Literal["all", "any", "phrase", "ai"] = "all",
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=25, ge=1, le=100),
):
  if match_mode == "ai":
    return passage_embeddings.search_music(ai_query_vector(request, query), page, per_page)
  try:
    return search_music(query, match_mode, page, per_page)
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/external-sites")
def external_sites_list():
  """The external sites the administrators chose to show in the sidebar (name, address and host only); the sidebar's
  "External sites" group appears only when there are some."""
  return {"sites": external_sites.list_public_sites()}


@app.get("/connecting")
def connecting_list():
  """The places on the Connecting page that visitors see, in order: name, description (cleaned HTML) and link."""
  return {"items": connecting.list_public_items()}


class ChurchFinderQuestion(BaseModel):
  place: str = Field(default="", max_length=500)


@app.post("/church-finder")
def church_finder_answer(body: ChurchFinderQuestion, request: Request):
  """Mainstream Protestant churches near a place, suggested by Gemini and filtered on the server (church_finder.py).
  Anyone may ask, up to a daily limit (their account, else their address). The place comes in the body, so it is not
  in the access log, and it is never logged."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
  if not get_settings()["church_finder"]:
    raise HTTPException(status_code=404, detail="This site does not offer a church finder.")
  visitor = f"user:{user['id']}" if user else f"address:{forwarded or (request.client.host if request.client else 'unknown')}"
  try:
    return church_finder.find(body.place, visitor)
  except church_finder.ChurchFinderProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/maps")
def maps_list(
  book: int | None = Query(default=None, ge=1, le=66),
  chapter: int | None = Query(default=None, ge=1, le=200),
  verse: int | None = Query(default=None, ge=1, le=200),
):
  """The published maps by title, with their verses; with a verse, only the maps linked to it."""
  return {"maps": list_maps(book=book, chapter=chapter, verse=verse)}


@app.get("/map-file/{map_id}/{which}")
def maps_file(map_id: str, which: Literal["display", "thumbnail"]):
  """A published map's picture: the WebP shown on the site ("display") or the small one for the list
  ("thumbnail"). The file as uploaded is never served (the owner's choice, for the maps' licences). Cached for a
  month: the page adds ?v= with the map's version, which changes when the picture is replaced."""
  found = map_file(map_id, which)
  if found is None:
    raise HTTPException(status_code=404, detail="That map was not found.")
  path, media_type = found
  headers = {"Cache-Control": "public, max-age=2592000", "X-Content-Type-Options": "nosniff"}
  return FileResponse(path, media_type=media_type, headers=headers)


@app.get("/message-file/{key}/picture.jpg")
def message_file_picture(key: str):
  """The picture of a Message a day's text message (MMS; message_files.py): fetched by the text service."""
  path = message_files.picture_file(key)
  if path is None:
    raise HTTPException(status_code=404, detail="This file is no longer here.")
  return FileResponse(path, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex"})


@app.get("/message-file/{key}")
def message_file_download(key: str):
  """The files of a Message a day, from the link in its text: the one file, or a .zip of them all. Kept 30 days."""
  found = message_files.download(key)
  if found is None:
    raise HTTPException(status_code=404, detail="These files are no longer here (they are kept for 30 days).")
  data, media_type, name = found
  return Response(
    data, media_type=media_type,
    headers={
      "Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff",
      "X-Robots-Tag": "noindex", "Cache-Control": "private, max-age=3600",
    },
  )


@app.get("/message-card/{name}")
def message_card(name: str):
  """A picture message card (message_cards.py): the verse or reading over a picture, under a random name that
  only its message carries. Telnyx fetches it to send an MMS. Kept KEEP_DAYS days, then deleted."""
  path = message_cards.card_file(name)
  if path is None:
    raise HTTPException(status_code=404, detail="That picture was not found.")
  headers = {
    "Cache-Control": "public, max-age=604800", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex",
  }
  return FileResponse(path, media_type="image/jpeg", headers=headers)


@app.get("/day-card/verse")
def day_card_verse(
  translation: str | None = Query(default=None, max_length=20),
  book: int | None = Query(default=None, ge=1, le=66),
  chapter: int | None = Query(default=None, ge=1, le=150),
  verse: int | None = Query(default=None, ge=1, le=176),
  bible: str | None = Query(default=None, max_length=20),
):
  """Verse of the day: a random well-known verse as a picture (day_cards.py), made anew each time, inline; bible: in
  that Bible (the site's or a YouVersion one). With translation, book, chapter and verse, that verse instead
  ("Download Card" under a search result)."""
  try:
    if translation and book and chapter and verse:
      return day_cards.chosen_verse_card(translation, book, chapter, verse)
    return day_cards.verse_card(bible=bible)
  except day_cards.DayCardProblem as problem:
    raise HTTPException(status_code=404, detail=str(problem))


@app.get("/day-card/devotional")
def day_card_devotional(
  day: date = Query(description="The visitor's own date, YYYY-MM-DD."),
  hour: int = Query(default=8, ge=0, le=23, description="The visitor's own hour: the evening reading from 17."),
):
  """Devotional of the day: today's reading of a daily devotional as a picture (day_cards.py), inline."""
  # The visitor's date is at most a day either side of the server's (time zones).
  if abs((day - date.today()).days) > 1:
    raise HTTPException(status_code=422, detail="That is not today's date.")
  try:
    return day_cards.devotional_card(day, hour)
  except day_cards.DayCardProblem as problem:
    raise HTTPException(status_code=404, detail=str(problem))


# --- Make your own verse card (custom_cards.py, added 2026-11-26) ----------------------------------------------


@app.get("/card-backgrounds")
def card_backgrounds():
  """The backgrounds a visitor can put a verse card on: the verse a day pictures in use, with thumbnails, and the
  plain one."""
  return {"backgrounds": custom_cards.backgrounds()}


@app.get("/card-background/{image_id}")
def card_background(image_id: str):
  """A background's thumbnail (240 wide), only while the picture is in use."""
  path = custom_cards.background_thumbnail(image_id)
  if path is None:
    raise HTTPException(status_code=404, detail="There is no such background.")
  return FileResponse(
    path, media_type="image/webp",
    headers={"Cache-Control": "public, max-age=2592000", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/card-pictures")
def card_pictures_list(request: Request):
  """The logged-in member's own pictures for their cards (card_pictures.py), newest first."""
  user = require_user(request, "Please log in to use your own pictures.")
  return {"pictures": card_pictures.list_pictures(user["id"])}


@app.post("/card-pictures")
async def card_pictures_save(request: Request):
  """Keeps a picture the logged-in member uploaded (the request's body is the picture)."""
  user = await run_in_threadpool(require_user, request, "Please log in to use your own pictures.")
  body = await request.body()
  try:
    return {"picture": await run_in_threadpool(card_pictures.save, user["id"], body)}
  except card_pictures.CardPictureProblem as problem:
    raise HTTPException(status_code=422, detail=str(problem))


@app.get("/card-pictures/{picture_id}/thumbnail")
def card_pictures_thumbnail(picture_id: str, request: Request):
  """The thumbnail of one of the logged-in member's own pictures. Nobody else is ever sent it."""
  user = require_user(request, "Please log in to use your own pictures.")
  path = card_pictures.picture_file(user["id"], picture_id, thumbnail=True)
  if path is None:
    raise HTTPException(status_code=404, detail="There is no such picture.")
  return FileResponse(
    path, media_type="image/webp",
    headers={"Cache-Control": "private, max-age=2592000", "X-Content-Type-Options": "nosniff"},
  )


@app.delete("/card-pictures/{picture_id}")
def card_pictures_remove(picture_id: str, request: Request):
  """Deletes one of the logged-in member's own pictures; the cards already made with it stay."""
  user = require_user(request, "Please log in to use your own pictures.")
  if not card_pictures.remove(user["id"], picture_id):
    raise HTTPException(status_code=404, detail="There is no such picture.")
  return {"pictures": card_pictures.list_pictures(user["id"])}


@app.get("/card-songs")
def card_songs_list(request: Request):
  """The songs the logged-in member may put in a card video (card_songs.py): their own, and Christian media's."""
  user = require_user(request, "Please log in to make a video.")
  return card_songs.list_songs(user["id"])


@app.post("/card-song-uploads")
async def card_songs_upload(request: Request, part: int = Query(0, ge=0), upload: str = Query("", max_length=60)):
  """Takes one part of a song the member uploads (the body is the bytes); part 0 starts it."""
  user = require_user(request, "Please log in to use your own song.")
  body = await request.body()
  try:
    return await run_in_threadpool(card_songs.upload_part, user["id"], upload, part, body)
  except card_songs.CardSongProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class CardSongRequest(BaseModel):
  upload: str = Field(max_length=60)
  name: str = Field(max_length=300)


@app.post("/card-songs")
def card_songs_save(body: CardSongRequest, request: Request):
  """Keeps a song sent with /card-song-uploads as the logged-in member's own."""
  user = require_user(request, "Please log in to use your own song.")
  try:
    return {"song": card_songs.save(user["id"], body.upload, body.name)}
  except card_songs.CardSongProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/card-songs/{song_id}")
def card_songs_remove(song_id: str, request: Request):
  """Deletes one of the logged-in member's own songs."""
  user = require_user(request, "Please log in to use your own song.")
  try:
    card_songs.remove(user["id"], song_id)
  except card_songs.CardSongProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return card_songs.list_songs(user["id"])


class CardVideoRequest(BaseModel):
  card_id: int
  song_id: str = Field(max_length=60)
  seconds: int


@app.post("/card-videos")
def card_videos_start(body: CardVideoRequest, request: Request):
  """Starts making a video of one of the member's saved cards with a song (card_videos.py); ask for it below."""
  user = require_user(request, "Please log in to make a video.")
  try:
    return card_videos.start(user["id"], body.card_id, body.song_id, body.seconds)
  except card_videos.CardVideoProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/card-videos")
def card_videos_list(request: Request):
  """The member's videos, for My cards."""
  user = require_user(request, "Please log in to see your videos.")
  return {"videos": card_videos.list_videos(user["id"])}


@app.delete("/card-videos/{video_id}")
def card_videos_delete(video_id: str, request: Request):
  user = require_user(request, "Please log in to delete a video.")
  try:
    card_videos.delete(user["id"], video_id)
  except card_videos.CardVideoProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"videos": card_videos.list_videos(user["id"])}


@app.get("/card-video/{key}")
def card_video_page(key: str):
  """The page a video in an email or text opens: anyone with the link, no login (card_videos.py)."""
  content = card_videos.page(key)
  if content is None:
    return HTMLResponse("<!DOCTYPE html><title>Video not found</title><p>This video is no longer here. Videos are kept for a month.</p>", status_code=404, headers=_LINK_PAGE_HEADERS)
  return HTMLResponse(content, headers=_LINK_PAGE_HEADERS)


@app.get("/card-video/{key}/{file}")
def card_video_file(key: str, file: Literal["file", "picture"]):
  """The video itself, or its picture, for that page and for notices."""
  path = card_videos.public_file(key, ".mp4" if file == "file" else ".jpg")
  if path is None:
    raise HTTPException(status_code=404, detail="That video is no longer here.")
  return FileResponse(
    path, media_type="video/mp4" if file == "file" else "image/jpeg",
    # Asked for again each time: a new video of the same card takes this address over.
    headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex"},
  )


@app.get("/card-videos/{video_id}")
def card_videos_status(video_id: str, request: Request):
  """Whether a video of the member's is ready."""
  user = require_user(request, "Please log in to make a video.")
  try:
    return card_videos.status(user["id"], video_id)
  except card_videos.CardVideoProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/card-videos/{video_id}/file")
def card_videos_file(video_id: str, request: Request):
  """A finished video, to the member it was made for only."""
  user = require_user(request, "Please log in to make a video.")
  path = card_videos.video_file(user["id"], video_id)
  if path is None:
    raise HTTPException(status_code=404, detail="That video is no longer here. Please make it again.")
  return FileResponse(
    path, media_type="video/mp4", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
  )


def card_maker_id(request: Request, background: str) -> int | None:
  """Who is making the card, asked only when its background is a member's own picture; None when logged out."""
  if not card_pictures.is_own(background):
    return None
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  return user["id"] if user else None


@app.get("/day-card/custom")
def day_card_custom(
  request: Request,
  translation: str = Query(max_length=20),
  book: int = Query(ge=1, le=66),
  chapter: int = Query(ge=1, le=150),
  verse: int = Query(ge=1, le=176),
  background: str = Query(max_length=60),
  end_verse: int | None = Query(default=None, ge=1, le=176),
  align: str = Query(default="center", max_length=8),
  orientation: str = Query(default="portrait", max_length=10),
):
  """The card of a verse (or a range, to end_verse) the visitor chose, on the background they chose, inline (a data:
  address). The Bible may be one of the site's or a YouVersion Bible (verse_text.py)."""
  try:
    return custom_cards.preview(
      translation, book, chapter, verse, background, end_verse=end_verse, align=align, orientation=orientation,
      user_id=card_maker_id(request, background),
    )
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


# The HTML of a member's own message as it comes from the editor; custom_cards cleans it and checks its length.
MESSAGE_FIELD = Field(default=None, max_length=2 * custom_cards.MESSAGE_HTML_LIMIT)


class CardStyleRequest(BaseModel):
  """How the verse is written on the card (card_text.VerseStyle), as every card was before unless chosen."""

  face: str = Field(default="script", max_length=12)
  bold: bool = True
  italic: bool = False
  size: str = Field(default="automatic", max_length=10)
  color: str = Field(default="#ffffff", max_length=7)
  # Where the words stand, a verse or an own message: "top", "middle" (the start) or "bottom" (message_cards.POSITIONS).
  position: str = Field(default="middle", max_length=10)

  # "Retain verse": with an own message, the card keeps the verse too, the message "above" or "below" it
  # (message_cards.MESSAGE_PLACES); None for the message alone.
  message_place: str | None = Field(default=None, max_length=5)

  def verse_style(self) -> VerseStyle:
    return VerseStyle(self.face, self.bold, self.italic, self.size, self.color)


class CardPreviewRequest(CardStyleRequest):
  translation: str = Field(max_length=20)
  book: int = Field(ge=1, le=66)
  chapter: int = Field(ge=1, le=150)
  verse: int = Field(ge=1, le=176)
  # The last verse of a range (in the same chapter); None for one verse.
  end_verse: int | None = Field(default=None, ge=1, le=176)
  # How the words are lined up: "center" (the start), "left" or "right".
  align: str = Field(default="center", max_length=8)
  # The card's shape: "portrait" (the start) or "landscape" (message_cards.ORIENTATIONS).
  orientation: str = Field(default="portrait", max_length=10)
  background: str = Field(max_length=60)
  # "Add my own message": its words take the place of the verse's on the card.
  message: str | None = MESSAGE_FIELD


@app.post("/day-card/custom")
def day_card_custom_with_message(body: CardPreviewRequest, request: Request):
  """The card as the card maker asks for it: with the verse's font, style, size and color, or with the visitor's own
  message in place of the verse's words (too long for a query string)."""
  try:
    return custom_cards.preview(
      body.translation, body.book, body.chapter, body.verse, body.background, body.message, body.end_verse, body.verse_style(), body.align,
      card_maker_id(request, body.background), body.orientation, body.position, body.message_place,
    )
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/card-recipients")
def card_recipients(request: Request):
  """The site users a logged-in member may send a card to, by name only."""
  user = require_user(request, "Please log in to send a card.")
  return {"recipients": custom_cards.recipients(user["id"])}


class CardSendRequest(CardStyleRequest):
  # The card drawn from a verse and background, or saved_card_id: one of the member's saved cards as it was kept.
  translation: str | None = Field(default=None, max_length=20)
  book: int | None = Field(default=None, ge=1, le=66)
  chapter: int | None = Field(default=None, ge=1, le=150)
  verse: int | None = Field(default=None, ge=1, le=176)
  end_verse: int | None = Field(default=None, ge=1, le=176)
  # How the words are lined up: "center" (the start), "left" or "right".
  align: str = Field(default="center", max_length=8)
  # The card's shape: "portrait" (the start) or "landscape" (message_cards.ORIENTATIONS).
  orientation: str = Field(default="portrait", max_length=10)
  background: str | None = Field(default=None, max_length=60)
  recipient_id: int | None = None
  email: str | None = Field(default=None, max_length=320)
  saved_card_id: int | None = None
  # With saved_card_id: the video made of that card goes instead of its picture.
  send_video: bool = False
  # The saved card being edited (My cards' Edit): the card sent replaces it.
  card_id: int | None = None
  # "Add my own message": its words take the place of the verse's on the card.
  message: str | None = MESSAGE_FIELD
  # When to send it (with its offset from UTC), and the sender's time zone; left out, or now, it goes at once.
  send_at: datetime | None = None
  # "Send me a copy": to the sender's own confirmed address, when the card goes.
  send_copy: bool = False
  timezone: str | None = Field(default=None, max_length=64)


@app.post("/day-card/send")
def day_card_send(body: CardSendRequest, request: Request):
  """Sends the card to a site user (as they chose: email, text or both) or to an email address, now or at a later
  time (scheduled_cards.py). Logged in only."""
  user = require_user(request, "Please log in to send a card.")
  try:
    if body.saved_card_id is None and None in (body.translation, body.book, body.chapter, body.verse, body.background):
      raise custom_cards.CardProblem("Choose a verse and a background.")
    choices = {
      "translation": body.translation, "book": body.book, "chapter": body.chapter, "verse": body.verse, "end_verse": body.end_verse,
      "background_id": body.background, "recipient_id": body.recipient_id, "email_address": body.email,
      "saved_card_id": body.saved_card_id, "editing_card_id": body.card_id, "message_html": body.message,
      "style": body.verse_style(), "align": body.align, "orientation": body.orientation, "position": body.position, "message_place": body.message_place,
      "send_video": body.send_video, "send_copy": body.send_copy,
    }
    later = scheduled_cards.later_moment(body.send_at)
    if later is not None:
      return scheduled_cards.schedule(user, later, body.timezone, **choices)
    return custom_cards.send(user, **choices)
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


# --- My cards (saved_cards.py, added 2026-11-26) ---------------------------------------------------------------


class CardSaveRequest(CardStyleRequest):
  translation: str = Field(max_length=20)
  book: int = Field(ge=1, le=66)
  chapter: int = Field(ge=1, le=150)
  verse: int = Field(ge=1, le=176)
  # The last verse of a range (in the same chapter); None for one verse.
  end_verse: int | None = Field(default=None, ge=1, le=176)
  # How the words are lined up: "center" (the start), "left" or "right".
  align: str = Field(default="center", max_length=8)
  # The card's shape: "portrait" (the start) or "landscape" (message_cards.ORIENTATIONS).
  orientation: str = Field(default="portrait", max_length=10)
  background: str = Field(max_length=60)
  card_id: int | None = None
  message: str | None = MESSAGE_FIELD
  # "Save a Copy": a new card, the others left as they are (card_id is then not used).
  as_copy: bool = False


@app.post("/saved-cards")
def saved_cards_save(body: CardSaveRequest, request: Request):
  """Keeps a card on the member's My cards (the page calls it when they download one); card_id replaces that
  saved card (Edit), and as_copy makes a new one beside it."""
  user = require_user(request, "Please log in to keep your cards.")
  try:
    return {
      "card": custom_cards.save(
        user["id"], body.translation, body.book, body.chapter, body.verse, body.background, body.card_id, body.message,
        body.end_verse, body.verse_style(), body.align, body.orientation, body.position, body.message_place,
        body.as_copy,
      )
    }
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/messages/unread")
def unread_messages(request: Request, timezone: str = ""):
  """The logged-in member's unread messages from the administrators (member_messages.py), newest first, marked read
  as they are handed over: the banner shows them once. First come the notices of their own day in timezone (the
  browser's), their appointments and scheduled tasks (day_notices.py)."""
  user = require_user(request, "Please log in to see your messages.")
  return {"messages": day_notices.take_unseen(user["id"], timezone) + member_messages.take_unread(user["id"])}


@app.get("/messages")
def my_messages(request: Request, timezone: str = ""):
  """The notices of the logged-in member's own day, then every message they were sent (My messages)."""
  user = require_user(request, "Please log in to see your messages.")
  return {"messages": day_notices.all_of_today(user["id"], timezone) + member_messages.all_messages(user["id"])}


@app.get("/scheduled-tasks/mine")
def my_scheduled_tasks(request: Request):
  """The logged-in member's own scheduled tasks (My schedule): upcoming and the last 60 days."""
  user = require_user(request, "Please log in to see your scheduled tasks.")
  return scheduled_tasks.member_tasks(user["id"])


def _led_day(on_date: str) -> date:
  try:
    return date.fromisoformat(on_date)
  except ValueError:
    raise HTTPException(status_code=404, detail="That person was not found.")


@app.get("/scheduled-tasks/led-people/{person_id}")
def led_person(person_id: int, task_id: int, on_date: str, request: Request):
  """A group or team leader clicks a name in their groups' section of My schedule: that person's name, email address,
  phone and note on the task that date (led_schedule.person_details). 404 for anyone not listed there for them."""
  user = require_user(request, "Please log in to see your scheduled tasks.")
  try:
    details = led_schedule.person_details(user["id"], person_id, task_id, _led_day(on_date))
  except led_schedule.PersonProblem as problem:
    raise HTTPException(status_code=404, detail=str(problem))
  return JSONResponse(details, headers={"Cache-Control": "private, no-store"})


@app.get("/scheduled-tasks/led-people/{person_id}/picture")
def led_person_picture(person_id: int, task_id: int, on_date: str, request: Request):
  """Their picture, by the admin lists' rules (the Planning Center photo, fetched when first asked for and kept,
  else the head shot); for the same people as led_person."""
  user = require_user(request, "Please log in to see your scheduled tasks.")
  try:
    found = led_schedule.person_picture(user["id"], person_id, task_id, _led_day(on_date))
  except led_schedule.PersonProblem as problem:
    raise HTTPException(status_code=404, detail=str(problem))
  return FileResponse(found["path"], media_type=found["media_type"], headers={
    "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
  })


@app.get("/my-groups-and-teams")
def my_groups_and_teams(request: Request):
  """My groups/teams: the names of the groups and teams the logged-in member is in or leads (groups_and_teams.py)."""
  user = require_user(request, "Please log in to see your groups and teams.")
  return JSONResponse({"groups": groups_and_teams.list_groups(user["id"])}, headers={"Cache-Control": "private, no-store"})


@app.get("/my-groups-and-teams/{group_id}/members")
def my_group_members(group_id: int, request: Request):
  """The members of a group or team, with their details: only for its leader, 404 for anyone else."""
  user = require_user(request, "Please log in to see your groups and teams.")
  try:
    members = groups_and_teams.list_members(user["id"], group_id)
  except groups_and_teams.GroupNotFound as problem:
    raise HTTPException(status_code=404, detail=str(problem))
  return JSONResponse({"members": members}, headers={"Cache-Control": "private, no-store"})


@app.get("/my-groups-and-teams/{group_id}/members/{member_id}/picture")
def my_group_member_picture(group_id: int, member_id: int, request: Request):
  """The full picture of someone in a group or team: only for its leader, 404 for anyone else."""
  user = require_user(request, "Please log in to see your groups and teams.")
  try:
    found = groups_and_teams.member_picture(user["id"], group_id, member_id)
  except groups_and_teams.GroupNotFound as problem:
    raise HTTPException(status_code=404, detail=str(problem))
  return FileResponse(found["path"], media_type=found["media_type"], headers={
    "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
  })


@app.post("/scheduled-tasks/mine/planning-center")
def import_planning_center_schedule(request: Request):
  """Import from Planning Center (planning_center_schedule.py): copies the member's coming Planning Center schedule
  into My schedule, skipping items already there. Answers the counts and the member's tasks again."""
  user = require_user(request, "Please log in to import your schedule.")
  try:
    counts = planning_center_schedule.import_schedule(user["id"])
  except planning_center_schedule.ImportProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {**counts, **scheduled_tasks.member_tasks(user["id"])}


class TaskRequest(BaseModel):
  task_id: int
  on_date: str = Field(max_length=10)
  # Optional, from the page: {"text": ...} (or {"html": ...}); cleaned like any scheduled task's note.
  note: dict | None = None


@app.get("/scheduled-tasks/offered")
def offered_scheduled_tasks(request: Request):
  """The tasks a member of a group may ask for, with their free dates in the next two months."""
  user = require_user(request, "Please log in to ask for a task.")
  return member_task_requests.offered(user["id"])


@app.post("/scheduled-tasks/mine")
def request_scheduled_task(body: TaskRequest, request: Request, background: BackgroundTasks):
  """The member asks for a task on a date: added unconfirmed, and their group leader is emailed (after answering)."""
  user = require_user(request, "Please log in to ask for a task.")
  try:
    added = member_task_requests.request_task(user["id"], body.task_id, body.on_date, note=body.note)
  except member_task_requests.RequestProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  background.add_task(member_task_requests.tell_leaders, added["notice"])
  return scheduled_tasks.member_tasks(user["id"])


class TaskNote(BaseModel):
  # From the editor: {"html": ...} (or {"text": ...}); cleaned like the note an administrator writes.
  note: dict | None = None


@app.patch("/scheduled-tasks/mine/{scheduled_id}")
def note_scheduled_task(scheduled_id: int, body: TaskNote, request: Request):
  """The member changes the note on one of their own coming tasks (nothing else changes, nobody is told)."""
  user = require_user(request, "Please log in to change your tasks.")
  try:
    member_task_requests.save_note(user["id"], scheduled_id, body.note)
  except member_task_requests.RequestProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return scheduled_tasks.member_tasks(user["id"])


@app.delete("/scheduled-tasks/mine/{scheduled_id}")
def withdraw_scheduled_task(scheduled_id: int, request: Request, background: BackgroundTasks):
  """The member takes themselves off one of their own coming tasks; their group leader is emailed."""
  user = require_user(request, "Please log in to change your tasks.")
  try:
    removed = member_task_requests.withdraw(user["id"], scheduled_id)
  except member_task_requests.RequestProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  background.add_task(member_task_requests.tell_leaders, removed["notice"])
  return scheduled_tasks.member_tasks(user["id"])


@app.delete("/scheduled-tasks/mine/planning-center/{item_id}")
def withdraw_planning_center_item(item_id: int, request: Request, background: BackgroundTasks):
  """The member takes themselves off one of their coming items imported from Planning Center: off the plan in
  Planning Center and off My schedule; the leader of a site team tied to it is emailed."""
  user = require_user(request, "Please log in to change your tasks.")
  try:
    removed = member_task_requests.withdraw_planning_center(user["id"], item_id)
  except member_task_requests.RequestProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  if removed["notice"]["leaders"]:
    background.add_task(member_task_requests.tell_leaders, removed["notice"])
  return scheduled_tasks.member_tasks(user["id"])


# --- Appointments (the members' scheduler, appointments.py) -------------------------------------------------


class AppointmentRequest(BaseModel):
  title: str = Field(default="", max_length=1000)
  date: str = Field(default="", max_length=10)
  time: str = Field(default="", max_length=5)
  timezone: str = Field(default="", max_length=64)
  duration_minutes: int = 60
  reminder_minutes: int | None = None
  # From the editor: {"html": ...}.
  note: dict | None = None
  # [{"id", "required"}] each.
  people: list[dict] = Field(default_factory=list, max_length=500)
  groups: list[dict] = Field(default_factory=list, max_length=100)
  # The files sent first through /appointment-uploads: [{"upload", "name"}].
  files: list[dict] = Field(default_factory=list, max_length=10)


class AppointmentAnswer(BaseModel):
  confirm: bool


class AppointmentProposal(BaseModel):
  date: str = Field(default="", max_length=10)
  time: str = Field(default="", max_length=5)
  timezone: str = Field(default="", max_length=64)
  message: str = Field(default="", max_length=2000)


class ProposalAnswer(BaseModel):
  accept: bool


def _appointment_problem(problem: "appointments.AppointmentProblem"):
  return HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/appointments")
def appointments_list(request: Request):
  """The logged-in member's appointments (organized, invited, past), the people and groups they may invite."""
  user = require_user(request, "Please log in to see your appointments.")
  return {
    **appointments.overview(user["id"]),
    "people": appointments.people(user["id"]),
    "groups": appointments.groups(user["id"]),
    # Nothing of Planning Center while its token is not saved (the owner's rule, 2026-12-19).
    "planning_center_events": (planning_center_group_events.member_events(user["id"])
                               if planning_center.is_configured() else []),
  }


@app.post("/appointments/planning-center")
def import_planning_center_events(request: Request):
  """Import from Planning Center on My appointments (planning_center_group_events.py): copies the coming events of
  the member's Planning Center groups, skipping events already there. Answers the counts and the events again."""
  user = require_user(request, "Please log in to import your groups' events.")
  try:
    counts = planning_center_group_events.import_events(user["id"])
  except planning_center_group_events.ImportProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {**counts, "planning_center_events": planning_center_group_events.member_events(user["id"])}


@app.post("/appointments")
def appointments_create(body: AppointmentRequest, request: Request, background: BackgroundTasks):
  """Makes an appointment; everyone invited is told after the answer."""
  user = require_user(request, "Please log in to make an appointment.")
  try:
    appointment_id = appointments.create(user["id"], body.model_dump())
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  background.add_task(appointments.send_invitations, appointment_id)
  return {"id": appointment_id, **appointments.overview(user["id"])}


# --- The site-help chatbot (site_help_chat.py) -----------------------------------------------------------


class SiteHelpQuestion(BaseModel):
  question: str = Field(default="", max_length=2000)
  # The conversation so far, from the page: [{"role": "visitor" | "assistant", "text"}].
  history: list[dict] = Field(default_factory=list, max_length=20)


@app.post("/site-help-chat")
def site_help_chat_answer(body: SiteHelpQuestion, request: Request):
  """Answers a question about using the site, and nothing else, from the Help page (Gemini). Anyone may ask, up to
  a daily limit (their account, else their address)."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
  visitor = f"user:{user['id']}" if user else f"address:{forwarded or (request.client.host if request.client else 'unknown')}"
  try:
    return {"answer": site_help_chat.answer(body.question, body.history, visitor)}
  except site_help_chat.ChatProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.post("/appointment-uploads")
async def appointment_upload(request: Request, upload: str = Query("", max_length=40), part: int = Query(0, ge=0, le=100)):
  """One part of a file to attach to an appointment (the page sends each file in parts under nginx's 1 MB limit).
  Answers {"upload", "size"}; the appointment then names the upload."""
  user = await run_in_threadpool(require_user, request, "Please log in to attach files.")
  data = await request.body()
  try:
    return await run_in_threadpool(appointments.upload_part, user["id"], upload, part, data)
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)


def _attached_file(found: dict) -> FileResponse:
  return FileResponse(
    found["path"], media_type=found["media_type"], filename=found["name"],
    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
  )


@app.get("/appointments/{appointment_id}/files/{file_id}")
def appointment_file(appointment_id: int, file_id: int, request: Request):
  """A file attached to an appointment, for its organizer and the people invited."""
  user = require_user(request, "Please log in to open the file.")
  try:
    return _attached_file(appointments.file_for_member(user["id"], appointment_id, file_id))
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)


@app.get("/appointment-file")
def appointment_file_by_link(token: str = Query("", max_length=100), file: int = Query(0)):
  """A file attached to an appointment, through an invitation's link (no login; that invitation's files only)."""
  try:
    return _attached_file(appointments.file_by_token(token, file))
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)


def _calendar_response(found: dict) -> Response:
  return Response(
    found["text"], media_type="text/calendar; charset=utf-8",
    headers={"Content-Disposition": f'attachment; filename="{found["name"]}"', "Cache-Control": "private, no-store",
             "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"},
  )


@app.get("/appointments/{appointment_id}/calendar.ics")
def appointment_calendar(appointment_id: int, request: Request):
  """The appointment as a calendar file, for its organizer and the people invited."""
  user = require_user(request, "Please log in to add it to your calendar.")
  try:
    return _calendar_response(appointments.calendar_for_member(user["id"], appointment_id))
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)


@app.get("/appointment-calendar")
def appointment_calendar_by_link(token: str = Query("", max_length=100)):
  """The calendar file through an invitation's link (no login; that invitation's appointment only)."""
  try:
    return _calendar_response(appointments.calendar_by_token(token))
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)


@app.post("/appointments/availability")
def appointments_availability(body: AppointmentRequest, request: Request):
  """Who of the organizer and the people chosen already has an appointment then or a scheduled task that day (a
  warning on the form; names and reasons only)."""
  user = require_user(request, "Please log in to make an appointment.")
  return appointments.availability(user["id"], body.model_dump())


@app.delete("/appointments/{appointment_id}")
def appointments_cancel(appointment_id: int, request: Request, background: BackgroundTasks):
  """The organizer cancels one of their coming appointments; everyone who had not declined is told."""
  user = require_user(request, "Please log in to change your appointments.")
  try:
    appointments.cancel(user["id"], appointment_id)
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  background.add_task(appointments.tell_cancelled, appointment_id)
  return appointments.overview(user["id"])


class AppointmentNewTime(BaseModel):
  date: str = Field(default="", max_length=10)
  time: str = Field(default="", max_length=5)
  timezone: str = Field(default="", max_length=64)
  # The note from the editor ({"html"}), changed with the time; left out keeps it.
  note: dict | None = None


@app.put("/appointments/{appointment_id}/time")
def appointments_change_time(appointment_id: int, body: AppointmentNewTime, request: Request, background: BackgroundTasks):
  """The organizer moves one of their coming appointments; everyone is asked about the new time (after answering)."""
  user = require_user(request, "Please log in to change your appointments.")
  try:
    appointments.change_time(user["id"], appointment_id, body.model_dump())
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  background.add_task(appointments.send_invitations, appointment_id, True)
  return appointments.overview(user["id"])


@app.put("/appointment-invitations/{invitation_id}")
def appointments_answer(invitation_id: int, body: AppointmentAnswer, request: Request, background: BackgroundTasks):
  """The member confirms or declines one of their invitations; the organizer is told when the answer changed."""
  user = require_user(request, "Please log in to answer.")
  try:
    result = appointments.answer(user["id"], invitation_id, body.confirm)
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  if result["changed"]:
    background.add_task(appointments.tell_organizer, invitation_id)
  return appointments.overview(user["id"])


@app.post("/appointment-invitations/{invitation_id}/proposals")
def appointments_propose(invitation_id: int, body: AppointmentProposal, request: Request, background: BackgroundTasks):
  """An invitee proposes another time; the organizer is told, with Accept and Decline links."""
  user = require_user(request, "Please log in to propose another time.")
  try:
    proposal_id = appointments.propose(user["id"], invitation_id, body.model_dump())
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  background.add_task(appointments.tell_proposal, proposal_id)
  return appointments.overview(user["id"])


@app.put("/appointment-proposals/{proposal_id}")
def appointments_answer_proposal(proposal_id: int, body: ProposalAnswer, request: Request, background: BackgroundTasks):
  """The organizer accepts or declines a proposed time on the page."""
  user = require_user(request, "Please log in to answer.")
  try:
    appointments.answer_proposal(user["id"], proposal_id, body.accept)
  except appointments.AppointmentProblem as problem:
    raise _appointment_problem(problem)
  background.add_task(appointments.tell_proposal_answer, proposal_id)
  return appointments.overview(user["id"])


# The links in the emails and texts (no login; open while Login required is on). A GET only shows a small page with a
# button, because mail scanners open every link; the button's POST answers. The token is in the address, so the page
# is kept from caches and from the Referer of any link on it.
_LINK_PAGE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex"}


def _link_page(make_page, status_code: int = 200) -> HTMLResponse:
  try:
    content = make_page()
  except appointments.AppointmentProblem as problem:
    return HTMLResponse(appointments.problem_page(problem), status_code=problem.status_code, headers=_LINK_PAGE_HEADERS)
  return HTMLResponse(content, status_code=status_code, headers=_LINK_PAGE_HEADERS)


@app.get("/appointment-answer")
def appointment_answer_page(token: str = Query("", max_length=100), answer: str = Query("", max_length=10)):
  if answer == "reschedule":
    return _link_page(lambda: appointments.reschedule_page(token))
  chosen = answer if answer in ("confirm", "decline") else None
  return _link_page(lambda: appointments.invitation_page(token, chosen))


@app.post("/appointment-answer")
async def appointment_answer_by_link(request: Request, background: BackgroundTasks, token: str = Query("", max_length=100), answer: str = Query("", max_length=10)):
  if answer in ("confirm", "decline", "reschedule") and await run_in_threadpool(appointments.is_organizer_token, token):
    # The organizer's copy: the same pages, but its buttons answer for nobody.
    return await run_in_threadpool(_link_page, lambda: appointments.organizer_copy_page(token))
  if answer == "reschedule":
    # The proposal form's fields (application/x-www-form-urlencoded), read here so no form package is needed.
    from urllib.parse import parse_qs
    body = (await request.body())[:8000].decode("utf-8", "replace")
    fields = {key: values[0] for key, values in parse_qs(body).items() if key in ("date", "time", "timezone", "message")}

    def propose_it():
      try:
        proposal_id = appointments.propose_by_token(token, fields)
      except appointments.AppointmentProblem as problem:
        if problem.status_code == 404 or str(problem).startswith("This appointment"):
          raise
        return appointments.reschedule_page(token, str(problem), fields)
      background.add_task(appointments.tell_proposal, proposal_id)
      return appointments.reschedule_sent_page(token)

    return await run_in_threadpool(_link_page, propose_it)
  return await run_in_threadpool(_answer_invitation_by_link, background, token, answer)


def _answer_invitation_by_link(background: BackgroundTasks, token: str, answer: str):
  if answer not in ("confirm", "decline"):
    return _link_page(lambda: appointments.invitation_page(token, None))

  def answer_it():
    result = appointments.answer_by_token(token, answer == "confirm")
    if result["changed"]:
      background.add_task(appointments.tell_organizer, result["invitation_id"])
    return appointments.invitation_answered_page(result, token)

  return _link_page(answer_it)


@app.get("/appointment-proposal")
def appointment_proposal_page(token: str = Query("", max_length=100), answer: str = Query("", max_length=10)):
  chosen = answer if answer in ("accept", "decline") else None
  return _link_page(lambda: appointments.proposal_page(token, chosen))


@app.post("/appointment-proposal")
def appointment_proposal_by_link(background: BackgroundTasks, token: str = Query("", max_length=100), answer: str = Query("", max_length=10)):
  if answer not in ("accept", "decline"):
    return _link_page(lambda: appointments.proposal_page(token, None))

  def answer_it():
    result = appointments.answer_proposal_by_token(token, answer == "accept")
    background.add_task(appointments.tell_proposal_answer, result["proposal_id"])
    return appointments.proposal_answered_page(result)

  return _link_page(answer_it)


@app.get("/saved-cards")
def saved_cards_list(request: Request):
  user = require_user(request, "Please log in to see your cards.")
  return {"cards": saved_cards.list_cards(user["id"])}


@app.get("/saved-cards/{card_id}/{size}")
def saved_cards_picture(card_id: int, size: str, request: Request):
  """A saved card's picture ("image") or thumbnail, to its own member only."""
  user = require_user(request, "Please log in to see your cards.")
  if size not in ("image", "thumbnail"):
    raise HTTPException(status_code=404, detail="Not found.")
  try:
    path = saved_cards.card_file(user["id"], card_id, thumbnail=size == "thumbnail")
  except saved_cards.SavedCardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return FileResponse(
    path, media_type="image/jpeg",
    headers={"Cache-Control": "private, max-age=31536000", "X-Content-Type-Options": "nosniff"},
  )


@app.delete("/saved-cards/{card_id}")
def saved_cards_delete(card_id: int, request: Request):
  user = require_user(request, "Please log in to see your cards.")
  try:
    saved_cards.delete(user["id"], card_id)
  except saved_cards.SavedCardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": card_id}


@app.get("/scheduled-cards")
def scheduled_cards_list(request: Request):
  """The member's cards waiting to be sent, and those that went or failed lately (scheduled_cards.py), and the cards
  their groups' scheduled messages will carry (group_cards.py)."""
  user = require_user(request, "Please log in to see your cards.")
  return {"cards": scheduled_cards.list_scheduled(user["id"]), "group_cards": group_cards.list_scheduled(user["id"])}


@app.get("/scheduled-group-cards/{schedule_id}/thumbnail")
def scheduled_group_cards_thumbnail(schedule_id: int, request: Request):
  user = require_user(request, "Please log in to see your cards.")
  try:
    path = group_cards.thumbnail(user["id"], schedule_id)
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return FileResponse(
    path, media_type="image/jpeg",
    headers={"Cache-Control": "private, max-age=31536000", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/scheduled-cards/{scheduled_id}/thumbnail")
def scheduled_cards_thumbnail(scheduled_id: int, request: Request):
  user = require_user(request, "Please log in to see your cards.")
  try:
    path = scheduled_cards.thumbnail(user["id"], scheduled_id)
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return FileResponse(
    path, media_type="image/jpeg",
    headers={"Cache-Control": "private, max-age=31536000", "X-Content-Type-Options": "nosniff"},
  )


@app.delete("/scheduled-cards/{scheduled_id}")
def scheduled_cards_cancel(scheduled_id: int, request: Request):
  """Cancels a waiting card, or takes one that went or failed off the list. Answers the list."""
  user = require_user(request, "Please log in to see your cards.")
  try:
    scheduled_cards.cancel(user["id"], scheduled_id)
  except custom_cards.CardProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"cards": scheduled_cards.list_scheduled(user["id"])}


class FilledForm(BaseModel):
  data: dict


class DoneForm(BaseModel):
  done: bool


class ChangedForm(FilledForm):
  # The version of the form that was opened (my_forms.working_on_form), so two people never overwrite each other.
  version: str


@app.get("/my-forms")
def my_forms_list(request: Request):
  """My forms (my_forms.py): the API forms the logged-in member may download (those open to All or kept to a group
  they are in), and the forms they sent in."""
  user = require_user(request, "Please log in to see your forms.")
  answer = my_forms.my_forms(user["id"])
  # Nothing of Planning Center while its token is not saved (the owner's rule, 2026-12-19).
  has_planning_center = planning_center.is_configured()
  answer["planning_center_forms"] = planning_center_forms.offered(user["id"]) if has_planning_center else []
  answer["planning_center_sent"] = planning_center_forms.sends(user["id"]) if has_planning_center else []
  return answer


def _planning_center_form_error(problem: planning_center_forms.FormsProblem) -> HTTPException:
  if problem.not_found:
    return HTTPException(status_code=404, detail=str(problem))
  if problem.status is not None and problem.status != 422:
    return HTTPException(status_code=502, detail=str(problem))
  return HTTPException(status_code=422, detail=str(problem))


@app.get("/my-forms/planning-center/{form_id}/fields")
def my_planning_center_form_fields(form_id: str, request: Request):
  """A Planning Center form offered to the member (planning_center_forms.py), with its questions to fill in."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return planning_center_forms.fields(user["id"], form_id)
  except planning_center_forms.FormsProblem as problem:
    raise _planning_center_form_error(problem)


@app.post("/my-forms/planning-center/{form_id}/send")
def my_planning_center_form_send(form_id: str, filled: FilledForm, request: Request):
  """Sends the member's answers to a Planning Center form straight to Planning Center."""
  user = require_user(request, "Please log in to send in a form.")
  try:
    return planning_center_forms.send(user["id"], form_id, filled.data)
  except planning_center_forms.FormsProblem as problem:
    raise _planning_center_form_error(problem)


@app.get("/my-forms/planning-center/sent/{send_id}")
def my_planning_center_form_sent(send_id: int, request: Request):
  """One Planning Center form the member sent, with its answers read back from Planning Center."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return planning_center_forms.sent_answers(user["id"], send_id)
  except planning_center_forms.FormsProblem as problem:
    raise _planning_center_form_error(problem)


@app.get("/my-forms/{form_id}/fields")
def my_forms_fields(form_id: str, request: Request):
  """A form offered to the member, with its fields laid out to fill in on the site."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return my_forms.fields(user["id"], form_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.get("/my-forms/{form_id}/pdf")
def my_forms_template_pdf(form_id: str, request: Request):
  """A form offered to the member, as its PDF, to be shown and filled in on the page."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    content, file_name = my_forms.template_pdf(user["id"], form_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))
  return Response(content, media_type="application/pdf", headers={
    "Content-Disposition": f'inline; filename="{file_name}"', "Cache-Control": "private, no-store",
  })


@app.post("/my-forms/{form_id}/fill")
def my_forms_fill(form_id: str, filled: FilledForm, request: Request):
  """A form filled in on the site."""
  user = require_user(request, "Please log in to send in a form.")
  try:
    return my_forms.fill(user["id"], form_id, filled.data)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.get("/my-forms/submissions/{submission_id}")
def my_forms_submission(submission_id: int, request: Request):
  """One of the member's own submitted forms with its values, read only."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return my_forms.submission(user["id"], submission_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.get("/my-forms/submissions/{submission_id}/pdf")
def my_forms_submission_pdf(submission_id: int, request: Request):
  """One of the member's own submitted forms as its filled-in PDF, to view."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    content, file_name = my_forms.submission_pdf(user["id"], submission_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))
  return Response(content, media_type="application/pdf", headers={
    "Content-Disposition": f'inline; filename="{file_name}"', "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  })


@app.get("/my-forms/working-on/{submission_id}")
def my_forms_working_on(submission_id: int, request: Request):
  """A form sent in that is sent to this member (Forms I am working on), with its answers."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return my_forms.working_on_submission(user["id"], submission_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.get("/my-forms/working-on/{submission_id}/form")
def my_forms_working_on_form(submission_id: int, request: Request):
  """A form sent to this member, with its fields, to change on the site."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    return my_forms.working_on_form(user["id"], submission_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.get("/my-forms/working-on/{submission_id}/pdf")
def my_forms_working_on_pdf(submission_id: int, request: Request, edit: bool = False):
  """A form sent to this member as its filled-in PDF: to view, or (edit) with every box open, to change on the page."""
  user = require_user(request, "Please log in to see your forms.")
  try:
    read = my_forms.working_on_edit_pdf if edit else my_forms.working_on_pdf
    content, file_name = read(user["id"], submission_id)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))
  return Response(content, media_type="application/pdf", headers={
    "Content-Disposition": f'inline; filename="{file_name}"', "Cache-Control": "private, no-store",
    "X-Content-Type-Options": "nosniff",
  })


@app.put("/my-forms/working-on/{submission_id}")
def my_forms_working_on_save(submission_id: int, filled: ChangedForm, request: Request):
  """Keeps this member's changes to a form sent to them, on this site only (never sent to Planning Center)."""
  user = require_user(request, "Please log in to change a form.")
  try:
    return my_forms.save_working_on(user["id"], submission_id, filled.data, filled.version)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))


@app.put("/my-forms/working-on/{submission_id}/done")
def my_forms_working_on_done(submission_id: int, done: DoneForm, request: Request):
  """Moves a form sent to this member to the finished ones, or back."""
  user = require_user(request, "Please log in to change a form.")
  try:
    my_forms.set_done(user["id"], submission_id, done.done)
  except api_forms.FormProblem as problem:
    raise HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem))
  return {"done": done.done}


@app.get("/prayer-chain")
def prayer_chain(request: Request, response: Response):
  """The Prayer Chain's requests, read from Planning Center (2026-12-22): only for a member it confirms is on the
  Prayer Chain and whose account's prayer flag is on (planning_center_prayers.py). Kept nowhere, browsers included. They are shown
  among the Prayer Wall's own; anyone else gets an empty list, never a sign that there is something to see."""
  response.headers["Cache-Control"] = "no-store"
  user = require_user(request, "Please log in.")
  try:
    return {"requests": planning_center_prayers.requests(user["id"])}
  except planning_center_prayers.PrayerProblem as problem:
    if problem.status != 403:
      logging.getLogger("planning_center_prayers").warning("Prayer Chain requests not shown: %s", problem)
    return {"requests": []}


@app.get("/team-songs")
def team_songs_library(request: Request):
  """Team songs (2026-12-20): the Planning Center songs, for a member of a team that may view them."""
  user = require_user(request, "Please log in to see the songs.")
  try:
    return team_songs.library(user["id"])
  except team_songs.TeamSongsProblem as problem:
    raise HTTPException(status_code=problem.status, detail=str(problem))


@app.get("/team-songs/plans/{plan_id}")
def team_songs_of_plan(plan_id: str, request: Request):
  """The songs of one plan the member is scheduled on, in a team that may view songs (Songs on My schedule;
  2026-12-21)."""
  user = require_user(request, "Please log in to see the songs.")
  try:
    return team_songs.plan_library(user["id"], plan_id)
  except team_songs.TeamSongsProblem as problem:
    raise HTTPException(status_code=problem.status, detail=str(problem))


@app.get("/team-songs/items/{key}")
def team_songs_item(key: str, request: Request):
  """One song item or plan file, to view or play in the page (never offered as a download)."""
  user = require_user(request, "Please log in to see the songs.")
  try:
    path, media_type = team_songs.open_item(user["id"], key)
  except team_songs.TeamSongsProblem as problem:
    raise HTTPException(status_code=problem.status, detail=str(problem))
  return FileResponse(path, media_type=media_type, headers={
    "Content-Disposition": "inline", "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox", "Referrer-Policy": "no-referrer",
  })


@app.get("/search-maps")
def search_the_maps(
  query: str = Query(min_length=1, max_length=500),
  match_mode: Literal["all", "any", "phrase"] = "all",
  page: int = Query(default=1, ge=1, le=1000),
  per_page: int = Query(default=25, ge=1, le=100),
):
  try:
    return search_maps(query, match_mode, page, per_page)
  except ValueError as error:
    raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/devotional-contents")
def devotional_contents(devotional: str = Query(min_length=1, max_length=60)):
  result = get_devotional_contents(devotional)
  if result is None:
    raise HTTPException(status_code=404, detail="That devotional was not found.")
  return result


@app.get("/devotional-unit")
def devotional_unit(
  devotional: str = Query(min_length=1, max_length=60),
  # Section 0 is a preface or prologue (the Summa's, or an uploaded book's).
  section: int = Query(ge=0, le=99),
  unit: int = Query(ge=1, le=999),
):
  result = get_devotional_unit(devotional, section, unit)
  if result is None:
    raise HTTPException(status_code=404, detail="That day or chapter was not found.")
  return result


@app.get("/site-settings")
def site_settings(site: str | None = Query(default=None, max_length=40)):
  """The site title and copyright line that the pages show, and the address of each icon an administrator
  replaced (header_icon, tab_icon; null for the site's own). Nothing private is ever in this answer.

  site: the marker a site address adds (?site=community, site_brands.py): its name, tagline, welcome paragraph,
  footer line and icons take the place of the site's own where it has them, and "site" says which brand it is."""
  # The YouVersion App Key is meant to be used in the browser by YouVersion's web SDK (frontend/src/youversion).
  return {
    **site_brands.branded_settings({**get_public_settings(), **site_icons.public_paths()}, site),
    "youversion_app_key": service_settings.get_setting("youversion_app_key") or None,
    # Log in with Planning Center is set up (its OAuth application's Client ID and Secret are saved), and so is the
    # Personal Access Token: without the token nothing of Planning Center shows (the owner's rule, 2026-12-19).
    "planning_center_login": planning_center_login.is_configured() and planning_center.is_configured(),
    # Import from Planning Center on My schedule can run (the Personal Access Token is saved).
    "planning_center_schedule": planning_center_schedule.is_available(),
  }


@app.get("/library-image/{name}")
def library_image(name: str):
  """A picture from a PDF or Word upload (document_import.py). Its name comes from its contents, so it never
  changes and can be cached for a year."""
  found = document_import.image_file(name)
  if found is None:
    raise HTTPException(status_code=404, detail="There is no such picture.")
  path, media_type = found
  return FileResponse(
    path, media_type=media_type,
    headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/editor-image/{name}")
def editor_image(name: str):
  """A picture put in a notice, an email or another text with the admin editors' Image button (editor_images.py). No
  login: the people reading an email have none. Its name comes from its contents, so it can be cached for a year."""
  found = editor_images.image_file(name)
  if found is None:
    raise HTTPException(status_code=404, detail="There is no such picture.")
  path, media_type = found
  return FileResponse(
    path, media_type=media_type,
    headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/library-page/{document}/{page}.webp")
def library_page(document: str, page: str):
  """A page of a PDF kept with "Preserve original pages" (document_import.py). Its folder is named from the PDF's
  contents, so a page never changes and can be cached for a year."""
  path = document_import.page_image_file(document, page)
  if path is None:
    raise HTTPException(status_code=404, detail="There is no such page.")
  return FileResponse(
    path, media_type="image/webp",
    headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
  )


@app.get("/kindle-books")
def kindle_books_index():
  """The published Kindle books (Read other books): title, author, the Kindle link and the cover's address."""
  return {"books": kindle_books.list_public_books()}


@app.get("/kindle-book-cover/{book_id}")
def kindle_book_cover(book_id: int):
  """A published Kindle book's picture (PNG, JPEG, WebP or GIF only). Cached for a month: the page adds ?v=, which
  changes when the picture is replaced."""
  found = kindle_books.cover_file(book_id)
  if found is None:
    raise HTTPException(status_code=404, detail="That book has no picture.")
  path, media_type = found
  return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=2592000", "X-Content-Type-Options": "nosniff"})


@app.get("/site-icon/{kind}")
def site_icon(kind: str, site: str | None = Query(default=None, max_length=40)):
  """An icon uploaded on the Site settings screen, or with site=<marker> one uploaded for that site address on the
  Site addresses page. Cached for a month: the page adds ?v= with its version, which changes when it is replaced.
  An SVG opened on its own cannot run anything (the sandbox policy)."""
  if kind not in site_icons.KINDS:
    raise HTTPException(status_code=404, detail="There is no such icon.")
  if site is not None and not site_brands.MARKER.match(site):
    raise HTTPException(status_code=404, detail="There is no such icon.")
  found = site_icons.current(kind, site)
  if found is None:
    raise HTTPException(status_code=404, detail="That icon has not been replaced.")
  path, media_type = found
  return FileResponse(
    path,
    media_type=media_type,
    headers={
      "Cache-Control": "public, max-age=2592000",
      "X-Content-Type-Options": "nosniff",
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    },
  )


@app.get("/contact-settings")
def contact_settings():
  """What the contact form needs to show itself: the public reCAPTCHA site key (empty when not set up)."""
  return {"recaptcha_site_key": get_recaptcha_site_key()}


class ContactRequest(BaseModel):
  name: str
  email: str
  phone: str = ""
  # The message as the editor (Quill) writes it: a little HTML, cleaned before use.
  message: str
  recaptcha_token: str = ""
  # "Send me a copy": only for a logged-in member, to their own confirmed address (never to the address typed, which
  # could be anyone's).
  send_copy: bool = False


@app.post("/contact")
def contact(request: ContactRequest, http_request: Request):
  """Checks the visitor and the message, then emails it with the server settings kept in Drupal."""
  forwarded = http_request.headers.get("x-forwarded-for", "").split(",")[0].strip()
  remote_address = forwarded or (http_request.client.host if http_request.client else None)
  try:
    values = check_message(request.name, request.email, request.phone, request.message)
    verify_recaptcha(request.recaptcha_token, remote_address)
    member = user_for_token(http_request.cookies.get(SESSION_COOKIE)) if request.send_copy else None
    copied = send_contact_message(values, member["email"] if member and member["email"] and member["email_verified"] else "")
  except ContactProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  except MailUnavailable as problem:
    logging.getLogger("contact").error("Contact message not sent: %s", problem)
    raise HTTPException(
      status_code=502,
      detail="Your message could not be sent right now. Please try again later.",
    )
  return {"sent": True, "copied": bool(copied)}


SESSION_COOKIE = "session"


class RegisterRequest(BaseModel):
  # An email address, or "" to set up the account with a cell phone number instead (phone; 2026-11-17).
  email: str = ""
  password: str
  password_confirmation: str
  first_name: str = ""
  last_name: str = ""
  # Optional; they may then log in with it (accounts.check_username; asked for on the form since 2026-12-03).
  username: str = Field(default="", max_length=100)
  phone: str = ""
  # The phone is a cell number (sms.py). How notices reach the member: "Send via Email", "Send via SMS" (one or
  # both; texts need a cell number, and ticking SMS is the consent to texts).
  phone_is_cell: bool = False
  send_via_email: bool = True
  send_via_sms: bool = False
  # Send Multimedia Messages: the verse a day and the devotionals as a picture (message_cards.py).
  send_multimedia: bool = False
  # A verse a day (verse_a_day.py): its time of day in the visitor's own time zone (an IANA name).
  verse_a_day: bool = False
  verse_time: str = "07:00"
  # The books its verses come from (the whole Bible when not given).
  verse_book_start: int | None = None
  verse_book_end: int | None = None
  verse_bible: str | None = Field(default=None, max_length=20)
  timezone: str = "UTC"


class LoginRequest(BaseModel):
  # What was typed in the login box: an email address, or the phone number of an account that logs in with it.
  email: str
  password: str


def start_session(response: Response, request: Request, token: str):
  """Puts the session token in a cookie that scripts cannot read (Secure when the visit is over HTTPS)."""
  is_secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
  response.set_cookie(
    SESSION_COOKIE,
    token,
    max_age=SESSION_DAYS * 24 * 60 * 60,
    httponly=True,
    secure=is_secure,
    samesite="lax",
    path="/",
  )


# The administrator's address for account requests, read from Drupal at most every 10 minutes (drush is slow).
ADDRESS_SECONDS = 600
_request_address = {"value": "", "read_at": None}


@app.get("/account/request-address")
def account_request_address():
  """While "Login required" is on (and so visitors cannot set up accounts), the address the log-in page offers for
  asking for one: the Contact email to address of the Site settings screen. Empty otherwise, or when none is set."""
  if not login_is_required():
    return {"email": ""}
  now = time.monotonic()
  if _request_address["read_at"] is None or now - _request_address["read_at"] > ADDRESS_SECONDS:
    _request_address["value"] = administrator_address()
    _request_address["read_at"] = now
  return {"email": _request_address["value"]}


@app.post("/account/register")
def account_register(body: RegisterRequest, request: Request, response: Response, background: BackgroundTasks):
  """Makes an account, emails a link to confirm the address (or, for an account set up with a phone number, texts a
  code to confirm it), and logs the visitor in. Refused while "Login required" is on: then only an administrator sets
  up accounts (Drupal Site users)."""
  if login_is_required():
    raise HTTPException(status_code=403, detail="New accounts are set up by the site's administrators. Please ask them for one.")
  if body.verse_a_day:
    # Checked before the account is made, so a bad time or zone does not leave half a sign-up.
    try:
      parse_time(body.verse_time)
      check_timezone(body.timezone)
      verse_a_day.check_book_range(body.verse_book_start, body.verse_book_end)
      verse_a_day.check_bible(body.verse_bible)
    except SubscriptionProblem as problem:
      raise HTTPException(status_code=problem.status_code, detail=str(problem))
  try:
    created = create_account(
      body.email, body.password, body.password_confirmation, body.first_name, body.last_name, body.phone,
      body.phone_is_cell, body.send_via_sms, body.send_via_email, body.send_multimedia, username=body.username,
    )
    user, token = log_in(body.email if created["email"] else body.phone, body.password)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  verification = start_verification(created["id"])
  if verification:
    background.add_task(send_verification_email, *verification)
  phone_code = start_phone_code(created["id"])
  if phone_code:
    background.add_task(send_phone_code, *phone_code)
  # A phone-only account gets its welcome text once its number is confirmed (account_confirm_phone).
  if created["sms_opt_in"] and created["email"]:
    background.add_task(sms.welcome_text, sms.texting_number(body.phone))
  if body.verse_a_day:
    verse_a_day.save_subscription(
      created["id"], body.verse_time, body.timezone, book_start=body.verse_book_start, book_end=body.verse_book_end,
      bible=body.verse_bible,
    )
  # The administrators chosen on Site users are emailed about it (new_account_emails; 2026-12-03).
  background.add_task(new_account_emails.notify, created["id"])
  start_session(response, request, token)
  return {"user": user}


class PhoneCodeRequest(BaseModel):
  code: str = Field(default="", max_length=20)


@app.post("/account/confirm-phone")
def account_confirm_phone(body: PhoneCodeRequest, request: Request, background: BackgroundTasks):
  """The logged-in member types the code texted to the phone their account logs in with. Wrong codes are counted
  (accounts.PHONE_CODE_ATTEMPTS). Once confirmed, texts can go to it (and the welcome text does, if they chose
  texts)."""
  user = require_user(request, "Please log in first.")
  try:
    confirmed = confirm_phone(user["id"], body.code)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  if confirmed["sms_opt_in"]:
    background.add_task(sms.welcome_text, sms.texting_number(confirmed["phone"]))
  return {"user": confirmed}


@app.post("/account/resend-phone-code")
def account_resend_phone_code(request: Request, background: BackgroundTasks):
  """Texts the logged-in member a new code for their phone (not more than one a minute)."""
  user = require_user(request, "Please log in first.")
  phone_code = start_phone_code(user["id"])
  if phone_code:
    background.add_task(send_phone_code, *phone_code)
  return {"sent": True}


class PhoneRequest(BaseModel):
  phone: str = Field(default="", max_length=200)
  phone_is_cell: bool = False
  send_via_email: bool = True
  send_via_sms: bool = False
  # Send Multimedia Messages; left as it is when not sent.
  send_multimedia: bool | None = None


@app.put("/account/phone")
def account_phone(body: PhoneRequest, request: Request, background: BackgroundTasks):
  """Changes the logged-in member's phone number and how their notices reach them, by email, text or both (the
  My account page). Turning texts on sends a welcome text that says how to stop."""
  user = require_user(request, "Please log in to change your account.")
  try:
    changed, welcome_number = update_phone(
      user["id"], body.phone, body.phone_is_cell, body.send_via_sms, body.send_via_email, body.send_multimedia
    )
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  if changed["logs_in_with_phone"] and not changed["phone_verified"]:
    # A new login number: confirmed again by a texted code; the welcome text waits for it.
    phone_code = start_phone_code(changed["id"])
    if phone_code:
      background.add_task(send_phone_code, *phone_code)
  elif welcome_number:
    background.add_task(sms.welcome_text, welcome_number)
  return {"user": changed}


class DetailsRequest(BaseModel):
  # YYYY-MM-DD, or "" for none.
  birthday: str = Field(default="", max_length=20)
  anniversary: str = Field(default="", max_length=20)
  # {street_line_1, street_line_2, city, state, zip, country_code}; null or all empty for none.
  address: dict[str, str] | None = None


@app.put("/account/details")
def account_details(body: DetailsRequest, request: Request):
  """The logged-in member's birthday, anniversary and address, for an account not connected to Planning Center
  (planning_center_details.set_by_hand; a connected account's come from Planning Center and are only shown)."""
  user = require_user(request, "Please log in to change your account.")
  try:
    planning_center_details.set_by_hand(user["id"], body.birthday, body.anniversary, body.address)
  except planning_center_details.DetailsProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"user": user_for_token(request.cookies.get(SESSION_COOKIE))}


class VerseSubscriptionRequest(BaseModel):
  # The time of day, such as "07:00", in the visitor's own time zone (an IANA name such as America/Chicago).
  send_time: str
  timezone: str
  # The books its verses come from, 1 to 66 (the whole Bible when not given).
  book_start: int | None = None
  book_end: int | None = None
  # The Bible it comes in: a site Bible's or a YouVersion Bible's code ('' or left out: the site's own, the BSB).
  bible: str | None = Field(default=None, max_length=20)


@app.get("/verse-subscription")
def verse_subscription_get(request: Request):
  """Whether the logged-in member gets a verse a day, and when (null when not)."""
  user = require_user(request, "Please log in to change your account.")
  return {"subscription": verse_a_day.get_subscription(user["id"])}


@app.put("/verse-subscription")
def verse_subscription_save(body: VerseSubscriptionRequest, request: Request):
  """Starts the verse a day, or changes its time."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"subscription": verse_a_day.save_subscription(
      user["id"], body.send_time, body.timezone, book_start=body.book_start, book_end=body.book_end, bible=body.bible,
    )}
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/verse-subscription")
def verse_subscription_delete(request: Request):
  user = require_user(request, "Please log in to change your account.")
  verse_a_day.delete_subscription(user["id"])
  return {"deleted": True}


@app.post("/sms/webhook")
async def sms_webhook(request: Request):
  """Telnyx calls this when someone replies to one of the site's texts: STOP turns their texts off, START back on,
  HELP gets an answer. Only webhooks signed by Telnyx are acted on."""
  body = await request.body()
  if not sms.verify_signature(body, request.headers.get("telnyx-signature-ed25519", ""), request.headers.get("telnyx-timestamp", "")):
    raise HTTPException(status_code=401, detail="Not signed by Telnyx.")
  # The database work is ordinary blocking code: run it off the event loop.
  return {"done": await run_in_threadpool(sms.handle_webhook, body)}


@app.post("/voice/webhook")
async def voice_webhook(request: Request):
  """Telnyx calls this with each event of a voice call (voice.py): answered, a key pressed, ended. Only webhooks
  signed by Telnyx (the texts' public key) are acted on."""
  body = await request.body()
  if not sms.verify_signature(body, request.headers.get("telnyx-signature-ed25519", ""), request.headers.get("telnyx-timestamp", "")):
    raise HTTPException(status_code=401, detail="Not signed by Telnyx.")
  return {"done": await run_in_threadpool(voice.handle_webhook, body)}


# Two-step login (two_step.py): the waiting browser's cookie, and the cookie of a browser it remembers.
TWO_STEP_COOKIE = "two_step"
DEVICE_COOKIE = "trusted_device"


def _set_cookie(response: Response, request: Request, name: str, value: str, seconds: int):
  is_secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
  response.set_cookie(name, value, max_age=seconds, httponly=True, secure=is_secure, samesite="lax", path="/")


@app.post("/account/login")
def account_login(body: LoginRequest, request: Request, response: Response):
  """Logs in, or, for an account with two-step login (two_step.py), answers {"two_step": {"ways": [...]}}: the
  page then asks how to send the link. Nothing is logged in until the link is confirmed."""
  try:
    user, token = log_in(body.email, body.password, request.cookies.get(DEVICE_COOKIE))
  except two_step.TwoStepNeeded as waiting:
    _set_cookie(response, request, TWO_STEP_COOKIE, waiting.wait_token, two_step.WAIT_MINUTES * 60)
    return {"user": None, "two_step": {"ways": waiting.ways, "minutes": two_step.WAIT_MINUTES}}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  start_session(response, request, token)
  return {"user": user}


class TwoStepSendRequest(BaseModel):
  way: str = Field(max_length=10)
  remember: bool = False


@app.post("/account/two-step/send")
def account_two_step_send(body: TwoStepSendRequest, request: Request, background: BackgroundTasks):
  """Sends the link of the login waiting in this browser, by email or text (sent after answering)."""
  try:
    way, destination, masked, link_token = two_step.send_link(request.cookies.get(TWO_STEP_COOKIE), body.way, body.remember)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  background.add_task(two_step.send_email_link if way == "email" else two_step.send_text_link, destination, link_token)
  return {"sent": True, "way": way, "to": masked}


@app.get("/account/two-step/status")
def account_two_step_status(request: Request, response: Response):
  """Asked by the waiting browser every few seconds: {"user": null} until the link is confirmed, then the user,
  with the session cookie (and the remembered-browser cookie when asked for)."""
  try:
    done = two_step.status(request.cookies.get(TWO_STEP_COOKIE))
  except AccountProblem as problem:
    # no-store on the refusal too: browsers may keep a 410 ("Gone") and answer later checks from it without asking,
    # which made a new login look expired at once (found 2026-12-01). The cookie is left for /account/login to replace.
    raise HTTPException(status_code=problem.status_code, detail=str(problem), headers={"Cache-Control": "no-store"})
  response.headers["Cache-Control"] = "no-store"
  if done is None:
    return {"user": None}
  user, session_token, device_token = done
  start_session(response, request, session_token)
  if device_token:
    _set_cookie(response, request, DEVICE_COOKIE, device_token, two_step.REMEMBER_DAYS * 24 * 60 * 60)
  response.delete_cookie(TWO_STEP_COOKIE, path="/")
  return {"user": user}


class TwoStepConfirmRequest(BaseModel):
  token: str = Field(max_length=200)


@app.post("/account/two-step/confirm")
def account_two_step_confirm(body: TwoStepConfirmRequest, request: Request, response: Response):
  """The "Yes, log me in" button on the page the link opens (any device): the waiting browser is then logged in.
  When the link was opened in that same browser (it holds the waiting login's cookie), it is logged in here and
  now, so the page can go straight to the welcome page; another device is not."""
  try:
    two_step.confirm(body.token)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  user = None
  wait_token = request.cookies.get(TWO_STEP_COOKIE)
  if wait_token:
    try:
      done = two_step.status(wait_token)
    except AccountProblem:
      done = None
    if done is not None:
      user, session_token, device_token = done
      start_session(response, request, session_token)
      if device_token:
        _set_cookie(response, request, DEVICE_COOKIE, device_token, two_step.REMEMBER_DAYS * 24 * 60 * 60)
      response.delete_cookie(TWO_STEP_COOKIE, path="/")
  return {"confirmed": True, "user": user}


class UsernameRequest(BaseModel):
  username: str = Field(default="", max_length=100)


@app.put("/account/username")
def account_username(body: UsernameRequest, request: Request):
  """The logged-in member chooses or changes the username they may log in with (My account; "" changes nothing)."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"user": accounts.set_username(user["id"], body.username)}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class DefaultBibleRequest(BaseModel):
  bible: str = Field(default="", max_length=40)


@app.put("/account/default-bible")
def account_default_bible(body: DefaultBibleRequest, request: Request):
  """The logged-in member's Default version: the Bible the site's Bible lists start on ("" for the site's own)."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"user": accounts.set_default_bible(user["id"], body.bible)}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class EncryptionPasswordRequest(BaseModel):
  # No max_length: FastAPI would echo a refused value, a password, in its error (as for the login password).
  password: str
  password_confirmation: str


@app.put("/account/encryption-password")
def account_encryption_password(body: EncryptionPasswordRequest, request: Request):
  """The logged-in member's encryption password for the form PDFs emailed to them (My account). Empty removes it."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"user": accounts.set_encryption_password(user["id"], body.password, body.password_confirmation)}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class ShareFaqQuestionsRequest(BaseModel):
  share: bool


@app.put("/account/share-faq-questions")
def account_share_faq_questions(body: ShareFaqQuestionsRequest, request: Request):
  """The logged-in member's Share my FAQ questions (the checkbox on My account)."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"user": accounts.set_share_faq_questions(user["id"], body.share)}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class TwoStepSettingRequest(BaseModel):
  enabled: bool


@app.put("/account/two-step")
def account_two_step_setting(body: TwoStepSettingRequest, request: Request):
  """The logged-in member turns two-step login on or off (the checkbox on My account)."""
  user = require_user(request, "Please log in to change your account.")
  try:
    return {"user": two_step.set_enabled(user["id"], body.enabled)}
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


PLANNING_CENTER_STATE_COOKIE = "planning_center_state"


def _back_to_site(path: str, result: str) -> RedirectResponse:
  """Back to a page of the site with the sign-in's result in the address (?planning-center=...), which the page
  reads and then takes out."""
  return RedirectResponse(sms.site_address(f"{path}?planning-center={result}"), status_code=303)


@app.get("/account/planning-center/start")
def planning_center_start(request: Request, purpose: str = "login"):
  """Log in with Planning Center (planning_center_login.py), or (purpose=connect, logged in) connect this account:
  sends the browser to Planning Center to sign in, with this browser's state in a cookie."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE)) if purpose == "connect" else None
  page = "/account" if purpose == "connect" else "/login"
  try:
    address, state = planning_center_login.begin(purpose, user["id"] if user else None)
  except planning_center_login.PlanningCenterLoginProblem as problem:
    return _back_to_site("/login" if problem.code == "log-in-first" else page, problem.code)
  response = RedirectResponse(address, status_code=303)
  _set_cookie(response, request, PLANNING_CENTER_STATE_COOKIE, state, planning_center_login.STATE_MINUTES * 60)
  return response


@app.get("/account/planning-center/return")
def planning_center_return(request: Request, state: str = "", code: str = "", error: str = ""):
  """Where Planning Center sends the member back (the callback address of the OAuth application)."""
  browser_state = request.cookies.get(PLANNING_CENTER_STATE_COOKIE)
  try:
    result = planning_center_login.finish(state, browser_state, "" if error else code, request.cookies.get(DEVICE_COOKIE))
  except two_step.TwoStepNeeded as waiting:
    response = _back_to_site("/login", "two-step")
    _set_cookie(response, request, TWO_STEP_COOKIE, waiting.wait_token, two_step.WAIT_MINUTES * 60)
  except planning_center_login.PlanningCenterLoginProblem as problem:
    response = _back_to_site("/account" if problem.purpose == "connect" else "/login", problem.code)
  else:
    if result["purpose"] == "connect":
      response = _back_to_site("/account", "connected")
    else:
      response = _back_to_site("/", "logged-in")
      start_session(response, request, result["token"])
  response.delete_cookie(PLANNING_CENTER_STATE_COOKIE, path="/")
  return response


@app.get("/account/planning-center/two-step")
def planning_center_two_step(request: Request):
  """The ways to send the two-step link of a Planning Center sign-in waiting in this browser ({ways, minutes})."""
  try:
    return two_step.pending(request.cookies.get(TWO_STEP_COOKIE))
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/account/planning-center")
def planning_center_disconnect(request: Request):
  """Disconnects the logged-in account from Planning Center (Log in with Planning Center then stops working for it)."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  if user is None:
    raise HTTPException(status_code=401, detail="Please log in.")
  return {"user": planning_center_login.disconnect_account(user["id"])}


@app.post("/account/logout")
def account_logout(request: Request, response: Response):
  log_out(request.cookies.get(SESSION_COOKIE))
  response.delete_cookie(SESSION_COOKIE, path="/")
  return {"user": None}


@app.get("/account/me")
def account_me(request: Request):
  """Who is logged in, or null. Logging in is never required; this only tells the page what to show."""
  return {"user": user_for_token(request.cookies.get(SESSION_COOKIE))}


@app.get("/account/head-shot")
def account_head_shot(request: Request):
  """The logged-in member's own head shot (head_shots.py). Nobody else is ever sent it."""
  user = require_user(request, "Please log in.")
  path = head_shots.path_for(user["id"])
  if not user.get("head_shot") or not path.is_file():
    raise HTTPException(status_code=404, detail="You have no picture.")
  # The address carries the version, so the browser may keep it; private, as it is one member's.
  return FileResponse(
    path, media_type="image/webp",
    headers={"Cache-Control": "private, max-age=31536000", "X-Content-Type-Options": "nosniff"},
  )


@app.put("/account/head-shot")
async def account_head_shot_save(request: Request):
  """A new head shot: the request body is the picture (the page shrinks it first, so it is under 1 MB)."""
  user = await run_in_threadpool(require_user, request, "Please log in.")
  body = await request.body()
  try:
    await run_in_threadpool(head_shots.save, user["id"], body)
  except head_shots.HeadShotProblem as problem:
    raise HTTPException(status_code=422, detail=str(problem))
  return {"user": await run_in_threadpool(user_for_token, request.cookies.get(SESSION_COOKIE))}


@app.delete("/account/head-shot")
def account_head_shot_remove(request: Request):
  """Takes the member's head shot away."""
  user = require_user(request, "Please log in.")
  head_shots.remove(user["id"])
  return {"user": user_for_token(request.cookies.get(SESSION_COOKIE))}


class PasswordChangeRequest(BaseModel):
  # No max_length here: a refused value would be echoed back in the error. change_password checks the lengths.
  current_password: str
  password: str
  password_confirmation: str


@app.post("/account/password")
def account_password(body: PasswordChangeRequest, request: Request):
  """The logged-in member changes their password (the My account page). Other devices are logged out; this
  one stays logged in. No password is logged or returned."""
  user = require_user(request, "Please log in to change your password.")
  try:
    change_password(
      user["id"],
      request.cookies.get(SESSION_COOKIE),
      body.current_password,
      body.password,
      body.password_confirmation,
      request.cookies.get(DEVICE_COOKIE),
    )
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"changed": True}


class CloseAccountRequest(BaseModel):
  # No max_length here: a refused value would be echoed back in the error. close_account checks the length.
  password: str


@app.post("/account/close")
def account_close(body: CloseAccountRequest, request: Request, response: Response, background: BackgroundTasks):
  """The logged-in member closes their own account (the My account page), after typing their password. Nothing is
  deleted: the account can no longer log in and gets no emails or texts. Every device is logged out (its sessions
  are removed) and this one's cookie is cleared. One short email says it was closed, and nothing is sent after."""
  user = require_user(request, "Please log in to close your account.")
  try:
    address = close_account(user["id"], body.password)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  response.delete_cookie(SESSION_COOKIE, path="/")
  if address:
    background.add_task(send_goodbye_email, address)
  return {"closed": True, "user": None}


class TokenRequest(BaseModel):
  token: str


class ForgotRequest(BaseModel):
  email: str


class ResetRequest(BaseModel):
  token: str
  password: str
  password_confirmation: str


@app.post("/account/verify")
def account_verify(body: TokenRequest, background: BackgroundTasks):
  """The link in the verification email. Now that the address is shown to be the member's, the account is connected
  to Planning Center when exactly one person there has its full name and this email address
  (planning_center_auto_connect; the owner's request, 2026-12-05)."""
  try:
    user_id = verify_email(body.token)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  background.add_task(planning_center_auto_connect.try_connect, user_id)
  return {"verified": True}


@app.post("/account/resend-verification")
def account_resend_verification(request: Request, background: BackgroundTasks):
  """Sends the logged-in visitor another link (not more than one a minute)."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  if user is None:
    raise HTTPException(status_code=401, detail="Please log in first.")
  verification = start_verification(user["id"])
  if verification:
    background.add_task(send_verification_email, *verification)
  return {"sent": True}


@app.post("/account/forgot-password")
def account_forgot_password(body: ForgotRequest, background: BackgroundTasks):
  """Emails a reset link if the address has an account. The answer is the same either way, and the email is
  sent after answering, so neither the words nor the time say whether the address has an account."""
  reset = start_password_reset(body.email)
  if reset:
    kind, target, token = reset
    # By email, or by text for an account that logs in with its phone.
    background.add_task(send_reset_email if kind == "email" else send_reset_text, target, token)
  return {"sent": True}


@app.post("/account/reset-password")
def account_reset_password(body: ResetRequest):
  try:
    reset_password(body.token, body.password, body.password_confirmation)
  except AccountProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"reset": True}


class NoteRequest(BaseModel):
  item_type: Literal["bible_verse", "commentary", "devotional"]
  source_code: str
  book_number: int | None = None
  chapter: int | None = None
  verse: int | None = None
  section: int | None = None
  unit: int | None = None
  # What the visitor wrote, as the editor (Quill) makes it: a little HTML, cleaned before it is kept.
  body: str


def require_user(request: Request, detail: str = "Please log in to use notes.") -> dict:
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  if user is None:
    raise HTTPException(status_code=401, detail=detail)
  return user


@app.post("/notes")
def notes_create(body: NoteRequest, request: Request):
  """Saves a note for the logged-in visitor."""
  user = require_user(request)
  try:
    return {"note": create_note(user["id"], **body.model_dump())}
  except NoteProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/notes")
def notes_list(
  request: Request,
  item_type: Literal["bible_verse", "commentary", "devotional", "map"] | None = None,
  source_code: str | None = None,
  book_number: int | None = None,
  chapter: int | None = None,
  verse: int | None = None,
  section: int | None = None,
  unit: int | None = None,
  query: str | None = Query(default=None, max_length=200),
  page: int = 1,
  per_page: int = 200,
):
  """One page of the logged-in visitor's own notes, newest first, with the total that match. Narrow it by
  kind (item_type), by item (the place as well) and by words in the text (query)."""
  user = require_user(request)
  try:
    return list_notes(user["id"], item_type, source_code, book_number, chapter, verse, section, unit, query, page, per_page)
  except NoteProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class NoteTextRequest(BaseModel):
  body: str


@app.put("/notes/{note_id}")
def notes_update(note_id: int, body: NoteTextRequest, request: Request):
  """Changes the text of one of the logged-in visitor's own notes."""
  user = require_user(request)
  try:
    return {"note": update_note(user["id"], note_id, body.body)}
  except NoteProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/notes/{note_id}")
def notes_delete(note_id: int, request: Request):
  user = require_user(request)
  try:
    delete_note(user["id"], note_id)
  except NoteProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


def maps_account(request: Request) -> dict:
  """The logged-in account, if an administrator allowed it notes, pins and routes on the maps (use_maps); else
  401 or 403."""
  user = require_user(request, "Please log in to add notes, pins and routes to maps.")
  if not user["use_maps"]:
    raise HTTPException(status_code=403, detail="Your account cannot add notes, pins and routes to maps.")
  return user


class MapMarkRequest(BaseModel):
  # note, pin or route (only when adding one: a change keeps the kind).
  kind: Literal["note", "pin", "route"] = "note"
  # A pin's place, from 0 to 1 across and down the map.
  x: float | None = None
  y: float | None = None
  # A route's points, [[x, y], ...], each from 0 to 1.
  points: list[list[float]] | None = Field(default=None, max_length=2000)
  name: str = Field(default="", max_length=1000)
  colour: str | None = Field(default=None, max_length=20)
  body: str = Field(default="", max_length=20000)
  # The email addresses of the members it is shared with (each another member allowed the maps); they see it
  # read-only with the author's name. Left out (null), a change keeps who it is shared with.
  shared_with: list[str] | None = Field(default=None, max_length=50)


@app.get("/maps/{map_id}/marks")
def map_marks_list(map_id: str, request: Request):
  """The logged-in member's own notes, pins and routes on a map, then those other members shared with them
  (read-only, with their names). Only members allowed the maps get any."""
  user = maps_account(request)
  try:
    return {"marks": list_marks(user["id"], map_id)}
  except MarkProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.post("/maps/{map_id}/marks")
def map_marks_create(map_id: str, body: MapMarkRequest, request: Request):
  user = maps_account(request)
  try:
    return {"mark": create_mark(user["id"], map_id, body.kind, body.model_dump())}
  except MarkProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.put("/map-marks/{mark_id}")
def map_marks_update(mark_id: int, body: MapMarkRequest, request: Request):
  """Changes one of the member's own marks; another member's is 404."""
  user = maps_account(request)
  try:
    return {"mark": update_mark(user["id"], mark_id, body.model_dump())}
  except MarkProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/map-marks/{mark_id}")
def map_marks_delete(mark_id: int, request: Request):
  user = maps_account(request)
  try:
    delete_mark(user["id"], mark_id)
  except MarkProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


class ConversationPostRequest(BaseModel):
  title: str = Field(max_length=1000)
  # Which board the new post goes on (a post never moves, so a change ignores it).
  board: str = Field(default="conversations", max_length=40)
  # What the member wrote, as the editor (Quill) makes it: a little HTML, cleaned before it is kept.
  body: str
  # The Prayer Wall choices (refused on Conversations): no name shown; only the author sees it; email it to the
  # prayer list (not with private).
  is_anonymous: bool = False
  is_private: bool = False
  email_to_prayer_list: bool = False
  # Conversations only (refused on the Prayer Wall): email each new reply by someone else to the author.
  email_replies: bool = False
  # Prayer Wall: "Email <group>" ("group") or "Email <group> leader" ("leader") for a group the member is in; sent
  # at once and makes the request private.
  share_with: str | None = Field(default=None, max_length=10)
  share_group_id: int | None = None
  # With share_with: "Send me a copy" of that email (nothing of it is kept).
  send_copy: bool = False
  # Conversations: a post to one member (direct_posts.py) instead of everyone; ignored on a change (it never moves).
  recipient_id: int | None = None
  # Conversations: a post to one of the member's groups (only its members see it); ignored on a change.
  to_group_id: int | None = None
  # With share_with "group" or to_group_id: only these members are emailed (ids from /my-groups; nothing of it is
  # kept); none given, everyone.
  member_ids: list[int] | None = Field(default=None, max_length=1000)


def conversations_account(request: Request) -> dict:
  """The logged-in account, if an administrator allowed it Conversations (use_conversations); else 401 or 403."""
  user = require_user(request, "Please log in to use Conversations.")
  if not user["use_conversations"]:
    raise HTTPException(status_code=403, detail="Your account cannot use Conversations.")
  return user


@app.get("/conversations/members")
def conversations_members(request: Request):
  """Who the member may send a post to (by name only): the others allowed to use Conversations."""
  user = conversations_account(request)
  return {"members": direct_posts.members(user["id"])}


def _direct_call(action):
  try:
    return action()
  except direct_posts.DirectPostProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


class MessageAnswerRequest(BaseModel):
  accept: bool


class MessageTokenAnswerRequest(BaseModel):
  token: str = Field(max_length=200)
  accept: bool


@app.get("/message-requests")
def message_requests(request: Request):
  """The logged-in member's waiting requests from people who would like to send them posts."""
  user = require_user(request, "Please log in.")
  return {"requests": direct_posts.requests_for(user["id"])}


@app.get("/message-permissions")
def message_permissions(request: Request):
  """Everyone who has asked to send the member posts, with the member's answer (My account)."""
  user = require_user(request, "Please log in.")
  return {"permissions": direct_posts.permissions_for(user["id"])}


@app.put("/message-permissions/{sender_id}")
def message_permission_answer(sender_id: int, body: MessageAnswerRequest, request: Request):
  """Accepts or declines posts from one sender, or changes the answer."""
  user = require_user(request, "Please log in.")
  return {"permission": _direct_call(lambda: direct_posts.answer(user["id"], sender_id, body.accept))}


@app.get("/message-request")
def message_request_by_link(token: str = ""):
  """The request a link in an email or text answers (no login needed: the link is the member's)."""
  return {"request": _direct_call(lambda: direct_posts.request_by_token(token))}


@app.post("/message-request")
def message_request_answer_by_link(body: MessageTokenAnswerRequest):
  return {"permission": _direct_call(lambda: direct_posts.answer_by_token(body.token, body.accept))}


@app.get("/conversations")
def conversations_list(
  request: Request,
  query: str | None = Query(default=None, max_length=200),
  mine: bool = False,
  page: int = 1,
  per_page: int = 10,
  board: str = Query(default="conversations", max_length=40),
):
  """One page of every member's posts on one board ("conversations", or "prayer" for the Prayer Wall), newest
  first, with the total that match; a post shows only on its own board. query keeps the posts with every word in the title, the text or
  the author's name; mine keeps the member's own.

  Anyone may read, with no login (the owner's choice, 2026-11-14); only a logged-in account with
  use_conversations may write, and only it sees its own posts as is_mine. can_post tells the page which."""
  user = user_for_token(request.cookies.get(SESSION_COOKIE))
  member = user if user is not None and user["use_conversations"] else None
  if mine and member is None:
    # "My posts" means nothing to a reader who cannot post.
    conversations_account(request)
  try:
    result = list_posts(member["id"] if member else 0, query, mine, page, per_page, board)
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {**result, "can_post": member is not None}


@app.get("/my-groups")
def my_groups_list(request: Request):
  """The groups the logged-in member is in, for the Prayer Wall's "Email <group>" choices."""
  user = require_user(request, "Please log in.")
  return {"groups": my_groups(user["id"])}


@app.post("/conversations")
def conversations_create(body: ConversationPostRequest, request: Request, background: BackgroundTasks):
  user = conversations_account(request)
  try:
    check_recipients(body.member_ids)
    post = create_post(
      user["id"], body.title, body.body, body.board, body.is_anonymous, body.is_private, body.email_to_prayer_list,
      body.email_replies, body.share_with, body.share_group_id, body.recipient_id, body.to_group_id,
    )
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  # A request for a group or its leader goes at once, after the answer (the page never waits for the mail server).
  if share_is_due(post["id"]):
    background.add_task(send_shared_request, post["id"], body.send_copy, body.member_ids)
  if post["recipient"]:
    # A post to one member: the first time, their request to accept or decline; once accepted, a note it came.
    background.add_task(direct_posts.notify_post, post["id"])
  elif post["to_group"]:
    # A post to a group: its members are told the way each chose (never Get Conversation Posts).
    background.add_task(notify_group_post, post["id"], member_ids=body.member_ids)
  else:
    # Accounts with Get Conversation Posts are emailed a new Conversations post (never a Prayer Wall one).
    background.add_task(send_new_post_emails, post["id"])
  return {"post": post}


@app.put("/conversations/{post_id}")
def conversations_update(post_id: int, body: ConversationPostRequest, request: Request, background: BackgroundTasks):
  """Changes one of the member's own posts; anyone else's is "not found". Choosing a group or its leader that it
  was not emailed to before emails it."""
  user = conversations_account(request)
  try:
    check_recipients(body.member_ids)
    post = update_post(
      user["id"], post_id, body.title, body.body, body.is_anonymous, body.is_private, body.email_to_prayer_list,
      body.email_replies, body.share_with, body.share_group_id,
    )
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  if share_is_due(post["id"]):
    background.add_task(send_shared_request, post["id"], body.send_copy, body.member_ids)
  return {"post": post}


class AnsweredRequest(BaseModel):
  answered: bool


@app.put("/conversations/{post_id}/answered")
def conversations_answered(post_id: int, body: AnsweredRequest, request: Request):
  """Marks one of the member's own Prayer Wall requests answered or not (a checkbox on the post, no editing)."""
  user = conversations_account(request)
  try:
    return {"post": set_answered(user["id"], post_id, body.answered)}
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/conversations/{post_id}")
def conversations_delete(post_id: int, request: Request):
  user = conversations_account(request)
  try:
    delete_post(user["id"], post_id)
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


class ConversationReplyRequest(BaseModel):
  # What the member wrote, as the editor (Quill) makes it: a little HTML, cleaned before it is kept.
  body: str


@app.post("/conversations/{post_id}/replies")
def conversations_reply(post_id: int, body: ConversationReplyRequest, request: Request, background: BackgroundTasks):
  """Adds the member's reply to any post. If the post's author asked for replies by email, it is sent after
  answering (so a slow mail server never holds up the page)."""
  user = conversations_account(request)
  try:
    reply = create_reply(user["id"], post_id, body.body)
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  background.add_task(send_reply_email, reply["id"])
  background.add_task(send_new_reply_emails, reply["id"])
  # On a post to one member, the other of the two is told (direct_posts.py).
  background.add_task(direct_posts.notify_reply, reply["id"])
  return {"reply": reply}


@app.put("/conversations/replies/{reply_id}")
def conversations_update_reply(reply_id: int, body: ConversationReplyRequest, request: Request):
  """Changes one of the member's own replies; anyone else's is "not found"."""
  user = conversations_account(request)
  try:
    return {"reply": update_reply(user["id"], reply_id, body.body)}
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/conversations/replies/{reply_id}")
def conversations_delete_reply(reply_id: int, request: Request):
  user = conversations_account(request)
  try:
    delete_reply(user["id"], reply_id)
  except ConversationProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


class PlaylistRequest(BaseModel):
  name: str = Field(max_length=1000)
  # The songs in the order they play, by id.
  song_ids: list[str] = Field(max_length=1000)


class ListSaveRequest(BaseModel):
  # A new list's name (when list_id is not given), or the list to add to.
  name: str = Field(default="", max_length=500)
  list_id: int | None = None
  # The ticked entries as the search showed them: kind, title, source, text and target (where to open it).
  items: list[dict] = Field(default_factory=list, max_length=200)


class ListRenameRequest(BaseModel):
  name: str = Field(max_length=500)


def _lists_call(work):
  try:
    return work()
  except saved_lists.ListProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.get("/lists")
def lists_index(request: Request):
  """The logged-in member's lists (My lists), most recently changed first, with how many entries each holds."""
  user = require_user(request, "Please log in to use lists.")
  return {"lists": saved_lists.list_lists(user["id"])}


# Export, import and sharing of My lists (2026-11-19). These come before /lists/{list_id}, whose number would not
# match "export".
IMPORT_BYTES = 20_000_000  # the owner's choice; nginx allows the same for this address (deploy/nginx)


class ListShareRequest(BaseModel):
  shared: bool


@app.get("/lists/export")
def lists_export(request: Request, list_id: int | None = None, playlist_id: int | None = None):
  """The member's lists and playlists (or one list, list_id, or one playlist, playlist_id) as a JSON file to download;
  Import on My lists reads it back."""
  user = require_user(request, "Please log in to use lists.")
  document = _lists_call(lambda: saved_lists.export_lists(user["id"], list_id, playlist_id))
  name = f"my-{'playlist' if playlist_id is not None else 'lists'}-{date.today().isoformat()}.json"
  return JSONResponse(document, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/lists/import")
async def lists_import(request: Request):
  """Adds the lists of an exported file (the request body is the file's JSON) as new lists."""
  user = await run_in_threadpool(require_user, request, "Please log in to use lists.")
  body = await request.body()
  if len(body) > IMPORT_BYTES:
    raise HTTPException(status_code=413, detail="That file is too large to import (at most 20 MB). Export fewer lists at a time.")
  try:
    document = json.loads(body)
  except ValueError:
    raise HTTPException(status_code=422, detail="That is not a lists file exported from this site.")
  return await run_in_threadpool(_lists_call, lambda: saved_lists.import_lists(user["id"], document))


@app.put("/lists/{list_id}/shared")
def lists_share(list_id: int, body: ListShareRequest, request: Request):
  """Shares one of the member's lists on Public lists, or stops (only accounts allowed share_lists may share)."""
  user = require_user(request, "Please log in to use lists.")
  return {"list": _lists_call(lambda: saved_lists.share_list(user, list_id, body.shared))}


@app.get("/public-lists")
def public_lists_index():
  """Every shared list (Public lists under Members): anyone who can use the site may read them."""
  return {"lists": saved_lists.list_public_lists()}


@app.get("/public-lists/{list_id}")
def public_lists_get(list_id: int):
  return {"list": _lists_call(lambda: saved_lists.get_public_list(list_id))}


@app.post("/public-lists/{list_id}/copy")
def public_lists_copy(list_id: int, request: Request):
  """Copy to My lists: the shared list becomes one of the logged-in member's own."""
  user = require_user(request, "Please log in to copy lists.")
  return {"list": _lists_call(lambda: saved_lists.copy_public_list(user["id"], list_id))}


@app.get("/lists/{list_id}")
def lists_get(list_id: int, request: Request):
  user = require_user(request, "Please log in to use lists.")
  return {"list": _lists_call(lambda: saved_lists.get_list(user["id"], list_id))}


@app.post("/lists")
def lists_save(body: ListSaveRequest, request: Request):
  """Saves ticked search results into a new list, or adds them to one of the member's lists."""
  user = require_user(request, "Please log in to use lists.")
  return _lists_call(lambda: saved_lists.save_items(user["id"], body.list_id, body.name, body.items))


@app.put("/lists/{list_id}")
def lists_rename(list_id: int, body: ListRenameRequest, request: Request):
  user = require_user(request, "Please log in to use lists.")
  return {"list": _lists_call(lambda: saved_lists.rename_list(user["id"], list_id, body.name))}


@app.delete("/lists/{list_id}")
def lists_delete(list_id: int, request: Request):
  user = require_user(request, "Please log in to use lists.")
  _lists_call(lambda: saved_lists.delete_list(user["id"], list_id))
  return {"deleted": True}


@app.delete("/lists/{list_id}/items/{item_id}")
def lists_remove_item(list_id: int, item_id: int, request: Request):
  user = require_user(request, "Please log in to use lists.")
  return {"list": _lists_call(lambda: saved_lists.remove_item(user["id"], list_id, item_id))}


@app.post("/lists/{list_id}/note")
def lists_copy_to_note(list_id: int, request: Request):
  """Copy to notes: one note holding the whole list, on its first verse (or other entry that can carry a note)."""
  user = require_user(request, "Please log in to use lists.")
  return {"note": _lists_call(lambda: saved_lists.copy_to_note(user["id"], list_id))}


@app.get("/playlists")
def playlists_list(request: Request):
  """The logged-in visitor's own playlists by name, each with its published songs in order."""
  user = require_user(request, "Please log in to use playlists.")
  return {"playlists": list_playlists(user["id"])}


@app.post("/playlists")
def playlists_save(body: PlaylistRequest, request: Request):
  """Saves songs as a playlist of the logged-in visitor; a name already used (in any case) is replaced."""
  user = require_user(request, "Please log in to use playlists.")
  try:
    playlist, replaced = save_playlist(user["id"], body.name, body.song_ids)
  except PlaylistProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"playlist": playlist, "replaced": replaced}


@app.delete("/playlists/{playlist_id}")
def playlists_delete(playlist_id: int, request: Request):
  user = require_user(request, "Please log in to use playlists.")
  try:
    delete_playlist(user["id"], playlist_id)
  except PlaylistProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


def _playlists_call(work):
  try:
    return work()
  except PlaylistProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.put("/playlists/{playlist_id}/shared")
def playlists_share(playlist_id: int, body: ListShareRequest, request: Request):
  """Shares one of the visitor's playlists on Public lists, or stops (only accounts allowed share_lists may share)."""
  user = require_user(request, "Please log in to use playlists.")
  return {"playlist": _playlists_call(lambda: share_playlist(user, playlist_id, body.shared))}


@app.get("/public-playlists")
def public_playlists_index():
  """Every shared playlist (on Public lists under Members): anyone who can use the site may see and play them."""
  return {"playlists": list_public_playlists()}


@app.get("/public-playlists/{playlist_id}")
def public_playlists_get(playlist_id: int):
  return {"playlist": _playlists_call(lambda: get_public_playlist(playlist_id))}


@app.post("/public-playlists/{playlist_id}/copy")
def public_playlists_copy(playlist_id: int, request: Request):
  """Copy to my playlists: the shared playlist becomes one of the logged-in visitor's own."""
  user = require_user(request, "Please log in to copy playlists.")
  return {"playlist": _playlists_call(lambda: copy_public_playlist(user["id"], playlist_id))}


class SubscriptionRequest(BaseModel):
  # The time of day, such as "07:00", in the visitor's own time zone (an IANA name such as America/Chicago).
  send_time: str
  timezone: str
  # For a devotional with chapters: the chapter to start with (the first when not given).
  start_section: int | None = None
  start_unit: int | None = None


@app.get("/devotional-subscriptions")
def subscriptions_list(request: Request):
  """The devotionals the logged-in visitor gets by email each day."""
  user = require_user(request)
  return {"subscriptions": list_subscriptions(user["id"])}


@app.put("/devotional-subscriptions/{devotional_id}")
def subscriptions_save(devotional_id: str, body: SubscriptionRequest, request: Request):
  """Starts the daily email of a devotional, or changes its time (needs a confirmed email address)."""
  user = require_user(request)
  try:
    return {
      "subscription": save_subscription(
        user["id"], devotional_id, body.send_time, body.timezone, body.start_section, body.start_unit
      )
    }
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/devotional-subscriptions/{devotional_id}")
def subscriptions_delete(devotional_id: str, request: Request):
  user = require_user(request)
  try:
    delete_subscription(user["id"], devotional_id)
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


class PrayerListSubscriptionRequest(BaseModel):
  # The day of the week (0 Monday to 6 Sunday) and time of day, such as "07:00", in the visitor's own time zone
  # (an IANA name such as America/Chicago).
  send_weekday: int = 0
  send_time: str
  timezone: str


@app.get("/prayer-list-subscription")
def prayer_list_get(request: Request):
  """Whether the logged-in visitor gets the weekly prayer list email, and when (null when not)."""
  user = require_user(request, "Please log in to get the prayer list by email.")
  return {"subscription": prayer_list.get_subscription(user["id"])}


@app.put("/prayer-list-subscription")
def prayer_list_save(body: PrayerListSubscriptionRequest, request: Request):
  """Starts the weekly prayer list email, or changes its day and time (needs a confirmed email address)."""
  user = require_user(request, "Please log in to get the prayer list by email.")
  try:
    return {"subscription": prayer_list.save_subscription(user["id"], body.send_weekday, body.send_time, body.timezone)}
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))


@app.delete("/prayer-list-subscription")
def prayer_list_delete(request: Request):
  user = require_user(request, "Please log in to get the prayer list by email.")
  try:
    prayer_list.delete_subscription(user["id"])
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
  return {"deleted": True}


@app.post("/subscriptions/unsubscribe")
def subscriptions_unsubscribe(token: str = Query(max_length=100)):
  """The link in every devotional email: stops that one subscription, with no login. Mail programs call it
  too (one-click unsubscribe), which is why the token is in the address."""
  try:
    stopped = unsubscribe(token)
    # devotional: what was stopped (its name); message: the sentence the stop page shows.
    return {"devotional": stopped["name"], "message": stopped["message"]}
  except SubscriptionProblem as problem:
    raise HTTPException(status_code=problem.status_code, detail=str(problem))
