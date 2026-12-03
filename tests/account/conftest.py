"""Fixtures for `paddock account delete` (CK_25, see tests/README.md): the real client (real `paddock_member.auth`)
against the HTTPS fake server, the member token in a throw-away keychain file and `HOME` a temporary directory with no
agent config from the machine running the tests."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
SRC = TESTS.parent / "src"
for _p in (SRC, TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from fixtures.server import MEMBER_A, FakeServer  # noqa: E402
from paddock_member import api  # noqa: E402
from paddock_member.auth import keychain  # noqa: E402

MEMBER_TOKEN = "pdt_" + "D" * 43
POLL_TOKEN = "plt_" + "P" * 22
CLEARED = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "GEMINI_CLI",
           "CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "PADDOCK_API_URL")


@pytest.fixture
def member(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeServer]:
    """Member A (@avery) logged in: the member token and a login poll token in the test keychain."""
    if sys.platform != "darwin":
        pytest.skip("macOS Keychain (/usr/bin/security) is only on macOS")
    for name in CLEARED:
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    kc = tmp_path / "paddock-test.keychain-db"
    subprocess.run([keychain.SECURITY, "create-keychain", "-p", "paddock-test-only", str(kc)], check=True,
                   capture_output=True)
    monkeypatch.setattr(api, "BUILD", "dev")
    monkeypatch.setenv(keychain.KEYCHAIN_ENV, str(kc))
    s = FakeServer(https=True)
    monkeypatch.setenv("PADDOCK_API_URL", s.url)
    monkeypatch.setenv("SSL_CERT_FILE", s.cafile)
    s.members[MEMBER_TOKEN] = MEMBER_A
    s.profile_of(MEMBER_A).update({"handle": "avery", "display_name": "Avery Sample"})
    keychain.store(api.api_origin(), MEMBER_TOKEN)
    keychain.store_poll_token(api.api_origin(), POLL_TOKEN)
    yield s
    s.stop()
    subprocess.run([keychain.SECURITY, "delete-keychain", str(kc)], check=False, capture_output=True)
