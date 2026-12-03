"""`paddock folders list | on <path> | off <path>` and `paddock card-types [list] | on <type> | off <type>`.

Folders (this Mac only, no server request): the folder settings in `~/.paddock/policies/projects.json`
(`local/policy.py`). A path is normalised with `realpath` and nothing inside the folder is read (the entry's key comes
from the path alone).
- `off` narrows what Paddock reads, so it applies at once: from the next collector run nothing under that folder is
  read, extracted or sent (the collector checks the policy before reading a session, before extraction and right
  before sending).
- `on` widens it, so it needs the member's own words from the conversation (`--said "<words>"` or `--said-stdin`,
  checked with `inbox.commands.check_words`) or a confirmation the member types at their own terminal; without either
  nothing changes. A folder inside another switched-off folder (or inside Paddock's own data folder) stays off.

Card types (one server write each, `PUT /v1/me/card-types` through `api.py`): `list` reads `sharing_scope` from
`GET /v1/me`; `on` and `off` both change what the server shares, so both need the member's words or the terminal
confirmation, and without them no request is made at all. The member's type names map to the server's fields
(`open-problems` is `technical_problems`).

As everywhere, the words check stops an agent's mistakes; it is not a security boundary against an agent allowed to
run arbitrary code on this Mac (SECURITY.md).
"""

from __future__ import annotations

import os
import re
import sys

from ..wording import (CARD_TYPES, LOGIN_NEEDED, NEED_CONFIRMATION, NOTHING_CHANGED, NOTHING_SENT, card_type_label,
                       not_typed, type_to_confirm)

STDIN_MAX = 10_000
# A template the agent did not fill in (`<what the member said>`): never the member's words.
_PLACEHOLDER = re.compile(r"<[^<>\n]{1,80}>")


def _p(text: str = "") -> None:
    print(text, flush=True)


def _words(args) -> tuple[bool, str | None, str | None]:
    """(given, the member's words or None, why not). `given` is False when neither --said nor --said-stdin was used."""
    from ..inbox.commands import check_words
    said, from_stdin = getattr(args, "said", None), bool(getattr(args, "said_stdin", False))
    if said is not None and from_stdin:
        return True, None, "Use --said or --said-stdin, not both."
    if said is None and not from_stdin:
        return False, None, None
    raw = sys.stdin.read(STDIN_MAX + 1).rstrip("\n") if from_stdin else said
    if _PLACEHOLDER.search(raw or ""):
        return True, None, "That is a placeholder, not the member's words. Pass only what the member said."
    words, why = check_words(raw)
    return True, words, why


def confirm(args, shown: str, word: str, outcome: str) -> tuple[bool, str | None]:
    """(go ahead, the member's words or None when they confirmed at their own terminal). Says why when not, and
    `outcome` ("Nothing changed." / "Nothing was sent.") then."""
    from ..groups.confirm import member_terminal
    given, words, why = _words(args)
    if given:
        if words is None:
            why = why or ""
            _p(why[:-len(NOTHING_SENT)] + outcome if why.endswith(NOTHING_SENT) else f"{why} {outcome}")
            return False, None
        _p(shown)
        return True, words
    term = member_terminal()
    if term is None:
        _p(NEED_CONFIRMATION if outcome == NOTHING_SENT else NEED_CONFIRMATION.replace(NOTHING_SENT, outcome, 1))
        return False, None
    try:
        term.write("\n" + shown.rstrip("\n") + "\n")
        typed = term.ask(type_to_confirm(word))
    finally:
        term.close()
    if typed == word:
        return True, None
    _p(not_typed(word, outcome))
    return False, None


# ============================================================================================ folders


def _shown_path(root: str) -> str:
    home = os.path.realpath(os.path.expanduser("~"))
    return "~" + root[len(home):] if root == home or root.startswith(home + os.sep) else root


def cmd_folders(args) -> int:
    from ..local import policy
    sub = getattr(args, "folders_cmd", None) or "list"
    try:
        if sub == "list":
            return _folders_list(policy)
        if sub == "off":
            (root,) = policy.set_off_folders([args.path])
            _p(f"Switched off: {_shown_path(root)}. From the next collector run nothing under it is read, made into "
               "draft cards or shared.")
            return 0
        return _folder_on(args, policy)
    except policy.PolicyFileError:
        _p(f"The folder settings file cannot be read ({_shown_path(policy.config.policies_path())}), so every folder "
           f"is treated as off. {NOTHING_CHANGED} Fix or move the file, then try again.")
        return 1


def _folders_list(policy) -> int:  # noqa: ANN001
    entries = policy.folder_entries()
    off = [e for e in entries if e["sharing"] == "off"]
    _p(f"Folders switched off on this Mac: {len(off)}" + (" (every other folder is read)" if off else
                                                         " (every folder is read)"))
    for e in off:
        _p(f"- {_shown_path(os.path.realpath(e['root']))}")
    back_on = [e for e in entries if e["sharing"] == "on"]
    for e in back_on:
        _p(f"- {_shown_path(os.path.realpath(e['root']))}: on again")
    _p("Paddock's own data folder (~/.paddock) is always off. Switch a folder off: `paddock folders off <path>`.")
    return 0


