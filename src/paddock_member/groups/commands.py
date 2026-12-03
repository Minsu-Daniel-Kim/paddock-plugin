"""`paddock groups` and its subcommands. Each one calls one Paddock route (two for the changes that show something
first) and draws the answer with `display.render`; `--format json` prints `{display, data}` as received.

Reads, run at once: `paddock groups` (my groups and my waiting requests), `browse [words]`, `show <slug|link>`,
`topics <slug> [--tree]`, `members <slug> [--topic T]`, `member <slug> @handle`, `requests <slug>`, `invites <slug>`,
and the read-only `--preview` of `request` and `leave`.

Changes, each only with one confirmation (`confirm.py`: the member's words with `--said`, or the member at their own
terminal), decided before the first request: `request`, `cancel`, `join`, `leave`, `share-existing`, `sharing`,
`create`, `edit`, `invite`, `invites <slug> revoke <id>`, `approve`, `deny`, `remove`, `role`, `connect`.

- Texts other people will read (`--note`, `--intro`, `--name`, `--why`) are checked on this Mac before anything is
  sent: lengths, and no secret-looking value (`local/secrets.py`); the server checks them again.
- `join <link>` takes only the code from an invite link (`.../j/<code>`), shows the group from
  `POST /v1/invites/preview` on the Paddock server this client talks to, and joins only after the confirmation. The
  link's own host is never contacted and no browser is opened. When the member is not logged in, `paddock login` runs
  first at their terminal; their agent is told to log them in first (the data notice needs their consent).
- `leave` shows the numbers of `leave-preview` (cards that stay in no group, introductions that are withdrawn) before
  asking. `request --share-profile` shows the topic summary the group's admins would see and sends its digest; when
  the summary changed in between, the server refuses and the new summary is shown and confirmed again.
- `create` shows the sentence that the group's intro is public to everyone who finds the group, before asking.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from urllib.parse import urlsplit

from .. import display
from ..inbox.store import clean
from ..local import secrets
from .confirm import Confirmation, source_agent

PUBLIC_SENTENCE = "소개 글은 이 그룹을 찾는 모든 사람에게 보입니다. 운영자는 규칙에 어긋나는 그룹을 숨길 수 있습니다."
NAME_MAX = 60
INTRO_MAX = 600
NOTE_MAX = 200
WHY_MAX = 300
USES_MAX = 200
DAYS_MAX = 30
POLICIES = ("open", "request", "invite")
POLICY_KO = {"open": "공개 (누구나 바로 들어옴, 목록에 보임)", "request": "요청 후 승인 (목록에 보임)",
             "invite": "비공개 (초대로만, 목록에 안 보임)"}
SHARING_KO = {"auto": "새 카드를 보낼 때 이 그룹에 기본으로 공유해요",
              "ask": "새 카드를 보낼 때마다 이 그룹에 공유할지 물어요",
              "off": "새 카드를 이 그룹에 기본으로 공유하지 않아요"}
SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_LINK_PATH = re.compile(r"^/j/([A-Za-z0-9_-]{1,200})/?$")
NOTHING_SENT = "서버에 아무것도 보내지 않았어요."
NOTHING_CHANGED = "아무것도 바뀌지 않았어요."

MESSAGES = {
    "groups.not_found": "그룹을 찾을 수 없어요 (없거나, 목록에 없는 그룹이거나, 볼 수 있는 사람이 아니에요).",
    "groups.forbidden": "그룹 관리자(또는 owner)만 할 수 있어요.",
    "groups.invite_unavailable": "이 초대는 쓸 수 없어요 (만료·회수·소진됐거나 잘못된 링크예요).",
    "groups.slug_taken": "그 slug는 이미 쓰이고 있어요. 다른 slug를 골라 주세요.",
    "groups.create_limit": "한 사람이 만들 수 있는 그룹 수를 넘었어요.",
    "groups.use_join": "이 그룹은 공개 그룹이라 요청 없이 들어가요: `paddock groups join <slug>`.",
    "groups.use_request": "이 그룹은 가입 요청으로 들어가요: `paddock groups request <slug> --note \"<한 줄>\"`.",
    "groups.invite_required": "이 그룹에는 초대로만 다시 들어갈 수 있어요.",
    "groups.request_exists": "이 그룹에 보낸 요청이 이미 기다리고 있어요.",
    "groups.too_many_requests": "동시에 기다릴 수 있는 가입 요청 수를 넘었어요. 다른 요청이 끝난 뒤 다시 해 주세요.",
    "groups.request_cooldown": "이 그룹에는 아직 다시 요청할 수 없어요.",
    "groups.already_decided": "이 요청은 이미 처리됐어요.",
    "groups.group_full": "그룹 정원이 찼어요.",
    "groups.last_owner": "마지막 owner는 나가거나, 내보내지거나, 역할을 낮출 수 없어요.",
    "groups.too_many_invites": "열린 초대 링크가 너무 많아요. `paddock groups invites <slug>`에서 쓰지 않는 링크를 회수해 주세요.",
    "groups.invite_exists": "이 사람에게 보낸 초대가 이미 열려 있어요.",
    "groups.already_connected": "이미 연결된 사람이에요. `paddock inbox`에서 대화를 이어 가세요.",
    "groups.stale_revision": "그사이 그룹이 바뀌었어요. 같은 명령을 다시 실행해 주세요.",
    "groups.connect_rate_limited": "오늘 보낼 수 있는 소개 요청을 다 썼어요. 내일 다시 해 주세요.",
    "groups.invite_rate_limited": "오늘 보낼 수 있는 초대를 다 썼어요. 내일 다시 해 주세요.",
    "groups.handle_required": "먼저 handle을 정해야 해요: `paddock profile set --handle <handle>`.",
    "groups.secret_detected": "비밀 값처럼 보이는 것이 있어 서버가 받지 않았어요.",
    "confirmation_required": "확인이 없어 서버가 받지 않았어요.",
}
KIND_MESSAGES = {
    "no_token": "로그인이 필요해요: `paddock login` (references/me.md 순서).",
    "unauthenticated": "서버가 이 Mac의 로그인을 받지 않아요 (회수됐거나 만료). `paddock login`으로 다시 로그인하세요.",
    "offline": "서버에 닿지 않았어요. 나중에 다시 해 주세요.",
    "unavailable": "서버가 지금 답하지 못해요. 나중에 다시 해 주세요.",
    "unknown_result": "서버에 닿았는지 알 수 없어요. `paddock groups`로 결과를 확인한 뒤 필요하면 다시 해 주세요.",
    "redirect": "서버가 다른 주소로 보내려 해서 멈췄어요.",
    "origin_not_allowed": "서버 주소를 쓸 수 없어요.",
    "rate_limited": "요청이 너무 많아요. 잠시 뒤 다시 해 주세요.",
    "bad_response": "서버 응답이 예상한 모양이 아니에요.",
}


def _p(text: str = "", err: bool = False) -> None:
    print(text, flush=True, file=sys.stderr if err else sys.stdout)


def error_text(e) -> str:  # noqa: ANN001  api.ApiError
    code = e.message_code or e.reason
    text = MESSAGES.get(code or "")
    if text is None:
        text = KIND_MESSAGES.get(e.kind) or f"서버가 받지 않았어요 ({code or e.kind})."
    if code == "groups.request_cooldown" and e.retry_after:
        text += f" (다시 요청할 수 있는 때: {e.retry_after})"
    return text


def _slug(raw: str) -> str | None:
    value = (raw or "").strip().lstrip("@").lower()
    return value if SLUG.fullmatch(value) else None


def _handle(raw: str) -> str | None:
    return _slug(raw)


def invite_code(raw: str) -> str | None:
    """The code of an invite link (`<scheme>://<host>/j/<code>` or `/j/<code>`), else None. Only the path is used:
    the host is never contacted."""
    text = (raw or "").strip()
    if "://" in text:
        try:
            parts = urlsplit(text)
        except ValueError:
            return None
        if parts.scheme.lower() not in ("https", "http") or parts.query or parts.fragment:
            return None
        path = parts.path
    elif text.startswith("/j/"):
        path = text
    else:
        return None
    m = _LINK_PATH.fullmatch(path)
    return m.group(1) if m else None


def _secret_rules(*texts: str | None) -> list[str]:
    found: set[str] = set()
    for text in texts:
        if text:
            found.update(secrets.scan(text))
    return sorted(found)


def _text(raw: str | None, limit: int, what: str, multiline: bool = False) -> tuple[str | None, str | None]:
    """(cleaned text, None) or (None, why)."""
    value = clean(raw, 100_000, multiline=multiline)
    if not value:
        return None, f"{what}이(가) 비어 있어요."
    if len(value) > limit:
        return None, f"{what}은(는) {limit}자까지예요 (지금 {len(value)}자)."
    return value, None


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def _key() -> str:
    return str(uuid.uuid4())


def _api():
    from ..api import Api
    return Api()


def _show(doc: dict, fmt: str, before: bool = False) -> None:
    """Draw an answer. `before`: something shown before a change (a preview); with `--format json` it goes to
    standard error, so standard output holds only the change's own answer."""
    if fmt == "json":
        _p(display.dumps(doc), err=before)
        return
    drawn = display.render(doc.get("display") if isinstance(doc, dict) else None)
    _p(drawn or "그릴 수 없는 응답이에요. `--format json`으로 받은 그대로 볼 수 있어요.")


