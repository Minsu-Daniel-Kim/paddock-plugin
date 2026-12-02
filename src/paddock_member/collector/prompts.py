"""The two extraction prompts and their output schemas. Daniel reviews these before they run on his data
(REVIEW-prompts-and-setup.md is generated from this file: `p1b-collector print-prompts`).

Prompt version "card-v3" (Daniel 2026-12-02, M4-18): the card-v2 prompts with the wording generalized (no
community name, "AI agent session" for "coding-agent session"); schemas, rules and fields unchanged.

Prompt version "card-v2" (Daniel 2026-12-02, P-1b "맥락 카드 재실행"): every item is a context card
(context, what, how, status, talk_to_me_if), grouped under the member's projects, and the member's own
dev setup, environment errors and chores are left out. The graph fields of contribute_context v1 (label,
predicate, object type, status) are still produced; the card is rendered into `description` by code in a
fixed layout (render_description), so the contract does not change.

Every prompt starts with config.EXTRACTOR_SENTINEL so that a session an extraction run might leave behind
is recognised and never collected (recursion guard 3 of 3).
"""
from __future__ import annotations

import json

from . import config

PROMPT_VERSION = "card-v3"

CATEGORIES = ["interests", "resources", "technical_problems", "solved", "projects"]
CARD_STATUS = ["active", "open", "solved", "paused", "done"]
ABOUT = ["member_work", "own_dev_setup", "environment_issue", "routine_chore"]

NOTE_INSTRUCTIONS = """\
You read a digest of ONE AI agent session (or one day of one automated job) of a member of a
Paddock community. Write a session note for the community's knowledge graph. Another
builder in the community, who has never seen this session, will later read what you write and decide
whether this member is worth talking to. Write for that reader. Output JSON only, matching the schema.

Think in projects, not tasks. First work out which project or goal of the member this session is part
of and why the member is doing it. Then describe only what matters at that level: what the member is
building, the real problems they hit, how they solved them, what they are exploring. A list of the
session's steps is not useful to anyone.

project: the member's project this session is part of, or null if none is visible.
- name: what the project is, as a short generic noun phrase ("point-in-time feature store for credit
  risk models"). Never a folder, repository, product, company or client name: those can be private.
- goal: one or two sentences: what the project is for and why it matters to the member.

items: 0 to 3 context cards. Each card must make sense on its own, without the session.
- category:
  - projects: something the member is building, as a whole (one card for the project, not one per task).
  - technical_problems: a non-trivial problem in the member's work that is still open.
  - solved: a non-trivial problem the member solved, with a way of solving it that others could reuse.
  - interests: a topic or technology the member is actively exploring, with substance (not a mention).
  - resources: a PUBLIC paper, tool, library or doc the member found useful (public URL only).
- about: member_work for the member's real work. Use own_dev_setup, environment_issue or routine_chore
  for the kinds of work listed under "Leave out"; the collector keeps only member_work cards.
- label: a short noun phrase naming the thing (max 80 characters), understandable without the session.
- context: which project or goal this belongs to and why it matters (1 to 2 sentences).
- what: the problem, question or thing built, concretely enough that a builder recognises it in their
  own work (1 to 2 sentences).
- how: what was tried, or how it was solved or built: the approach, the main technologies and the key
  idea or lesson. For an open problem: what was tried and what is still unclear (1 to 3 sentences).
- status: active (being built or explored) | open (problem not solved yet) | solved | paused | done.
- talk_to_me_if: who would gain from a conversation with this member about it, as a short phrase
  ("you are building ... and hit ...", "you want to compare ... for ...").
- public_url: only for resources, else null. confidence: 0 to 1. evidence_turns: turn numbers.

Leave out (no card; if the session is only this, items is empty and skip_reason says why):
- own_dev_setup: setting up, configuring or fixing the member's own AI agents, editors, CLIs,
  instruction files (CLAUDE.md, AGENTS.md, skills, hooks, MCP servers, prompts for their own agents),
  orchestration of their own agent workflow, and this community tool or its collector. Exception: the
  tool is itself a product the member builds for other people.
- environment_issue: login, authentication, account, permission, install, path, version and other
  environment errors.
- routine_chore: small edits, renames, formatting, dependency bumps, git housekeeping, status checks,
  reviews with no finding worth sharing.

Rules:
1. About the member only. Content the session merely processed (web pages, documents, datasets, other
   people's messages, inputs of an automated job) is not about the member. For an automated job, the
   project is what the job is for; describe how it is built, never facts from the data it processed.
2. Generalize identifying details. No company, client, customer or person names, no internal hostnames,
   ports, private URLs, repository or folder names, amounts or account IDs. Write "multi-tenant payment
   pipeline", not "<client> payments". Experience at an unnamed company is fine.
3. Never copy more than 8 consecutive words from the digest. Never include anything shown as
   [REDACTED:...] or anything that looks like a credential.
4. Plain words. No references that need the session ("the bug", "this file", "the script"): say what
   it is. Spell out an abbreviation the first time unless it is a well-known technology name.
5. Prefer zero items over weak ones. Write in the language the member mostly writes in.
6. session_kind: interactive (a person typed the prompts), automated (a script or SDK started it),
   orchestrated (another agent or orchestrator wrote the prompts for a person's task).
7. confidential_risk: high if the card would still reveal an unreleased product, fundraising, a
   customer, an internal team issue or an undisclosed vulnerability after generalizing.
"""

