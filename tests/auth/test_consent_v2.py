"""MBR-11 with notice v2 (identity-and-groups §13.1; security-data §13.5; M11-06): a Mac whose member accepted only
the v1 notice collects nothing until the member logs in with v2, and the hooks say so once a day.

The collector and the hook run for real on synthetic sessions; the auth subpackage is the fake one of
`fixtures/sessions.py` (its accepted notice version is set per step) and the headless agents are the fake runner.
"""

from __future__ import annotations

import io
import json
import os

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


def test_MBR_11_v1_consent_blocks_collection_until_login(env, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    """MBR-11: with only the v1 consent, the collector neither scans nor extracts and nothing is sent; every hook
    leaves no marker and starts no run; SessionStart (or a prompt) tells the agent once a day "로그인을 연결해 주세요:
    paddock login" and nothing more. After the member accepted v2 at login, collection runs as before."""
    env.auth.notice = 1
    assert member_config.NOTICE_VERSION == 2 and not member_config.consent_ok()
    write_claude(env, sid="s1")
    discovered: list[str] = []
    for name, ad in ADAPTERS.items():
        original = ad.discover
        monkeypatch.setattr(ad, "discover", lambda *a, _n=name, _o=original: discovered.append(_n) or _o(*a))
    assert collector.run(baseline=0.0, force_batch=True) == {"skipped": "no_consent"}
    assert send.send_due() == {"skipped": "no_consent"}
    assert discovered == [] and env.fake.calls == 0

    first = _hook("SessionStart", capsys, monkeypatch)
    context = json.loads(first)["hookSpecificOutput"]["additionalContext"]
    assert "로그인을 연결해 주세요: paddock login" in context
    assert _hook("SessionStart", capsys, monkeypatch) == ""                 # once a day
    assert _hook("UserPromptSubmit", capsys, monkeypatch) == ""
    assert _hook("Stop", capsys, monkeypatch) == "" and _markers() == []
    stamp = os.path.join(member_config.paddock_dir(), "login_note.json")
    member_config.write_json_atomic(stamp, {"noted_at": 0})                  # a day later
    agy = json.loads(_hook("PreInvocation", capsys, monkeypatch, agent="antigravity"))
    assert "paddock login" in agy["injectSteps"][0]["systemMessage"]["systemMessage"]

    env.auth.notice = None                                                   # never accepted any notice: silence
    member_config.write_json_atomic(stamp, {"noted_at": 0})
    assert _hook("SessionStart", capsys, monkeypatch) == ""

    env.auth.notice = 2                                                      # logged in with the v2 notice
    st = collector.run(baseline=0.0, force_batch=True)
    assert "skipped" not in st and st["chunks"] == 1
    assert "claude_code" in discovered and env.fake.calls >= 1
    out = _hook("SessionStart", capsys, monkeypatch)
    assert "로그인을 연결해 주세요" not in out
