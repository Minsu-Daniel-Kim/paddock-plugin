"""Outbox: drafts waiting for the member, and their sending state.

One file per draft, `~/.paddock/outbox/<draft_id>.json` (600), written atomically. A draft is

    {"schema": 1, "draft_id", "created_at", "origin": "collector" | "request", "source_agent",
     "owner": null | {"token_fp", "member_id"} (the login recorded in `account.json` when the draft was made),
     "project_key", "source_cwds": [...], "sharing_category", "summary": <one member-facing text>,
     "contribute_context": <the exact body that is sent>, "state", "reason",
     "approval": null | {"content_hash", "api_origin", "member_id", "token_fp", "approved_at", "by"},
     "send": {"attempts", "next_at", "day", "day_attempts", "started_at", "last_error"},
     "result": null | {"contribution_id", "revision_id", "sent_at"}}

States: pending (waiting for `paddock outbox approve <id>@<hash8>`), approved (bound to the approver), sending (a
request went out and its result is unknown), sent, quarantined (binding no longer matches or the server said 401:
re-approval needed), dropped (member, folder off, server refusal: reason code only), blocked (secret scanner).

`content_hash` is sha256 of the canonical JSON of `contribute_context` (what is sent). The member sees its first 8
hex and must name them when approving; an approval whose hash differs from the current content is void. The token
itself is never stored here, only its fingerprint (api.token_fingerprint).

The groups a contribution is shared with (its audience) are part of what the member approves. An approval names
either an audience, the sorted IDs of the member's groups (`approval.audience_group_ids`, sent as
`audience_group_ids`), or none (`null`: the server's default, every group of the member whose sharing is `auto` at
that moment; only an automatic approval, made while asking is off, has none). With an audience the hash is sha256 of the canonical JSON of
`{"audience_group_ids": [sorted ids], "contribute_context": ...}` (`audience_hash`), so the same draft has another
`<id>@<hash8>` for each audience, and changing the audience voids the approval like changing the content does.
`approval.audience_slugs` keeps the group names the member saw, for display only.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager

from .. import config

ACTIVE = ("approved", "sending")
_ID = re.compile(r"^[0-9a-f]{6,32}$")
_REF = re.compile(r"^([0-9a-f]{6,32})@([0-9a-f]{8})$")


def canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(payload: dict) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


def audience_hash(payload: dict, audience: list[str] | None) -> str:
    """The hash an approval binds: the content alone for the server's default audience (`None`), else the content and
    the sorted group IDs."""
    if audience is None:
        return content_hash(payload)
    return content_hash({"audience_group_ids": sorted(audience), "contribute_context": payload})


def hash8(draft: dict, audience: list[str] | None = None) -> str:
    return audience_hash(draft["contribute_context"], audience)[:8]


def ref(draft: dict, audience: list[str] | None = None) -> str:
    return f"{draft['draft_id']}@{hash8(draft, audience)}"


def parse_ref(text: str) -> tuple[str, str] | None:
    m = _REF.fullmatch((text or "").strip().lower())
    return (m.group(1), m.group(2)) if m else None


def _path(draft_id: str) -> str:
    if not _ID.fullmatch(draft_id or ""):
        raise ValueError("bad draft id")
    return os.path.join(config.outbox_dir(), f"{draft_id}.json")


def new_draft(payload: dict, *, origin: str, source_agent: str, summary: str, project_key: str | None,
              source_cwds: list[str], now: float | None = None) -> dict:
    now = time.time() if now is None else now
    from ..inbox.store import current_account
    return {
        "schema": 1,
        "owner": current_account(),     # the login recorded when it was made: {token_fp, member_id} or None
        "draft_id": payload["idempotency_key"].replace("-", "")[:10],
        "created_at": now,
        "origin": origin,
        "source_agent": source_agent,
        "project_key": project_key,
        "source_cwds": list(source_cwds),
        "sharing_category": (payload.get("scope") or {}).get("sharing_category"),
        "summary": summary,
        "contribute_context": payload,
        "state": "pending",
        "reason": None,
        "approval": None,
        "send": {"attempts": 0, "next_at": 0, "day": None, "day_attempts": 0, "started_at": None,
                 "last_error": None},
        "result": None,
    }


def load(draft_id: str) -> dict | None:
    try:
        doc = config.read_json(_path(draft_id))
    except ValueError:
        return None
    return doc if isinstance(doc, dict) and doc.get("draft_id") == draft_id else None


def save(draft: dict) -> None:
    config.write_json_atomic(_path(draft["draft_id"]), draft)


def put_new(draft: dict) -> tuple[dict, bool]:
    """Store a new draft. A draft with the same id that already exists is kept as it is (same idempotency key = same
    draft; a rerun never resets its state). Returns (stored draft, created)."""
    existing = load(draft["draft_id"])
    if existing is not None:
        return existing, False
    save(draft)
    return draft, True


def all_drafts() -> list[dict]:
    try:
        names = sorted(os.listdir(config.outbox_dir()))
    except OSError:
        return []
    out = []
    for n in names:
        if n.endswith(".json") and not n.startswith("."):
            d = load(n[:-5])
            if d is not None:
                out.append(d)
    out.sort(key=lambda d: (d.get("created_at") or 0, d["draft_id"]))
    return out


@contextmanager
def lock(wait_seconds: float = 0.0):
    """Only one process sends or changes approvals at a time. Yields True when the lock is held, False otherwise."""
    config.ensure_dir(config.outbox_dir())
    fd = os.open(os.path.join(config.outbox_dir(), ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.time() + wait_seconds
    held = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held = True
                break
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK) or time.time() >= deadline:
                    break
                time.sleep(0.05)
        yield held
    finally:
        if held:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