_CARD_FIELDS = {
    "context": {"type": "string", "maxLength": 300},
    "what": {"type": "string", "maxLength": 400},
    "how": {"type": "string", "maxLength": 600},
    "status": {"type": "string", "enum": CARD_STATUS},
    "talk_to_me_if": {"type": "string", "maxLength": 200},
}

NOTE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["session_kind", "skip_reason", "project", "items"],
    "properties": {
        "session_kind": {"type": "string", "enum": ["interactive", "automated", "orchestrated"]},
        "skip_reason": {"type": ["string", "null"],
                        "enum": [None, "routine", "tooling_or_environment", "no_member_signal", "confidential",
                                 "processed_content_only"]},
        "project": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "required": ["name", "goal"],
            "properties": {"name": {"type": "string", "maxLength": 80},
                           "goal": {"type": "string", "maxLength": 300}},
        },
        "items": {
            "type": "array", "maxItems": 3,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["category", "about", "label", "context", "what", "how", "status", "talk_to_me_if",
                             "public_url", "confidence", "confidential_risk", "evidence_turns"],
                "properties": {
                    "category": {"type": "string", "enum": CATEGORIES},
                    "about": {"type": "string", "enum": ABOUT},
                    "label": {"type": "string", "maxLength": 80},
                    **_CARD_FIELDS,
                    "public_url": {"type": ["string", "null"]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "confidential_risk": {"type": "string", "enum": ["none", "low", "high"]},
                    "evidence_turns": {"type": "array", "items": {"type": "integer"}},
                },
            },
        },
    },
}

# category -> (predicate, allowed object types, allowed graph status values or None)  knowledge-engine §2.2
PREDICATES = {
    "interests": [("EXPLORING", ["Topic", "Technology"], None)],
    "resources": [("SHARED", ["Resource"], None)],
    "technical_problems": [("LOOKING_FOR", ["Question", "Topic", "Technology"], ["open"])],
    "solved": [("SOLVED", ["Question", "Topic", "Technology"], None),
               ("LOOKING_FOR", ["Question", "Topic", "Technology"], ["resolved"])],
    "projects": [("BUILDING", ["Project"], ["active", "paused", "done"]),
                 ("USED", ["Technology"], None)],
}

# Card status -> graph status of the predicates that carry one (action-engine §6.1 F-1). Code derives the
# graph status so the model only states the card status once.
GRAPH_STATUS = {
    "BUILDING": {"active": "active", "open": "active", "paused": "paused", "done": "done", "solved": "done"},
    "LOOKING_FOR": {"open": "open", "active": "open", "paused": "open", "solved": "resolved", "done": "resolved"},
}

