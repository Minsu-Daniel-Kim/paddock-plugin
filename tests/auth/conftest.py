"""Fixtures for the member login tests (MBR_09, MBR_01, MBR_11, IDN_10, see tests/README.md). Run `uv run pytest tests/auth`.

`src` and `tests` are also put on `sys.path` here, so these tests run without the pytest settings in pyproject.toml.
Everything real but the places: `HOME` is a temporary directory (consent.json, the pending login file), the Keychain is
a throw-away keychain file (`security create-keychain`), the terminal is a pseudo-terminal opened by its path, the
Paddock API is the HTTPS fake server (`fixtures/server.py`, trusted through `SSL_CERT_FILE`), the browser is a recorder,
and the clock of the login wait is a fake one (no real sleeping in-process).
"""

from __future__ import annotations

import errno
import fcntl
import os
import socket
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

from fixtures.server import FakeServer  # noqa: E402
from paddock_member import api  # noqa: E402
from paddock_member.auth import device, keychain, login  # noqa: E402

ORIGIN = "https://api.paddock.test"
AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID")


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


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No agent shell markers from the shell that runs the tests, and no request can reach a real server: the API
    origin is a closed local port unless a test starts the fake server."""
    for name in AGENT_MARKERS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PADDOCK_API_URL", f"http://127.0.0.1:{_closed_port()}")


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Terminal]:
    master, slave = os.openpty()
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    term = Terminal(master, os.ttyname(slave))
    monkeypatch.setattr(login, "TTY_PATH", term.path)
    yield term
    os.close(master)
    os.close(slave)


@pytest.fixture
def no_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login, "TTY_PATH", "/nonexistent/paddock-tty")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setenv("HOME", str(path))
    return path


@pytest.fixture
def test_keychain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A throw-away keychain file (never the login keychain); macOS only."""
    if sys.platform != "darwin":
        pytest.skip("macOS Keychain (/usr/bin/security) is only on macOS; the client supports macOS only ([020.7])")
    path = tmp_path / "paddock-test.keychain-db"
    subprocess.run([keychain.SECURITY, "create-keychain", "-p", "paddock-test-only", str(path)], check=True,
                   capture_output=True)
    monkeypatch.setattr(api, "BUILD", "dev")        # only a development build honours KEYCHAIN_ENV
    monkeypatch.setenv(keychain.KEYCHAIN_ENV, str(path))
    yield path
    subprocess.run([keychain.SECURITY, "delete-keychain", str(path)], check=False, capture_output=True)


@pytest.fixture
def login_server(home: Path, test_keychain: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeServer]:
    """The HTTPS fake Paddock API as this client's origin (a development build reads PADDOCK_API_URL)."""
    s = FakeServer(https=True)
    monkeypatch.setenv("PADDOCK_API_URL", s.url)
    monkeypatch.setenv("SSL_CERT_FILE", s.cafile)
    yield s
    s.stop()


@dataclass
class Clock:
    now: float = 1_800_000_000.0
    sleeps: list[float] = field(default_factory=list)
    on_sleep: list = field(default_factory=list)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        for hook in self.on_sleep:
            hook()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(device, "_now", c.time)
    monkeypatch.setattr(device, "_sleep", c.sleep)
    return c


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    opened: list[str] = []
    monkeypatch.setattr(device, "open_browser", lambda url: opened.append(url) or True)
    return opened
