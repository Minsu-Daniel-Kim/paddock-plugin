"""The sign-in record `~/.paddock/consent.json` (mode 600), written once the browser sign-in completed.

`{"schema": 1, "notice_version": <n>, "accepted_at": "<UTC ISO 8601>", "api_origin": "<origin>", "method": <m>}`.
Completing the sign-in is the member's OK to the data notice (no agreement step since v0.2.4), so `method` is `sign_in`;
records written by earlier clients say `terminal` or `member_words`, or `null` before v2. Never the token, never any
words. `accepted_notice_version()` is what the collector checks before reading or extracting anything: `None` when there
is no record or it is not a valid schema-1 record (nothing is read before the first sign-in on this Mac).
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

__all__ = ["CONSENT_METHODS", "CONSENT_SCHEMA", "accepted_notice_version", "consent_path", "write_consent"]

CONSENT_SCHEMA = 1
CONSENT_METHODS = ("sign_in", "terminal", "member_words")


def consent_path() -> Path:
    return Path.home() / ".paddock" / "consent.json"


def write_consent(notice_version: int, api_origin: str, method: str | None = None) -> Path:
    """Write the record atomically with mode 600 (directory 700)."""
    path = consent_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"schema": CONSENT_SCHEMA, "notice_version": notice_version,
              "accepted_at": datetime.now(UTC).isoformat(timespec="seconds"), "api_origin": api_origin,
              "method": method if method in CONSENT_METHODS else None}
    # A new temporary file in the same directory (`mkstemp`: O_EXCL, never an existing name or a symlink), then an
    # atomic rename over the record (a symlink at the record's name is replaced, never followed).
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".consent-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    return path


def accepted_notice_version() -> int | None:
    """The notice version the member accepted, or `None` (no record, unreadable, or not schema 1)."""
    try:
        record = json.loads(consent_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("schema") != CONSENT_SCHEMA:
        return None
    version = record.get("notice_version")
    return version if isinstance(version, int) and not isinstance(version, bool) and version >= 1 else None
