"""Version 1.0 of the external API (external_api/__init__.py says how versions sit side by side).

Every request needs "Authorization: Bearer <token>", a token made on the Drupal "API tokens" page by an
administrator or Website administrator (api_tokens.py). Errors are {"detail": "..."} with the HTTP status.

  GET  /v1/me                              who the token belongs to
  GET  /v1/forms                           the form templates taking submissions
  GET  /v1/forms/{form_id}                 one template, with its fields
  GET  /v1/forms/{form_id}/template        the template's PDF
  POST /v1/forms/{form_id}/submissions     {"data": {"field": value, ...}} -> 201, the submission
  GET  /v1/forms/{form_id}/submissions     that form's submissions, newest first (?page=&per_page=), without data
  GET  /v1/submissions/{submission_id}     one submission with its data
  GET  /v1/submissions/{submission_id}/pdf the filled-in form as a PDF

With no token (public_router, public_forms.py), only for a template marked public:
  GET  /v1/public/forms/{form_id}/form.pdf     a copy of the form stamped with its own hidden id
  POST /v1/public/forms/{form_id}/submissions  the PDF's own Submit button: the PDF, XFDF, FDF or HTML form data,
                                               taken only from a copy downloaded above, once
  GET  /v1/public/forms/{form_id}/submissions  a short page saying what the address is for
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import api_forms
import api_tokens
import public_forms
from api_forms import FormProblem

logger = logging.getLogger(__name__)

VERSION = "1.0"


async def api_user(request: Request, response: Response, authorization: str | None = Header(default=None)) -> dict:
  """The token's owner, or a 401/403/503. Also sets the API-Version header on every answer."""
  response.headers["API-Version"] = VERSION
  try:
    return await run_in_threadpool(api_tokens.user_for_request, authorization)
  except api_tokens.NotAllowed as problem:
    headers = {"API-Version": VERSION}
    if problem.status == 401:
      headers["WWW-Authenticate"] = 'Bearer realm="api"'
    raise HTTPException(status_code=problem.status, detail=str(problem), headers=headers) from problem


router = APIRouter(prefix="/v1", tags=["API version 1.0"], dependencies=[Depends(api_user)])


def _problem(problem: FormProblem) -> HTTPException:
  return HTTPException(status_code=404 if problem.not_found else 422, detail=str(problem), headers={"API-Version": VERSION})


def _form(template: dict) -> dict:
  """A template as version 1 shows it: never the server's file names or who uploaded it."""
  return {
    "id": template["id"], "title": template["title"], "description": template["description"],
    "page_count": template["page_count"], "accepting_submissions": template["is_accepting"],
    "fields": [
      {key: field[key] for key in ("name", "type", "options", "multiline", "editable") if key in field}
      for field in template["fields"]
    ],
    "updated_at": template["updated_at"],
    "template_url": f"/v1/forms/{template['id']}/template",
  }


def _submission(submission: dict, with_data: bool = True) -> dict:
  answer = {
    "id": submission["id"], "form_id": submission["form_id"], "form_title": submission["form_title"],
    "submitted_by": submission["submitted_by"], "submitted_at": submission["submitted_at"],
    "pdf_url": f"/v1/submissions/{submission['id']}/pdf",
  }
  if with_data:
    answer["data"] = submission["data"]
  return answer


class SubmissionRequest(BaseModel):
  data: dict[str, Any]


@router.get("/me")
def me(user: dict = Depends(api_user)):
  return {"api_version": VERSION, "name": user["name"], "drupal_uid": user["drupal_uid"]}


@router.get("/forms")
def forms():
  return {"forms": [_form(template) for template in api_forms.list_templates(accepting_only=True)]}


@router.get("/forms/{form_id}")
def form(form_id: str):
  try:
    return _form(api_forms.get_template(form_id))
  except FormProblem as problem:
    raise _problem(problem) from problem


@router.get("/forms/{form_id}/template")
def form_template(form_id: str):
  try:
    path = api_forms.template_file(form_id)
  except FormProblem as problem:
    raise _problem(problem) from problem
  return FileResponse(path, media_type="application/pdf", filename=f"{form_id}.pdf", headers={
    "API-Version": VERSION, "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
  })


@router.post("/forms/{form_id}/submissions", status_code=201)
def submit(form_id: str, request: SubmissionRequest, user: dict = Depends(api_user)):
  try:
    return _submission(api_forms.submit(form_id, request.data, user["name"], user["token_id"]))
  except FormProblem as problem:
    raise _problem(problem) from problem


