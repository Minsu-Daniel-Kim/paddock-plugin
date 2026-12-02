"""Approving and sending drafts (member-agent §7, §13.2, §13.4, §13.6).

Approval binds a draft to the person who approved it: `{content_hash, api_origin, member_id, token_fp}`, with
`member_id` from `GET /v1/me` at that moment and `token_fp` the sha256 prefix of the Keychain token.

Right before each request, in this order (security-data §8 order, then the binding):
  1. the approval's content hash equals the current content, else the approval is void (back to pending);
  2. folder policy on every source folder (realpath prefix), else dropped (`project_off`);
  3. secret scanner on every free-text field, else blocked;
  4. origin and token fingerprint equal the approval's, else quarantined (re-approval needed; a draft whose earlier
     request has an unknown result is quarantined as `maybe_sent` instead of being resent with another token);
  5. `GET /v1/me`: member id equals the approval's (else quarantined) and the draft's sharing category is on
     (else dropped `sharing_category_off`).
Then `POST /v1/contributions` with the draft's deterministic `idempotency_key`. A `401` stops sending and quarantines
every draft approved with that token. `403` drops the draft with the server's reason code. A failure before the
request reached the server keeps the draft approved with backoff; an unknown result keeps it `sending`, and only the
same token may resend it, with the same key.

Nothing is sent before the member accepted this build's notice (`config.consent_ok`).
"""
from __future__ import annotations

import json
import os
import time

from .. import config
from ..api import Api, ApiError
from ..local import policy, secrets
from . import store

BACKOFF_BASE_SECONDS = 60
BACKOFF_MAX_SECONDS = 6 * 3600
DAILY_ATTEMPTS_PER_DRAFT = 12


def auth_state_path() -> str:
    return os.path.join(config.paddock_dir(), "auth_state.json")


def _note_auth(state: str, token_fp: str | None, now: float) -> None:
    """What doctor shows about the last send attempt's login state (no token, only the fingerprint)."""
    config.write_json_atomic(auth_state_path(), {"state": state, "token_fp": token_fp, "at": now})


def _quarantine(d: dict, reason: str) -> None:
    d["state"] = "quarantined"
    d["reason"] = reason
    store.save(d)


def _backoff(d: dict, now: float, error: str) -> None:
    s = d["send"]
    s["last_error"] = error
    s["next_at"] = now + min(BACKOFF_BASE_SECONDS * (2 ** max(0, s["attempts"] - 1)), BACKOFF_MAX_SECONDS)
    store.save(d)


def _quarantine_token(token_fp: str, now: float) -> int:
    """Server said 401: every draft approved with this token waits for a new approval (§13.6)."""
    n = 0
    for d in store.all_drafts():
        if d.get("state") in store.ACTIVE and (d.get("approval") or {}).get("token_fp") == token_fp:
            _quarantine(d, "maybe_sent" if d["state"] == "sending" else "unauthenticated")
            n += 1
    _note_auth("unauthenticated", token_fp, now)
    return n


def category_on(me: dict, category: str | None) -> bool:
    scope = me.get("sharing_scope") if isinstance(me, dict) else None
    cats = scope.get("categories") if isinstance(scope, dict) else None
    if not isinstance(cats, dict) or category not in cats:
        return True                     # server default: every category on (security-data §10)
    return cats.get(category) is not False


