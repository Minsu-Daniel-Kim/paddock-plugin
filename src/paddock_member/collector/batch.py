"""Batch step: session notes -> contribute_context v1 drafts, second secret scan.
No network here: drafts go to the local outbox (outbox/store.py), which sends only what the member approved.

One draft = one project (project_key) and one sharing category: notes are grouped by project
before the model sees them (pipeline.run_batch), and a draft whose notes come from more than one project is dropped.

card-v4 (client v0.2.5): one card is one contribution with
- p1, the card itself (the category's predicate and object, as before), whose `object.new` has no `description`: the
  card body (`prompts.render_body`) goes into `post.body`, where the server's release check and the card screen read
  it, and member-content nodes (Question, Project, Resource) keep no copy of it;
- p2..p4 from the card's `links`, each a vocabulary node (Topic or Technology) with the predicate code takes from
  `prompts.secondary` (role x type x realised); a link with no row, out of the graph's range or repeating another
  proposal is left out, and the card still goes. Every proposal cites the same evidence.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import uuid

from . import config, digest, prompts
from ..local import policy
from ..local import secrets as redact

# Namespace of the deterministic idempotency keys of collector drafts.
NAMESPACE = uuid.UUID("3b0b6c55-4f0e-4a39-9d7e-2c1f8e6a5d10")
_URL = re.compile(r"^(https?)://([^/?#\s]+)([/?#][^\s]*)?$", re.I)


def norm_label(label: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", " ", (label or "").lower()).strip()


def name_key(label: str) -> str:
    """A vocabulary name compared as a name: case folded and whitespace collapsed, punctuation kept (`C`, `C++` and
    `C#` are three names)."""
    return " ".join((label or "").casefold().split())


def public_url(url) -> str | None:
    """Only plain public http(s) URLs: no credentials, no port, no localhost/private IPs/internal TLDs.
    (Parsed with a pattern: urllib is imported only by api.py.)"""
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
    """A card draft (card-v4 fields, or a card-v2/v3 draft with `what`) -> the graph fields build_payload needs: `body`
    in the fixed card layout and the predicate's graph status. A draft that carries a `description` and no card fields
    (an old explicit request) passes through unchanged."""
    if "description" in d and "context" not in d:
        return d
    out = dict(d)
    out["lang"] = prompts.text_lang(d)
    out["card_status"] = d.get("status")
    out["status"] = prompts.graph_status(d.get("predicate"), d.get("status"))
    out["body"] = prompts.render_body(dict(out, status=d.get("status")))   # card status, not graph
    return out


def check_mapping(d: dict) -> bool:
    for pred, types, statuses in prompts.PREDICATES.get(d.get("category"), []):
        if d.get("predicate") == pred and d.get("object_type") in types:
            if statuses is None:
                return d.get("status") in (None, "none")
            return d.get("status") in statuses
    return False


def secondary_proposals(d: dict, evidence_ids: list[str], observed: str | None) -> list[dict]:
    """p2..p4 from the card's links (module docstring). The labels are vocabulary names: one line, at most 60
    characters; a link whose label is empty or repeats an earlier proposal (same predicate, type and name) is left
    out."""
    seen = {(d.get("predicate"), d.get("object_type"), name_key(d.get("label") or ""))}
    out = []
    for link in d.get("links") or []:
        mapped = prompts.secondary(d.get("category"), link)
        label = " ".join(str((link or {}).get("label") or "").split())[:60].strip() if isinstance(link, dict) else ""
        if mapped is None or not label:
            continue
        predicate, otype, status = mapped
        key = (predicate, otype, name_key(label))
        if key in seen or not key[2]:
            continue
        seen.add(key)
        p = {"proposal_id": f"p{len(out) + 2}", "predicate": predicate,
             "object": {"new": {"type": otype, "label": label, "lang": prompts.text_lang({"label": label})}},
             "evidence_ids": list(evidence_ids)}
        if observed:
            p["observed_at"] = observed
        if status:
            p["status"] = status
        out.append(p)
        if len(out) >= prompts.LINKS_MAX:
            break
    return out


def check_proposal(p: dict) -> bool:
    """One proposal against the graph's range (prompts.RANGES), as the server's contract check judges it."""
    new = ((p.get("object") or {}).get("new")) if isinstance(p, dict) else None
    return isinstance(new, dict) and new.get("type") in prompts.RANGES.get(p.get("predicate"), ())


def build_payload(d: dict, notes: list[dict], chunks: dict, key_salt: str, now: float) -> dict | None:
    """One validated draft -> contribute_context v1 payload, or None if it breaks the contract. `key_salt` goes into
    the idempotency key (the collector's fixed pipeline.KEY_SALT, or a request's own content hash)."""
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
        return None             # unknown folder or more than one project: never one draft
    status = d.get("status") if d.get("status") not in (None, "none") else None
    note_ids = sorted(n["note_id"] for n in used)
    ikey = str(uuid.uuid5(NAMESPACE, "|".join([key_salt, d["category"], d["predicate"], norm_label(d["label"]),
                                                  str(status), ",".join(note_ids)])))
    evidence = [{"evidence_id": f"e{i + 1}", "summary": d["evidence_summary"],
                 "source": {"kind": "session", "ref": r}} for i, r in enumerate(refs[:5])]
    if url:
        evidence.append({"evidence_id": f"e{len(evidence) + 1}", "summary": d["evidence_summary"],
                         "source": {"kind": "url", "ref": url}})
    evidence_ids = [e["evidence_id"] for e in evidence]
    observed_iso = config.iso(observed) if observed else None
    proposal = {"proposal_id": "p1", "predicate": d["predicate"],
                "object": {"new": {"type": d["object_type"], "label": d["label"], "lang": d.get("lang") or "en"}},
                "evidence_ids": list(evidence_ids)}
    if observed_iso:
        proposal["observed_at"] = observed_iso
    if status:
        proposal["status"] = status
    proposals = [proposal] + [p for p in secondary_proposals(d, evidence_ids, observed_iso) if check_proposal(p)]
    for i, p in enumerate(proposals[1:], 2):
        p["proposal_id"] = f"p{i}"
    body = d.get("body") or d.get("description") or ""      # an old explicit request: its description is the card
    return {"schema_version": 1, "idempotency_key": ikey,
            "scope": {"project_key": pkey, "sharing_category": d["category"]},
            "kind": "contribute", "proposals": proposals, "evidence": evidence,
            "post": {"body": body, "publication": False} if body else None}


GRAPH_WORDS = {"SOLVED": "solved", "USED": "used", "EXPERIENCED_IN": "experienced in", "EXPLORING": "exploring",
               "LOOKING_FOR": "looking for", "BUILDING": "building", "SHARED": "shared"}


def graph_line(payload: dict) -> str | None:
    """`outbox list`'s one line on what the card adds to the graph besides itself: "Graph links: solved · CI test
    bottleneck / used · Buildkite", or None when there is no vocabulary proposal."""
    parts = []
    for p in (payload or {}).get("proposals", [])[1:]:
        new = ((p or {}).get("object") or {}).get("new") if isinstance(p, dict) else None
        if isinstance(new, dict) and isinstance(new.get("label"), str):
            parts.append(f"{GRAPH_WORDS.get(p.get('predicate'), str(p.get('predicate')).lower())} · {new['label']}")
    return ("Graph links: " + " / ".join(parts)) if parts else None


