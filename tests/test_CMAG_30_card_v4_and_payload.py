"""CMAG-30: client input shapes and card-v4 (client v0.2.5), core flow and safety core.

1. Ten synthetic digests with the recorded real answers of the card-v4 prompts (tests/fixtures/card_v4_recorded.json):
   the five lived engineering experiences are kept (member_work or engineering_practice) and pass the structure gate;
   the five kinds of noise (theme, login error, alias, dependency bump, Paddock setup) make no card.
2. A collector card is one contribution: p1 (the card, no `description`), vocabulary proposals from its links with
   the predicate from code (Buildkite: SOLVED Topic, USED Technology, EXPERIENCED_IN Topic), the card body in
   `post.body`, every proposal citing the same evidence, never CAN_HELP_WITH; a link out of range drops only itself.
3. The structure gate: a card missing a required field gets one repair call; still missing (or "drop"): no draft.
4. Explicit `contribute`: a card's links become proposals and a missing field is one line of guidance, not a refusal;
   a raw v1 body's card text moves into `post.body`; the secret scan covers every proposal and the post body.
5. A channel question carries evidence `e1` and its text in `post.body`; every proposal of the bootstrap reference's
   example cites evidence.

Real client code on a temporary HOME, the fake auth and the fake server; synthetic data only.
"""
from __future__ import annotations

import io
import json
import pathlib
import re
import sys

import pytest

from fixtures.server import MEMBER_A, server  # noqa: F401
from fixtures.sessions import FakeRunner, env, good_batch, write_claude  # noqa: F401
from paddock_member import cli
from paddock_member.collector import batch, extract, prompts, switches
from paddock_member.collector import pipeline as collector
from paddock_member.collector.ledger import Ledger
from paddock_member.local import secrets
from paddock_member.outbox import store

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECORDED = json.loads((ROOT / "tests" / "fixtures" / "card_v4_recorded.json").read_text(encoding="utf-8"))
CHUNK = {"chunk_id": "c1", "agent": "claude_code", "sid": "s1", "sessions": '["s1"]', "observed_at": 1.0,
         "cwd": "/tmp/demo-project", "kind": "interactive", "redactions": "[]", "settled_at": 1.0}
GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"          # synthetic, built at runtime


def _payload(d: dict) -> dict | None:
    return batch.build_payload(d, [{"note_id": "n1", "chunk_id": "c1"}], {"c1": CHUNK}, "native", 2.0)


def _outbox() -> list[dict]:
    led = Ledger()
    try:
        return [json.loads(r["json"]) for r in led.q("SELECT json FROM outbox ORDER BY created")]
    finally:
        led.close()


# ----------------------------------------------------------------------------- 1. keep and drop (recorded answers)

@pytest.mark.parametrize("name", sorted(RECORDED["cases"]))
def test_CMAG_30_recorded_digests_keep_and_drop(name):
    case = RECORDED["cases"][name]
    note = extract.validate(case["note"], prompts.NOTE_SCHEMA)
    kept = prompts.shareable_only(note["items"])
    if case["want"] == "drop":
        assert kept == [], name                                       # no card from personal setup or chores
        return
    assert kept, name
    drafts = extract.validate(case["batch"], prompts.BATCH_SCHEMA)["drafts"]
    solved = [d for d in drafts if d["category"] == "solved"]
    assert solved and all(d["about"] in prompts.SHAREABLE for d in drafts)
    for d in solved:
        assert prompts.missing_fields(d) == [], (name, d["label"])     # problem, how, outcome, a problem topic
        p = _payload(dict(d, note_ids=["n1"]))
        assert p is not None and len(p["proposals"]) >= 2              # the card and at least one vocabulary edge
        assert all(batch.check_proposal(x) for x in p["proposals"])


# ----------------------------------------------------------------------------- 2. one card, several proposals

