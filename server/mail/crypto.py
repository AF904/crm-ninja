"""Encrypt mailbox passwords and API keys at rest, using a key made from DJANGO_SECRET_KEY.

If the secret key changes, saved passwords can't be read; people re-enter them."""
import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _f():
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("crmninja-mail:" + settings.SECRET_KEY).encode()).digest()))


def encrypt(value: str) -> str:
    return _f().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _f().decrypt(token.encode()).decode()
    except InvalidToken:
        return ""
