"""Embeddings made in the background after an upload or change (embed_later.py). Nothing is started for real."""

import embed_later


def test_an_item_is_embedded_in_the_background_only_when_it_can_be(monkeypatch, tmp_path):
  started = []
  monkeypatch.setattr(embed_later.subprocess, "Popen", lambda command, **options: started.append(command[2:]))
  monkeypatch.setattr(embed_later, "LOG_FOLDER", tmp_path)
  # The tests turn it off (conftest.py).
  assert embed_later.start("music", "amazing-god") is False
  monkeypatch.setenv("EMBED_AUTOMATICALLY", "on")
  monkeypatch.setenv("GEMINI_API_KEY", "")
  assert embed_later.start("music", "amazing-god") is False
  monkeypatch.setenv("GEMINI_API_KEY", "test-key")
  assert embed_later.start("music", "amazing-god") is True
  # An Other book is embedded with the devotionals.
  assert embed_later.start("book", "orthodoxy") is True
  assert embed_later.start("map", "jerusalem") is False and embed_later.start("music", "../etc") is False
  assert started == [["music", "--source=amazing-god"], ["devotional", "--source=orthodoxy"]]
  assert (tmp_path / "music-amazing-god.log").exists()