def summary(d: dict) -> str:
    """The one member-facing description of a draft (shown by `paddock outbox list`): the label and the card as it
    will be sent. The outbox and the sending path treat it as one opaque text."""
    d = card_to_draft(d)
    return f"[{d.get('category')}] {d.get('label')}\n{d.get('body') or d.get('description') or ''}".rstrip()


def envelope(payload: dict, d: dict, notes: list[dict], chunks: dict, batch_id: str, now: float, state: str) -> dict:
    """The ledger's record of one draft: the payload, the card it was made from, and what handoff needs."""
    used = [n for n in notes if n["note_id"] in set(d.get("note_ids") or [])]
    chs = [chunks[n["chunk_id"]] for n in used if n["chunk_id"] in chunks]
    card = None
    if "context" in d:          # the structured card next to the payload (local only, never sent)
        card = {k: d.get(k) for k in ("project", "about", *prompts.CARD_KEYS)}
    pkey, cwds = project_of(chs)
    return {
        "draft_id": payload["idempotency_key"].replace("-", "")[:10],
        "project_key": pkey,
        "source_cwds": cwds,
        "summary": summary(d),
        "state": state,                     # ready | held (ask_before_send / first review) | declined
        "batch_id": batch_id,
        "created_at": config.iso(now),
        "source_agents": sorted({c["agent"] for c in chs}),
        "prompt_version": prompts.PROMPT_VERSION if card else None,
        "card": card,
        "contribute_context": payload,
    }


def batch_id_for(key_salt: str, note_ids: list[str]) -> str:
    return hashlib.sha256((key_salt + "|" + ",".join(sorted(note_ids))).encode()).hexdigest()[:16]


def redact_draft_text(d):
    """Every string in the draft masked with both scanner lists (label, description, evidence summary, resource URL,
    aliases ...) before it goes back to a model."""
    if isinstance(d, str):
        return redact.redact_text(d)
    if isinstance(d, dict):
        return {k: redact_draft_text(v) for k, v in d.items()}
    if isinstance(d, list):
        return [redact_draft_text(v) for v in d]
    return d
