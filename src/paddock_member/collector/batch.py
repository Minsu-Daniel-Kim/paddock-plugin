"""Batch step: session notes -> contribute_context v1 drafts (action-engine §6.1), second secret scan.
No network here: drafts go to the local outbox (outbox/store.py), which sends only what the member approved.

One draft = one project (project_key) and one sharing category (member-agent §13.3): notes are grouped by project
before the model sees them (pipeline.run_batch), and a draft whose notes come from more than one project is dropped.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import time
import uuid
from collections import Counter

from . import config, digest, prompts
from ..local import policy
from ..local import secrets as redact

# Namespace of the deterministic idempotency keys of collector drafts (member-agent §7-1).
NAMESPACE = uuid.UUID("3b0b6c55-4f0e-4a39-9d7e-2c1f8e6a5d10")
_URL = re.compile(r"^(https?)://([^/?#\s]+)([/?#][^\s]*)?$", re.I)


def norm_label(label: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", " ", (label or "").lower()).strip()


def public_url(url) -> str | None:
    """Only plain public http(s) URLs: no credentials, no port, no localhost/private IPs/internal TLDs.
    (Parsed with a pattern: urllib is imported only by api.py, MBR-13.)"""
    if not isinstance(url, str) or not url.strip():
        return None
    m = _URL.match(url.strip())
    if not m or "@" in m.group(2) or ":" in m.group(2):
        return None
    host = m.group(2).lower()
    if host == "localhost" or "." not in host or host.endswith((".local", ".internal", ".corp", ".lan", ".home",
                                                                ".intranet", ".localhost")):
        return None
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return None
    except ValueError:
        pass
    return url.strip()


def free_text(payload: dict) -> str:
    """Free-text fields of a contribute_context payload (security-data §8 F-10). IDs and enums excluded."""
    return redact.free_text(payload)


def scan_payload(payload: dict) -> list[str]:
    return redact.scan_payload(payload)


def project_of(chunks) -> tuple[str | None, list[str]]:
    """(project_key, working folders) of the chunks a draft rests on. project_key is None unless every chunk has a
    known folder and all of them belong to one project."""
    def folders(c):
        try:
            extra = json.loads(c["cwds"] or "[]")
        except (KeyError, IndexError, TypeError, ValueError):
            extra = []
        return [c["cwd"], *extra]
    cwds = sorted({f for c in chunks for f in folders(c) if f})
    if not chunks or any(not c["cwd"] for c in chunks):
        return None, cwds
    keys = {policy.project_key(c) for c in cwds}
    return (keys.pop() if len(keys) == 1 else None), cwds


def card_to_draft(d: dict) -> dict:
    """A card-v2 draft (context/what/how/status/talk_to_me_if) -> the graph fields build_payload needs:
    `description` in the fixed card layout and the predicate's graph status. Drafts that already carry a
    `description` (the member's explicit `contribute` request) pass through unchanged."""
    if "description" in d and "context" not in d:
        return d
    out = dict(d)
    out["lang"] = prompts.text_lang(d)
    out["card_status"] = d.get("status")
    out["status"] = prompts.graph_status(d.get("predicate"), d.get("status"))
    out["description"] = prompts.render_description(dict(out, status=d.get("status")))   # card status, not graph
    return out


def check_mapping(d: dict) -> bool:
    for pred, types, statuses in prompts.PREDICATES.get(d.get("category"), []):
        if d.get("predicate") == pred and d.get("object_type") in types:
            if statuses is None:
                return d.get("status") in (None, "none")
            return d.get("status") in statuses
    return False


def build_payload(d: dict, notes: list[dict], chunks: dict, arm: str, now: float) -> dict | None:
    """One validated draft -> contribute_context v1 payload, or None if it breaks the contract."""
    d = card_to_draft(d)
    if not check_mapping(d):
        return None
    url = None
    if d["category"] == "resources":
        url = public_url(d.get("public_url"))
        if not url:
            return None
    used = [n for n in notes if n["note_id"] in set(d.get("note_ids") or [])]
    if not used:
        return None
    chs = [chunks[n["chunk_id"]] for n in used if n["chunk_id"] in chunks]
    refs = []
    for c in chs:
        for sid in json.loads(c["sessions"] or "[]") or [c["sid"]]:
            r = digest.session_ref(c["agent"], sid)
            if r not in refs:
                refs.append(r)
    observed = max((c["observed_at"] or 0 for c in chs), default=0) or None
    if observed and observed > now:
        observed = now
    pkey, _cwds = project_of(chs)
    if pkey is None:
        return None             # unknown folder or more than one project: never one draft (member-agent §13.3)
    status = d.get("status") if d.get("status") not in (None, "none") else None
    note_ids = sorted(n["note_id"] for n in used)
    ikey = str(uuid.uuid5(NAMESPACE, "|".join([arm, d["category"], d["predicate"], norm_label(d["label"]),
                                                  str(status), ",".join(note_ids)])))
    evidence = [{"evidence_id": f"e{i + 1}", "summary": d["evidence_summary"],
                 "source": {"kind": "session", "ref": r}} for i, r in enumerate(refs[:5])]
    if url:
        evidence.append({"evidence_id": f"e{len(evidence) + 1}", "summary": d["evidence_summary"],
                         "source": {"kind": "url", "ref": url}})
    proposal = {"proposal_id": "p1", "predicate": d["predicate"],
                "object": {"new": {"type": d["object_type"], "label": d["label"], "lang": d.get("lang") or "en",
                                   "description": d["description"]}},
                "evidence_ids": [e["evidence_id"] for e in evidence]}
    if observed:
        proposal["observed_at"] = config.iso(observed)
    if status:
        proposal["status"] = status
    return {"schema_version": 1, "idempotency_key": ikey,
            "scope": {"project_key": pkey, "sharing_category": d["category"]},
            "kind": "contribute", "proposals": [proposal], "evidence": evidence, "post": None}


def summary(d: dict) -> str:
    """The one member-facing description of a draft (shown by `paddock outbox list`): the label and the card as it
    will be sent. The outbox and the sending path treat it as one opaque text."""
    d = card_to_draft(d)
    return f"[{d.get('category')}] {d.get('label')}\n{d.get('description') or ''}".rstrip()


def envelope(payload: dict, d: dict, notes: list[dict], chunks: dict, arm: str, batch_id: str, now: float,
             state: str) -> dict:
    used = [n for n in notes if n["note_id"] in set(d.get("note_ids") or [])]
    chs = [chunks[n["chunk_id"]] for n in used if n["chunk_id"] in chunks]
    card = None
    if "context" in d:          # card-v2: the structured card next to the payload (local only, never sent)
        card = {k: d.get(k) for k in ("project", "context", "what", "how", "status", "talk_to_me_if")}
    red = Counter()
    for c in chs:
        red.update(json.loads(c["redactions"] or "[]"))
    pkey, cwds = project_of(chs)
    return {
        "draft_id": payload["idempotency_key"].replace("-", "")[:10],
        "project_key": pkey,
        "source_cwds": cwds,
        "summary": summary(d),
        "arm": arm,
        "state": state,                     # ready | held (ask_before_send / first review) | declined
        "batch_id": batch_id,
        "created_at": config.iso(now),
        "source_agents": sorted({c["agent"] for c in chs}),
        "launchers": sorted({c["launcher"] or "?" for c in chs}),
        "session_kinds": sorted({c["kind"] for c in chs}),
        "note_ids": sorted(n["note_id"] for n in used),
        "change": d.get("change"),
        "redactions_in_inputs": dict(red),
        "scan": "pass",
        "prompt_version": prompts.PROMPT_VERSION if card else None,
        "card": card,
        "contribute_context": payload,
    }


def batch_id_for(arm: str, note_ids: list[str]) -> str:
    return hashlib.sha256((arm + "|" + ",".join(sorted(note_ids))).encode()).hexdigest()[:16]


def now() -> float:
    return time.time()


def redact_draft_text(d):
    """Every string in the draft masked (label, description, evidence summary, resource URL, aliases ...)
    before it goes back to a model in the rewrite request."""
    if isinstance(d, str):
        return redact.redact(d)[0]
    if isinstance(d, dict):
        return {k: redact_draft_text(v) for k, v in d.items()}
    if isinstance(d, list):
        return [redact_draft_text(v) for v in d]
    return d
