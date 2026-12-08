"""CMAG-24: the Mission 14 member commands (client v0.2.5), safety core and core flow.

1. The applicant's interview: nothing is sent without the member's words or with a secret-looking value; with them,
   start, two replies and a resume after a break follow the server contract, and the claim is said to become the
   member's first card.
2. Admin settings, pulse, a contextual invite (one use by default; a note only with the member's words) and an
   admission decision send the contract bodies.
3. A field note decision needs the member's words and says approving is public; a pod message with a secret is not
   sent; Answer-as-Application sends an L1 answer card and the application, and marking it helpful is one request.
4. An inbox item of a kind this client does not know is drawn, with its `paddock field-notes` action, and the skill
   keeps the applicant norm (no invented experience). The release files name 0.2.5.

Real client code on a temporary HOME, the fake auth and the fake server; synthetic data only.
"""
from __future__ import annotations

import json
import pathlib
import uuid

from fixtures.inbox import item
from fixtures.server import MEMBER_A, server  # noqa: F401
from fixtures.sessions import env  # noqa: F401
from paddock_member import cli

IID = str(uuid.UUID(int=901))
GAP = str(uuid.UUID(int=902))
TOPIC = str(uuid.UUID(int=903))
NOTE = str(uuid.UUID(int=904))
POD = str(uuid.UUID(int=905))
SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
WORDS = "yes, send it"
SKILL = pathlib.Path(__file__).resolve().parents[1] / "plugins" / "paddock" / "skills" / "paddock"


def _writes(server, path_part: str) -> list[dict]:
    return [r for r in server.requests if r["method"] != "GET" and path_part in r["path"]]


def test_CMAG_24_interview_needs_words_blocks_secrets_and_resumes(env, server, capsys):
    base = "/v1/groups/gamma/admissions"
    server.knowledge[("POST", f"{base}/start")] = (201, {"interview_id": IID, "state": "awaiting_turn1", "turn": 1,
                                                        "question": "What did you dig into these two weeks?"})
    server.knowledge[("POST", f"{base}/{IID}/reply")] = (200, {"state": "awaiting_turn2", "turn": 2,
                                                              "question": "Where does your approach stop working?"})
    server.knowledge[("GET", f"{base}/{IID}")] = (200, {"interview_id": IID, "state": "awaiting_turn2", "turn": 2,
                                                       "question": "Where does your approach stop working?"})
    start = ["channels", "admission", "start", "gamma", "--claim", "I rebuilt a pgvector index without downtime"]

    assert cli.main(start) == 2                                            # no words: nothing sent
    assert cli.main([*start[:-1], f"token {SECRET}", "--said", WORDS]) == 2  # a secret in the claim
    assert _writes(server, "admissions") == []
    capsys.readouterr()

    assert cli.main([*start, "--said", WORDS]) == 0
    out = capsys.readouterr().out
    assert "becomes your first card in #gamma" in out and "question 1 of 2" in out and "never invent" in out
    body = _writes(server, "/start")[0]["body"]
    assert body == {"claim": "I rebuilt a pgvector index without downtime", "share_profile": False,
                    "member_words": WORDS, **({"session_ref": body["session_ref"]} if "session_ref" in body else {})}

    reply = ["channels", "admission", "reply", "gamma", "--answer"]
    assert cli.main([*reply, "A shadow table and a swap, measured on synthetic data."]) == 2
    assert cli.main([*reply, f"I used {SECRET}", "--said", WORDS]) == 2
    assert _writes(server, "/reply") == []
    assert cli.main([*reply, "A shadow table and a swap, measured on synthetic data.", "--said", WORDS]) == 0
    sent = _writes(server, "/reply")[0]
    assert sent["path"] == f"{base}/{IID}/reply" and sent["body"]["answer"].startswith("A shadow table")
    assert "question 2 of 2" in capsys.readouterr().out

    assert cli.main(["channels", "admission", "status", "gamma"]) == 0          # resume after a break
    assert "Where does your approach stop working?" in capsys.readouterr().out

    server.knowledge[("POST", f"{base}/{IID}/reply")] = (200, {"state": "pending"})
    assert cli.main([*reply, "It stops at very large tables; then I batch.", "--said", WORDS]) == 0
    assert "waiting for its admins" in capsys.readouterr().out


