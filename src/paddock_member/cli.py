"""`paddock`: the member CLI (stdlib argparse, ADR-020 [020.7] / P-1b decision 1).

Each subpackage that has `register(subparsers)` adds its own commands (found with pkgutil): `auth` (login, logout;
M4-11), `collector` (hook, run, preview, doctor, settings), `outbox` (outbox, contribute, me, retract), `install`
(setup, uninstall). `paddock hook <agent> <event>` takes a fast path without argparse (agent hooks: < 1 s, exit 0).
There is no command that answers an introduction (ACT-26); answers go through Discord.
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import sys

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="paddock", description="Paddock member client")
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
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["hook"] and len(argv) >= 3:       # fast path: no argparse, no heavy imports
        from .collector import hook
        return hook.main(argv[1], argv[2])
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
