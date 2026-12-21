"""Tests for the pictures of site users in the admin's lists (people_pictures.py). Pictures are made here with Pillow
and Planning Center is faked; the folders are temporary ones (conftest.py). Their own @people-pictures-test.example
accounts."""

import base64
import io

import pytest
from PIL import Image

import head_shots
import people_pictures
import planning_center
import planning_center_photos
import site_users
from search import connect
import pii_sql

DOMAIN = "people-pictures-test.example"
AVATAR = "https://avatars.planningcenteronline.com/uploads/person/123/abc.jpg"


@pytest.fixture(autouse=True)
def clean():
  def clear():
    with connect() as connection:
      pii_sql.delete_users(connection, f"%@{DOMAIN}")

  clear()
  yield
  clear()


def account(name: str, person_id: str | None = None) -> int:
  with connect() as connection:
    return pii_sql.insert_user(
      connection, email=f"{name}@{DOMAIN}", password_hash="x", first_name=name.title(),
      planning_center_person_id=person_id,
    )


def picture(colour=(200, 40, 40), kind="JPEG", size=(900, 600)) -> bytes:
  output = io.BytesIO()
  Image.new("RGB", size, colour).save(output, kind)
  return output.getvalue()


@pytest.fixture
def planning_center_faked(monkeypatch):
  """Planning Center set up, with person 123's avatar as `avatar["address"]`; counts the downloads."""
  avatar = {"address": AVATAR, "downloads": 0, "asked": 0}

  def get(path, **_):
    avatar["asked"] += 1
    return {"data": {"attributes": {"avatar": avatar["address"]}}}

  def download(address):
    avatar["downloads"] += 1
    return picture((20, 120, 200))

  monkeypatch.setattr(planning_center, "is_configured", lambda: True)
  monkeypatch.setattr(planning_center, "get", get)
  monkeypatch.setattr(planning_center_photos, "_download", download)
  return avatar


def test_small_pictures_are_made_once_from_the_head_shot():
  with_picture = account("ann")
  without = account("ben")
  head_shots.save(with_picture, picture())
  pictures = people_pictures.small([with_picture, without, "nonsense", -4])
  assert set(pictures) == {str(with_picture), str(without)}
  assert pictures[str(with_picture)]["photo"] is True
  data = pictures[str(with_picture)]["picture"]
  assert data.startswith("data:image/webp;base64,")
  with Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))) as small:
    assert small.size == (people_pictures.SMALL_SIZE, people_pictures.SMALL_SIZE)
  kept = list((head_shots.folder() / "small").glob(f"{with_picture}-*.webp"))
  assert len(kept) == 1
  assert pictures[str(without)] == {"picture": None, "photo": False}
  # A new head shot gives a new small picture, and the old one goes.
  head_shots.save(with_picture, picture((10, 200, 10)))
  assert people_pictures.small([with_picture])[str(with_picture)]["picture"] != data
  assert len(list((head_shots.folder() / "small").glob(f"{with_picture}-*.webp"))) == 1


def test_the_photo_is_the_head_shot_without_planning_center():
  user_id = account("cat", person_id="123")
  with pytest.raises(people_pictures.PictureProblem):
    people_pictures.photo(user_id)
  head_shots.save(user_id, picture())
  found = people_pictures.photo(user_id)
  assert found == {"path": str(head_shots.path_for(user_id)), "media_type": "image/webp"}


def test_the_planning_center_photo_is_fetched_once_and_kept(planning_center_faked):
  user_id = account("dan", person_id="123")
  assert people_pictures.small([user_id])[str(user_id)] == {"picture": None, "photo": True}
  found = people_pictures.photo(user_id)
  assert found["media_type"] == "image/jpeg"
  with Image.open(found["path"]) as kept:
    assert kept.size == (900, 600)
  assert people_pictures.photo(user_id) == found
  assert planning_center_faked["downloads"] == 1
  assert planning_center_faked["asked"] == 1
  # Looked up again after KEEP_DAYS, but fetched again only when the address changed.
  people_pictures._keep(user_id, AVATAR, None)
  record = people_pictures._record_path(user_id)
  record.write_text(record.read_text().replace('"checked_at": ', '"checked_at": 1, "old": '))
  people_pictures.photo(user_id)
  assert planning_center_faked["asked"] == 2
  assert planning_center_faked["downloads"] == 1


def test_a_stand_in_avatar_gives_the_head_shot(planning_center_faked):
  planning_center_faked["address"] = "https://people.planningcenteronline.com/static/no_photo_thumbnail.svg"
  user_id = account("eve", person_id="123")
  head_shots.save(user_id, picture())
  assert people_pictures.photo(user_id)["media_type"] == "image/webp"
  assert planning_center_faked["downloads"] == 0


def test_the_pictures_go_when_the_account_is_deleted(planning_center_faked):
  user_id = account("fay", person_id="123")
  head_shots.save(user_id, picture())
  people_pictures.small([user_id])
  people_pictures.photo(user_id)
  assert people_pictures._photo_path(user_id).is_file()
  site_users.delete_user(user_id)
  assert not people_pictures._photo_path(user_id).exists()
  assert not people_pictures._record_path(user_id).exists()
  assert not list((head_shots.folder() / "small").glob(f"{user_id}-*.webp"))
