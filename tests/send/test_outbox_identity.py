"""MBR-12: a queued draft is bound to the member and token that approved it (member-agent §13.6)."""
import pytest

from fixtures.server import MEMBER_A
from fixtures.sessions import TOKEN_A, TOKEN_A2, TOKEN_B, approve_without_sending, queue_request
from paddock_member import cli
from paddock_member.outbox import send, store


@pytest.mark.parametrize("change", ["other_member", "same_member_new_token", "server_401"])
def test_MBR_12_identity_change_quarantines(env, server, monkeypatch, capsys, change):
    """MBR-12: a draft approved with A's token is not sent after (1) logging in as B, (2) A's new token, (3) a 401;
    `outbox list` and `doctor` show it as needing a new approval, and a later login does not send it either."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    approve_without_sending(monkeypatch, ref)
    approval = store.load(ref.split("@")[0])["approval"]
    assert approval["member_id"] == MEMBER_A and approval["api_origin"] == server.url
    assert len(approval["token_fp"]) == 16 and TOKEN_A not in str(approval)
    if change == "other_member":
        env.auth.token = TOKEN_B
    elif change == "same_member_new_token":
        env.auth.token = TOKEN_A2
    else:
        del server.members[TOKEN_A]                      # revoked on the server: 401
    stats = send.send_due()
    d = store.load(ref.split("@")[0])
    assert server.contribution_posts() == [] and d["state"] == "quarantined"
    assert stats.get("stopped") == ("unauthenticated" if change == "server_401" else None)
    capsys.readouterr()
    cli.main(["outbox", "list"])
    assert "needs a new approval" in capsys.readouterr().out
    cli.main(["doctor"])
    out = capsys.readouterr().out
    assert "(1 need a new approval)" in out and TOKEN_A not in out and TOKEN_B not in out
    cli.main(["doctor", "--verbose"])
    out = capsys.readouterr().out
    assert "needs a new approval" in out and TOKEN_A not in out and TOKEN_B not in out
    env.auth.token = TOKEN_A2                            # logs in again with a working token
    send.send_due()
    assert server.contribution_posts() == [] and store.load(ref.split("@")[0])["state"] == "quarantined"
    assert cli.main(["outbox", "approve", store.ref(store.load(ref.split("@")[0]), [])]) == 0   # re-approved by name
    assert len(server.contribution_posts()) == 1


def test_MBR_12_unknown_result_resend_same_token_only(env, server, monkeypatch, capsys):
    """MBR-12: a draft whose response was lost is resent with the same idempotency_key only while the token is the
    same (one contribution on the server); after a token change it is not resent and shows "may already be up"."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch, label="First question")
    server.lose_next_response = True
    assert cli.main(["outbox", "approve", ref]) == 0
    d = store.load(ref.split("@")[0])
    assert d["state"] == "sending" and server.stored() == 1
    send.send_due(now=d["send"]["next_at"] + 1)
    posts = server.contribution_posts()
    assert len(posts) == 2 and posts[0]["body"]["idempotency_key"] == posts[1]["body"]["idempotency_key"]
    assert server.stored() == 1 and store.load(ref.split("@")[0])["state"] == "sent"

    ref2 = queue_request(monkeypatch, label="Second question")
    server.lose_next_response = True
    cli.main(["outbox", "approve", ref2])
    assert server.stored() == 2 and len(server.contribution_posts()) == 3
    env.auth.token = TOKEN_A2
    d2 = store.load(ref2.split("@")[0])
    send.send_due(now=d2["send"]["next_at"] + 1)
    d2 = store.load(ref2.split("@")[0])
    assert len(server.contribution_posts()) == 3 and d2["state"] == "quarantined" and d2["reason"] == "maybe_sent"
    capsys.readouterr()
    cli.main(["outbox", "list"])
    assert "may already be shared: check with `paddock me`" in capsys.readouterr().out


def test_MBR_12_login_changing_during_a_send_run_sends_nothing(env, server, monkeypatch):
    """Fresh-session trust review (M4-12): the POST carries only the token whose fingerprint matched the approval; a
    login that changes between the check and the request sends nothing and quarantines the draft."""
    from paddock_member import api
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    approve_without_sending(monkeypatch, ref)
    real_me = api.Api.me

    def me_then_switch(self, *a, **k):
        out = real_me(self, *a, **k)
        env.auth.token = TOKEN_B                     # another member logs in right after the check
        return out
    monkeypatch.setattr(api.Api, "me", me_then_switch)
    stats = send.send_due()
    assert stats["stopped"] == "identity_changed" and server.contribution_posts() == []
    assert store.load(ref.split("@")[0])["state"] == "quarantined"
