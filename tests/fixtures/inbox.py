"""Synthetic inbox items in the M4-23 display shape (invented names and text only), and a pseudo-terminal standing in
for the member's own terminal (M4-24)."""
from __future__ import annotations

import errno
import fcntl
import os
import sys
import threading
import time
import uuid

import pytest

from paddock_member.inbox import commands


def item(kind: str = "intro_proposal", status: str = "new", respondable: bool | None = None, **kw) -> dict:
    """A synthetic InboxItem (invented names and text only)."""
    iid = kw.pop("id", str(uuid.uuid4()))
    respondable = (kind == "intro_proposal" and status == "new") if respondable is None else respondable
    doc = {"id": iid, "kind": kind, "created_at": "2026-12-02T09:00:00Z", "status": status,
           "title": kw.pop("title", f"Synthetic {kind} title"),
           "body": kw.pop("body", "Member Rowan Example works on a synthetic data pipeline.\nThey asked about caching."),
           "facts": kw.pop("facts", [{"label": "Why", "value": "both work on synthetic caching"}]),
           "actions": kw.pop("actions", [{"label": "Accept", "command": f"paddock inbox respond {iid} accept"},
                                         {"label": "Decline", "command": f"paddock inbox respond {iid} decline"}]
                             if respondable else []),
           "respondable": respondable}
    doc.update(kw)
    return doc


class Terminal:
    """The master side of a pseudo-terminal; `path` is the slave the command opens as its terminal."""

    def __init__(self, master: int, path: str):
        self.master, self.path, self.screen = master, path, bytearray()

    def type(self, text: str) -> None:
        os.write(self.master, text.encode("utf-8"))

    def drain(self) -> str:
        while True:
            try:
                chunk = os.read(self.master, 65536)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EIO):
                    break
                raise
            if not chunk:
                break
            self.screen += chunk
        return self.screen.decode("utf-8", "replace")

    def wait_for(self, text: str, timeout: float = 5.0, after: int = 0) -> None:
        """Wait until `text` appears on the screen after byte offset `after`."""
        deadline = time.monotonic() + timeout
        while True:
            self.drain()
            if text in bytes(self.screen[after:]).decode("utf-8", "replace"):
                return
            if time.monotonic() > deadline:
                raise AssertionError(f"terminal never showed {text!r}")
            time.sleep(0.005)


@pytest.fixture
def terminal(monkeypatch):
    """The member at a terminal: standard input is the pseudo-terminal and the command's TTY_PATH points at it."""
    for k in commands.AGENT_ENV_MARKERS:          # the test itself may run inside an agent's shell
        monkeypatch.delenv(k, raising=False)
    master, slave = os.openpty()
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    term = Terminal(master, os.ttyname(slave))
    monkeypatch.setattr(commands, "TTY_PATH", term.path)
    stdin = open(term.path, encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", stdin)
    yield term
    stdin.close()
    os.close(master)
    os.close(slave)


def run_at_terminal(term: Terminal, argv: list[str], typed: str | None) -> int:
    """Run `paddock <argv>` in a thread; when it asks, type `typed` (+ Enter) at the terminal."""
    from paddock_member import cli
    result: dict = {}
    term.drain()
    start = len(term.screen)
    t = threading.Thread(target=lambda: result.setdefault("rc", cli.main(argv)), daemon=True)
    t.start()
    if typed is not None:
        term.wait_for("to go ahead", after=start)
        term.type(typed + "\n")
    t.join(10)
    assert not t.is_alive(), "command did not finish"
    return result["rc"]
