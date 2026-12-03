"""`paddock`: the member CLI (standard library argparse).

Each subpackage that has `register(subparsers)` adds its own commands (found with pkgutil): `auth` (login, logout,
whoami, devices), `collector` (hook, run, preview, doctor, settings), `groups` (channels), `outbox` (outbox, contribute,
me, retract), `inbox` (inbox, inbox respond / reply / thread / close, contact), `install` (setup, uninstall),
`profile` (profile), `sharing` (folders, card-types), `knowledge` (ask, cards, questions), `insights` (insights),
`account` (account delete). `paddock hook <agent> <event>`
takes a fast path without argparse (agent hooks: < 1 s, exit 0). Routine channel, profile, inbox, contact and device
writes need no confirmation. New text going out (card approval, `questions ask|answer`, `insights send|approve`),
`account delete` and the
writes that widen sharing need the member's own words from the conversation (`--said "..."`) or, where offered, the
member at their own terminal; without them nothing is sent. That check stops mistakes; it is not a security boundary
against an agent allowed to run arbitrary code.

When a command could not reach the Paddock server (`api` kind `offline`), its output ends with one more line
(`offline_hint`, on stderr): an agent's sandbox may block the network, and the member can approve running `paddock`
outside the sandbox or run it in their own terminal. It is an explanation for the member, named after the agent whose
shell marker is set; it never tells the agent to change its own permissions, and Paddock never changes them.
"""
from __future__ import annotations

import argparse
import importlib
import os
import pkgutil
import re
import sys

from . import __version__


class QuietParser(argparse.ArgumentParser):
    """argparse whose usage errors never repeat a value: an unrecognised option is named without what was attached to
    it (`--opt=<value>` shows as `--opt=…`), loose values show as `…`, an explicit argument argparse ignored is not
    quoted, and anything else that looks like a secret or a Paddock token is masked. A token pasted into any option,
    known or not, never reaches the screen or an agent's transcript. Sub-parsers inherit this class
    (`add_subparsers` uses the parent's class)."""

    def error(self, message: str):  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: {quiet_error(message)}\n")


def quiet_error(message: str) -> str:
    head, sep, rest = message.partition("unrecognized arguments: ")
    if sep:
        shown = []
        for tok in rest.split(" "):
            if tok.startswith("-") and len(tok) > 1:
                name, eq, _value = tok.partition("=")
                shown.append(name + ("=…" if eq else ""))
            else:
                shown.append("…")
        message = head + sep + " ".join(shown)
    message = re.sub(r"(explicit argument) .*", r"\1 '…'", message)
    from .install.setup_hooks import mask
    return mask(message)


def build_parser() -> argparse.ArgumentParser:
    ap = QuietParser(prog="paddock", description="Paddock member client", allow_abbrev=False)
    ap.add_argument("--version", action="version", version=f"paddock-member {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="<command>")
    package = sys.modules[__package__]
    for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda i: i.name):
        if not info.ispkg:
            continue
        mod = importlib.import_module(f"{__package__}.{info.name}")
        register = getattr(mod, "register", None)
        if callable(register):
            register(sub)
    _no_abbreviations(ap)
    return ap


def _no_abbreviations(parser: argparse.ArgumentParser) -> None:
    """No parser accepts an abbreviated long option: `--sa` must never stand for `--said` (the member's words)."""
    parser.allow_abbrev = False
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub in action.choices.values():
                _no_abbreviations(sub)


# The agent named in the offline hint, by the shell marker it sets (`inbox.commands.AGENT_ENV_MARKERS`).
AGENT_NAMES = {"CODEX_THREAD_ID": "Codex", "CODEX_TOOL_CALL_ID": "Codex", "CLAUDECODE": "Claude Code",
               "GEMINI_CLI": "Gemini CLI"}


def offline_hint() -> str:
    """The line after an offline error: what the member can do when an agent's sandbox blocks the network."""
    from .inbox.commands import AGENT_ENV_MARKERS

    agent = next((AGENT_NAMES.get(k) for k in AGENT_ENV_MARKERS if os.environ.get(k) and AGENT_NAMES.get(k)), None)
    where = f"inside {agent}'s sandbox" if agent else "inside an AI agent's sandbox"
    return (f"Note: could not reach the Paddock server. If this ran {where}, the sandbox may block the network: "
            "the member can approve running `paddock` outside the sandbox, or run it in their own terminal. The member "
            "decides that approval; the agent does not change it.")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["hook"] and len(argv) >= 3:       # fast path: no argparse, no heavy imports
        from .collector import hook
        return hook.main(argv[1], argv[2])
    args = build_parser().parse_args(argv)
    from . import api

    api.reset_offline()
    try:
        return int(args.func(args) or 0)
    finally:
        if api.offline_seen():
            print(offline_hint(), file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