def send_due(api: Api | None = None, only: set[str] | None = None, now: float | None = None) -> dict:
    """Send approved drafts that are due (all of them, or only the named ones regardless of backoff)."""
    now = time.time() if now is None else now
    stats = {"sent": 0, "quarantined": 0, "dropped": 0, "blocked": 0, "waiting": 0, "voided": 0}
    if not config.consent_ok():
        return {"skipped": "no_consent"}
    with store.lock(wait_seconds=30 if only else 0) as held:
        if not held:
            return {"skipped": "locked"}
        due = [d for d in store.all_drafts() if d.get("state") in store.ACTIVE
               and (only is None or d["draft_id"] in only)]
        if not due:
            return stats
        api = api or Api()
        token_fp = api.current_token_fp()
        if token_fp is None:
            _note_auth("login_required", None, now)
            return {**stats, "skipped": "no_token"}
        me = None
        day = config_day(now)
        for d in due:
            s = d["send"]
            if s.get("day") != day:
                s["day"], s["day_attempts"] = day, 0
            if only is None and (s.get("next_at") or 0) > now:
                stats["waiting"] += 1
                continue
            if s["day_attempts"] >= DAILY_ATTEMPTS_PER_DRAFT:
                stats["waiting"] += 1
                continue
            payload = d["contribute_context"]
            approval = d.get("approval") or {}
            if approval.get("content_hash") != store.content_hash(payload):
                d.update(state="pending", approval=None, reason="changed_after_approval")
                store.save(d)
                stats["voided"] += 1
                continue
            if not policy.allowed(d.get("source_cwds")):
                d.update(state="dropped", reason="project_off")
                store.save(d)
                stats["dropped"] += 1
                continue
            hits = secrets.scan_payload(payload)
            if hits:
                d.update(state="blocked", reason="secret:" + ",".join(hits))
                store.save(d)
                stats["blocked"] += 1
                continue
            if approval.get("api_origin") != api.origin or approval.get("token_fp") != token_fp:
                _quarantine(d, "maybe_sent" if d["state"] == "sending" else "identity_changed")
                stats["quarantined"] += 1
                continue
            if me is None:
                try:
                    me = api.me(d.get("source_agent") or "manual")
                except ApiError as e:
                    if e.kind == "unauthenticated":
                        stats["quarantined"] += _quarantine_token(token_fp, now)
                    elif e.kind == "no_token":
                        _note_auth("login_required", None, now)
                    return {**stats, "stopped": e.kind}
            if approval.get("member_id") is None:
                approval["member_id"] = me.get("member_id")
            elif approval.get("member_id") != me.get("member_id"):
                _quarantine(d, "maybe_sent" if d["state"] == "sending" else "identity_changed")
                stats["quarantined"] += 1
                continue
            if not category_on(me, d.get("sharing_category")):
                d.update(state="dropped", reason="sharing_category_off")
                store.save(d)
                stats["dropped"] += 1
                continue
            was_unknown = d["state"] == "sending"     # an earlier request of this draft has an unknown result
            d["state"] = "sending"
            s["started_at"] = now
            s["attempts"] += 1
            s["day_attempts"] += 1
            store.save(d)
            try:
                res = api.contribute(payload, d.get("source_agent") or "manual", expect_token_fp=approval["token_fp"])
            except ApiError as e:
                if e.kind == "unauthenticated":
                    d["state"] = "sending" if was_unknown else "approved"   # 401: this request was not processed
                    store.save(d)
                    stats["quarantined"] += _quarantine_token(token_fp, now)
                    return {**stats, "stopped": "unauthenticated"}
                if e.kind == "no_token":
                    d["state"] = "sending" if was_unknown else "approved"
                    store.save(d)
                    return {**stats, "stopped": "no_token"}
                if e.kind == "identity_changed":     # the login changed during this run: nothing was sent
                    d["state"] = "sending" if was_unknown else "approved"
                    _quarantine(d, "maybe_sent" if was_unknown else "identity_changed")
                    return {**stats, "quarantined": stats["quarantined"] + 1, "stopped": "identity_changed"}
                if e.kind in ("forbidden", "invalid", "conflict", "not_found"):
                    d.update(state="dropped", reason=f"server_{e.kind}:{e.reason or e.code or ''}".rstrip(":"))
                    store.save(d)
                    stats["dropped"] += 1
                    continue
                if e.kind in ("offline", "redirect", "origin_not_allowed") and not was_unknown:
                    d["state"] = "approved"     # the server did not process this request
                _backoff(d, now, e.kind)
                stats["waiting"] += 1
                if e.kind in ("offline", "redirect"):
                    return {**stats, "stopped": e.kind}
                continue
            d.update(state="sent", reason=None,
                     result={"contribution_id": res.get("contribution_id"), "revision_id": res.get("revision_id"),
                             "sent_at": now})
            s["last_error"] = None
            store.save(d)
            stats["sent"] += 1
        _note_auth("ok", token_fp, now)
        return stats


