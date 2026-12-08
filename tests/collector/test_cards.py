"""Context cards (prompt version card-v4; card-v2 ported from P-1b main 46f4450): card schema, fixed body layout in
`post.body`, graph status, the noise rule in code, and the card in the local envelope only. Synthetic data only. (The P-1b blind
sheet, rerun and DeepSeek tests are experiment tooling that is not part of the member client.)"""
import json

import pytest

from fixtures.sessions import GOOD_NOTE, FakeRunner, good_batch, write_claude
from paddock_member.collector import batch, config, extract, prompts, switches
from paddock_member.collector import pipeline as collector
from paddock_member.collector.ledger import Ledger
from paddock_member.outbox import store


def done_first_review():
    switches.set_switch("first_review_done", True, "test")


def run(**kw):
    return collector.run(baseline=0.0, **kw)


def outbox():
    led = Ledger()
    try:
        return [json.loads(r["json"]) for r in led.q("SELECT json FROM outbox ORDER BY created")]
    finally:
        led.close()


def noisy_note():
    n = json.loads(json.dumps(GOOD_NOTE))
    base = n["items"][0]
    n["items"] += [
        dict(base, about="own_dev_setup", label="Agent instruction file cleanup"),
        dict(base, about="environment_issue", label="CLI login error after upgrade"),
        dict(base, about="routine_chore", label="Dependency bump"),
    ]
    return n


# ----------------------------------------------------------------------------- layout and graph fields

def test_body_is_the_fixed_card_layout():
    d = good_batch(["n1"])["drafts"][0]
    d["decision"] = {"chosen": "Jittered backoff", "alternatives": ["Fixed delay"], "why": "it spreads retries"}
    d["caveat"] = "Delays the first retry."
    assert prompts.render_body(d).split("\n") == [
        "Project: Webhook delivery service",
        "Context: Part of a webhook delivery service that must not flood slow receivers.",
        "Problem: Retry storms sent duplicate deliveries when a receiver slowed down.",
        "Chose: Jittered backoff (considered: Fixed delay) — it spreads retries",
        "How: Exponential backoff with jitter stopped duplicate deliveries.",
        "Outcome: Duplicate deliveries stopped.",
        "Watch out: Delays the first retry.",
        "Status: solved",
        "Talk to me if: you run webhooks and see retry storms",
    ]
    ko = prompts.render_body(dict(d, lang="ko", category="projects", status="active", how="줄\n바꿈"))
    assert ko.split("\n")[0].startswith("맥락: ")                  # a projects card is the project: no project line
    assert "만드는 것: " in ko and "어떻게: 줄 바꿈" in ko and "상태: 진행 중" in ko and "이런 분과 이야기하면 좋음: " in ko
    long = dict(d, **{k: "word " * 80 for k in ("context", "problem", "how", "outcome", "caveat")})
    assert len(prompts.render_body(long)) <= prompts.BODY_MAX     # the 30-second card


@pytest.mark.parametrize("category,predicate,obj,card_status,graph", [
    ("projects", "BUILDING", "Project", "active", "active"),
    ("projects", "BUILDING", "Project", "done", "done"),
    ("technical_problems", "LOOKING_FOR", "Question", "open", "open"),
    ("solved", "LOOKING_FOR", "Question", "solved", "resolved"),     # status change of an earlier problem
    ("solved", "SOLVED", "Question", "solved", None),
    ("interests", "EXPLORING", "Topic", "active", None),
])
def test_graph_status_is_derived_from_the_card_status(category, predicate, obj, card_status, graph):
    d = good_batch(["n1"], category=category, predicate=predicate, object_type=obj, status=card_status)["drafts"][0]
    chunk = {"chunk_id": "c1", "agent": "claude_code", "sid": "s1", "sessions": '["s1"]', "observed_at": 1.0,
             "cwd": "/tmp/demo-project", "kind": "interactive", "redactions": "[]", "settled_at": 1.0}
    p = batch.build_payload(d, [{"note_id": "n1", "chunk_id": "c1"}], {"c1": chunk}, "native", 2.0)
    assert p is not None
    prop = p["proposals"][0]
    assert prop.get("status") == graph
    words = prompts.CARD_STATUS_WORDS["en"]
    assert f"\nStatus: {words[card_status]}\n" in p["post"]["body"]        # card status, every predicate
    assert set(prop["object"]["new"]) == {"type", "label", "lang"}          # the card body is in post.body only


