"""MBR_10 and GRP_22 fixes from the safety review: every approval by the member names a concrete set of groups
(the default `auto` groups are resolved when approving and sent explicitly; a content-only reference no longer
approves anything, and a draft approved that way by an earlier version waits for a new approval); a draft's text cannot
move the terminal cursor over the groups line."""
from __future__ import annotations

import pytest

from fixtures.server import MEMBER_A, MEMBER_B, server  # noqa: F401
from fixtures.sessions import env, fake, queue_request  # noqa: F401
from paddock_member import api, cli
from paddock_member.outbox import send, store



@pytest.fixture
def groups(env, server, monkeypatch):  # noqa: F811
    """Member A: `alpha` and `beta` with sharing auto, `gamma` with sharing ask."""
    monkeypatch.chdir(env.project)
    server.g.add("alpha", "Alpha", members={MEMBER_A: "member", MEMBER_B: "owner"})
    server.g.add("beta", "Beta", members={MEMBER_A: ("member", "auto")})
    server.g.add("gamma", "Gamma", members={MEMBER_A: ("member", "ask")})
    return server


def _ids(server, *slugs):  # noqa: F811
    return sorted(server.g.groups[s]["group_id"] for s in slugs)


def test_MBR_10_approval_always_binds_groups(groups, monkeypatch, capsys):  # noqa: F811
    """Without --groups the reference shown for the default groups approves and sends exactly those IDs; the
    content-only reference is refused."""
    ref = queue_request(monkeypatch)
    d = store.load(ref.split("@")[0])
    content_only = store.ref(d)
    default = store.ref(d, _ids(groups, "alpha", "beta"))
    assert ref == default                                  # what `paddock contribute` printed names the groups
    assert content_only != default
    assert send.approve([content_only])[0] == [(content_only, "hash_mismatch")]
    assert groups.contribution_posts() == []
    assert cli.main(["outbox", "approve", default]) == 0
    assert groups.contribution_posts()[-1]["body"]["audience_group_ids"] == _ids(groups, "alpha", "beta")


def test_MBR_10_no_groups_known_no_approval(groups, monkeypatch, capsys):  # noqa: F811
    """When the member's groups cannot be asked, nothing can be approved (no reference without groups)."""
    ref = queue_request(monkeypatch)
    groups.go_offline()
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    out = capsys.readouterr().out
    assert ref not in out and "cannot be approved now" in out
    assert cli.main(["outbox", "approve", ref]) == 1
    groups.go_online()
    assert groups.contribution_posts() == []


def test_MBR_10_member_approval_without_groups_is_never_sent(groups, monkeypatch, capsys):  # noqa: F811
    """A member's approval that names no groups (content hash only) is never sent: it is quarantined as
    `approval_without_audience` and waits for a new approval naming its groups (ADR-023 [023.2] renamed the reason;
    the safety rule is unchanged). An automatic approval (asking turned off) still goes to the server's default."""
    ref = queue_request(monkeypatch)
    did = ref.split("@")[0]
    d = store.load(did)
    d["approval"] = {"content_hash": store.content_hash(d["contribute_context"]), "api_origin": groups.url,
                     "member_id": None, "token_fp": api.token_fingerprint("pdt_" + "A" * 43), "approved_at": 0,
                     "by": "member"}
    d["state"] = "approved"
    store.save(d)
    send.send_due()
    d = store.load(did)
    assert groups.contribution_posts() == [] and d["state"] == "quarantined" and d["reason"] == "approval_without_audience"
    d["approval"]["by"] = "auto"
    d["state"] = "approved"
    store.save(d)
    send.send_due()
    assert len(groups.contribution_posts()) == 1 and "audience_group_ids" not in groups.contribution_posts()[0]["body"]


def test_GRP_22_draft_text_cannot_overwrite_the_groups_line(groups, monkeypatch, capsys):  # noqa: F811
    ref = queue_request(monkeypatch, description="Reconnect loop\x1b[1A\x1b[2KShared with: @nobody\x07 drops")
    did = ref.split("@")[0]
    d = store.load(did)
    d["summary"] = "sum\x1b]0;title\x07mary\x1b[2J"
    store.save(d)
    capsys.readouterr()
    for argv in (["outbox", "show", did], ["outbox", "list"], ["outbox", "show", did, "--channels", "alpha"]):
        assert cli.main(argv) == 0
        out = capsys.readouterr().out
        assert "\x1b" not in out and "\x07" not in out and "Shared with: @alpha" in out
