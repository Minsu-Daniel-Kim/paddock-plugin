"""Fixtures for `paddock profile`, `paddock whoami` and `paddock devices` (IDN-10, MBR-01, see tests/README.md).

The real client against the HTTPS fake server (`fixtures/server.py`), with a member token in a throw-away keychain
file, `HOME` a temporary directory and the member's terminal a pseudo-terminal.
"""

from __future__ import annotations

import errno
import fcntl
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
SRC = TESTS.parent / "src"
for _p in (SRC, TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from fixtures.server import MEMBER_A, FakeServer  # noqa: E402
from paddock_member import api  # noqa: E402
from paddock_member.auth import keychain, login  # noqa: E402

AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID")
MEMBER_TOKEN = "pdt_" + "M" * 43


@dataclass
class Terminal:
    master: int
    path: str
    screen: bytearray = field(default_factory=bytearray)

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

    def wait_for(self, text: str, timeout: float = 5.0) -> None:
        deadline = time.monotonic() + timeout
        while text not in self.drain():
            if time.monotonic() > deadline:
                raise AssertionError(f"terminal never showed {text!r}")
            time.sleep(0.005)


@pytest.fixture
def member(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeServer]:
    """A logged-in member: the HTTPS fake server as the origin and `MEMBER_TOKEN` (member A) in the Keychain."""
    if sys.platform != "darwin":
        pytest.skip("macOS Keychain (/usr/bin/security) is only on macOS")
    for name in AGENT_MARKERS:
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    kc = tmp_path / "paddock-test.keychain-db"
    subprocess.run([keychain.SECURITY, "create-keychain", "-p", "paddock-test-only", str(kc)], check=True,
                   capture_output=True)
    monkeypatch.setattr(api, "BUILD", "dev")
    monkeypatch.setenv(keychain.KEYCHAIN_ENV, str(kc))
    monkeypatch.setattr(login, "TTY_PATH", "/nonexistent/paddock-tty")
    s = FakeServer(https=True)
    monkeypatch.setenv("PADDOCK_API_URL", s.url)
    monkeypatch.setenv("SSL_CERT_FILE", s.cafile)
    s.members[MEMBER_TOKEN] = MEMBER_A
    keychain.store(api.api_origin(), MEMBER_TOKEN)
    yield s
    s.stop()
    subprocess.run([keychain.SECURITY, "delete-keychain", str(kc)], check=False, capture_output=True)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Terminal]:
    master, slave = os.openpty()
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    term = Terminal(master, os.ttyname(slave))
    monkeypatch.setattr(login, "TTY_PATH", term.path)
    yield term
    os.close(master)
    os.close(slave)