def _folder_on(args, policy) -> int:  # noqa: ANN001
    root = os.path.realpath(os.path.expanduser(args.path))
    entries = policy.folder_entries()
    if not any(e["sharing"] == "off" and os.path.realpath(e["root"]) == root for e in entries):
        still = [e["root"] for e in entries if e["sharing"] == "off" and policy.inside(root, e["root"])]
        if still or policy.inside(root, policy.config.paddock_dir()):
            where = _shown_path(os.path.realpath(still[0])) if still else "~/.paddock"
            _p(f"{_shown_path(root)} is inside {where}, which is switched off; it stays off. {NOTHING_CHANGED}")
            return 1
        _p(f"{_shown_path(root)} is not switched off. {NOTHING_CHANGED}")
        return 0
    shown = (f"Switch {_shown_path(root)} back on: from the next collector run, agent sessions in it can become draft "
             "cards again (each is still shared only after the member approves it).")
    ok, _words_given = confirm(args, shown, "on", NOTHING_CHANGED)
    if not ok:
        return 2
    root, outcome = policy.set_on_folder(root)
    if outcome == "on":
        _p(f"Switched on: {_shown_path(root)}.")
        return 0
    if outcome == "already_on":
        _p(f"{_shown_path(root)} is not switched off. {NOTHING_CHANGED}")
        return 0
    _p(f"{_shown_path(root)} is inside {_shown_path(outcome.split(':', 1)[1])}, which is switched off; it stays off. "
       f"{NOTHING_CHANGED}")
    return 1


# ============================================================================================ card types


def _type_field(raw: str) -> str | None:
    return CARD_TYPES.get((raw or "").strip().lower())


def _api_error(e) -> str:  # noqa: ANN001  api.ApiError
    if e.kind in ("no_token", "unauthenticated"):
        return LOGIN_NEEDED
    if e.kind == "unknown_result":
        return "Not known whether the server got it. Check with `paddock card-types`, then run it again if needed."
    if (e.message_code or e.reason) == "confirmation_required":
        return "The server refused it: the change had no confirmation."
    return f"The Paddock server did not take it ({e.message_code or e.reason or e.kind})."


def cmd_card_types(args) -> int:
    from ..api import Api, ApiError
    sub = getattr(args, "card_types_cmd", None) or "list"
    if sub == "list":
        try:
            me = Api().me()
        except ApiError as e:
            _p(_api_error(e))
            return 1
        scope = me.get("sharing_scope") if isinstance(me.get("sharing_scope"), dict) else {}
        cats = scope.get("categories") if isinstance(scope.get("categories"), dict) else {}
        _p("Card types (what Paddock may share):")
        for name, field in CARD_TYPES.items():
            value = cats.get(field)
            _p(f"- {name}: {'on' if value is True else 'off' if value is False else 'unknown'}")
        _p("Change one: `paddock card-types on <type>` or `paddock card-types off <type>`.")
        return 0
    field = _type_field(args.type)
    if field is None:
        _p(f"Card types: {', '.join(CARD_TYPES)}. {NOTHING_SENT}")
        return 2
    turn_on = sub == "on"
    label = card_type_label(field)
    shown = (f"Turn the card type {label} {'on' if turn_on else 'off'}: "
             + ("draft cards of this type can be shared again (each only after the member approves it)."
                if turn_on else "Paddock stops sharing cards of this type."))
    ok, words = confirm(args, shown, sub, NOTHING_SENT)
    if not ok:
        return 2
    from ..groups.confirm import source_agent
    from ..inbox.commands import session_ref
    try:
        doc = Api().set_card_types({field: turn_on}, source_agent(), member_words=words,
                                   confirmed_in_terminal=words is None,
                                   session_ref=session_ref(args) if words is not None else None)
    except ApiError as e:
        _p(_api_error(e))
        return 1
    data = doc.get("data") if isinstance(doc, dict) and isinstance(doc.get("data"), dict) else {}
    types = data.get("card_types") if isinstance(data.get("card_types"), dict) else {}
    now = types.get(field)
    _p(f"Card type {label}: {'on' if now is True else 'off' if now is False else ('on' if turn_on else 'off')}.")
    return 0


# ============================================================================================ parser


def register(sub) -> None:
    said_help = ("the member's own words from this conversation asking for this, verbatim (lets their agent run it)")

    def add_said(parser) -> None:  # noqa: ANN001
        parser.add_argument("--said", help=said_help)
        parser.add_argument("--said-stdin", action="store_true", help="read the member's words from standard input")
        parser.add_argument("--session", help="the agent session reference (default: from the agent's environment)")

    f = sub.add_parser("folders", allow_abbrev=False,
                       help="folders on this Mac Paddock may read: list | on <path> | off <path>")
    fs = f.add_subparsers(dest="folders_cmd", metavar="<subcommand>")
    fs.add_parser("list", allow_abbrev=False, help="the folders switched off")
    p = fs.add_parser("off", allow_abbrev=False, help="switch a folder off (at once; nothing under it is read)")
    p.add_argument("path")
    p = fs.add_parser("on", allow_abbrev=False,
                      help="switch a folder back on (only with the member's words or at their terminal)")
    p.add_argument("path")
    add_said(p)
    f.set_defaults(func=cmd_folders)

    c = sub.add_parser("card-types", allow_abbrev=False,
                       help="which card types Paddock shares: list | on <type> | off <type> (types: "
                            + ", ".join(CARD_TYPES) + ")")
    cs = c.add_subparsers(dest="card_types_cmd", metavar="<subcommand>")
    cs.add_parser("list", allow_abbrev=False, help="each card type, on or off")
    for name, text in (("on", "share cards of this type again"), ("off", "stop sharing cards of this type")):
        p = cs.add_parser(name, allow_abbrev=False, help=text + " (only with the member's words or at their terminal)")
        p.add_argument("type", metavar="<type>")
        add_said(p)
    c.set_defaults(func=cmd_card_types)