def test_open_problem_with_a_solved_card_breaks_the_mapping_and_is_dropped():
    d = good_batch(["n1"], category="technical_problems", predicate="LOOKING_FOR", status="solved")["drafts"][0]
    chunk = {"chunk_id": "c1", "agent": "claude_code", "sid": "s1", "sessions": '["s1"]', "observed_at": 1.0,
             "cwd": "/tmp/demo-project", "kind": "interactive", "redactions": "[]", "settled_at": 1.0}
    assert batch.build_payload(d, [{"note_id": "n1", "chunk_id": "c1"}], {"c1": chunk}, "native", 2.0) is None


def test_draft_carries_the_card_next_to_the_unchanged_payload(env, fake):
    done_first_review()
    write_claude(env, sid="s1")
    run(force_batch=True)
    [d] = outbox()
    assert d["prompt_version"] == prompts.PROMPT_VERSION
    assert d["card"]["project"] == "Webhook delivery service" and d["card"]["status"] == "solved"
    body = d["contribute_context"]["post"]["body"]
    assert body.startswith("Project: Webhook delivery service\nContext: ")
    assert "card" not in d["contribute_context"] and "prompt_version" not in d["contribute_context"]
    [queued] = store.all_drafts()                                  # the outbox (what is sent) has no card either
    assert "card" not in json.dumps(queued["contribute_context"]) and queued["summary"].startswith("[solved] ")


def test_note_schema_accepts_no_project_and_rejects_an_unknown_about():
    n = dict(json.loads(json.dumps(GOOD_NOTE)), project=None)
    assert extract.validate(n, prompts.NOTE_SCHEMA)["project"] is None
    n["items"][0]["about"] = "something_else"
    with pytest.raises(extract.ExtractError):
        extract.validate(n, prompts.NOTE_SCHEMA)


def test_old_style_explicit_contribution_still_passes_through():
    d = {"category": "solved", "predicate": "SOLVED", "object_type": "Question", "label": "x", "description": "y",
         "status": None, "public_url": None, "evidence_summary": "z", "note_ids": ["manual"], "change": "new"}
    assert batch.card_to_draft(d) is d


# ----------------------------------------------------------------------------- noise rule

def test_noise_cards_never_reach_the_batch_step(env, monkeypatch):
    done_first_review()
    f = FakeRunner(note=noisy_note())
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    run(force_batch=True)
    [batch_prompt] = [p for _, p in f.prompts if "\nNOTES:\n" in p]
    sent = json.loads(batch_prompt.rsplit("\nNOTES:\n", 1)[1])
    labels = [i["label"] for n in sent for i in n["items"]]
    assert labels == ["Webhook retries with jitter"]
    assert sent[0]["project"]["name"] == "Webhook delivery service"


def test_a_session_with_only_noise_makes_no_batch_call(env, monkeypatch):
    done_first_review()
    n = noisy_note()
    n["items"] = n["items"][1:]
    f = FakeRunner(note=n)
    monkeypatch.setattr(extract, "call", f)
    write_claude(env, sid="s1")
    run(force_batch=True)
    assert not [p for _, p in f.prompts if "\nNOTES:\n" in p] and outbox() == []


def test_prompts_state_the_noise_rule_and_the_card_fields():
    for text in (prompts.NOTE_INSTRUCTIONS, prompts.BATCH_INSTRUCTIONS):
        for word in ("context", "problem", "decision", "how", "outcome", "caveat", "links", "talk_to_me_if", "project",
                     "login", "instruction files", "engineering_practice"):
            assert word in text
    assert all(a in prompts.NOTE_INSTRUCTIONS for a in prompts.ABOUT)
    assert "tooling" in prompts.BATCH_SCHEMA["properties"]["dropped"]["items"]["properties"]["reason"]["enum"]
    assert prompts.note_prompt("d").startswith(config.EXTRACTOR_SENTINEL)


def test_headings_follow_the_text_language_not_the_lang_field():
    d = good_batch(["n1"])["drafts"][0]
    assert batch.card_to_draft(dict(d, lang="ko"))["body"].split("\n")[1].startswith("Context: ")
    ko = dict(d, lang="en", context="웹훅 전송 서비스의 일부입니다.", problem="느린 수신자 때문에 재시도가 몰렸습니다.",
              how="지터를 넣은 지수 백오프로 해결했습니다.", outcome="중복 전송이 멈췄습니다.",
              talk_to_me_if="웹훅 재시도 폭주를 겪는 분")
    out = batch.card_to_draft(ko)
    assert out["lang"] == "ko" and "맥락: 웹훅" in out["body"]


def test_long_fields_are_clipped_at_a_word_boundary():
    n = json.loads(json.dumps(GOOD_NOTE))
    n["items"][0]["context"] = "word " * 100
    out = extract.validate(n, prompts.NOTE_SCHEMA)["items"][0]["context"]
    assert len(out) <= 200 and out.endswith("word…")
