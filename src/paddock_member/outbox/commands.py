"""Member commands that queue, approve and send, and the two that read or retract on the server
(member-agent §13.2, §13.4): `outbox list|approve|drop`, `contribute --input`, `me`, `retract`.

`me` and `retract` send no project content, so they work inside an off folder (security-data §8 O-3).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid

from ..api import SOURCE_AGENTS, Api, ApiError
from ..local import policy, secrets
from . import send, store

CATEGORIES = ("interests", "resources", "technical_problems", "solved", "projects", "availability")
# Namespace of deterministic keys made on this device (a request draft without a key, a retract).
NAMESPACE = uuid.UUID("9a3f0c1e-6d2b-4f7a-8e55-1c0d2b7e4a93")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

QUARANTINE_NOTE = {
    "maybe_sent": "이미 올라갔을 수 있음, `paddock me`로 확인 (다시 승인하면 같은 key로 한 번 더 보냄)",
}
REASON_TEXT = {
    "member": "멤버가 뺌", "project_off": "폴더 공유가 꺼짐", "sharing_category_off": "이 공유 항목이 꺼짐",
    "changed_after_approval": "승인 뒤 내용이 바뀌어 승인 무효",
}


def _p(*a) -> None:
    print(*a)


def register(sub) -> None:
    o = sub.add_parser("outbox", help="drafts waiting for your OK: list | approve <id>@<hash8>... | drop <id>...")
    os_ = o.add_subparsers(dest="outbox_cmd")
    ls = os_.add_parser("list")
    ls.add_argument("--all", action="store_true", help="also sent, dropped and blocked drafts")
    ls.add_argument("--format", choices=["markdown", "json"], default="markdown")
    ap = os_.add_parser("approve")
    ap.add_argument("refs", nargs="+", metavar="<id>@<hash8>")
    dp = os_.add_parser("drop")
    dp.add_argument("refs", nargs="+", metavar="<id>")
    o.set_defaults(func=cmd_outbox)

    c = sub.add_parser("contribute", help="queue one contribute_context JSON for your approval")
    c.add_argument("--input", required=True, help="file path, or - for standard input")
    c.add_argument("--agent", default="manual", choices=list(SOURCE_AGENTS))
    c.set_defaults(func=cmd_contribute)

    m = sub.add_parser("me", help="your contributions and sharing settings on the server")
    m.add_argument("--format", choices=["markdown", "json"], default="markdown")
    m.set_defaults(func=cmd_me)

    r = sub.add_parser("retract", help="take a contribution down (works in any folder)")
    r.add_argument("contribution_id")
    r.set_defaults(func=cmd_retract)


# --------------------------------------------------------------------------- outbox

def _state_text(d: dict) -> str:
    st, reason = d.get("state"), d.get("reason")
    if st == "quarantined":
        return "다시 승인 필요" if reason != "maybe_sent" else QUARANTINE_NOTE["maybe_sent"]
    if st == "sending":
        return "보내는 중(결과 모름, 같은 로그인으로 다시 보냄)"
    if st in ("dropped", "blocked"):
        return f"{st}: {REASON_TEXT.get(reason, reason)}"
    if st == "pending" and reason:
        return f"pending: {REASON_TEXT.get(reason, reason)}"
    return st or "?"


def _draft_view(d: dict) -> dict:
    return {"ref": store.ref(d), "draft_id": d["draft_id"], "hash8": store.hash8(d), "state": d.get("state"),
            "reason": d.get("reason"), "sharing_category": d.get("sharing_category"), "summary": d.get("summary"),
            "folder": os.path.basename((d.get("source_cwds") or [""])[0].rstrip("/")) or None,
            "text_to_send": [{"field": f, "text": t} for f, t in secrets.free_text_fields(d["contribute_context"])],
            "contribution_id": (d.get("result") or {}).get("contribution_id")}


def cmd_outbox(args) -> int:
    sub = getattr(args, "outbox_cmd", None) or "list"
    if sub == "approve":
        return _approve(args.refs)
    if sub == "drop":
        res = send.drop(args.refs)
        for r, outcome in res:
            _p(f"{r}: {outcome}")
        _mark_first_review()
        return 0 if all(o == "dropped" for _, o in res) else 1
    drafts = store.all_drafts()
    if not getattr(args, "all", False):
        drafts = [d for d in drafts if d.get("state") in ("pending", "approved", "sending", "quarantined")]
    views = [_draft_view(d) for d in drafts]
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps(views, ensure_ascii=False, indent=2))
        return 0
    if not views:
        _p("대기 중인 초안이 없어요.")
        return 0
    _p(f"초안 {len(views)}개. 올리려면 `paddock outbox approve <id>@<hash8>`, 빼려면 `paddock outbox drop <id>`.")
    for d, v in zip(drafts, views):
        _p(f"\n## {v['ref']}  [{_state_text(d)}]  {v['sharing_category']}"
           + (f"  (폴더 {v['folder']})" if v["folder"] else ""))
        _p(v["summary"] or "")
        _p("보낼 글 전체:")
        for item in v["text_to_send"]:
            _p(f"  - {item['field']}: {item['text']}")
    return 0


def _approve(refs: list[str]) -> int:
    results, stats = send.approve(refs)
    texts = {"approved": "승인함", "bad_ref": "형식은 <id>@<hash8>", "not_found": "없는 초안",
             "hash_mismatch": "내용이 바뀌었어요. `paddock outbox list`로 다시 확인하고 새 hash로 승인하세요",
             "not_approvable": "승인할 수 없는 상태", "blocked": "비밀 값처럼 보이는 것이 있어 보낼 수 없음",
             "project_off": "폴더 공유가 꺼져 있음", "login_required": "로그인 필요 (paddock login)",
             "server_unreachable": "서버에 닿지 않아 승인하지 못했어요. 나중에 다시", "no_consent":
             "안내 동의가 필요해요 (paddock login)", "busy": "다른 paddock 작업이 끝난 뒤 다시"}
    for r, outcome in results:
        _p(f"{r}: {texts.get(outcome, outcome)}")
    if stats:
        _p("보내기: " + json.dumps(stats, ensure_ascii=False, sort_keys=True))
        for d in store.all_drafts():
            if d.get("draft_id") in {(store.parse_ref(r) or ("",))[0] for r, _ in results}:
                _p(f"  {store.ref(d)}: {_state_text(d)}")
    _mark_first_review()
    return 0 if results and all(o == "approved" for _, o in results) else 1


def _mark_first_review() -> None:
    """The first collector results were reviewed once (member-agent §7-6) when none of them waits any more."""
    from ..collector import switches
    drafts = [d for d in store.all_drafts() if d.get("origin") == "collector"]
    if drafts and not any(d.get("state") == "pending" for d in drafts):
        if not switches.load().get("first_review_done"):
            switches.set_switch("first_review_done", True, "outbox")


# --------------------------------------------------------------------------- contribute (direct request)

def _read_input(path: str) -> object:
    text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    return json.loads(text)


def request_summary(body: dict) -> str:
    parts = []
    for p in body.get("proposals") or []:
        new = ((p or {}).get("object") or {}).get("new") if isinstance(p, dict) else None
        if isinstance(new, dict):
            parts.append(f"{p.get('predicate')} {new.get('type')} \"{new.get('label')}\": {new.get('description') or ''}"
                         .rstrip(": "))
        elif isinstance(p, dict):
            parts.append(f"{p.get('predicate')} -> node {str(((p.get('object') or {}).get('node_id')) or '')[:8]}")
    post = body.get("post")
    if isinstance(post, dict) and isinstance(post.get("body"), str):
        parts.append(post["body"])
    return f"[{(body.get('scope') or {}).get('sharing_category')}] " + " / ".join(parts)


_PROPOSAL_KEYS = ("proposal_id", "predicate", "object", "observed_at", "evidence_ids", "status", "valid")
_NEW_KEYS = ("type", "label", "lang", "aliases", "description")
_EVIDENCE_KEYS = ("evidence_id", "summary", "source")
_SOURCE_KEYS = ("source_id", "kind", "ref")


def _only(d, keys) -> dict:
    return {k: d[k] for k in keys if isinstance(d, dict) and k in d}


def contract_fields(body: dict) -> dict:
    """Only the contribute_context v1 fields (action-engine §6.1). Anything else an agent put in the JSON is dropped,
    so what `outbox list` shows (every free-text field) is everything that carries content."""
    out = _only(body, ("idempotency_key", "contribution_id", "expected_content_revision", "scope", "proposals",
                       "evidence", "post"))
    out["scope"] = _only(body.get("scope"), ("project_key", "sharing_category"))
    props = []
    for p in body.get("proposals") or []:
        q = _only(p, _PROPOSAL_KEYS)
        obj = q.get("object")
        if isinstance(obj, dict):
            q["object"] = ({"new": _only(obj["new"], _NEW_KEYS)} if isinstance(obj.get("new"), dict)
                           else _only(obj, ("node_id",)))
        props.append(q)
    out["proposals"] = props
    evidence = []
    for e in body.get("evidence") or []:
        f = _only(e, _EVIDENCE_KEYS)
        if isinstance(f.get("source"), dict):
            f["source"] = _only(f["source"], _SOURCE_KEYS)
        evidence.append(f)
    out["evidence"] = evidence
    post = body.get("post")
    out["post"] = _only(post, ("body", "publication")) if isinstance(post, dict) else None
    return out


# Default graph predicate and object type of a card per sharing category (prompts.PREDICATES, first row).
CARD_DEFAULTS = {"projects": ("BUILDING", "Project"), "technical_problems": ("LOOKING_FOR", "Question"),
                 "solved": ("SOLVED", "Question"), "interests": ("EXPLORING", "Topic"),
                 "resources": ("SHARED", "Resource")}


def card_request(card: dict, cwd: str, agent: str) -> tuple[dict | None, str]:
    """A context card asked for by the member (the same fields the collector's batch step writes, prompt version
    card-v2) -> (contribute_context v1 body, summary), built by the collector's own code so a requested draft
    looks exactly like an automatic one. (None, reason) when the card breaks the schema or the mapping."""
    from ..collector import batch, extract, prompts
    category = card.get("category")
    if category not in CARD_DEFAULTS:
        return None, "category"
    predicate, object_type = CARD_DEFAULTS[category]
    d = {"category": category, "predicate": card.get("predicate") or predicate,
         "object_type": card.get("object_type") or object_type, "label": card.get("label"),
         "project": card.get("project"), "context": card.get("context"), "what": card.get("what"),
         "how": card.get("how"), "status": card.get("status"), "talk_to_me_if": card.get("talk_to_me_if") or "",
         "public_url": card.get("public_url"), "evidence_summary": card.get("evidence_summary") or "",
         "note_ids": ["request"], "change": "new", "lang": "en"}
    try:
        d = extract.validate(d, prompts.BATCH_SCHEMA["properties"]["drafts"]["items"])
    except extract.ExtractError as e:
        return None, e.detail or "schema"
    chunk = {"chunk_id": "request", "cwd": cwd, "sessions": "[]", "sid": "request", "agent": agent,
             "observed_at": None}
    arm = "request:" + store.content_hash(d)[:16]
    payload = batch.build_payload(d, [{"note_id": "request", "chunk_id": "request"}], {"request": chunk}, arm,
                                  time.time())
    if payload is None:
        return None, "mapping"
    return payload, batch.summary(d)


def cmd_contribute(args) -> int:
    """A direct request (paddock skill, references/contribute.md): checked like a collector draft, then queued for the
    member's approval (member-agent §13.2: in the launch cut every request waits in the same queue). The input is a
    context card (same fields as the collector's drafts) or a contribute_context v1 body."""
    cwd = os.getcwd()
    if policy.decide(cwd) != "on":
        _p("이 폴더는 공유가 꺼져 있어 아무것도 기록하지 않았어요.")
        return 3
    try:
        body = _read_input(args.input)
    except (OSError, ValueError, UnicodeDecodeError):
        _p("입력이 contribute_context JSON이 아니에요.")
        return 2
    if isinstance(body, dict) and "context" in body and "proposals" not in body:
        payload, why = card_request(body, os.path.realpath(cwd), args.agent)
        if payload is None:
            _p(f"카드 형식이 맞지 않아요({why}). category, label, context, what, how, status가 필요해요.")
            return 2
        return _queue(payload, why, cwd, args.agent)
    if not isinstance(body, dict) or not isinstance(body.get("proposals"), list) or not body["proposals"] \
            or not isinstance(body.get("scope"), dict) or body["scope"].get("sharing_category") not in CATEGORIES:
        _p("입력 형식: action-engine §6.1 contribute_context v1 (scope.sharing_category 하나, proposals 하나 이상).")
        return 2
    body = contract_fields(body)
    body["schema_version"] = 1
    body["kind"] = "contribute"
    body["scope"] = {**body["scope"], "project_key": policy.project_key(cwd)}
    body["evidence"] = [({**e, "source": {"kind": "session", "ref": f"{args.agent}:request"}}
                         if isinstance(e, dict) and not isinstance(e.get("source"), dict) else e)
                        for e in (body.get("evidence") or [])]
    if not (isinstance(body.get("idempotency_key"), str) and _UUID_RE.match(body["idempotency_key"])):
        body.pop("idempotency_key", None)
        body["idempotency_key"] = str(uuid.uuid5(NAMESPACE, "request|" + store.canonical(body)))
    return _queue(body, request_summary(body), cwd, args.agent)


def _queue(body: dict, summary: str, cwd: str, agent: str) -> int:
    hits = secrets.scan_payload(body)
    if hits:
        _p("비밀 값처럼 보이는 것(" + ", ".join(hits) + ")이 있어 기록하지 않았어요. 빼고 다시 써 주세요.")
        return 2
    draft = store.new_draft(body, origin="request", source_agent=agent, summary=summary,
                            project_key=body["scope"]["project_key"], source_cwds=[os.path.realpath(cwd)])
    stored, created = store.put_new(draft)
    v = _draft_view(stored)
    _p(("대기열에 넣었어요: " if created else "이미 대기열에 있어요: ") + v["ref"] + f" [{_state_text(stored)}]")
    _p(v["summary"])
    _p("보낼 글 전체:")
    for item in v["text_to_send"]:
        _p(f"  - {item['field']}: {item['text']}")
    _p(f"멤버가 확인한 뒤 올리려면: paddock outbox approve {v['ref']}")
    return 0


# --------------------------------------------------------------------------- me / retract

def _api_error(e: ApiError) -> int:
    text = {"no_token": "로그인 필요 (paddock login)",
            "unauthenticated": "서버가 token을 거절했어요 (paddock login, 또는 운영자에게 새 token 요청)",
            "offline": "서버에 닿지 않아요", "redirect": "서버가 다른 주소로 보내려 해서 멈췄어요",
            "not_found": "없는 기여예요", "forbidden": "허용되지 않아요"}.get(e.kind, e.kind)
    _p(f"error: {text}" + (f" ({e.reason})" if e.reason else ""))
    return 1


def cmd_me(args) -> int:
    try:
        me = Api().me()
    except ApiError as e:
        return _api_error(e)
    if args.format == "json":
        _p(json.dumps(me, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    _p(f"멤버 {str(me.get('member_id') or '')[:8]}")
    cats = ((me.get("sharing_scope") or {}).get("categories") or {}) if isinstance(me.get("sharing_scope"), dict) \
        else {}
    if cats:
        _p("공유 항목: " + ", ".join(f"{k}={'on' if v else 'off'}" for k, v in sorted(cats.items())))
    contribs = me.get("contributions") or []
    _p(f"기여 {len(contribs)}개")
    for c in contribs:
        if isinstance(c, dict):
            _p(f"  {c.get('contribution_id')}  {c.get('sharing_category')}  {c.get('state')}  {c.get('created_at')}")
    return 0


def cmd_retract(args) -> int:
    cid = (args.contribution_id or "").strip().lower()
    if not _UUID_RE.match(cid):
        _p("contribution_id는 UUID입니다 (`paddock me`에서 확인).")
        return 2
    key = str(uuid.uuid5(NAMESPACE, "retract|" + cid))
    try:
        res = Api().retract(cid, key)
    except ApiError as e:
        return _api_error(e)
    _p(f"내렸어요: {res.get('contribution_id')} ({res.get('state')})")
    return 0