def test_CMAG_30_buildkite_card_payload():
    [d] = RECORDED["cases"]["ci_buildkite"]["batch"]["drafts"]
    assert d["about"] == "engineering_practice"
    p = _payload(dict(d, note_ids=["n1"]))
    props = p["proposals"]
    assert [(x["proposal_id"], x["predicate"], x["object"]["new"]["type"]) for x in props] == [
        ("p1", "SOLVED", "Question"), ("p2", "SOLVED", "Topic"), ("p3", "USED", "Technology"),
        ("p4", "EXPERIENCED_IN", "Topic")]
    assert [x["object"]["new"]["label"] for x in props[1:]] == ["CI test bottleneck", "Buildkite", "Test sharding"]
    assert all("description" not in x["object"]["new"] for x in props)          # the card text is not on a node
    ids = [e["evidence_id"] for e in p["evidence"]]
    assert all(x["evidence_ids"] == ids for x in props)                        # every proposal: the same evidence
    body = p["post"]["body"]
    assert p["post"]["publication"] is False and len(body) <= prompts.BODY_MAX
    for head in ("Problem: ", "Chose: Buildkite", "How: ", "Outcome: ", "Watch out: "):
        assert head in body, head
    assert "CAN_HELP_WITH" not in json.dumps(p)
    assert batch.graph_line(p) == "Graph links: solved · CI test bottleneck / used · Buildkite / experienced in · " \
                                  "Test sharding"
    fields = dict(secrets.free_text_fields(p))                                  # the scan covers all of it
    assert fields["post.body"] == body and "proposals[3].object.new.label" in fields


def test_CMAG_30_out_of_range_link_drops_only_itself():
    links = [{"role": "problem_topic", "type": "Topic", "label": "Webhook retry storms", "realised": True},
             {"role": "method", "type": "Technology", "label": "Jitter", "realised": True},          # no such row
             {"role": "used_tool", "type": "Topic", "label": "Backoff", "realised": True},            # USED: Technology
             {"role": "can_help", "type": "Topic", "label": "Webhooks", "realised": True}]            # not a role
    d = good_batch(["n1"], links=links)["drafts"][0]
    p = _payload(d)
    assert [(x["predicate"], x["object"]["new"]["label"]) for x in p["proposals"]] == [
        ("SOLVED", "Webhook retries with jitter"), ("SOLVED", "Webhook retry storms")]
    # Considered, not used: EXPLORING, never USED. A link repeating another proposal is left out.
    tried = [{"role": "used_tool", "type": "Technology", "label": "Kafka", "realised": False},
             {"role": "explored_tool", "type": "Technology", "label": "kafka", "realised": True}]
    p = _payload(good_batch(["n1"], links=tried)["drafts"][0])
    assert [(x["predicate"], x["object"]["new"]["label"]) for x in p["proposals"][1:]] == [("EXPLORING", "Kafka")]
    for category, row in prompts.SECONDARY.items():                              # the table never leaves the range
        for role, cells in row.items():
            for (otype, _realised), (predicate, _status) in cells.items():
                assert predicate != "CAN_HELP_WITH" and otype in prompts.RANGES[predicate], (category, role)


# ----------------------------------------------------------------------------- 3. structure gate and repair

def _run_with(monkeypatch, env, runner) -> dict:  # noqa: F811
    switches.set_switch("first_review_done", True, "test")
    monkeypatch.setattr(extract, "call", runner)
    write_claude(env, sid="s1")
    return collector.run(baseline=0.0, force_batch=True)


def test_CMAG_30_missing_outcome_repair_then_weak(env, monkeypatch):  # noqa: F811
    f = FakeRunner(batch=lambda ids: good_batch(ids, outcome=""))              # the notes do not show the result
    _run_with(monkeypatch, env, f)
    assert f.repairs == 1 and _outbox() == []                                  # one repair, then dropped: weak
    [repair] = [p for _, p in f.prompts if "\nREPAIR_NOTES:\n" in p]
    assert "missing outcome" in repair and "Never invent" in repair


def test_CMAG_30_repair_fills_the_field(env, monkeypatch):  # noqa: F811
    f = FakeRunner(batch=lambda ids: good_batch(ids, outcome=""),
                   repair=lambda card: dict(card, outcome="Duplicate deliveries stopped.", drop=False))
    _run_with(monkeypatch, env, f)
    [d] = _outbox()
    assert f.repairs == 1 and "Outcome: Duplicate deliveries stopped." in d["contribute_context"]["post"]["body"]


def test_CMAG_30_practice_and_setup_cards(env, monkeypatch):  # noqa: F811
    def two(ids):
        out = good_batch(ids, about="engineering_practice")
        out["drafts"] += good_batch(ids, label="Editor theme", about="own_dev_setup")["drafts"]
        return out
    f = FakeRunner(batch=two)
    _run_with(monkeypatch, env, f)
    [d] = _outbox()                                     # the practice card stays, the personal setup card goes
    assert d["card"]["about"] == "engineering_practice" and f.repairs == 0
    assert prompts.missing_fields(dict(good_batch(["n1"], category="interests")["drafts"][0],
                                       about="engineering_practice", outcome="")) == ["outcome"]