def test_CMAG_24_admin_settings_pulse_invite_context_and_decide(env, server, capsys):
    server.profile_of(MEMBER_A).update({"handle": "avery"})
    server.g.add("alpha", "Alpha Builders", "request", "Synthetic.", {MEMBER_A: "owner"})
    server.knowledge[("PUT", "/v1/groups/alpha/pulse")] = (200, {"display": {"title": "Pulse off"},
                                                                  "data": {"slug": "alpha", "enabled": False}})
    server.knowledge[("POST", f"/v1/groups/alpha/admissions/{IID}/decide")] = (200, {"display": {"title": "Revoked"},
                                                                                     "data": {}})

    assert cli.main(["channels", "settings", "alpha", "--members-can-invite", "off", "--interview", "auto"]) == 0
    patch = [w for w in server.g.writes if w["method"] == "PATCH"][-1]["body"]
    assert patch["members_can_invite"] is False and patch["interview_mode"] == "auto_triage"
    assert patch["expected_revision"] == 1

    assert cli.main(["channels", "pulse", "alpha", "off"]) == 0
    assert _writes(server, "/pulse")[0]["body"] == {"enabled": False}

    assert cli.main(["channels", "invite", "alpha", "--for-gap", GAP]) == 0
    invite = [w for w in server.g.writes if w["path"].endswith("/invites")][-1]["body"]
    assert invite["for_gap_id"] == GAP and invite["max_uses"] == 1
    n = len(server.g.writes)
    assert cli.main(["channels", "invite", "alpha", "--note", "You fixed this exact reindex last month"]) == 2
    assert cli.main(["channels", "invite", "alpha", "--for-gap", GAP, "--for-question", GAP]) == 2
    assert len(server.g.writes) == n                                       # a note needs the member's words
    assert cli.main(["channels", "invite", "alpha", "--note", "You fixed this exact reindex", "--said", WORDS]) == 0
    assert [w for w in server.g.writes if w["path"].endswith("/invites")][-1]["body"]["note"] == \
        "You fixed this exact reindex"

    assert cli.main(["channels", "admission", "decide", "alpha", IID, "revoke"]) == 0
    assert _writes(server, "/decide")[0]["body"] == {"decision": "revoke"}


