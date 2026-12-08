"""MBR-11 (identity-and-groups §13.1; security-data §13.5), reduced by ADR-023 [023.2] (M11-22) and the notice decision
of 2026-12-07 (CG-25, M13-10): a Mac without a sign-in record collects nothing until the member signs in, and the hooks
stay silent (the once-a-day "connect a login" note of the v1 branch was removed). A record of an earlier notice version
counts: a signed-in member is never asked to sign in again because the notice changed.

The collector and the hook run for real on synthetic sessions; the auth subpackage is the fake one of
`fixtures/sessions.py` (its accepted notice version is set per step) and the headless agents are the fake runner.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest

from fixtures.sessions import env, write_claude  # noqa: F401  (the `env` fixture)
from paddock_member import config as member_config
from paddock_member.collector import config, hook
from paddock_member.collector import pipeline as collector
from paddock_member.collector.adapters import ADAPTERS
from paddock_member.outbox import send


def _hook(event: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
          agent: str = "claude_code") -> str:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert hook.main(agent, event) == 0
    return capsys.readouterr().out


def _markers() -> list[str]:
    d = config.marks_dir()
    return os.listdir(d) if os.path.isdir(d) else []


LOGIN_NOTE_WORDS = ("로그인을 연결해 주세요", "connect a login", "notice changed")


@pytest.mark.parametrize("earlier", [3, 4])
def test_MBR_11_no_consent_record_blocks_collection_until_login(env, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                                                capsys: pytest.CaptureFixture[str],
                                                                earlier: int) -> None:
    """MBR-11, CG-25 (safety core: nothing is read before the member has signed in): without a sign-in record the
    collector neither scans nor extracts and nothing is sent; every hook of every agent prints nothing, leaves no
    marker, starts no run and writes no file. Once the member signed in (a record of v4, or of v3 from an earlier
    client), collection runs as before."""
    env.auth.notice = None
    assert member_config.NOTICE_VERSION == 4 and not member_config.consent_ok()
    write_claude(env, sid="s1")
    discovered: list[str] = []
    for name, ad in ADAPTERS.items():
        original = ad.discover
        monkeypatch.setattr(ad, "discover", lambda *a, _n=name, _o=original: discovered.append(_n) or _o(*a))
    assert collector.run(baseline=0.0, force_batch=True) == {"skipped": "no_consent"}
    assert send.send_due() == {"skipped": "no_consent"}
    assert discovered == [] and env.fake.calls == 0

    before = sorted(str(p) for p in Path(member_config.paddock_dir()).rglob("*")) \
        if os.path.isdir(member_config.paddock_dir()) else []
    for agent, event in (("claude_code", "SessionStart"), ("claude_code", "UserPromptSubmit"),
                         ("claude_code", "Stop"), ("codex", "SessionStart"), ("gemini_cli", "BeforeAgent"),
                         ("antigravity", "PreInvocation"), ("antigravity", "SessionStart")):
        assert _hook(event, capsys, monkeypatch, agent=agent) == ""
    assert _markers() == []
    after = sorted(str(p) for p in Path(member_config.paddock_dir()).rglob("*")) \
        if os.path.isdir(member_config.paddock_dir()) else []
    assert after == before                                                   # no stamp, no marker, no state file

    env.auth.notice = earlier                                                # signed in (now, or under v3)
    st = collector.run(baseline=0.0, force_batch=True)
    assert "skipped" not in st and st["chunks"] == 1
    assert "claude_code" in discovered and env.fake.calls >= 1


def test_MBR_11_login_note_is_gone_from_the_client() -> None:
    """MBR-11 (ADR-023 [023.2]): the once-a-day "connect a login" note exists nowhere in the client: not in the hook
    module, not in any source file, the plugin or the member documents."""
    assert not hasattr(hook, "login_note") and not hasattr(hook, "LOGIN_NOTE")
    client = Path(__file__).resolve().parents[2]
    files = [*(client / "src").rglob("*.py"), *(client / "plugins").rglob("*.md"), client / "README.md",
             client / "SECURITY.md"]
    hits = [str(f) for f in files if any(w in f.read_text("utf-8") for w in LOGIN_NOTE_WORDS) or
            "login_note" in f.read_text("utf-8")]
    assert hits == []
