"""`paddock profile show | set --handle --name --bio | hide | unhide`.

- `show`: `GET /v1/me/profile`, drawn from the server's display shape (`render.py`); `--format json` prints
  `{display, data}` as received.
- `set`, `hide`, `unhide`: `PATCH /v1/me/profile` with one confirmation. Before anything is sent, the values are
  checked here (lengths, and no secret-looking value: `local/secrets.py`); then either the member's agent passes the
  member's own words from the conversation (`--said`, sent as `member_words` with a content-free session reference),
  or the member, at their own terminal, sees the change and types `저장` (`confirmed_in_terminal: true`). With neither,
  nothing is sent (exit 2). Like the inbox answers, this guards against an agent's mistake; it is not a security
  boundary (SECURITY.md).

`confirm(...)` is shared with `paddock devices revoke` (`auth/account.py`).
"""

from __future__ import annotations

import json
import uuid

from paddock_member.profile import render

__all__ = ["confirm", "register", "save_handle"]

HANDLE_MAX = 31
NAME_MAX = 60
BIO_MAX = 120
SAVE_WORDS = ("저장", "save")
HANDLE_RULE = "handle은 3–30자 영문 소문자·숫자·-이고 처음과 끝은 영문 소문자나 숫자예요."
NEED_CONFIRMATION = ("이 명령은 멤버가 이 대화에서 직접 요청했을 때만 에이전트가 멤버의 말을 그대로 --said \"<멤버의 말>\"에 넣어 "
                     "실행하거나, 멤버가 자기 터미널에서 직접 입력해 확인해요. 아무것도 보내지 않았어요.")


def _p(text: str) -> None:
    print(text, flush=True)


def login_hint(e) -> str | None:  # noqa: ANN001  api.ApiError
    return {"no_token": "로그인이 필요해요: `paddock login`.",
            "unauthenticated": "서버가 이 Mac의 token을 받지 않아요(회수됐거나 만료). `paddock login`으로 다시 로그인하세요."
            }.get(e.kind)


def confirm(args, shown: str, words: tuple[str, str]) -> tuple[bool, str | None, str | None]:
    """(go ahead, the member's words or None for a terminal confirmation, session reference). Says why when not."""
    from paddock_member.auth.login import member_terminal
    from paddock_member.inbox.commands import check_words, session_ref

    if getattr(args, "said", None) is not None:
        said, why = check_words(args.said)
        if said is None:
            _p(why or NEED_CONFIRMATION)
            return False, None, None
        return True, said, session_ref(args)
    tty = member_terminal()
    if tty is None:
        _p(NEED_CONFIRMATION)
        return False, None, None
    try:
        tty.write(shown.rstrip("\n") + "\n")
        tty.write(f"계속하려면 '{words[0]}'(또는 '{words[1]}')를 입력하세요. 다른 입력은 취소예요: ")
        typed = tty.readline().strip()
    finally:
        tty.close()
    if typed in words:
        return True, None, None
    _p(f"'{words[0]}'를 입력하지 않아 아무것도 보내지 않았어요.")
    return False, None, None


def _secret_rules(values: dict) -> list[str]:
    from paddock_member.local import secrets

    found: set[str] = set()
    for value in values.values():
        if isinstance(value, str):
            found.update(secrets.scan(value))
    return sorted(found)


def _fields(args) -> tuple[dict | None, str | None]:
    """The fields of `profile set`, cleaned and checked, or (None, why)."""
    from paddock_member.inbox.store import clean

    fields: dict = {}
    if args.handle is not None:
        handle = args.handle.strip().lstrip("@").lower()
        if not 1 <= len(handle) <= HANDLE_MAX or clean(handle, HANDLE_MAX) != handle:
            return None, HANDLE_RULE
        fields["handle"] = handle
    for name, attr, limit in (("display_name", "name", NAME_MAX), ("bio", "bio", BIO_MAX)):
        raw = getattr(args, attr)
        if raw is None:
            continue
        value = clean(raw, 10_000)
        if not value:
            return None, f"--{attr}가 비어 있어요."
        if len(value) > limit:
            return None, f"--{attr}는 {limit}자까지예요 (지금 {len(value)}자)."
        fields[name] = value
    if not fields:
        return None, "바꿀 것을 주세요: --handle, --name, --bio 중 하나 이상."
    return fields, None


def _describe(fields: dict) -> str:
    names = {"handle": "handle", "display_name": "이름", "bio": "한 줄 소개"}
    lines = ["Paddock 프로필을 이렇게 바꿔요 (같은 그룹 멤버에게 보여요):"]
    for key, value in fields.items():
        if key == "profile_hidden":
            lines.append("- 한 줄 소개와 주제 수준 프로필을 " + ("숨겨요 (handle과 이름은 그룹 멤버 목록에 남아요)"
                                                       if value else "다시 보여요"))
        else:
            lines.append(f"- {names[key]}: {'@' if key == 'handle' else ''}{value}")
    return "\n".join(lines)