def _data(doc: object) -> dict:
    data = doc.get("data") if isinstance(doc, dict) else None
    return data if isinstance(data, dict) else {}


# ============================================================================================ reads


def _read(args, call) -> int:  # noqa: ANN001
    from ..api import ApiError
    try:
        doc = call(_api())
    except ApiError as e:
        _p(error_text(e))
        return 1
    _show(doc, args.format)
    return 0


def cmd_mine(args) -> int:
    return _read(args, lambda api: api.groups_mine(source_agent()))


def cmd_browse(args) -> int:
    words = " ".join(args.words).strip() or None
    return _read(args, lambda api: api.groups_browse(words, args.cursor, source_agent()))


def cmd_show(args) -> int:
    code = invite_code(args.target)
    if code is not None:
        return _read(args, lambda api: api.invite_preview(code, source_agent()))
    slug = _slug(args.target)
    if slug is None:
        _p("그룹 slug(예: eval-builders)나 초대 링크(…/j/<code>)를 주세요. " + NOTHING_SENT)
        return 2
    return _read(args, lambda api: api.group(slug, "", source_agent()))


def _need_slug(raw: str) -> str | None:
    slug = _slug(raw)
    if slug is None:
        _p("그룹 slug는 3–30자 영문 소문자·숫자·-예요. " + NOTHING_SENT)
    return slug


