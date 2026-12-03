"""CK-23 (client relaxations, [024.11]): `outbox list` shows the waiting drafts as one numbered batch, and one sentence
of the member's approves exactly the cards and channels it names. The words are bound to each approval; cards not
named keep waiting; words that do not match the selection, or a batch that changed since it was shown, approve
nothing."""
from __future__ import annotations

import re

import pytest

from fixtures.server import MEMBER_A, MEMBER_B, server  # noqa: F401
from fixtures.sessions import env, fake, queue_request  # noqa: F401
from paddock_member import cli
from paddock_member.outbox import store

WORDS = "1, 3을 alpha에 올려 줘"


@pytest.fixture
def world(env, server, monkeypatch):  # noqa: F811
    """Member A: `alpha` and `beta` share new cards automatically, `gamma` asks each time."""
    monkeypatch.chdir(env.project)
    server.g.add("alpha", "Alpha", members={MEMBER_A: ("member", "auto"), MEMBER_B: "owner"})
    server.g.add("beta", "Beta", members={MEMBER_A: ("member", "auto")})
    server.g.add("gamma", "Gamma", members={MEMBER_A: ("member", "ask")})
    return server


def _ids(server, *slugs):  # noqa: F811
    return sorted(server.g.groups[s]["group_id"] for s in slugs)


def _four(monkeypatch) -> list[str]:
    return [queue_request(monkeypatch, label=f"Synthetic card number {i}").split("@")[0] for i in range(1, 5)]


def _batch(capsys) -> str:
    capsys.readouterr()
    assert cli.main(["outbox", "list"]) == 0
    out = capsys.readouterr().out
    return re.search(r"^Batch ([0-9a-f]{8}) ", out, re.M).group(1)


def test_CK_23_batch_words_bind_selected_cards_and_audiences(world, monkeypatch, capsys):
    ids = _four(monkeypatch)
    b8 = _batch(capsys)
    # words and selection disagree: nothing approved, nothing sent
    for argv in (["1", "2", "3", "--channels", "alpha"],          # a card the words do not name
                 ["1", "3", "--channels", "alpha,beta"],           # a channel the words do not name
                 ["1", "3"]):                                      # the words name alpha, the default is alpha+beta
        assert cli.main(["outbox", "approve", "--batch", b8, "--said", WORDS, *argv]) == 2
        assert "Nothing was approved" in capsys.readouterr().out
    assert cli.main(["outbox", "approve", "--batch", b8, "1", "3"]) == 2      # no words: nothing
    # a channel the member is not in, named with #: not sent to the default channels instead
    assert cli.main(["outbox", "approve", "--batch", b8, "--said", "share 1 only to #delta", "1"]) == 2
    assert "#delta" in capsys.readouterr().out
    assert world.contribution_posts() == []
    assert all(store.load(i)["state"] == "pending" for i in ids)

    assert cli.main(["outbox", "approve", "--batch", b8, "--said", WORDS, "1", "3", "--channels", "alpha"]) == 0
    posts = world.contribution_posts()
    alpha = _ids(world, "alpha")
    assert len(posts) == 2 and all(p["body"]["audience_group_ids"] == alpha for p in posts)
    for i in (ids[0], ids[2]):
        d = store.load(i)
        a = d["approval"]
        assert d["state"] == "sent" and a["member_words"] == WORDS and a["audience_group_ids"] == alpha
        assert a["ref"] == store.ref(d, alpha) and a["numbers"] == [1, 3] and a["batch"] == b8
    assert [store.load(i)["state"] for i in (ids[1], ids[3])] == ["pending", "pending"]     # not named: waiting

    # the rest, as a new batch: words without numbers cover only the whole batch, default channels
    b8 = _batch(capsys)
    assert cli.main(["outbox", "approve", "--batch", b8, "--said", "나머지도 공유해 줘", "1"]) == 2
    assert len(world.contribution_posts()) == 2
    assert cli.main(["outbox", "approve", "--batch", b8, "--said", "나머지도 공유해 줘", "all"]) == 0
    posts = world.contribution_posts()
    assert len(posts) == 4 and posts[-1]["body"]["audience_group_ids"] == _ids(world, "alpha", "beta")


def test_CK_23_changed_batch_approves_nothing(world, monkeypatch, capsys):
    ids = _four(monkeypatch)
    b8 = _batch(capsys)
    queue_request(monkeypatch, label="A fifth card arrived after the list")
    capsys.readouterr()
    assert cli.main(["outbox", "approve", "--batch", b8, "--said", WORDS, "1", "3", "--channels", "alpha"]) == 1
    out = capsys.readouterr().out
    assert "nothing was approved" in out and re.search(r"^Batch [0-9a-f]{8} ", out, re.M)   # shown again
    assert world.contribution_posts() == []

    b8 = _batch(capsys)
    d = store.load(ids[2])
    d["contribute_context"]["proposals"][0]["object"]["new"]["description"] = "Changed after it was shown."
    store.save(d)
    assert cli.main(["outbox", "approve", "--batch", b8, "--said", WORDS, "1", "3", "--channels", "alpha"]) == 1
    assert world.contribution_posts() == []
    assert all(store.load(i)["state"] == "pending" for i in ids)
