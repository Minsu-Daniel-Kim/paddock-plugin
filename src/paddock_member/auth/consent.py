"""The member's consent record `~/.nitro/paddock/consent.json` (mode 600).

`{"schema": 1, "notice_version": <n>, "accepted_at": "<UTC ISO 8601>", "api_origin": "<origin>", "method": <m>}`, where
`method` is how the notice was accepted at login: `terminal` (typed on the member's terminal) or `member_words` (the
member's words to their agent, `--said`); `null` for a record written before v2. Never the token, never the words (the
server keeps those with the login). `accepted_notice_version()` is what the collector checks before reading or
extracting anything: `None` when there is no record or it is not a valid schema-1 record.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

__all__ = ["CONSENT_METHODS", "CONSENT_SCHEMA", "accepted_notice_version", "consent_path", "write_consent"]

CONSENT_SCHEMA = 1
CONSENT_METHODS = ("terminal", "member_words")


def consent_path() -> Path:
    return Path.home() / ".nitro" / "paddock" / "consent.json"


def write_consent(notice_version: int, api_origin: str, method: str | None = None) -> Path:
    """Write the record atomically with mode 600 (directory 700)."""
    path = consent_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {"schema": CONSENT_SCHEMA, "notice_version": notice_version,
              "accepted_at": datetime.now(UTC).isoformat(timespec="seconds"), "api_origin": api_origin,
              "method": method if method in CONSENT_METHODS else None}
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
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