# ----------------------------------------------------------------------------- 4. explicit contribute

CARD = {"category": "solved", "label": "Retry storms stopped with jittered backoff",
        "project": "Webhook delivery service", "context": "Part of a webhook delivery service.",
        "problem": "Retry storms sent duplicate deliveries when a receiver slowed down.",
        "decision": {"chosen": "Jittered backoff", "alternatives": ["Fixed delay"], "why": "it spreads retries"},
        "how": "Exponential backoff with jitter and an idempotency key per event.", "status": "solved",
        "links": [{"role": "used_tool", "type": "Technology", "label": "Redis", "realised": True}],
        "evidence_summary": "The member asked to share how they fixed retry storms."}


def test_CMAG_30_explicit_contribute(env, monkeypatch, capsys):  # noqa: F811
    monkeypatch.chdir(env.tmp)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(CARD)))
    assert cli.main(["contribute", "--input", "-", "--agent", "codex"]) == 0       # not refused for a missing field
    out = capsys.readouterr().out
    assert "Missing: outcome, a link with role problem_topic." in out and "Graph links: used · Redis" in out
    [d] = store.all_drafts()
    p = d["contribute_context"]
    assert [(x["predicate"], x["object"]["new"]["label"]) for x in p["proposals"]] == [
        ("SOLVED", "Retry storms stopped with jittered backoff"), ("USED", "Redis")]
    assert "Chose: Jittered backoff (considered: Fixed delay)" in p["post"]["body"]

    raw = {"scope": {"sharing_category": "projects"}, "proposals": [
        {"proposal_id": "p1", "predicate": "BUILDING", "status": "active",
         "object": {"new": {"type": "Project", "label": "Eval harness", "description": "What it is.\nHow it works."}},
         "evidence_ids": ["e1"]},
        {"proposal_id": "p2", "predicate": "USED",
         "object": {"new": {"type": "Technology", "label": "DuckDB", "description": "An in-process SQL engine."}},
         "evidence_ids": ["e1"]}],
        "evidence": [{"evidence_id": "e1", "summary": "asked to share"}]}
    store_before = len(store.all_drafts())
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(raw)))
    assert cli.main(["contribute", "--input", "-"]) == 0
    [d] = [x for x in store.all_drafts() if x["contribute_context"]["scope"]["sharing_category"] == "projects"]
    assert len(store.all_drafts()) == store_before + 1
    p = d["contribute_context"]
    assert "description" not in p["proposals"][0]["object"]["new"]                # member content: no copy on the node
    assert p["proposals"][1]["object"]["new"]["description"] == "An in-process SQL engine."   # a one-line concept stays
    assert p["post"] == {"body": "What it is.\nHow it works.", "publication": False}

    leaky = dict(raw, post={"body": f"key {GH}"})                                   # the post body is scanned too
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(leaky)))
    assert cli.main(["contribute", "--input", "-"]) == 2 and GH not in capsys.readouterr().out


# ----------------------------------------------------------------------------- 5. question and bootstrap shapes

def test_CMAG_30_question_body(env, server, monkeypatch, capsys):  # noqa: F811
    server.g.add("alpha", "Alpha Builders", "request", "Synthetic.", {MEMBER_A: "owner"})
    monkeypatch.chdir(env.tmp)
    text = "Where should test sharding live, Buildkite or GitHub Actions?\nFour agents run tests at once."
    assert cli.main(["questions", "ask", text, "--channel", "alpha", "--said", "yes, ask alpha that"]) == 0, \
        capsys.readouterr().out
    [req] = [r for r in server.requests if r["path"] == "/v1/contributions"]
    body = req["body"]
    [p] = body["proposals"]
    assert p["object"]["new"] == {"type": "Question",
                                  "label": "Where should test sharding live, Buildkite or GitHub Actions?"}
    assert p["evidence_ids"] == ["e1"] and body["evidence"][0]["evidence_id"] == "e1"
    assert body["post"] == {"body": text, "publication": False}


def test_CMAG_30_bootstrap_reference_example_cites_evidence():
    ref = (ROOT / "plugins" / "paddock" / "skills" / "paddock" / "references" / "bootstrap.md").read_text("utf-8")
    example = json.loads(re.search(r"<<'JSON'\n(.*?)\nJSON", ref, re.S).group(1))
    ids = {e["evidence_id"] for e in example["evidence"]}
    assert example["proposals"] and all(p.get("evidence_ids") and set(p["evidence_ids"]) <= ids
                                        for p in example["proposals"])
