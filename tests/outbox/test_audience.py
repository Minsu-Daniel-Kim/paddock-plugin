"""GRP_22 and MBR_10: which channels (server groups) a draft card goes to is part of what the member approves.

`outbox list` (and `paddock contribute`) shows the default audience (the member's `auto` groups) and the
`<id>@<hash8>` for exactly that audience; `outbox show <id> --channels a` shows the reference for another audience; `outbox approve <ref> --channels a`
sends `audience_group_ids` for that audience only. A reference made for one audience does not approve another, an
approval whose audience changed is void, and when the member left a group before the draft was sent the server's
`invalid_audience` quarantines the draft for a new approval."""
from __future__ import annotations

import json
import re

import pytest

from fixtures.server import MEMBER_A, MEMBER_B, server  # noqa: F401
from fixtures.sessions import env, fake, queue_request  # noqa: F401
from paddock_member import cli, wording
from paddock_member.outbox import send, store


@pytest.fixture
def groups(env, server, monkeypatch):  # noqa: F811
    """Member A: `alpha` and `beta` with sharing auto, `gamma` with sharing ask, `delta` off."""
    monkeypatch.chdir(env.project)
    server.g.add("alpha", "Alpha", members={MEMBER_A: "member", MEMBER_B: "owner"})
    server.g.add("beta", "Beta", members={MEMBER_A: ("member", "auto")})
    server.g.add("gamma", "Gamma", members={MEMBER_A: ("member", "ask")})
    server.g.add("delta", "Delta", members={MEMBER_A: ("member", "off")})
    return server


def _ids(server, *slugs):  # noqa: F811
    return sorted(server.g.groups[s]["group_id"] for s in slugs)


def _ref(out: str, draft_id: str) -> str:
    return re.search(rf"\b({draft_id}@[0-9a-f]{{8}})\b", out).group(1)


def test_GRP_22_narrow_audience_flow(groups, monkeypatch, capsys):
    """GRP-22 (S13): list -> show --channels alpha -> approve --channels alpha sends to alpha only; the default reference
    and the old hash do not approve the narrowed audience; leaving alpha before sending quarantines the draft."""
    ref0 = queue_request(monkeypatch, label="Exactly-once webhook handling")
    did = ref0.split("@")[0]
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    out = capsys.readouterr().out
    default_ref = _ref(out, did)
    d = store.load(did)
    assert default_ref == store.ref(d, _ids(groups, "alpha", "beta")) == ref0
    assert "Shared with: @alpha, @beta (default: your channels that share new cards automatically)" in out
    assert "Ask each time: @gamma" in out and "@delta" not in out
    assert out.splitlines()[0] == wording.outbox_header(1) == ("1 draft waiting. Nothing is shared until the member "
                                                               "approves one by name.")
    assert wording.NO_CHANNEL_CARD not in out

    assert cli.main(["outbox", "show", did, "--channels", "alpha"]) == 0
    out = capsys.readouterr().out
    narrow = _ref(out, did)
    assert narrow == store.ref(d, _ids(groups, "alpha")) and narrow != default_ref
    assert "Shared with: @alpha\n" in out and f"`paddock outbox approve {narrow} --channels alpha`" in out

    for old in (store.ref(d), default_ref):                          # another audience's hash: refused, nothing sent
        assert cli.main(["outbox", "approve", old, "--channels", "alpha"]) == 1
        assert "not the hash for these channels" in capsys.readouterr().out
    assert cli.main(["outbox", "approve", narrow, "--channels", "beta"]) == 1
    assert cli.main(["outbox", "approve", narrow, "--channels", "nope"]) == 1
    assert "not a channel of yours" in capsys.readouterr().out
    assert groups.contribution_posts() == []

    assert cli.main(["outbox", "approve", narrow, "--channels", "alpha"]) == 0
    posts = groups.contribution_posts()
    assert len(posts) == 1 and posts[0]["body"]["audience_group_ids"] == _ids(groups, "alpha")
    assert {k: v for k, v in posts[0]["body"].items() if k != "audience_group_ids"} == d["contribute_context"]
    d = store.load(did)
    assert d["state"] == "sent" and d["approval"]["audience_slugs"] == ["alpha"]
    assert cli.main(["me"]) == 0
    assert "shared with: @alpha" in capsys.readouterr().out

    # approved for alpha, then the member leaves alpha before it goes out: quarantined, asked again
    ref2 = queue_request(monkeypatch, label="Second synthetic question")
    did2 = ref2.split("@")[0]
    narrow2 = store.ref(store.load(did2), _ids(groups, "alpha"))
    with monkeypatch.context() as m:
        m.setattr(send, "send_due", lambda *a, **k: {})
        assert send.approve([narrow2], groups=["alpha"])[0] == [(narrow2, "approved")]
    groups.g.groups["alpha"]["members"].pop(MEMBER_A)
    stats = send.send_due()
    d2 = store.load(did2)
    assert stats["quarantined"] == 1 and d2["state"] == "quarantined" and d2["reason"] == "audience_invalid"
    assert len(groups.contribution_posts()) == 2 and groups.stored() == 1        # refused by the server, not stored
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    out = capsys.readouterr().out
    assert "needs a new approval" in out and "Shared with: @beta (default" in out
    assert cli.main(["outbox", "approve", _ref(out, did2)]) == 0
    assert groups.contribution_posts()[-1]["body"]["audience_group_ids"] == _ids(groups, "beta")