def cmd_topics(args) -> int:
    slug = _need_slug(args.slug)
    return 2 if slug is None else _read(args, lambda api: api.group_topics(slug, args.tree, source_agent()))


def cmd_members(args) -> int:
    slug = _need_slug(args.slug)
    topic = clean(args.topic, 100) if args.topic else None
    return 2 if slug is None else _read(args, lambda api: api.group_members(slug, topic, source_agent()))


def cmd_member(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None:
        return 2
    if handle is None:
        _p("handle을 주세요 (예: @sam). " + NOTHING_SENT)
        return 2
    return _read(args, lambda api: api.group_member(slug, handle, source_agent()))


def cmd_requests(args) -> int:
    slug = _need_slug(args.slug)
    return 2 if slug is None else _read(args, lambda api: api.group(slug, "requests", source_agent()))


def cmd_invites(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    if args.action is None:
        return _read(args, lambda api: api.group(slug, "invites", source_agent()))
    if args.action != "revoke" or not args.invite_id or not UUID.fullmatch(args.invite_id.lower()):
        _p("초대 회수는 `paddock groups invites <slug> revoke <invite_id>`예요 (id는 `paddock groups invites <slug>`). "
           + NOTHING_SENT)
        return 2
    invite_id = args.invite_id.lower()
    return _change(args, slug, "DELETE", f"invites/{invite_id}", {},
                   f"@{slug}의 초대 {invite_id}를 회수해요. 그 링크나 초대로는 더 들어올 수 없어요.", ("회수", "revoke"))


# ============================================================================================ changes


def _send(api, conf: Confirmation, method: str, slug: str | None, sub: str, fields: dict, fmt: str) -> int:  # noqa: ANN001
    from ..api import ApiError
    try:
        doc = api.group_write(method, slug, sub, fields, _key(), source_agent(), member_words=conf.words,
                              session_ref=conf.session_ref)
    except ApiError as e:
        _p(error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
        return 1
    _show(doc, fmt)
    return 0


def _change(args, slug: str | None, method: str, sub: str, fields: dict, shown: str, words: tuple[str, str]) -> int:
    """A change with nothing to look up first: confirmation, then the one request."""
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        if not conf.ask(shown, words):
            return 2
        return _send(_api(), conf, method, slug, sub, fields, args.format)


def cmd_cancel(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    return _change(args, slug, "DELETE", "requests/mine", {}, f"@{slug}에 보낸 가입 요청을 취소해요.", ("취소", "cancel"))


def cmd_share_existing(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    shown = (f"지금 가진 내 카드를 @{slug}에도 공유해요. 그 그룹 멤버에게는 카드 원문이 아니라 주제 요약만 보여요. "
             "되돌리려면 그 그룹을 나가거나 카드를 내려야 해요.")
    return _change(args, slug, "POST", "share-existing", {}, shown, ("공유", "share"))


def cmd_sharing(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    shown = f"@{slug} 공유 설정을 {args.mode}로 바꿔요: {SHARING_KO[args.mode]}."
    return _change(args, slug, "PUT", "sharing", {"mode": args.mode}, shown, ("저장", "save"))


def cmd_remove(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None or handle is None:
        if handle is None and slug is not None:
            _p("내보낼 사람의 handle을 주세요 (예: @sam). " + NOTHING_SENT)
        return 2
    shown = f"@{handle}를 @{slug}에서 내보내요. 이 사람은 초대로만 다시 들어올 수 있어요."
    return _change(args, slug, "POST", f"members/{handle}/remove", {}, shown, ("내보내기", "remove"))


def cmd_role(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None or handle is None:
        if handle is None and slug is not None:
            _p("역할을 바꿀 사람의 handle을 주세요 (예: @sam). " + NOTHING_SENT)
        return 2
    shown = f"@{slug}에서 @{handle}의 역할을 {args.role}로 바꿔요."
    return _change(args, slug, "PUT", f"members/{handle}/role", {"role": args.role}, shown, ("저장", "save"))


def cmd_connect(args) -> int:
    slug, handle = _need_slug(args.slug), _handle(args.handle)
    if slug is None:
        return 2
    if handle is None:
        _p("소개를 청할 사람의 handle을 주세요 (예: @sam). " + NOTHING_SENT)
        return 2
    why, problem = _text(args.why, WHY_MAX, "--why")
    if why is None:
        _p(f"{problem} {NOTHING_SENT}")
        return 2
    if not _secret_rule_check(why):
        return 2
    shown = f"@{slug}의 @{handle}에게 소개를 청해요. 상대에게 이 이유가 보여요:\n{_quoted(why)}"
    return _change(args, slug, "POST", "connect", {"handle": handle, "why": why}, shown, ("보내기", "send"))


def _secret_rule_check(*texts: str | None) -> bool:
    rules = _secret_rules(*texts)
    if rules:
        _p(f"비밀 값처럼 보이는 것이 있어 서버에 아무것도 보내지 않았어요 ({', '.join(rules)}). 빼고 다시 써 주세요.")
        return False
    return True


def cmd_invite(args) -> int:
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    fields: dict = {}
    if args.handle is not None:
        handle = _handle(args.handle)
        if handle is None or args.uses is not None or args.days is not None:
            _p("handle 초대는 `paddock groups invite <slug> @handle`만 (7일, 한 번). 링크는 --uses/--days. " + NOTHING_SENT)
            return 2
        fields["invitee_handle"] = handle
        shown = f"@{handle}를 @{slug}에 초대해요. 받는 사람의 Paddock 인박스로 초대가 가요."
    else:
        if args.uses is not None and not 1 <= args.uses <= USES_MAX or args.days is not None and not 1 <= args.days <= DAYS_MAX:
            _p(f"--uses는 1–{USES_MAX}, --days는 1–{DAYS_MAX}예요. " + NOTHING_SENT)
            return 2
        if args.uses is not None:
            fields["max_uses"] = args.uses
        if args.days is not None:
            fields["expires_days"] = args.days
        shown = (f"@{slug} 초대 링크를 만들어요"
                 + (f" ({args.days}일" if args.days else " (기본 기간") + (f", {args.uses}회)" if args.uses else ", 기본 횟수)")
                 + ". 링크를 가진 사람은 승인 없이 들어와요. 링크는 이번 출력에 한 번만 보여요.")
    return _change(args, slug, "POST", "invites", fields, shown, ("만들기", "create"))


def cmd_create(args) -> int:
    slug = _slug(args.slug or "")
    if slug is None:
        _p("--slug는 3–30자 영문 소문자·숫자·-예요 (처음과 끝은 영문 소문자나 숫자). " + NOTHING_SENT)
        return 2
    name, why = _text(args.name, NAME_MAX, "--name")
    intro, why2 = _text(args.intro, INTRO_MAX, "--intro", multiline=True)
    if name is None or intro is None:
        _p(f"{why or why2} {NOTHING_SENT}")
        return 2
    if not _secret_rule_check(name, intro):
        return 2
    shown = "\n".join([PUBLIC_SENTENCE, "", f"만들 그룹: {name} (@{slug}) · {POLICY_KO[args.policy]}", "소개 글 전문:",
                       _quoted(intro)])
    return _change(args, None, "POST", "", {"slug": slug, "name": name, "intro": intro, "policy": args.policy}, shown,
                   ("만들기", "create"))


def cmd_edit(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    fields: dict = {}
    lines = [f"@{slug}을(를) 이렇게 고쳐요:"]
    if args.name is not None:
        name, why = _text(args.name, NAME_MAX, "--name")
        if name is None:
            _p(f"{why} {NOTHING_SENT}")
            return 2
        fields["name"] = name
        lines.append(f"- 이름: {name}")
    if args.intro is not None:
        intro, why = _text(args.intro, INTRO_MAX, "--intro", multiline=True)
        if intro is None:
            _p(f"{why} {NOTHING_SENT}")
            return 2
        fields["intro"] = intro
        lines += [f"- 소개 글 전문 ({PUBLIC_SENTENCE})", _quoted(intro)]
    if args.policy is not None:
        fields["policy"] = args.policy
        lines.append(f"- 방식: {POLICY_KO[args.policy]}")
    if not fields:
        _p("바꿀 것을 주세요: --name, --intro, --policy 중 하나 이상. " + NOTHING_SENT)
        return 2
    if not _secret_rule_check(fields.get("name"), fields.get("intro")):
        return 2
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        try:
            group = api.group(slug, "", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        revision = _data(group).get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            _p("이 그룹을 고칠 수 있는 관리자가 아니에요 (그룹 멤버 보기에서 고칠 수 있는 판을 받지 못했어요). " + NOTHING_SENT)
            return 1
        if not conf.ask("\n".join(lines), ("저장", "save")):
            return 2
        return _send(api, conf, "PATCH", slug, "", {"expected_revision": revision, **fields}, args.format)


def cmd_decide(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    who = (args.who or "").strip().lower()
    request_id = who if UUID.fullmatch(who) else None
    handle = None if request_id else _handle(who)
    if request_id is None and handle is None:
        _p("누구의 요청인지 handle(예: @sam)이나 요청 id를 주세요. " + NOTHING_SENT)
        return 2
    decision = "approve" if args.groups_cmd == "approve" else "deny"
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        if request_id is None:
            try:
                listing = api.group(slug, "requests", source_agent())
            except ApiError as e:
                _p(f"{error_text(e)} {NOTHING_CHANGED}")
                return 1
            found = [r for r in _data(listing).get("requests") or [] if isinstance(r, dict) and r.get("handle") == handle]
            rid = found[0].get("request_id") if len(found) == 1 else None
            if not isinstance(rid, str) or not UUID.fullmatch(rid):
                _p(f"@{slug}에 @{handle}의 대기 중인 요청이 없어요. `paddock groups requests {slug}`로 확인해 주세요. "
                   + NOTHING_SENT)
                return 1
            request_id = rid
        who_text = f"@{handle}" if handle else f"요청 {request_id}"
        shown = (f"@{slug}에서 {who_text}의 가입 요청을 승인해요. 바로 그룹 멤버가 돼요." if decision == "approve" else
                 f"@{slug}에서 {who_text}의 가입 요청을 거절해요. 상대에게는 \"요청이 마감됐어요\"만 가요.")
        words = ("승인", "approve") if decision == "approve" else ("거절", "deny")
        if not conf.ask(shown, words):
            return 2
        return _send(api, conf, "POST", slug, f"requests/{request_id}/decide", {"decision": decision}, args.format)


def cmd_leave(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    if args.preview:
        return _read(args, lambda api: api.group(slug, "leave-preview", source_agent()))
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        try:
            preview = api.group(slug, "leave-preview", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        _show(preview, args.format, before=True)
        data = _data(preview)
        numbers = [data.get(k) for k in ("cards_only_here", "cards_shared_here", "pending_intros")]
        if not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in numbers):
            _p("나가기 전에 보여야 할 숫자를 서버에서 받지 못해 멈췄어요. " + NOTHING_SENT)
            return 1
        only, shared, intros = numbers
        shown = (f"@{slug}에서 나가요. 이 그룹에 공유한 내 카드 {shared}개가 이 그룹에서 바로 안 쓰이고, 그중 {only}개는 "
                 f"어느 그룹에도 없게 돼요(나만 봐요). 이 그룹을 통해 기다리던 소개 {intros}건이 취소돼요. 이미 연결된 "
                 "사람과의 대화는 그대로예요.")
        if not conf.ask(shown, ("나가기", "leave")):
            return 2
        return _send(api, conf, "POST", slug, "leave", {}, args.format)


def _ensure_login(conf: Confirmation) -> bool:
    """True when a Paddock login is there (or was just made at the member's terminal)."""
    api = _api()
    if api.current_token_fp() is not None:
        return True
    if conf.terminal is None:
        _p("Paddock 로그인이 먼저 필요해요. 에이전트는 `paddock login --show-notice`부터 로그인 순서(references/me.md)를 "
           "따르고, 로그인을 마친 뒤 같은 `paddock groups join` 명령을 다시 실행하세요. " + NOTHING_SENT)
        return False
    _p("Paddock 로그인이 먼저 필요해요. 로그인을 시작해요.")
    from .. import cli
    rc = cli.main(["login"])
    if rc != 0 or _api().current_token_fp() is None:
        _p("로그인을 마치지 못해 그룹에 들어가지 않았어요. 로그인을 마친 뒤 같은 명령을 다시 실행하세요.")
        return False
    return True


def cmd_join(args) -> int:
    from ..api import ApiError
    code = invite_code(args.target)
    slug = None if code is not None else _slug(args.target)
    if code is None and slug is None:
        _p("초대 링크(…/j/<code>)나 그룹 slug를 주세요. " + NOTHING_SENT)
        return 2
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        if not _ensure_login(conf):
            return 1
        api = _api()
        try:
            preview = api.invite_preview(code, source_agent()) if code else api.group(slug, "", source_agent())
        except ApiError as e:
            _p(f"{error_text(e)} {NOTHING_CHANGED}")
            return 1
        _show(preview, args.format, before=True)
        data = _data(preview)
        target = data.get("slug") if code else slug
        if not isinstance(target, str) or not SLUG.fullmatch(target):
            _p("서버가 들어갈 그룹을 알려 주지 않아 멈췄어요. " + NOTHING_SENT)
            return 1
        if isinstance(data.get("role"), str):
            _p(f"이미 @{target} 멤버예요. " + NOTHING_SENT)
            return 0
        shown = f"@{target}에 들어가요. 들어가면 그룹 멤버에게 내 handle·이름·한 줄 소개가 보여요."
        if not conf.ask(shown, ("들어가기", "join")):
            return 2
        return _send(api, conf, "POST", target, "join", {"invite_code": code} if code else {}, args.format)


def cmd_request(args) -> int:
    from ..api import ApiError
    slug = _need_slug(args.slug)
    if slug is None:
        return 2
    note = None
    if args.note is not None or not args.preview:
        note, why = _text(args.note, NOTE_MAX, "--note")
        if note is None:
            _p(f"{why} 관리자에게 보일 한 줄 메모를 --note로 주세요. {NOTHING_SENT}")
            return 2
        if not _secret_rule_check(note):
            return 2
    if args.preview:
        if not args.share_profile:
            _p(f"@{slug} 관리자에게 보이는 것: 내 handle · 표시 이름 · 한 줄 소개 · 요청 메모"
               + (f"\n요청 메모:\n{_quoted(note)}" if note else ""))
            return 0
        try:
            preview = _api().group(slug, "request-preview", source_agent())
        except ApiError as e:
            _p(error_text(e))
            return 1
        checked = verified_summary(preview)
        if checked is None:
            _p(SUMMARY_UNVERIFIED + " " + NOTHING_SENT)
            return 1
        lines, digest = checked
        _show(preview, args.format)
        if args.format != "json":
            _p("\n".join(lines))
            _p(f"summary_digest: {digest}")
            _p("(이 요약 전체를 멤버에게 그대로 보이고, 멤버가 이 대화에서 요청을 보내라고 하면 "
               f"`paddock groups request {slug} --note \"<메모>\" --share-profile --summary-digest {digest} "
               "--said \"<멤버의 말>\"`로 보내요.)")
        return 0
    if args.summary_digest is not None and not args.share_profile:
        _p("--summary-digest는 --share-profile과 함께만 써요. " + NOTHING_SENT)
        return 2
    if args.share_profile and args.said is not None and not (
            args.summary_digest and re.fullmatch(r"[0-9a-f]{16}", args.summary_digest)):
        _p("주제 요약을 함께 보내려면 먼저 `paddock groups request <slug> --share-profile --preview`의 요약을 멤버에게 "
           "그대로 보이고, 그 summary_digest를 --summary-digest로 주세요. " + NOTHING_SENT)
        return 2
    conf = Confirmation.open(args)
    if conf is None:
        return 2
    with conf:
        api = _api()
        digest = args.summary_digest
        if args.share_profile and conf.terminal is not None:
            try:
                preview = api.group(slug, "request-preview", source_agent())
            except ApiError as e:
                _p(f"{error_text(e)} {NOTHING_CHANGED}")
                return 1
            checked = verified_summary(preview)
            if checked is None:
                _p(SUMMARY_UNVERIFIED + " " + NOTHING_SENT)
                return 1
            lines, digest = checked
            conf.show("\n".join(lines))
        base = (f"@{slug}에 가입 요청을 보내요. 관리자에게 보이는 것: 내 handle · 표시 이름 · 한 줄 소개 · 요청 메모"
                + (" · 위의 주제 요약" if args.share_profile else "") + f"\n요청 메모:\n{_quoted(note)}")
        if not conf.ask(base, ("보내기", "send")):
            return 2
        for _attempt in range(3):
            fields = {"note": note, "share_profile": bool(args.share_profile)}
            if args.share_profile:
                fields["summary_digest"] = digest
            try:
                doc = api.group_write("POST", slug, "requests", fields, _key(), source_agent(),
                                      member_words=conf.words, session_ref=conf.session_ref)
            except ApiError as e:
                if e.message_code != "groups.summary_changed":
                    _p(error_text(e) + ("" if e.kind == "unknown_result" else " " + NOTHING_CHANGED))
                    return 1
                checked = verified_summary(e.preview)
                if checked is None or (e.summary_digest is not None and e.summary_digest != checked[1]):
                    _p("그사이 관리자에게 보일 주제 요약이 바뀌었는데, 새 요약 전체를 받지 못해 멈췄어요. "
                       f"`paddock groups request {slug} --share-profile --preview`로 다시 확인해 주세요. {NOTHING_CHANGED}")
                    return 1
                lines, new = checked
                _p("그사이 관리자에게 보일 주제 요약이 바뀌었어요.")
                if conf.terminal is None:
                    _p("\n".join(lines))
                    _p(f"새 요약 전체를 멤버에게 그대로 보이고 다시 확인받은 뒤 --summary-digest {new}로 다시 실행하세요. "
                       f"{NOTHING_CHANGED}")
                    return 1
                conf.show("\n".join(lines))
                if not conf.ask("이 새 요약으로 보낼까요?", ("보내기", "send")):
                    return 2
                digest = new
                continue
            _show(doc, args.format)
            return 0
        _p("주제 요약이 계속 바뀌어 멈췄어요. 잠시 뒤 다시 해 주세요. " + NOTHING_CHANGED)
        return 1


SUMMARY_AXES = (("building", "만드는 중"), ("exploring", "탐구"), ("looking_for", "찾는 중"),
                ("can_help_with", "도울 수 있음"), ("solved", "해결"))
SUMMARY_UNVERIFIED = "서버가 준 주제 요약과 그 digest가 맞지 않아(또는 요약이 없어) 멈췄어요."


def verified_summary(doc: object) -> tuple[list[str], str] | None:
    """(every line of the topic summary the admins would see, its digest) when the digest is the SHA-256 prefix of the
    summary's canonical JSON (the same rule the server uses), else None: what the member confirms is then exactly
    what the digest covers, shown in full (never cut to a display limit)."""
    data = _data(doc)
    summary, digest = data.get("summary"), data.get("summary_digest")
    if not isinstance(summary, dict) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{16}", digest):
        return None
    if set(summary) != {key for key, _ in SUMMARY_AXES}:
        return None
    canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16] != digest:
        return None
    lines = ["관리자에게 보일 주제 요약 전체 (summary_digest가 가리키는 내용 그대로):"]
    for key, label in SUMMARY_AXES:
        topics = summary[key]
        if not isinstance(topics, list) or not all(isinstance(t, dict) and isinstance(t.get("name"), str)
                                                    for t in topics):
            return None
        names = [display.plain(t["name"], 200) for t in topics]
        lines.append(f"- {label}: {', '.join(names) if names else '없음'}")
    return lines, digest


# ============================================================================================ parser


def cmd_groups(args) -> int:
    handlers = {None: cmd_mine, "browse": cmd_browse, "show": cmd_show, "topics": cmd_topics, "members": cmd_members,
                "member": cmd_member, "request": cmd_request, "cancel": cmd_cancel, "join": cmd_join,
                "leave": cmd_leave, "share-existing": cmd_share_existing, "sharing": cmd_sharing,
                "create": cmd_create, "edit": cmd_edit, "invite": cmd_invite, "invites": cmd_invites,
                "requests": cmd_requests, "approve": cmd_decide, "deny": cmd_decide, "remove": cmd_remove,
                "role": cmd_role, "connect": cmd_connect}
    return handlers[getattr(args, "groups_cmd", None)](args)


def register(sub) -> None:
    fmt = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    fmt.add_argument("--format", choices=["markdown", "json"], default="markdown")
    said = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    said.add_argument("--said", help="the member's own words from this conversation asking for this, verbatim (lets "
                                     "their agent run it; sent with the request)")
    said.add_argument("--session", help="the agent session reference (default: from the agent's environment)")
    write = [fmt, said]

    g = sub.add_parser("groups", allow_abbrev=False, parents=[fmt],
                       help="your Paddock groups: find, look at, join, request, leave, manage (changes only with your "
                            "words or at your terminal)")
    gs = g.add_subparsers(dest="groups_cmd", metavar="<subcommand>")
    p = gs.add_parser("browse", allow_abbrev=False, parents=[fmt], help="find listed groups")
    p.add_argument("words", nargs="*")
    p.add_argument("--cursor")
    p = gs.add_parser("show", allow_abbrev=False, parents=[fmt], help="a group (or the group an invite link opens)")
    p.add_argument("target", metavar="<slug|link>")
    p = gs.add_parser("topics", allow_abbrev=False, parents=[fmt], help="a group's topic map")
    p.add_argument("slug")
    p.add_argument("--tree", action="store_true")
    p = gs.add_parser("members", allow_abbrev=False, parents=[fmt], help="a group's members (members only)")
    p.add_argument("slug")
    p.add_argument("--topic")
    p = gs.add_parser("member", allow_abbrev=False, parents=[fmt], help="one member's topic profile (members only)")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p = gs.add_parser("request", allow_abbrev=False, parents=write, help="ask to join a group")
    p.add_argument("slug")
    p.add_argument("--note", help="one line the group's admins read (up to 200 characters)")
    p.add_argument("--share-profile", action="store_true", help="also show the admins your topic summary")
    p.add_argument("--summary-digest", help="the summary_digest of the summary the member saw (--preview)")
    p.add_argument("--preview", action="store_true", help="show what the admins would see; send nothing")
    p = gs.add_parser("cancel", allow_abbrev=False, parents=write, help="cancel your waiting request")
    p.add_argument("slug")
    p = gs.add_parser("join", allow_abbrev=False, parents=write, help="join with an invite link, a handle invite or an open group")
    p.add_argument("target", metavar="<link|slug>")
    p = gs.add_parser("leave", allow_abbrev=False, parents=write, help="leave a group (shows what changes first)")
    p.add_argument("slug")
    p.add_argument("--preview", action="store_true", help="show what leaving would change; leave nothing")
    p = gs.add_parser("share-existing", allow_abbrev=False, parents=write, help="share your existing cards with a group too")
    p.add_argument("slug")
    p = gs.add_parser("sharing", allow_abbrev=False, parents=write, help="whether new cards go to a group by default")
    p.add_argument("slug")
    p.add_argument("mode", choices=["auto", "ask", "off"])
    p = gs.add_parser("create", allow_abbrev=False, parents=write, help="create a group")
    p.add_argument("--slug", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--intro", required=True, help="one paragraph, public to everyone who finds the group")
    p.add_argument("--policy", choices=list(POLICIES), default="request")
    p = gs.add_parser("edit", allow_abbrev=False, parents=write, help="change a group's name, intro or policy (admins)")
    p.add_argument("slug")
    p.add_argument("--name")
    p.add_argument("--intro")
    p.add_argument("--policy", choices=list(POLICIES))
    p = gs.add_parser("invite", allow_abbrev=False, parents=write, help="make an invite link, or invite a member by handle (admins)")
    p.add_argument("slug")
    p.add_argument("handle", nargs="?", metavar="@handle")
    p.add_argument("--uses", type=int)
    p.add_argument("--days", type=int)
    p = gs.add_parser("invites", allow_abbrev=False, parents=write, help="open invites; `revoke <id>` takes one back (admins)")
    p.add_argument("slug")
    p.add_argument("action", nargs="?", choices=["revoke"])
    p.add_argument("invite_id", nargs="?")
    p = gs.add_parser("requests", allow_abbrev=False, parents=[fmt], help="waiting join requests (admins)")
    p.add_argument("slug")
    for name, text in (("approve", "approve a join request (admins)"), ("deny", "deny a join request (admins)")):
        p = gs.add_parser(name, allow_abbrev=False, parents=write, help=text)
        p.add_argument("slug")
        p.add_argument("who", metavar="<@handle|request_id>")
    p = gs.add_parser("remove", allow_abbrev=False, parents=write, help="remove a member (admins)")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p = gs.add_parser("role", allow_abbrev=False, parents=write, help="make a member admin or member (owners)")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p.add_argument("role", choices=["admin", "member"])
    p = gs.add_parser("connect", allow_abbrev=False, parents=write, help="ask for an introduction to a member of your group")
    p.add_argument("slug")
    p.add_argument("handle", metavar="@handle")
    p.add_argument("--why", required=True, help="why you want to talk (up to 300 characters; they read it)")
    g.set_defaults(func=cmd_groups)
