"""Encryption of email addresses and phone numbers in the Bible database (added 2026-12-01 at the owner's request).

Every email address and phone number the site keeps is stored encrypted: members' accounts (users.email, phone,
sms_number, login_phone), group contacts (group_members.email, phone), the copies of sent group emails
(group_message_copies.from_address, to_address, reply_to, bcc) and the leaders' addresses copied from Drupal
(member_groups.owner_email, admin_tasks.owner_email).

- encrypt() / decrypt(): AES-256-GCM with a random 12-byte nonce, so the same address encrypts differently every
  time. Stored as text, "pii1:" + base64(nonce + ciphertext + tag). None stays None.
- lookup(): a keyed fingerprint (HMAC-SHA256, its own key) of the normalized value, kept beside it in a *_lookup
  column, so an exact address or number can be found (logging in, "already in use", STOP replies) and kept unique
  without decrypting every row. normalize_email / the +15551234567 form of a number decide what is equal.

The two keys come from the environment (PII_ENCRYPTION_KEY, PII_LOOKUP_KEY: 32 random bytes each, base64), which the
servers set in ml-service/.env, never in the database or the admin Backup zip. Without them nothing that reads an
address works: losing them loses every address and number for good, so the owner keeps a copy off the servers.
`python pii.py new-keys` prints a new pair. A copy of the site (the containers) may keep them in data/pii-keys.json
(PII_KEYS_FILE), made on its first start.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
from functools import lru_cache
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "pii1:"
# Bound into every ciphertext, so a value encrypted for something else with the same key is refused.
ASSOCIATED_DATA = b"bible-and-beyond pii1"
NONCE_BYTES = 12
KEYS_FILE = Path(os.environ.get("PII_KEYS_FILE", Path(__file__).resolve().parent / "data" / "pii-keys.json"))


class KeysMissing(RuntimeError):
  """The encryption keys are not set: nothing with an address or phone can be read or saved."""


def _decode_key(name: str, text: str) -> bytes:
  try:
    key = base64.b64decode(text, validate=True)
  except ValueError as error:
    raise KeysMissing(f"{name} is not valid base64.") from error
  if len(key) != 32:
    raise KeysMissing(f"{name} must be 32 bytes (base64 of 32 random bytes).")
  return key


@lru_cache(maxsize=1)
def _keys() -> tuple[bytes, bytes]:
  encryption, lookup_key = os.environ.get("PII_ENCRYPTION_KEY", ""), os.environ.get("PII_LOOKUP_KEY", "")
  if not (encryption and lookup_key) and KEYS_FILE.is_file():
    saved = json.loads(KEYS_FILE.read_text())
    encryption, lookup_key = saved.get("encryption", ""), saved.get("lookup", "")
  if not (encryption and lookup_key):
    raise KeysMissing(
      "PII_ENCRYPTION_KEY and PII_LOOKUP_KEY are not set (ml-service/.env). Without them no email address or "
      "phone number can be read or saved."
    )
  first, second = _decode_key("PII_ENCRYPTION_KEY", encryption), _decode_key("PII_LOOKUP_KEY", lookup_key)
  if first == second:
    raise KeysMissing("PII_ENCRYPTION_KEY and PII_LOOKUP_KEY must be different keys.")
  return first, second


def forget_keys() -> None:
  """Reads the keys again next time (the tests change them)."""
  _keys.cache_clear()


def is_encrypted(value) -> bool:
  return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(value: str | None) -> str | None:
  if value is None:
    return None
  nonce = secrets.token_bytes(NONCE_BYTES)
  sealed = AESGCM(_keys()[0]).encrypt(nonce, value.encode("utf-8"), ASSOCIATED_DATA)
  return PREFIX + base64.b64encode(nonce + sealed).decode("ascii")


def decrypt(value: str | None) -> str | None:
  """The value as it was saved. Anything not encrypted is refused, so a value left unencrypted by mistake is
  noticed rather than passed on."""
  if value is None:
    return None
  if not is_encrypted(value):
    raise ValueError("A value that should be encrypted is not.")
  raw = base64.b64decode(value[len(PREFIX):])
  return AESGCM(_keys()[0]).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], ASSOCIATED_DATA).decode("utf-8")


def decrypt_list(values: list | None) -> list:
  return [decrypt(value) for value in (values or [])]


def encrypt_list(values: list | None) -> list:
  return [encrypt(value) for value in (values or [])]


def _fingerprint(kind: str, normalized: str) -> str:
  return hmac.new(_keys()[1], f"{kind}:{normalized}".encode("utf-8"), hashlib.sha256).hexdigest()


def email_lookup(address: str | None) -> str | None:
  """The fingerprint of an email address (any case, spaces trimmed), or None."""
  if address is None or not address.strip():
    return None
  return _fingerprint("email", address.strip().lower())


def phone_lookup(phone: str | None) -> str | None:
  """The fingerprint of a phone number: a US or Canadian number in its +15551234567 form however it is written,
  any other number by its digits (and a leading +). None for none."""
  if phone is None or not phone.strip():
    return None
  from sms import texting_number

  number = texting_number(phone)
  if number is None:
    number = ("+" if phone.strip().startswith("+") else "") + "".join(character for character in phone if character.isdigit())
  return _fingerprint("phone", number)


# users' columns and the kind of fingerprint each has.
USER_COLUMNS = {"email": "email", "phone": "phone", "sms_number": "phone", "login_phone": "phone"}


def user_values(**fields) -> dict:
  """The values to save for some of users.email, phone, sms_number, login_phone: each encrypted, with its
  fingerprint ("email_lookup" ...). An empty value ("" or None) is saved as NULL."""
  values = {}
  for name, value in fields.items():
    kind = USER_COLUMNS[name]
    value = value if value else None
    values[name] = encrypt(value)
    values[f"{name}_lookup"] = (email_lookup if kind == "email" else phone_lookup)(value)
  return values


def new_keys() -> dict:
  return {"encryption": base64.b64encode(secrets.token_bytes(32)).decode(), "lookup": base64.b64encode(secrets.token_bytes(32)).decode()}


def make_keys_file() -> bool:
  """For a copy of the site with no keys in its environment (the containers): makes data/pii-keys.json (mode 600)
  once. True when it was made."""
  if os.environ.get("PII_ENCRYPTION_KEY") or KEYS_FILE.exists():
    return False
  KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
  descriptor = os.open(KEYS_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
  with os.fdopen(descriptor, "w") as file:
    json.dump(new_keys(), file)
  return True


if __name__ == "__main__":
  if sys.argv[1:] == ["new-keys"]:
    keys = new_keys()
    print(f"PII_ENCRYPTION_KEY={keys['encryption']}\nPII_LOOKUP_KEY={keys['lookup']}")
  elif sys.argv[1:] == ["make-keys-file"]:
    print("made" if make_keys_file() else "kept")
  else:
    print("usage: pii.py new-keys | make-keys-file", file=sys.stderr)
    sys.exit(2)