def test_MBR_10_audience_in_approval_hash(groups, monkeypatch, capsys):
    """MBR-10 widened to the audience: the hash covers the content and the sorted group IDs; changing the audience of
    an approval voids it at send time like changing the content; the content-only reference (what earlier versions
    approved) approves nothing; no channel, `--channels none`, sends `[]`."""
    ref = queue_request(monkeypatch)
    did = ref.split("@")[0]
    d = store.load(did)
    ids = _ids(groups, "alpha", "beta")
    assert store.audience_hash(d["contribute_context"], ids) == store.audience_hash(d["contribute_context"],
                                                                                    list(reversed(ids)))
    assert store.hash8(d, ids) != store.hash8(d) != store.hash8(d, [])
    with monkeypatch.context() as m:
        m.setattr(send, "send_due", lambda *a, **k: {})
        assert send.approve([store.ref(d, _ids(groups, "alpha"))], groups=["alpha"])[0][0][1] == "approved"
    d = store.load(did)
    d["approval"]["audience_group_ids"] = ids                   # the audience changed after the approval
    store.save(d)
    send.send_due()
    d = store.load(did)
    assert groups.contribution_posts() == [] and d["state"] == "pending" and d["reason"] == "changed_after_approval"

    content_only = store.ref(store.load(did))
    assert cli.main(["outbox", "approve", content_only]) == 1 and groups.contribution_posts() == []
    assert cli.main(["outbox", "approve", ref]) == 0          # the reference for the default groups (alpha, beta)
    body = groups.contribution_posts()[-1]["body"]
    assert body["audience_group_ids"] == ids
    assert {k: v for k, v in body.items() if k != "audience_group_ids"} == store.load(did)["contribute_context"]

    ref3 = queue_request(monkeypatch, label="Only for me")
    d3 = store.load(ref3.split("@")[0])
    assert cli.main(["outbox", "show", d3["draft_id"], "--channels", "none"]) == 0
    out = capsys.readouterr().out
    assert "Shared with: no channel (only you see it)" in out
    assert cli.main(["outbox", "approve", store.ref(d3, []), "--channels", "none"]) == 0
    assert groups.contribution_posts()[-1]["body"]["audience_group_ids"] == []


def test_GRP_22_no_group_ids_no_approval(groups, monkeypatch, capsys):
    """When the server's group list has no IDs, no audience can be bound: no reference is shown and nothing is
    approved, with or without `--groups` (never guessed, never left to the server's default)."""
    groups.g.mine_has_group_id = False
    with monkeypatch.context() as m:
        m.setattr(groups.g, "mine_has_group_id", True)
        ref = queue_request(monkeypatch)
    did = ref.split("@")[0]
    capsys.readouterr()
    assert cli.main(["outbox", "list", "--format", "json"]) == 0
    view = json.loads(capsys.readouterr().out)[0]
    assert view["ref"] is None and view["audience"]["unknown"] is True and view["audience"]["ask_groups"] == ["gamma"]
    assert cli.main(["outbox", "show", did, "--channels", "alpha"]) == 1
    assert "the server gave no channel IDs" in capsys.readouterr().out
    assert cli.main(["outbox", "approve", ref, "--channels", "alpha"]) == 1
    assert cli.main(["outbox", "approve", ref]) == 1
    assert cli.main(["outbox", "approve", store.ref(store.load(did))]) == 1
    assert groups.contribution_posts() == []


def test_GRP_22_list_offline_shows_no_reference(env, server, monkeypatch, capsys):  # noqa: F811
    """Offline, `outbox list` still shows every draft, but without a reference: nothing can be approved until the
    groups are known."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    server.go_offline()
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    out = capsys.readouterr().out
    assert ref not in out and f"## {ref.split('@')[0]}" in out and "cannot be approved now" in out
