"""Shared test set-up."""

import pytest


@pytest.fixture(autouse=True)
def no_saved_service_settings(tmp_path, monkeypatch):
  """Tests never read or write the real service settings file (the keys saved on the Site settings screen),
  so the keys come from the environment the tests set, as before."""
  monkeypatch.setenv("SERVICE_SETTINGS_FILE", str(tmp_path / "service_settings.json"))
  monkeypatch.setenv("WEBRTC_CREDENTIAL_FILE", str(tmp_path / "telnyx-webrtc.json"))
  monkeypatch.setenv("VOICEMAIL_FOLDER", str(tmp_path / "voicemail"))
  monkeypatch.setenv("AUDIO_BOOKS_FOLDER", str(tmp_path / "audio-books"))
  # No emails about new accounts (test_new_account_emails turns them on with the senders faked).
  monkeypatch.setenv("NEW_ACCOUNT_EMAILS", "off")
  # No emails about forms sent in (test_form_submission_emails turns them on with the senders faked).
  monkeypatch.setenv("FORM_SUBMISSION_EMAILS", "off")
  # No notes to members about their forms (test_my_forms turns them on with the senders faked).
  monkeypatch.setenv("FORM_RECEIPTS", "off")
  # No embeddings made in the background after an upload (embed_later.py).
  monkeypatch.setenv("EMBED_AUTOMATICALLY", "off")
  # No team sign-ups sent to Planning Center in the background (test_planning_center_signups calls process itself).
  monkeypatch.setenv("PLANNING_CENTER_SIGNUPS", "off")
  monkeypatch.setenv("PLANNING_CENTER_FORM_FORWARDING", "off")


@pytest.fixture(autouse=True)
def no_real_site_icons(tmp_path, monkeypatch):
  """Tests never read, replace or remove the real site icons (data/site-icons)."""
  monkeypatch.setenv("SITE_ICONS_FOLDER", str(tmp_path / "site-icons"))
  monkeypatch.setenv("KINDLE_COVERS_FOLDER", str(tmp_path / "kindle-covers"))
  monkeypatch.setenv("HEAD_SHOTS_FOLDER", str(tmp_path / "head-shots"))
  monkeypatch.setenv("PLANNING_CENTER_PHOTOS_FOLDER", str(tmp_path / "planning-center-photos"))
  monkeypatch.setenv("SAVED_CARDS_FOLDER", str(tmp_path / "saved-cards"))
  monkeypatch.setenv("CARD_PICTURES_FOLDER", str(tmp_path / "card-pictures"))
  monkeypatch.setenv("CARD_SONGS_FOLDER", str(tmp_path / "card-songs"))
  monkeypatch.setenv("CARD_VIDEOS_FOLDER", str(tmp_path / "card-videos"))
  monkeypatch.setenv("MESSAGE_FILES_FOLDER", str(tmp_path / "message-files"))


@pytest.fixture(autouse=True)
def no_real_library_images(tmp_path, monkeypatch):
  """Tests never write pictures of uploaded documents into the real data/library-images."""
  monkeypatch.setenv("LIBRARY_IMAGES_FOLDER", str(tmp_path / "library-images"))
  monkeypatch.setenv("EDITOR_IMAGES_FOLDER", str(tmp_path / "editor-images"))
  monkeypatch.setenv("LIBRARY_PAGES_FOLDER", str(tmp_path / "library-pages"))


@pytest.fixture(autouse=True)
def no_real_maps(tmp_path, monkeypatch):
  """Tests never write map files into the real data/maps."""
  monkeypatch.setenv("MAPS_FOLDER", str(tmp_path / "maps"))


@pytest.fixture(autouse=True)
def no_real_verse_images(tmp_path, monkeypatch):
  """Tests never write pictures into the real data/verse-images."""
  monkeypatch.setenv("VERSE_IMAGES_FOLDER", str(tmp_path / "verse-images"))
  monkeypatch.setenv("MESSAGE_CARDS_FOLDER", str(tmp_path / "message-cards"))


@pytest.fixture(autouse=True)
def no_real_api_forms(tmp_path, monkeypatch):
  """Tests never write form templates into the real data/api-forms."""
  monkeypatch.setenv("API_FORMS_FOLDER", str(tmp_path / "api-forms"))
