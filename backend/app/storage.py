"""Secure per-user file storage with path-traversal protection."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path

from backend.app.config import get_settings

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def user_dir(user_id: str) -> Path:
    if ".." in user_id or not SAFE_ID_RE.match(user_id):
        raise ValueError("Invalid user identifier.")
    path = Path(get_settings().storage_dir).resolve() / user_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_user_file(user_id: str, data: bytes, extension: str = ".pdf") -> tuple[str, int, str]:
    """Store bytes in the user's private directory. Returns (stored_filename, size, sha256)."""
    if extension not in {".pdf"}:
        raise ValueError("Unsupported file extension.")
    filename = f"{uuid.uuid4().hex}{extension}"
    target = user_dir(user_id) / filename
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    # Restrict permissions to owner where supported.
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return filename, len(data), hashlib.sha256(data).hexdigest()


def user_file_path(user_id: str, stored_filename: str) -> Path:
    if ".." in stored_filename or not SAFE_ID_RE.match(stored_filename):
        raise ValueError("Invalid stored filename.")
    root = user_dir(user_id).resolve()
    path = (root / stored_filename).resolve()
    if root not in path.parents or not path.is_file():
        raise FileNotFoundError("Stored file not found.")
    return path


def delete_user_file(user_id: str, stored_filename: str) -> None:
    try:
        path = user_file_path(user_id, stored_filename)
        path.unlink()
    except (ValueError, FileNotFoundError):
        pass
