"""`paddock profile show | set --handle --name --bio | hide | unhide`.

- `show`: `GET /v1/me/profile`, drawn from the server's display shape (`render.py`); `--format json` prints
  `{display, data}` as received.
- `set`, `hide`, `unhide`: `PATCH /v1/me/profile`. Before anything is sent, the values are checked here (lengths, and
  no secret-looking value: `local/secrets.py`). A routine write needs no confirmation (client v0.2.2 on)
 : the change is printed and sent. A confirmation that comes is sent too: the
  member's own words from the conversation (`--said`, sent as `member_words` with a content-free session reference),
  or, at the member's own terminal, the member sees the change and types `save` (`confirmed_in_terminal: true`).

`confirm(...)` is shared with `paddock devices revoke` (`auth/account.py`).
"""

from __future__ import annotations

import json
import uuid

from paddock_member.profile import render
from paddock_member.wording import LOGIN_NEEDED, NEED_CONFIRMATION, NOTHING_SENT, not_typed, type_to_confirm

__all__ = ["confirm", "register", "save_handle"]

HANDLE_MAX = 31
NAME_MAX = 60
BIO_MAX = 120
SAVE_WORDS = ("save",)
HANDLE_RULE = ("A handle is 3-30 characters: lowercase letters, digits and -, starting and ending with a letter or "
               "digit.")


def _p(text: str) -> None:
    print(text, flush=True)


def login_hint(e) -> str | None:  # noqa: ANN001  api.ApiError
    return LOGIN_NEEDED if e.kind in ("no_token", "unauthenticated") else None


def confirm(args, shown: str, words: tuple[str, ...]) -> tuple[bool, str | None, str | None, bool]:
    """(go ahead, the member's words or None, session reference, confirmed at the member's terminal). Says why when
    not. Routine writes need no confirmation (client v0.2.2 on): with neither `--said` nor the member's
    terminal, `shown` is printed and the answer is go ahead without one."""
    from paddock_member.auth.login import member_terminal
    from paddock_member.inbox.commands import check_words, session_ref

    if getattr(args, "said", None) is not None:
        said, why = check_words(args.said)
        if said is None:
            _p(why or NEED_CONFIRMATION)
            return False, None, None, False
        return True, said, session_ref(args), False
    tty = member_terminal()
    if tty is None:
        _p(shown.rstrip("\n"))
        return True, None, None, False
    try:
        tty.write(shown.rstrip("\n") + "\n")
        tty.write(type_to_confirm(words[0]))
        typed = tty.readline().strip()
    finally:
        tty.close()
    if typed in words:
        return True, None, None, True
    _p(not_typed(words[0]))
    return False, None, None, False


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
            return None, f"--{attr} is empty."
        if len(value) > limit:
            return None, f"--{attr} takes up to {limit} characters (now {len(value)})."
        fields[name] = value
    if not fields:
        return None, "Give at least one change: --handle, --name or --bio."
    return fields, None


def _describe(fields: dict) -> str:
    names = {"handle": "handle", "display_name": "name", "bio": "bio"}
    lines = ["Change your Paddock profile (members of your channels see it):"]
    for key, value in fields.items():
        if key == "profile_hidden":
            lines.append("- " + ("hide your bio and topic profile (your handle and name stay in channel member lists)"
                                 if value else "show your bio and topic profile again"))
        else:
            lines.append(f"- {names[key]}: {'@' if key == 'handle' else ''}{value}")
    return "\n".join(lines)


def _error_sentence(e) -> str:  # noqa: ANN001  api.ApiError
    code = e.message_code or e.reason
    if code == "profile.handle_taken":
        return "That handle is taken. Pick another one."
    if code == "profile.handle_change_too_soon":
        return "A handle can change only once every 30 days."
    if code == "profile.secret_detected":
        return "The server did not save it: something looks like a secret value."
    if code == "confirmation_required":
        return "The server did not save it: the change had no confirmation."
    if e.status == 422:
        return f"Not saved: a value breaks the rules ({e.reason or 'invalid_input'}). " + HANDLE_RULE
    return login_hint(e) or f"Not saved ({e.kind}). Try again later."


def _patch(api, fields: dict, said: str | None, ref: str | None, source_agent: str,  # noqa: ANN202
           at_terminal: bool = False):
    return api.set_profile(fields, str(uuid.uuid4()), source_agent, member_words=said, session_ref=ref,
                           confirmed_in_terminal=at_terminal)


def save_handle(api, handle: str, source_agent: str = "manual") -> tuple[bool, str]:
    """The first login's handle, typed by the member at their terminal (`confirmed_in_terminal`): (saved, why not)."""
    from paddock_member.api import ApiError

    handle = handle.strip().lstrip("@").lower()
    if not 1 <= len(handle) <= HANDLE_MAX or not handle.isascii() or _secret_rules({"handle": handle}):
        return False, HANDLE_RULE
    try:
        _patch(api, {"handle": handle}, None, None, source_agent, at_terminal=True)
    except ApiError as e:
        return False, _error_sentence(e)
    return True, ""


def _write(args, fields: dict) -> int:
    from paddock_member.api import Api, ApiError
    from paddock_member.inbox.commands import source_agent

    rules = _secret_rules(fields)
    if rules:
        _p(f"Something looks like a secret value ({', '.join(rules)}). {NOTHING_SENT}")
        return 2
    go, said, ref, at_terminal = confirm(args, _describe(fields), SAVE_WORDS)
    if not go:
        return 2
    try:
        doc = _patch(Api(), fields, said, ref, source_agent(), at_terminal)
    except ApiError as e:
        _p(_error_sentence(e))
        return 1
    _p("Saved.")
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
            _p(f"{why} {NOTHING_SENT}")
            return 2
        return _write(args, fields)
    if sub in ("hide", "unhide"):
        return _write(args, {"profile_hidden": sub == "hide"})
    try:
        doc = Api().profile(source_agent())
    except ApiError as e:
        _p(login_hint(e) or f"Could not get your profile from the Paddock server ({e.kind}). Try again later.")
        return 1
    if getattr(args, "format", "markdown") == "json":
        _p(json.dumps(render.safe_json({"display": doc.get("display"), "data": doc.get("data")}), ensure_ascii=False,
                      indent=2))
        return 0
    _p(render.render(doc.get("display")) or "The profile answer could not be drawn.")
    return 0


def register(sub) -> None:
    said_help = ("the member's own words from this conversation asking for this change, verbatim (lets their agent "
                 "run it; sent with the request)")
    p = sub.add_parser("profile", help="your Paddock profile: handle, name, bio (seen by members of your channels)")
    p.add_argument("--format", choices=["markdown", "json"], default="markdown")
    psub = p.add_subparsers(dest="profile_cmd")
    show = psub.add_parser("show", help="show your profile")
    show.add_argument("--format", choices=["markdown", "json"], default="markdown")
    s = psub.add_parser("set", help="change handle, name or bio")
    s.add_argument("--handle")
    s.add_argument("--name")
    s.add_argument("--bio")
    for name, text in (("hide", "hide your bio and topic profile from members of your channels"),
                       ("unhide", "show them again")):
        psub.add_parser(name, help=text)
    for parser in (s, psub.choices["hide"], psub.choices["unhide"]):
        parser.add_argument("--said", help=said_help)
        parser.add_argument("--session", help="the agent session reference (default: from the agent's environment)")
    p.set_defaults(func=cmd_profile)