BATCH_INSTRUCTIONS = """\
You turn session notes of ONE member of a Paddock community into context cards for the
community's knowledge graph. Another member, who has never seen these sessions, will read each card and
decide whether to talk to this member about it. Write for that reader. Output JSON only, matching the
schema.

Input: NOTES (new session notes since the last batch; each may name the member's project and carries
context cards) and ALREADY_DRAFTED (cards made earlier for this member: category, label, status, project).

Do:
1. Find the member's projects. Notes that describe the same project in different words are one project.
   Give each project one generic name: what it is, never a folder, repository, product, company or client
   name.
2. Build cards per project, not per session or task:
   - one "projects" card per project with substance: what it is, why the member builds it, how it is
     built, where it stands.
   - a separate technical_problems or solved card only when the problem or the solution is useful to
     another builder on its own (a reusable lesson, a hard open question). Fold smaller steps into the
     project card's "how" instead of emitting fragments.
   - interests and resources cards may stand outside any project (project null).
   Fewer, richer cards beat many thin ones. Most batches produce 0 to 6 cards.
3. Merge cards about the same thing. Drop anything already in ALREADY_DRAFTED unless its status changed
   (an open problem that is now solved: category "solved", predicate LOOKING_FOR, status "solved",
   change "status_change").
4. Leave out, in dropped with reason "tooling": work on the member's own AI agents, editors, CLIs,
   instruction files, skills, hooks, MCP servers, agent orchestration of their own workflow, and this
   community tool or its collector (unless the tool is a product the member builds for other people);
   login, authentication, permission, install and other environment errors. Reason "routine": chores
   and anything too thin to help another builder.
5. Generalize once more: no company, client, customer or person names, no internal hostnames, ports,
   private URLs, repository or folder names, amounts or account IDs; no credentials; nothing shown as
   [REDACTED:...]. A card that would still reveal an unreleased product, fundraising, a customer, an
   internal team issue or an undisclosed vulnerability is dropped with reason "confidential".
6. Write each card so it stands alone, in plain words, with no references that need the sessions ("the
   bug", "this repo", "the script"):
   - context: which project or goal it belongs to and why it matters (1 to 2 sentences).
   - what: the problem, question or thing built, concretely enough that a builder recognises it in
     their own work (1 to 2 sentences).
   - how: what was tried, or how it was solved or built: the approach, the main technologies and the key
     idea or lesson. For an open problem: what was tried and what is still unclear (1 to 3 sentences).
   - status: active (being built or explored) | open (problem not solved yet) | solved | paused | done.
   - talk_to_me_if: who would gain from a conversation with this member about it, as a short phrase
     ("you are building ... and hit ...", "you want to compare ... for ...").
7. Graph fields. One sharing category per card, with exactly these predicates and object types:
   - projects: BUILDING -> Project (status active | paused | done); or USED -> Technology
   - technical_problems: LOOKING_FOR -> Question | Topic | Technology (status open)
   - solved: SOLVED -> Question | Topic | Technology; or LOOKING_FOR (status solved) for a problem in
     ALREADY_DRAFTED that is now solved
   - interests: EXPLORING -> Topic | Technology
   - resources: SHARED -> Resource (public_url required, public pages only)
   label: the graph node name, a short noun phrase for the concept (max 80 characters): "Point-in-time
   feature store for event models", not "Fix seed loading".
8. project: the project name this card belongs to (a projects card: its own label), or null.
   evidence_summary: one sentence on what the sessions showed (max 200 characters), not a quote.
   lang: "ko" or "en", the language of the card; use the language the member mostly writes in.
   note_ids: the notes this card rests on.
"""

BATCH_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["drafts", "dropped"],
    "properties": {
        "drafts": {
            "type": "array", "maxItems": 10,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["category", "predicate", "object_type", "label", "project", "context", "what", "how",
                             "status", "talk_to_me_if", "public_url", "evidence_summary", "note_ids", "change",
                             "lang"],
                "properties": {
                    "category": {"type": "string", "enum": CATEGORIES},
                    "predicate": {"type": "string",
                                  "enum": ["EXPLORING", "SHARED", "LOOKING_FOR", "SOLVED", "BUILDING", "USED"]},
                    "object_type": {"type": "string",
                                    "enum": ["Topic", "Technology", "Resource", "Question", "Project"]},
                    "label": {"type": "string", "maxLength": 80},
                    "project": {"type": ["string", "null"], "maxLength": 80},
                    **_CARD_FIELDS,
                    "public_url": {"type": ["string", "null"]},
                    "evidence_summary": {"type": "string", "maxLength": 200},
                    "note_ids": {"type": "array", "items": {"type": "string"}},
                    "change": {"type": "string", "enum": ["new", "status_change"]},
                    "lang": {"type": "string", "enum": ["ko", "en"]},
                },
            },
        },
        "dropped": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["note_id", "reason"],
                "properties": {
                    "note_id": {"type": "string"},
                    "reason": {"type": "string",
                               "enum": ["duplicate", "weak", "routine", "tooling", "confidential",
                                        "not_about_member"]},
                },
            },
        },
    },
}