def config_day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


# --------------------------------------------------------------------------- approval

def approve(refs: list[str], api: Api | None = None, now: float | None = None) -> tuple[list[tuple[str, str]], dict]:
    """Approve exactly the named drafts (`<draft_id>@<hash8>`) and send them. Returns ([(ref, outcome)], send stats).
    outcome: approved | bad_ref | not_found | hash_mismatch | not_approvable | blocked | project_off |
    login_required | server_unreachable."""
    now = time.time() if now is None else now
    results: list[tuple[str, str]] = []
    ok: list[dict] = []
    if not config.consent_ok():
        return [(r, "no_consent") for r in refs], {}
    with store.lock(wait_seconds=30) as held:
        if not held:
            return [(r, "busy") for r in refs], {}
        for r in refs:
            parsed = store.parse_ref(r)
            if parsed is None:
                results.append((r, "bad_ref"))
                continue
            d = store.load(parsed[0])
            if d is None:
                results.append((r, "not_found"))
                continue
            if d.get("state") not in ("pending", "quarantined", "approved", "sending", "dropped") or \
                    (d.get("state") == "dropped" and d.get("reason") != "member"):
                results.append((r, "not_approvable"))
                continue
            if store.hash8(d) != parsed[1]:
                results.append((r, "hash_mismatch"))
                continue
            if secrets.scan_payload(d["contribute_context"]):
                results.append((r, "blocked"))
                continue
            if not policy.allowed(d.get("source_cwds")):
                results.append((r, "project_off"))
                continue
            ok.append(d)
        if ok:
            api = api or Api()
            token_fp = api.current_token_fp()
            member_id, failure = None, None
            if token_fp is None:
                failure = "login_required"
            else:
                try:
                    member_id = api.me().get("member_id")
                except ApiError as e:
                    failure = "login_required" if e.kind in ("unauthenticated", "no_token") else "server_unreachable"
            for d in ok:
                if failure:
                    results.append((store.ref(d), failure))
                    continue
                d["approval"] = {"content_hash": store.content_hash(d["contribute_context"]),
                                 "api_origin": api.origin, "member_id": member_id, "token_fp": token_fp,
                                 "approved_at": now, "by": "member"}
                d.update(state="approved", reason=None)
                d["send"]["next_at"] = 0
                store.save(d)
                results.append((store.ref(d), "approved"))
    approved = {d["draft_id"] for d in ok if d.get("state") == "approved"}
    stats = send_due(api, only=approved, now=now) if approved else {}
    return results, stats


def auto_approval(api: Api, payload: dict, now: float) -> dict | None:
    """Binding for a draft that goes out without asking (ask_before_send off, first review done): the token that was
    in the Keychain when the draft was made. None when nobody is logged in (the draft then waits for the member)."""
    token_fp = api.current_token_fp()
    if token_fp is None:
        return None
    return {"content_hash": store.content_hash(payload), "api_origin": api.origin, "member_id": None,
            "token_fp": token_fp, "approved_at": now, "by": "auto"}


def drop(refs: list[str]) -> list[tuple[str, str]]:
    """Drop the named drafts (`<draft_id>` or `<draft_id>@<hash8>`); they are never sent."""
    out = []
    with store.lock(wait_seconds=30) as held:
        for r in refs:
            draft_id = (r or "").split("@", 1)[0].strip().lower()
            d = store.load(draft_id) if held else None
            if d is None:
                out.append((r, "not_found" if held else "busy"))
                continue
            if d.get("state") in ("sent",):
                out.append((r, "already_sent"))
                continue
            d.update(state="dropped", reason="member", approval=None)
            store.save(d)
            out.append((r, "dropped"))
    return out


def load_auth_state() -> dict:
    doc = config.read_json(auth_state_path())
    return doc if isinstance(doc, dict) else {}


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)