@router.get("/forms/{form_id}/submissions")
def form_submissions(form_id: str, page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=200)):
  try:
    api_forms.get_template(form_id)
  except FormProblem as problem:
    raise _problem(problem) from problem
  answer = api_forms.list_submissions(form_id, page, per_page)
  answer["submissions"] = [_submission(submission, with_data=False) for submission in answer["submissions"]]
  return answer


@router.get("/submissions/{submission_id}")
def submission(submission_id: int):
  try:
    return _submission(api_forms.get_submission(submission_id))
  except FormProblem as problem:
    raise _problem(problem) from problem


@router.get("/submissions/{submission_id}/pdf")
def submission_pdf(submission_id: int):
  try:
    content, file_name = api_forms.filled_pdf(submission_id)
  except FormProblem as problem:
    raise _problem(problem) from problem
  return Response(content, media_type="application/pdf", headers={
    "API-Version": VERSION, "Content-Disposition": f'attachment; filename="{file_name}"',
    "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
  })


# --- Without a token: forms sent in from the PDF's own Submit button (public_forms.py) ----------------------------

public_router = APIRouter(prefix="/v1/public", tags=["API version 1.0, no token"])
PUBLIC_HEADERS = {
  "API-Version": VERSION, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
  "X-Robots-Tag": "noindex",
}


def _sender_address(request: Request) -> str:
  """The sender's address, for the counts only. The last X-Forwarded-For entry is the one nginx added (earlier ones
  are whatever the sender wrote)."""
  forwarded = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
  if forwarded:
    return forwarded[-1]
  return request.client.host if request.client else "unknown"


@public_router.post("/forms/{form_id}/submissions")
async def public_submission(form_id: str, request: Request):
  content_type = request.headers.get("content-type", "")
  length = request.headers.get("content-length", "")
  kind = "fdf" if any(name in content_type.lower() for name in ("pdf", "fdf")) else "html"
  try:
    if length.isdigit() and int(length) > public_forms.MAX_BODY_BYTES:
      raise public_forms.PublicFormProblem("What was sent is too large.", status=413)
    body = await request.body()
    if body:
      kind = public_forms.kind_of(body, content_type)
    kind, result = await run_in_threadpool(public_forms.take, form_id, body, content_type, _sender_address(request))
    title, message, status = "Received", public_forms.thanks(result), 201 if result["submission_id"] else 200
  except public_forms.PublicFormProblem as problem:
    title, message, status = "Not sent", str(problem), problem.status
    # Why it was refused, never the answers: the PDF reader may not have shown the person its reply.
    logger.warning("A form sent in to %s was refused (%s): %s", form_id[:60], status, problem.log_reason)
  if kind in ("pdf", "fdf", "xfdf"):
    # A PDF reader shows the /Status of an FDF answer in a box, and nothing useful for an error status.
    return Response(public_forms.fdf_answer(message), media_type="application/vnd.fdf", headers=PUBLIC_HEADERS)
  return HTMLResponse(public_forms.html_answer(title, message), status_code=status, headers=PUBLIC_HEADERS)


@public_router.get("/forms/{form_id}/form.pdf")
def public_download(form_id: str, request: Request):
  try:
    content, file_name = public_forms.download(form_id, _sender_address(request),
                                               session_token=request.cookies.get("session"))
  except public_forms.PublicFormProblem as problem:
    title = {404: "Not found", 403: "Not for this account"}.get(problem.status, "Not now")
    return HTMLResponse(public_forms.html_answer(title, str(problem)),
                        status_code=problem.status, headers=PUBLIC_HEADERS)
  return Response(content, media_type="application/pdf", headers={
    **PUBLIC_HEADERS, "Content-Disposition": f'attachment; filename="{file_name}"',
  })


@public_router.get("/forms/{form_id}/submissions")
def public_submission_page(form_id: str):
  try:
    template = public_forms.public_template(form_id)
  except public_forms.PublicFormProblem as problem:
    return HTMLResponse(public_forms.html_answer("Not found", str(problem)), status_code=problem.status, headers=PUBLIC_HEADERS)
  return HTMLResponse(public_forms.html_answer(
    template["title"],
    "This address takes the form when it is sent from its PDF's Submit button. Download the form from "
    f"{api_forms.public_download_url(form_id)}, fill it in with Adobe Acrobat or Reader and press its Submit button.",
  ), headers=PUBLIC_HEADERS)