def _error_sentence(e) -> str:  # noqa: ANN001  api.ApiError
    code = e.message_code or e.reason
    if code == "profile.handle_taken":
        return "그 handle은 이미 쓰이고 있어요. 다른 handle을 골라 주세요."
    if code == "profile.handle_change_too_soon":
        return "handle은 30일에 한 번만 바꿀 수 있어요."
    if code == "profile.secret_detected":
        return "비밀 값처럼 보이는 것이 있어 서버가 저장하지 않았어요."
    if code == "confirmation_required":
        return "확인이 없어 서버가 저장하지 않았어요."
    if e.status == 422:
        return f"값이 규칙에 맞지 않아 저장하지 않았어요 ({e.reason or 'invalid_input'}). " + HANDLE_RULE
    return login_hint(e) or f"저장하지 못했어요 ({e.kind}). 나중에 다시 해 주세요."


def _patch(api, fields: dict, said: str | None, ref: str | None, source_agent: str):  # noqa: ANN202
    return api.set_profile(fields, str(uuid.uuid4()), source_agent, member_words=said, session_ref=ref)


def save_handle(api, handle: str, source_agent: str = "manual") -> tuple[bool, str]:
    """The first login's handle, typed by the member at their terminal (`confirmed_in_terminal`): (saved, why not)."""
    from paddock_member.api import ApiError

    handle = handle.strip().lstrip("@").lower()
    if not 1 <= len(handle) <= HANDLE_MAX or not handle.isascii() or _secret_rules({"handle": handle}):
        return False, HANDLE_RULE
    try:
        _patch(api, {"handle": handle}, None, None, source_agent)
    except ApiError as e:
        return False, _error_sentence(e)
    return True, ""


def _write(args, fields: dict) -> int:
    from paddock_member.api import Api, ApiError
    from paddock_member.inbox.commands import source_agent

    rules = _secret_rules(fields)
    if rules:
        _p(f"비밀 값처럼 보이는 것이 있어 아무것도 보내지 않았어요 ({', '.join(rules)}).")
        return 2
    go, said, ref = confirm(args, _describe(fields), SAVE_WORDS)
    if not go:
        return 2
    try:
        doc = _patch(Api(), fields, said, ref, source_agent())
    except ApiError as e:
        _p(_error_sentence(e))
        return 1
    _p("저장했어요.")
    drawn = render.render(doc.get("display"))
    if drawn:
        _p(drawn)
    return 0


def cmd_profile(args) -> int:
    from paddock_member.api import Api, ApiError
    from paddock_member.inbox.commands import source_agent

    sub = getattr(args, "profile_cmd", None) or "show"
    if sub == "set":
        fields, why = _fields(args)
        if fields is None:
            _p(f"{why} 아무것도 보내지 않았어요.")
            return 2
        return _write(args, fields)
    if sub in ("hide", "unhide"):
        return _write(args, {"profile_hidden": sub == "hide"})
    try:
        doc = Api().profile(source_agent())
    except ApiError as e:
        _p(login_hint(e) or f"서버에 닿지 않아 프로필을 받지 못했어요 ({e.kind}). 나중에 다시 해 주세요.")
        return 1
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps(render.safe_json({"display": doc.get("display"), "data": doc.get("data")}), ensure_ascii=False,
                      indent=2))
        return 0
    _p(render.render(doc.get("display")) or "프로필을 그릴 수 없는 응답이에요.")
    return 0


def register(sub) -> None:
    said_help = ("the member's own words from this conversation asking for this change, verbatim (lets their agent "
                 "run it; sent with the request)")
    p = sub.add_parser("profile", help="your Paddock profile: handle, name, one-line bio (seen by your groups' members)")
    p.add_argument("--format", choices=["markdown", "json"], default="markdown")
    psub = p.add_subparsers(dest="profile_cmd")
    show = psub.add_parser("show", help="show your profile")
    show.add_argument("--format", choices=["markdown", "json"], default="markdown")
    s = psub.add_parser("set", help="change handle, name or bio (you at your terminal, or your agent with --said)")
    s.add_argument("--handle")
    s.add_argument("--name")
    s.add_argument("--bio")
    for name, text in (("hide", "hide your bio and topic profile from your groups' members"),
                       ("unhide", "show them again")):
        psub.add_parser(name, help=text)
    for parser in (s, psub.choices["hide"], psub.choices["unhide"]):
        parser.add_argument("--said", help=said_help)
        parser.add_argument("--session", help="the agent session reference (default: from the agent's environment)")
    p.set_defaults(func=cmd_profile)