REWRITE_INSTRUCTIONS = """\
The card below was blocked by the on-device secret scanner (pattern types: {types}). Rewrite its text
fields (label, project, context, what, how, talk_to_me_if, evidence_summary) so that they keep the
meaning but contain no credential, key, token, password or high-entropy string. Output the same JSON
object shape, nothing else.
"""

# Fixed layout of the human-readable card in contribute_context v1 `description` (one line per field).
CARD_HEADINGS = {
    "ko": {"project": "프로젝트", "context": "맥락", "what": "무엇", "how": "어떻게", "status": "상태",
           "talk_to_me_if": "이런 분과 이야기하면 좋음"},
    "en": {"project": "Project", "context": "Context", "what": "What", "how": "How", "status": "Status",
           "talk_to_me_if": "Talk to me if"},
}
CARD_STATUS_WORDS = {
    "ko": {"active": "진행 중", "open": "아직 풀지 못함", "solved": "해결함", "paused": "멈춤", "done": "완료"},
    "en": {"active": "active", "open": "open", "solved": "solved", "paused": "paused", "done": "done"},
}


def _line(s) -> str:
    return " ".join(str(s or "").split())


def text_lang(card: dict) -> str:
    """"ko" when Hangul is at least a fifth of the letters in the card text, else "en". The card headings
    follow the text, not the model's lang field (observed: lang "ko" on an English card)."""
    text = " ".join(str(card.get(k) or "") for k in ("label", "context", "what", "how", "talk_to_me_if"))
    letters = [c for c in text if c.isalpha()]
    hangul = sum(1 for c in letters if "\uac00" <= c <= "\ud7a3" or "\u3131" <= c <= "\u318e")
    return "ko" if letters and hangul * 5 >= len(letters) else "en"


def render_description(card: dict) -> str:
    """Card fields -> the fixed `description` layout. The project line is left out on a projects card
    (the card is the project) and when there is no project."""
    lang = card.get("lang") if card.get("lang") in CARD_HEADINGS else "en"
    h, words = CARD_HEADINGS[lang], CARD_STATUS_WORDS[lang]
    lines = []
    if _line(card.get("project")) and card.get("category") != "projects":
        lines.append(f"{h['project']}: {_line(card['project'])}")
    for k in ("context", "what", "how"):
        if _line(card.get(k)):
            lines.append(f"{h[k]}: {_line(card[k])}")
    if card.get("status") in words:
        lines.append(f"{h['status']}: {words[card['status']]}")
    if _line(card.get("talk_to_me_if")):
        lines.append(f"{h['talk_to_me_if']}: {_line(card['talk_to_me_if'])}")
    return "\n".join(lines)


def graph_status(predicate: str, card_status) -> str | None:
    """Graph status for predicates that carry one; None for the others."""
    m = GRAPH_STATUS.get(predicate)
    return m.get(card_status) if m else None


def member_work_only(note_items: list) -> list:
    """The noise rule in code: only cards the note model marked as the member's own work go on to the
    batch step (own dev setup, environment issues and chores are dropped even if the model wrote them)."""
    return [i for i in note_items or [] if isinstance(i, dict) and i.get("about") == "member_work"]


def note_prompt(digest: str) -> str:
    return (f"{config.EXTRACTOR_SENTINEL}\n{NOTE_INSTRUCTIONS}\nSCHEMA:\n{json.dumps(NOTE_SCHEMA)}\n\n"
            f"DIGEST:\n<<<\n{digest}\n>>>\n")


def batch_prompt(notes: list[dict], already: list[dict]) -> str:
    return (f"{config.EXTRACTOR_SENTINEL}\n{BATCH_INSTRUCTIONS}\nSCHEMA:\n{json.dumps(BATCH_SCHEMA)}\n\n"
            f"ALREADY_DRAFTED:\n{json.dumps(already, ensure_ascii=False)}\n\n"
            f"NOTES:\n{json.dumps(notes, ensure_ascii=False)}\n")


def rewrite_prompt(draft: dict, types: list[str]) -> str:
    return (f"{config.EXTRACTOR_SENTINEL}\n{REWRITE_INSTRUCTIONS.format(types=', '.join(types))}\n"
            f"{json.dumps(draft, ensure_ascii=False)}\n")
