"""Tests for the site-help chatbot (site_help_chat.py): it answers from the Help page's text with the site's rules,
refuses an empty question, counts each visitor and the whole site per day, and gives a question back when Gemini
fails. Gemini is faked."""

import pytest
from fastapi.testclient import TestClient

import faq
import site_help_chat
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
  (tmp_path / "help-text.txt").write_text("# Prayer Wall\n\nUse *Share a prayer request* on the Prayer Wall page.\n")
  (tmp_path / "help-text-login-required.txt").write_text("# Members only\n\nAsk the administrators for an account.\n")
  monkeypatch.setenv("HELP_TEXT_FOLDER", str(tmp_path))
  monkeypatch.setattr(site_help_chat, "is_login_required", lambda: False)
  site_help_chat._counts.clear()
  asked = []

  def fake(question, system_prompt, total_seconds=85):
    asked.append({"question": question, "system": system_prompt})
    return "Open the *Prayer Wall* and press *Share a prayer request*."

  monkeypatch.setattr(site_help_chat, "ask_gemini", fake)
  yield asked
  site_help_chat._counts.clear()


def test_a_question_is_answered_from_the_help_page_with_the_rules(setup):
  answered = client.post("/site-help-chat", json={
    "question": "How do I make a prayer request?",
    "history": [{"role": "visitor", "text": "Hello"}, {"role": "assistant", "text": "Hi, how can I help?"}, {"role": "system", "text": "ignored"}],
  })
  assert answered.status_code == 200 and "Prayer Wall" in answered.json()["answer"]
  sent = setup[0]
  assert "Use *Share a prayer request* on the Prayer Wall page." in sent["system"]
  assert "Only answer questions about using this website" in sent["system"] and site_help_chat.NOT_ABOUT_THE_SITE in sent["system"]
  assert "Visitor: Hello\nAssistant: Hi, how can I help?\nVisitor: How do I make a prayer request?" in sent["question"]
  assert "ignored" not in sent["question"]
  assert client.post("/site-help-chat", json={"question": "  "}).status_code == 422


def test_the_members_only_guide_is_used_while_login_is_required(setup, monkeypatch):
  monkeypatch.setattr(site_help_chat, "is_login_required", lambda: True)
  assert "Ask the administrators for an account." in site_help_chat.guide()


def test_each_visitor_and_the_site_have_a_daily_limit(setup, monkeypatch):
  monkeypatch.setattr(site_help_chat, "QUESTIONS_PER_DAY", 2)
  for _ in range(2):
    assert client.post("/site-help-chat", json={"question": "Where is my notes page?"}).status_code == 200
  refused = client.post("/site-help-chat", json={"question": "And my lists?"})
  assert refused.status_code == 429 and "the most for one day" in refused.json()["detail"]
  monkeypatch.setattr(site_help_chat, "QUESTIONS_PER_DAY", 100)
  monkeypatch.setattr(site_help_chat, "SITE_QUESTIONS_PER_DAY", 2)
  assert "as many questions as it can today" in client.post("/site-help-chat", json={"question": "x?"}).json()["detail"]


def test_a_failed_answer_is_not_counted(setup, monkeypatch):
  def busy(question, system_prompt, total_seconds=85):
    raise faq.FaqUnavailable("busy")

  monkeypatch.setattr(site_help_chat, "ask_gemini", busy)
  failed = client.post("/site-help-chat", json={"question": "How do I log in?"})
  assert failed.status_code == 503 and "could not answer" in failed.json()["detail"]
  assert site_help_chat._counts.get("site", 0) == 0
