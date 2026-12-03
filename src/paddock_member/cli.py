"""`paddock`: the member CLI (standard library argparse).

Each subpackage that has `register(subparsers)` adds its own commands (found with pkgutil): `auth` (login, logout),
`collector` (hook, run, preview, doctor, settings), `outbox` (outbox, contribute, me, retract), `inbox`
(inbox, inbox respond / reply / thread / close, contact), `install` (setup, uninstall). `paddock hook <agent> <event>`
takes a fast path without argparse (agent hooks: < 1 s, exit 0). An introduction is answered by the member's agent
only with the member's own words from the conversation (`paddock inbox respond ... --said "..."`), or by the member at
their own terminal; without either it sends nothing. That check stops mistakes; it is not a security boundary against
an agent allowed to run arbitrary code.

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
import sys

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="paddock", description="Paddock member client", allow_abbrev=False)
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
    if agent:
        cause = (f"{agent}의 sandbox 안에서 실행 중이라 네트워크가 막혔을 수 있어요. 멤버에게 이렇게 전해 주세요: "
                 "`paddock` 명령을 sandbox 밖에서 실행하도록 승인하거나")
    else:
        cause = ("AI 에이전트의 sandbox 안에서 실행했다면 네트워크가 막혔을 수 있어요. 그때는 멤버가 `paddock` 명령을 "
                 "sandbox 밖에서 실행하도록 승인하거나")
    return (f"참고: Paddock 서버에 닿지 못했어요. {cause}, 자기 터미널에서 직접 실행하면 돼요. "
            "승인 설정은 멤버가 정하고 에이전트가 대신 바꾸지 않아요.")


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
