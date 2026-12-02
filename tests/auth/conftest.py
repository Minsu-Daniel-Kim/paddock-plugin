"""Fixtures for the member login tests (MBR-09). Run from the repo root: `uv run pytest client/paddock-member/tests/auth`.

The client package has no `pyproject.toml` of its own yet (M4-12 adds it), so `client/paddock-member/src` is put on
`sys.path` here. Everything real but the places: `HOME` is a temporary directory (consent.json), the Keychain is a
throw-away keychain file (`security create-keychain`), and the terminal is a pseudo-terminal opened by its path.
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

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from paddock_member.auth import keychain, login  # noqa: E402

ORIGIN = "https://api.paddock.test"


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
def terminal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Terminal]:
    master, slave = os.openpty()
    fcntl.fcntl(master, fcntl.F_SETFL, fcntl.fcntl(master, fcntl.F_GETFL) | os.O_NONBLOCK)
    term = Terminal(master, os.ttyname(slave))
    monkeypatch.setattr(login, "TTY_PATH", term.path)
    yield term
    os.close(master)
    os.close(slave)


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
    monkeypatch.setenv(keychain.KEYCHAIN_ENV, str(path))
    yield path
    subprocess.run([keychain.SECURITY, "delete-keychain", str(path)], check=False, capture_output=True)
