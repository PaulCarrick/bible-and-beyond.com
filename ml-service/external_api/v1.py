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
"""

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import api_forms
import api_tokens
from api_forms import FormProblem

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
