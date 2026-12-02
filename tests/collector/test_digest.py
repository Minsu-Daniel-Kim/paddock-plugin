"""MBR-04 (P-1b robustness, ported): digest limits, redaction shapes, outbox idempotence, failure kinds, and the
read-only commands (doctor, preview)."""
import json

import pytest

from fixtures.sessions import FakeRunner, settings, write_claude, write_codex
from paddock_member import cli
from paddock_member.collector import config, digest, extract, switches
from paddock_member.collector import pipeline as collector
from paddock_member.collector.adapters import claude_code
from paddock_member.collector.ledger import Ledger
from paddock_member.local import secrets as redact
from paddock_member.outbox import store


def test_digest_cap_keeps_head_and_tail_and_shrinks_replies_first(env):
    turns = [(f"Prompt {i}: " + "word " * 300, f"Reply {i}: " + "answer " * 400) for i in range(60)]
    p = claude_code.parse(write_claude(env, sid="big", turns=turns), 0)
    text, _ = digest.build("claude_code", "cli@default", "interactive", p)
    assert len(text) <= config.DIGEST_MAX_CHARS
    assert "Prompt 0:" in text and "Prompt 59:" in text            # beginning and end both kept


def test_redaction_marks_every_secret_shape():
    pw = "S3cr3tPassw0rd"
    samples = [  # (text, the part that must disappear)
        ("postgres://app:" + pw + "@db.example.com:5432/main", pw),
        ("DB_PASSWORD=" + "hunter2-but-longer-9", "hunter2-but-longer-9"),
        ("xoxb-" + "123456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx", "AbCdEfGhIjKlMnOpQrStUvWx"),
        ("sk-" + "proj-" + "Ab3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z", "Ab3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"),
        ("eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk",
         "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
    ]
    for text, secret in samples:
        out, types = redact.redact(f"before {text} after")
        assert types and secret not in out, text[:12]
        assert redact.scan_payload({"evidence": [{"summary": f"before {text} after"}]}), text[:12]


def test_same_input_twice_gives_the_same_outbox(env):
    switches.set_switch("first_review_done", True, "t")
    write_claude(env, sid="s1")
    write_codex(env, sid="88888888-8888-8888-8888-888888888888")
    collector.run(trigger="t", settings=settings(), force_batch=True)
    first = json.dumps(store.all_drafts(), sort_keys=True)
    collector.run(trigger="t", settings=settings(), force_batch=True)
    assert json.dumps(store.all_drafts(), sort_keys=True) == first and store.all_drafts()


# A single timeout is the task's problem, not the runner's (test_one_timeout_retries_... in test_extraction.py). In P-1b
# this case also backed claude off because claude batched the codex notes; batches now go to the session's own agent.
@pytest.mark.parametrize("kind", ["auth", "error"])
def test_other_cli_failures_back_off_only_that_runner(env, monkeypatch, kind):
    calls = []

    def call(runner, prompt, schema, s, model=None, timeout=None):
        calls.append(runner)
        if runner == "claude":
            raise extract.ExtractError(kind)
        return FakeRunner()(runner, prompt, schema, s, model)
    monkeypatch.setattr(extract, "call", call)
    write_claude(env, sid="s1")
    write_codex(env, sid="99999999-9999-9999-9999-999999999999")
    collector.run(trigger="t", settings=settings())
    led = Ledger()
    assert led.one("SELECT last_error FROM arms WHERE runner='claude'")["last_error"] == kind
    assert led.one("SELECT COUNT(*) AS n FROM notes")["n"] == 1      # codex went ahead
    assert calls.count("codex") >= 1


def test_doctor_and_preview_show_counts_not_secrets(env, capsys):
    assert cli.main(["doctor"]) == 0 and "collector: 아직 돈 적 없음" in capsys.readouterr().out
    write_claude(env, sid="s1", turns=[("Use key AKIA" + "Q7XK2M3PLW4RT6ZN to deploy", "Deployed.")])
    collector.run(trigger="t", settings=settings(), force_batch=True)
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "claude_code" in out and "mode auto_and_ask" in out and "processed" in out and "pending=1" in out
    assert env.auth.token not in out
    assert cli.main(["preview"]) == 0
    out = capsys.readouterr().out
    assert "aws-access-key=1" in out and "AKIA" not in out and '"contribute_context"' not in out