def test_CMAG_24_field_notes_pods_and_answer_as_application(env, server, capsys):
    server.knowledge[("POST", f"/v1/field-notes/{NOTE}/decide")] = (200, {"display": {"title": "Approved"},
                                                                          "data": {"state": "approved"}})
    server.knowledge[("POST", f"/v1/pods/{POD}/respond")] = (200, {"display": {"title": "Joined"}, "data": {}})
    server.knowledge[("POST", f"/v1/applications/{IID}/helpful")] = (200, {"display": {"title": "Helpful"},
                                                                           "data": {}})
    server.knowledge[("GET", "/v1/public/frontiers")] = (200, {"items": [
        {"channel": "gamma", "gap_id": GAP, "topics": [{"id": TOPIC, "label": "pgvector reindexing"}],
         "kind": "unanswered_question", "demand": "someone_looking", "open_days": 5}], "generated_at": "2026-12-08"})
    not_released = (422, {"error": {"code": "invalid_input", "message_code": "action.invalid_input",
                                    "details": {"reason": "not_released"}}})
    server.knowledge[("POST", "/v1/groups/gamma/applications")] = not_released
    # M14-18: apply finds the gap on the channel's own public page; approving shows the waiting note in full.
    server.knowledge[("GET", "/c/gamma.json")] = (200, {"open_frontier": [
        {"gap_id": GAP, "topics": ["pgvector reindexing"], "kind": "unanswered_question", "demand": "someone_looking",
         "open_days": 5}]})
    server.inbox[MEMBER_A] = [item("field_note_approval", title="Approve a public Field Note from #gamma?",
                                   body=f"Synthetic.\nNote ID: {NOTE}",
                                   quoted=[{"by": "community_manager", "text": "Title: Reindexing without downtime"}],
                                   actions=[{"label": "Approve", "command": f"paddock field-notes approve {NOTE}"}])]

    approve = ["field-notes", "approve", NOTE, "--as", "role", "--role", "infra engineer"]
    assert cli.main(approve) == 2 and _writes(server, "field-notes") == []
    capsys.readouterr()
    assert cli.main([*approve, "--said", WORDS]) == 0
    assert "public web page" in capsys.readouterr().out
    body = _writes(server, "field-notes")[0]["body"]
    assert body["decision"] == "approve" and body["attribution"] == "role" and body["role_label"] == "infra engineer"
    assert body["member_words"] == WORDS

    assert cli.main(["pods", "reply", POD, "--text", f"use {SECRET}"]) == 2 and _writes(server, "/pods/") == []
    assert cli.main(["pods", "respond", POD, "accept"]) == 0
    assert _writes(server, "/respond")[0]["body"] == {"accept": True}

    apply = ["channels", "apply", "gamma", "--gap", GAP, "--answer", "Shadow table, then swap; synthetic numbers."]
    assert cli.main(apply) == 2 and _writes(server, "/v1/contributions") == []
    assert cli.main([*apply, "--said", WORDS]) == 1                        # sent; the card is still being checked
    card = _writes(server, "/v1/contributions")[0]["body"]
    assert card["card_kind"] == "note" and card["audience_group_ids"] == []                       # L1: only theirs
    assert card["proposals"][0]["object"] == {"node_id": TOPIC}
    cid = server.contributions[(MEMBER_A, card["idempotency_key"])]
    assert f"--card {cid}" in capsys.readouterr().out
    server.knowledge[("POST", "/v1/groups/gamma/applications")] = (200, {"display": {"title": "Applied"}, "data": {}})
    assert cli.main(["channels", "apply", "gamma", "--gap", GAP, "--card", cid, "--said", WORDS]) == 0
    sent = _writes(server, "/applications")[-1]["body"]
    assert sent["gap_id"] == GAP and sent["contribution_id"] == cid and sent["member_words"] == WORDS
    assert len(_writes(server, "/v1/contributions")) == 1

    assert cli.main(["questions", "helpful", "--application", IID]) == 0
    assert _writes(server, f"/v1/applications/{IID}/helpful")


def test_CMAG_24_unknown_notice_kind_skill_norm_and_version(env, server, capsys):
    server.inbox[MEMBER_A] = [item("brand_new_kind", title="A field note from your cards",
                                   actions=[{"label": "Approve", "command": f"paddock field-notes approve {NOTE}"}])]
    assert cli.main(["inbox"]) == 0
    out = capsys.readouterr().out
    assert "A field note from your cards" in out and f"paddock field-notes approve {NOTE}" in out

    skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    admission = (SKILL / "references" / "admission.md").read_text(encoding="utf-8")
    assert "never invent experience" in skill and "Never invent experience" in admission
    assert "first card" in admission and "--said" in admission
    resonance = (SKILL / "references" / "resonance.md").read_text(encoding="utf-8")
    assert "paddock config set whisper off" in resonance and "One line a day at most" in resonance
    assert "nobody can guarantee" in (SKILL / "references" / "together.md").read_text(encoding="utf-8")

    from paddock_member import __version__
    assert __version__ == "0.2.5"
    assert json.loads((SKILL.parents[1] / ".claude-plugin" / "plugin.json").read_text())["version"] == "0.2.5"
