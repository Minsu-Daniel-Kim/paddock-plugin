"""MBR-04: sending is idempotent and survives crashes, offline periods, 401 and concurrent runs (member-agent §7-4).
The P-1b robustness tests (truncated files, unknown records, recursion, hook < 1 s and exit 0) are in tests/collector."""
import time

import pytest

from fixtures.sessions import approve_without_sending, good_batch, queue_request, settings, write_claude
from paddock_member import api, cli
from paddock_member.collector import pipeline as collector
from paddock_member.collector import switches
from paddock_member.outbox import send, store


def auto_mode():
    switches.set_switch("ask_before_send", False, "command")
    switches.set_switch("first_review_done", True, "t")


def test_MBR_04_same_draft_twice_one_contribution(env, server, monkeypatch):
    """MBR-04: the same draft processed twice (collector rerun, approve twice, resend) is one contribution."""
    auto_mode()
    write_claude(env, sid="s1")
    collector.run(trigger="t", settings=settings(), force_batch=True)
    collector.run(trigger="t", settings=settings(), force_batch=True)
    [d] = store.all_drafts()
    assert d["state"] == "sent" and server.stored() == 1 and len(server.contribution_posts()) == 1
    d["state"], d["result"] = "approved", None                  # e.g. a crash lost the "sent" mark
    store.save(d)
    send.send_due()
    assert len(server.contribution_posts()) == 2 and server.stored() == 1
    assert store.load(d["draft_id"])["result"]["contribution_id"] == next(iter(server.contributions.values()))


def test_MBR_04_killed_while_sending_then_rerun(env, server, monkeypatch):
    """MBR-04: the process dies after the server stored the contribution but before the answer was recorded; the
    rerun sends the same idempotency_key and the server still has one contribution."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    approve_without_sending(monkeypatch, ref)
    real = api.Api.contribute

    def die_after_post(self, body, source_agent="manual", expect_token_fp=None):
        real(self, body, source_agent, expect_token_fp)
        raise SystemExit(137)                                   # killed: nothing after the request runs
    with monkeypatch.context() as m:
        m.setattr(api.Api, "contribute", die_after_post)
        with pytest.raises(SystemExit):
            send.send_due()
    assert store.load(ref.split("@")[0])["state"] == "sending" and server.stored() == 1
    send.send_due(now=time.time() + 1)                          # next run (the named backoff does not apply: no error)
    assert store.load(ref.split("@")[0])["state"] == "sent"
    assert server.stored() == 1 and len(server.contribution_posts()) == 2


def test_MBR_04_offline_then_online_sends_once(env, server):
    """MBR-04: offline, the draft stays in the outbox; the next run after the server is back sends it once, and
    later runs send nothing more."""
    auto_mode()
    server.go_offline()
    write_claude(env, sid="s1")
    t = time.time()
    collector.run(trigger="t", settings=settings(), force_batch=True, now=t)
    [d] = store.all_drafts()
    assert stats_offline_stop(d) and server.requests == []
    collector.run(trigger="t", settings=settings(), now=t + 60)  # still offline
    server.go_online()
    collector.run(trigger="t", settings=settings(), now=t + 120)
    collector.run(trigger="t", settings=settings(), now=t + 7200)
    assert len(server.contribution_posts()) == 1 and store.load(d["draft_id"])["state"] == "sent"


def stats_offline_stop(d) -> bool:
    """Offline is found by the first request of the run (GET /v1/me), before any POST: the draft keeps its state and
    no attempt is counted."""
    return d["state"] == "approved" and d["send"]["attempts"] == 0


def test_MBR_04_offline_post_keeps_the_draft_with_backoff(env, server, monkeypatch):
    """A POST that cannot connect keeps the draft approved with a backoff, and it goes out once later."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    approve_without_sending(monkeypatch, ref)
    real = api.Api.contribute

    def offline(self, body, source_agent="manual", expect_token_fp=None):
        raise api.ApiError("offline")
    with monkeypatch.context() as m:
        m.setattr(api.Api, "contribute", offline)
        send.send_due()
    d = store.load(ref.split("@")[0])
    assert d["state"] == "approved" and d["send"]["last_error"] == "offline" and d["send"]["next_at"] > time.time()
    send.send_due()                                             # inside the backoff: waits
    assert server.contribution_posts() == [] and real is api.Api.contribute
    send.send_due(now=d["send"]["next_at"] + 1)
    send.send_due(now=d["send"]["next_at"] + 2)
    assert len(server.contribution_posts()) == 1 and store.load(d["draft_id"])["state"] == "sent"


def test_MBR_04_401_stops_and_doctor_shows(env, server, capsys):
    """MBR-04: a 401 stops sending (no POST) and doctor says the login is needed."""
    auto_mode()
    del server.members[env.auth.token]
    env.fake.batch = lambda ids: good_batch(ids, label=f"Topic {ids[0][:6]}")
    write_claude(env, sid="s1")
    write_claude(env, sid="s2", turns=[("Another task", "Done.")])
    stats = collector.run(trigger="t", settings=settings(), force_batch=True)
    assert stats["send"]["stopped"] == "unauthenticated" and server.contribution_posts() == []
    assert {d["state"] for d in store.all_drafts()} == {"quarantined"}
    capsys.readouterr()
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "로그인 필요" in out and "unauthenticated" in out


def test_MBR_04_two_at_once_one_works(env, server):
    """MBR-04: a second collector run or a second sender started while one works does nothing."""
    with collector.RunLock(collector.config.lock_path()):
        assert collector.run(trigger="t", settings=settings()) == {"skipped": "another collector run holds the lock"}
    auto_mode()
    write_claude(env, sid="s1")
    with store.lock() as held:
        assert held
        collector.run(trigger="t", settings=settings(), force_batch=True)
        assert send.send_due() == {"skipped": "locked"}
    assert server.contribution_posts() == []
    send.send_due()
    assert len(server.contribution_posts()) == 1
