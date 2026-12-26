"""Local encryption for edge device passwords stored in devices.json.

Uses Fernet (cryptography) with a per-machine key under userdata/.
Plaintext legacy ``password`` fields are accepted on load and re-encrypted on save.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from edgeai_studio.paths import USERDATA_DIR

_ENC_PREFIX = "enc:v1:"
_KEY_PATH = USERDATA_DIR / ".device_secret"


def device_secret_path() -> Path:
    return _KEY_PATH


@lru_cache(maxsize=1)
def _fernet():
    from cryptography.fernet import Fernet

    path = _KEY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        key = path.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        path.write_bytes(key + b"\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return Fernet(key)


def encrypt_secret(plain: str) -> str:
    text = str(plain or "")
    if not text:
        return ""
    if text.startswith(_ENC_PREFIX):
        return text
    token = _fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return _ENC_PREFIX + token


def decrypt_secret(stored: str) -> str:
    text = str(stored or "")
    if not text:
        return ""
    if not text.startswith(_ENC_PREFIX):
        # 兼容历史明文
        return text
    token = text[len(_ENC_PREFIX) :].encode("ascii")
    try:
        return _fernet().decrypt(token).decode("utf-8")
    except Exception:  # noqa: BLE001 — 密钥丢失时退回空，避免整表不可读
        return ""


def is_encrypted_secret(stored: str) -> bool:
    return str(stored or "").startswith(_ENC_PREFIX)
