"""The extraction prompts, their output schemas, and the code rules around them.

Prompt version "card-v4" (client v0.2.5): a card is a lived experience
another builder can reuse, in fields: context, problem, decision {chosen, alternatives (up to 3), why} or null, how,
outcome with outcome_kind (measured | observed | not_yet), caveat, status, talk_to_me_if, and up to three `links` (graph
links to vocabulary: {role, type, label, realised}). `about` gains `engineering_practice` (how the member builds: CI,
tests, deploys, agent engineering... only with a problem, a choice and an outcome another builder could reuse);
`own_dev_setup` is narrowed to personal setup with no lesson for others. The model judges what is worth keeping and
which role a link plays; code decides everything structural:
- `shareable_only`: only member_work and engineering_practice cards go on (the noise rule in code);
- `missing_fields`: the structure gate (required fields per category; a card missing one gets one repair call, then
  is dropped as weak, pipeline.run_batch);
- `secondary`: role x object type -> predicate for the vocabulary proposals p2..p4 (the model never names a predicate
  for a link; `CAN_HELP_WITH` is never made);
- `render_body`: the 30-second card layout (about 900 characters) that goes into `post.body` (batch.build_payload).

Every prompt starts with config.EXTRACTOR_SENTINEL so that a session an extraction run might leave behind
is recognised and never collected (recursion guard 3 of 3).
"""
from __future__ import annotations

import json

from . import config

PROMPT_VERSION = "card-v4"

CATEGORIES = ["interests", "resources", "technical_problems", "solved", "projects"]
CARD_STATUS = ["active", "open", "solved", "paused", "done"]
ABOUT = ["member_work", "engineering_practice", "own_dev_setup", "environment_issue", "routine_chore"]
SHAREABLE = ("member_work", "engineering_practice")
OUTCOME_KINDS = ["measured", "observed", "not_yet"]
LINK_ROLES = ["problem_topic", "used_tool", "method", "explored_tool", "topic"]
LINK_TYPES = ["Topic", "Technology"]
LINKS_MAX = 3
BODY_MAX = 900

_CARD_RULES = """\
- about: member_work (the member's product or research), engineering_practice (how the member
  builds: CI, tests, builds, deploys, observability, cost, multi-agent orchestration, evals,
  agent hooks/skills, ONLY when there is a problem, a choice and an outcome another builder
  could reuse), own_dev_setup (personal preferences and setup with no lesson for others:
  editor, terminal, themes, aliases, wording of one's own instruction files, connecting one's
  own tools; and this community tool and its collector), environment_issue (login,
  authentication, account, permission, install, path, version and other environment errors),
  routine_chore (small edits, renames, formatting, dependency bumps, git housekeeping, status
  checks, reviews with no finding worth sharing).
  Test: would a builder who hits the same engineering problem in their own team change what
  they do after reading this card? If yes, it is not own_dev_setup.
- label: a short noun phrase a person reads as the card's title (max 80 characters),
  understandable without the session.
- context: which project or goal, and why it matters (1 sentence).
- problem: the pain: the symptom and its scale or impact, concretely ("merge checks took over
  40 minutes and failed at random when several agents ran tests at once") (1-2 sentences).
  For a projects card: what is being built.
- decision: what was chosen, up to 3 alternatives that were considered, and why this one over
  them. null when no choice was made. Alternatives are public tool names or generic roles
  ("internal deploy orchestrator"), never an internal system's name.
- how: the reusable method or key idea, not the steps of the session (1-2 sentences). For an
  open problem: what was tried and what is still unclear.
- outcome: what changed, before -> after when the session shows it (durations, ratios,
  percentages and counts of failures are fine; money, customer or user counts, revenue and
  headcount are not). outcome_kind: measured (numbers shown), observed (described without
  numbers), not_yet (not known yet; then say so in outcome). Never invent a number.
- caveat: when this approach breaks, what it costs, or the trade-off ("" if none shown).
- status: active (being built or explored) | open (problem not solved yet) | solved | paused | done.
- talk_to_me_if: who would gain from a conversation with this member about it, as a short phrase
  ("you are building ... and hit ...", "you want to compare ... for ...").
- links: up to 3 graph links, each a canonical concept or public technology name, not a
  sentence: problem_topic (the reusable problem as a concept: "CI test bottleneck"), used_tool
  (a technology the member actually used here: "Buildkite"), explored_tool (considered or tried
  briefly), method (the technique as a concept: "Test sharding"), topic. type: Topic for a
  concept, Technology for a tool, library, service or language. realised true only when the
  session shows real use. Never a company, client, product, repository or internal system name.
"""

NOTE_INSTRUCTIONS = f"""\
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

items: 0 to 3 context cards. A good card is a lived experience another builder can reuse:
the pain, the choice and why, how, what changed, and when it breaks. Each card must make sense on
its own, without the session.
- category:
  - projects: something the member is building, as a whole (one card for the project, not one per task).
  - technical_problems: a non-trivial problem in the member's work that is still open.
  - solved: a non-trivial problem the member solved, with a way of solving it that others could reuse.
  - interests: a topic or technology the member is actively exploring, with substance (not a mention).
  - resources: a PUBLIC paper, tool, library or doc the member found useful (public URL only).
{_CARD_RULES}- public_url: only for resources, else null. confidence: 0 to 1. evidence_turns: turn numbers.

Leave out (the collector keeps only member_work and engineering_practice cards; if the session is only
own_dev_setup, environment_issue or routine_chore, items is empty and skip_reason says why).

Rules:
1. About the member only. Content the session merely processed (web pages, documents, datasets, other
   people's messages, inputs of an automated job) is not about the member. For an automated job, the
   project is what the job is for; describe how it is built, never facts from the data it processed.
2. Generalize identifying details. No company, client, customer or person names, no internal hostnames,
   ports, private URLs, repository or folder names, money amounts or account IDs. Write "multi-tenant
   payment pipeline", not "<client> payments". Experience at an unnamed company is fine.
3. Never copy more than 8 consecutive words from the digest. Never include anything shown as
   [REDACTED:...] or anything that looks like a credential.
4. Plain words. No references that need the session ("the bug", "this file", "the script"): say what
   it is. Spell out an abbreviation the first time unless it is a well-known technology name.
5. Prefer zero items over weak ones. Write in the language the member mostly writes in.
6. session_kind: interactive (a person typed the prompts), automated (a script or SDK started it),
   orchestrated (another agent or orchestrator wrote the prompts for a person's task).
7. confidential_risk: high if the card would still reveal an unreleased product, fundraising, a
   customer, an internal team issue, an undisclosed vulnerability, an internal incident or outage with
   identifiable impact, the member's security posture or an exposed credential, or vendor pricing or
   contract terms after generalizing.
"""

_DECISION = {"type": ["object", "null"], "additionalProperties": False,
             "required": ["chosen", "alternatives", "why"],
             "properties": {"chosen": {"type": "string", "maxLength": 80},
                            "alternatives": {"type": "array", "maxItems": 3,
                                             "items": {"type": "string", "maxLength": 60}},
                            "why": {"type": "string", "maxLength": 250}}}

_LINKS = {"type": "array", "maxItems": LINKS_MAX,
          "items": {"type": "object", "additionalProperties": False,
                    "required": ["role", "type", "label", "realised"],
                    "properties": {"role": {"type": "string", "enum": LINK_ROLES},
                                   "type": {"type": "string", "enum": LINK_TYPES},
                                   "label": {"type": "string", "maxLength": 60},
                                   "realised": {"type": "boolean"}}}}

_CARD_FIELDS = {
    "context": {"type": "string", "maxLength": 200},
    "problem": {"type": "string", "maxLength": 300},
    "decision": _DECISION,
    "how": {"type": "string", "maxLength": 400},
    "outcome": {"type": "string", "maxLength": 250},
    "outcome_kind": {"type": "string", "enum": OUTCOME_KINDS},
    "caveat": {"type": "string", "maxLength": 250},
    "status": {"type": "string", "enum": CARD_STATUS},
    "talk_to_me_if": {"type": "string", "maxLength": 160},
    "links": _LINKS,
}
CARD_KEYS = tuple(_CARD_FIELDS)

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
                "required": ["category", "about", "label", *CARD_KEYS, "public_url", "confidence",
                             "confidential_risk", "evidence_turns"],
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

# category -> (predicate, allowed object types, allowed graph status values or None) of the card's own proposal (p1),
# as the server's graph accepts them
PREDICATES = {
    "interests": [("EXPLORING", ["Topic", "Technology"], None)],
    "resources": [("SHARED", ["Resource"], None)],
    "technical_problems": [("LOOKING_FOR", ["Question", "Topic", "Technology"], ["open"])],
    "solved": [("SOLVED", ["Question", "Topic", "Technology"], None),
               ("LOOKING_FOR", ["Question", "Topic", "Technology"], ["resolved"])],
    "projects": [("BUILDING", ["Project"], ["active", "paused", "done"]),
                 ("USED", ["Technology"], None)],
}

# The graph's object range of every predicate a card may write (the server refuses the whole
# contribution when one proposal is out of range, so code checks each proposal here first).
RANGES = {
    "EXPLORING": ("Topic", "Technology"),
    "SHARED": ("Resource",),
    "LOOKING_FOR": ("Question", "Topic", "Technology"),
    "SOLVED": ("Question", "Topic", "Technology"),
    "BUILDING": ("Project",),
    "USED": ("Technology",),
    "EXPERIENCED_IN": ("Topic", "Technology"),
}

# The vocabulary proposals p2..p4: category -> role -> {(object type, realised): (predicate,
# graph status)}. Realised false means "considered or tried briefly": EXPLORING, never USED. A role, type or realised
# value not in this table makes no proposal (the card itself still goes). CAN_HELP_WITH is never made here: only the
# member says they can help.
SECONDARY = {
    "solved": {
        "problem_topic": {("Topic", True): ("SOLVED", None), ("Topic", False): ("SOLVED", None),
                          ("Technology", True): ("SOLVED", None), ("Technology", False): ("SOLVED", None)},
        "used_tool": {("Technology", True): ("USED", None), ("Technology", False): ("EXPLORING", None)},
        "method": {("Topic", True): ("EXPERIENCED_IN", None), ("Topic", False): ("EXPLORING", None)},
        "explored_tool": {("Technology", True): ("EXPLORING", None), ("Technology", False): ("EXPLORING", None)},
        "topic": {("Topic", True): ("EXPERIENCED_IN", None), ("Topic", False): ("EXPLORING", None)},
    },
    "technical_problems": {
        "problem_topic": {("Topic", True): ("LOOKING_FOR", "open"), ("Topic", False): ("LOOKING_FOR", "open"),
                          ("Technology", True): ("LOOKING_FOR", "open"),
                          ("Technology", False): ("LOOKING_FOR", "open")},
        "used_tool": {("Technology", True): ("USED", None), ("Technology", False): ("EXPLORING", None)},
        "explored_tool": {("Technology", True): ("EXPLORING", None), ("Technology", False): ("EXPLORING", None)},
        "topic": {("Topic", True): ("EXPLORING", None), ("Topic", False): ("EXPLORING", None)},
    },
    "projects": {
        "used_tool": {("Technology", True): ("USED", None), ("Technology", False): ("EXPLORING", None)},
        "method": {("Topic", True): ("EXPERIENCED_IN", None), ("Topic", False): ("EXPLORING", None)},
        "topic": {("Topic", True): ("EXPLORING", None), ("Topic", False): ("EXPLORING", None)},
    },
    "interests": {
        "topic": {("Topic", True): ("EXPLORING", None), ("Topic", False): ("EXPLORING", None),
                  ("Technology", True): ("EXPLORING", None), ("Technology", False): ("EXPLORING", None)},
        "explored_tool": {("Technology", True): ("EXPLORING", None), ("Technology", False): ("EXPLORING", None),
                          ("Topic", True): ("EXPLORING", None), ("Topic", False): ("EXPLORING", None)},
    },
    "resources": {},
}

# The structure gate: required card fields per category; an `engineering_practice` card also
# needs a problem and an outcome. ("link:<role>" = at least one link with that role.)
REQUIRED = {
    "solved": ("problem", "how", "outcome", "link:problem_topic"),
    "technical_problems": ("problem", "how", "link:problem_topic"),
    "projects": ("context", "how", "link:used_tool"),
    "interests": (),
    "resources": (),
}
REQUIRED_PRACTICE = ("problem", "outcome")

# Card status -> graph status of the predicates that carry one. Code derives the
# graph status so the model only states the card status once.
GRAPH_STATUS = {
    "BUILDING": {"active": "active", "open": "active", "paused": "paused", "done": "done", "solved": "done"},
    "LOOKING_FOR": {"open": "open", "active": "open", "paused": "open", "solved": "resolved", "done": "resolved"},
}

BATCH_INSTRUCTIONS = f"""\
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
2. Build cards per project, not per session or task. A good card is a lived experience another builder
   can reuse: the pain, the choice and why, how, what changed, and when it breaks.
   - one "projects" card per project with substance: what it is, why the member builds it, how it is
     built, where it stands.
   - a separate technical_problems or solved card only when the problem or the solution is useful to
     another builder on its own (a reusable lesson, a hard open question). Fold smaller steps into the
     project card's "how" instead of emitting fragments.
   - When several notes tell one story (an open problem, then a choice, then a result), make ONE solved
     card with the whole arc.
   - interests and resources cards may stand outside any project (project null).
   Fewer, richer cards beat many thin ones. Most batches produce 0 to 6 cards.
3. Merge cards about the same thing. Drop anything already in ALREADY_DRAFTED unless its status changed
   (an open problem that is now solved: category "solved", predicate LOOKING_FOR, status "solved",
   change "status_change").
4. Leave out, in dropped with reason "tooling": personal setup with no lesson for others (editor,
   terminal, themes, aliases, wording of the member's own instruction files, connecting their own tools)
   and this community tool or its collector (unless the tool is a product the member builds for other
   people); login, authentication, permission, install and other environment errors. Keep engineering
   practice that another builder could reuse (CI, tests, builds, deploys, observability, cost,
   multi-agent orchestration, evals, agent hooks or skills with a problem, a choice and an outcome):
   about "engineering_practice". Test: would a builder who hits the same engineering problem in their
   own team change what they do after reading this card? Reason "routine": chores and anything too thin
   to help another builder. Reason "weak": a card whose problem, how or outcome the notes do not show.
5. Generalize once more: no company, client, customer or person names, no internal hostnames, ports,
   private URLs, repository or folder names, money amounts or account IDs; no credentials; nothing shown
   as [REDACTED:...]. Numbers only as durations, ratios, percentages or counts of failures; never money,
   customer or user counts, revenue or headcount. A card that would still reveal an unreleased product,
   fundraising, a customer, an internal team issue, an undisclosed vulnerability, an internal incident
   with identifiable impact, the member's security posture or vendor pricing or contract terms is
   dropped with reason "confidential".
6. Write each card so it stands alone, in plain words, with no references that need the sessions ("the
   bug", "this repo", "the script"), with these fields:
{_CARD_RULES}7. Graph fields of the card itself. One sharing category per card, with exactly these predicates and
   object types:
   - projects: BUILDING -> Project (status active | paused | done); or USED -> Technology
   - technical_problems: LOOKING_FOR -> Question | Topic | Technology (status open)
   - solved: SOLVED -> Question | Topic | Technology; or LOOKING_FOR (status solved) for a problem in
     ALREADY_DRAFTED that is now solved
   - interests: EXPLORING -> Topic | Technology
   - resources: SHARED -> Resource (public_url required, public pages only)
   For solved and technical_problems use Question: the label is the card's title a person reads. The
   links carry the vocabulary (code turns each link into a graph edge; you never name a predicate for a
   link).
8. project: the project name this card belongs to (a projects card: its own label), or null.
   evidence_summary: one sentence on what the sessions showed (max 200 characters), not a quote.
   lang: "ko" or "en", the language of the card; use the language the member mostly writes in.
   note_ids: the notes this card rests on.
"""

_DRAFT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["category", "about", "predicate", "object_type", "label", "project", *CARD_KEYS, "public_url",
                 "evidence_summary", "note_ids", "change", "lang"],
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "about": {"type": "string", "enum": ABOUT},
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
}

BATCH_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["drafts", "dropped"],
    "properties": {
        "drafts": {"type": "array", "maxItems": 10, "items": _DRAFT},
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
DRAFT_SCHEMA = _DRAFT

REPAIR_SCHEMA = {**_DRAFT, "required": [*_DRAFT["required"], "drop"],
                 "properties": {**_DRAFT["properties"], "drop": {"type": "boolean"}}}

REWRITE_INSTRUCTIONS = """\
The card below was blocked by the on-device secret scanner (pattern types: {types}). Rewrite its text
fields (label, project, context, problem, decision, how, outcome, caveat, talk_to_me_if, links labels,
evidence_summary) so that they keep the meaning but contain no credential, key, token, password or
high-entropy string. Output the same JSON object shape, nothing else.
"""

REPAIR_INSTRUCTIONS = """\
The card below is missing {fields}. Fill them only from the NOTES below; if the notes do not show it,
return the card unchanged with "drop": true. Never invent a problem, a number or a result. The rules of
the card fields stay the same (generalized, no names, numbers only as durations, ratios or counts).
Output the same JSON object shape with "drop", nothing else.
"""

# Fixed layout of the human-readable card in the contribution's `post.body` (one line per field).
CARD_HEADINGS = {
    "ko": {"project": "프로젝트", "context": "맥락", "problem": "문제", "building": "만드는 것", "decision": "선택",
           "considered": "검토", "how": "어떻게", "outcome": "결과", "caveat": "주의", "status": "상태",
           "talk_to_me_if": "이런 분과 이야기하면 좋음"},
    "en": {"project": "Project", "context": "Context", "problem": "Problem", "building": "Building",
           "decision": "Chose", "considered": "considered", "how": "How", "outcome": "Outcome",
           "caveat": "Watch out", "status": "Status", "talk_to_me_if": "Talk to me if"},
}
CARD_STATUS_WORDS = {
    "ko": {"active": "진행 중", "open": "아직 풀지 못함", "solved": "해결함", "paused": "멈춤", "done": "완료"},
    "en": {"active": "active", "open": "open", "solved": "solved", "paused": "paused", "done": "done"},
}
# When the body is over BODY_MAX: the side lines (the first three) cut to their first sentence in this order, then
# every line here shortened in proportion (each keeps at least SHRINK_FLOOR characters).
_SHRINK_ORDER = ("caveat", "talk_to_me_if", "context", "decision", "how", "problem", "outcome")
SHRINK_FLOOR = 60


def _line(s) -> str:
    return " ".join(str(s or "").split())


def _decision_text(decision) -> str:
    return " ".join(_line(decision.get(k)) for k in ("chosen", "why")) + " " + " ".join(
        _line(a) for a in decision.get("alternatives") or []) if isinstance(decision, dict) else ""


def text_lang(card: dict) -> str:
    """"ko" when Hangul is at least a fifth of the letters in the card text, else "en". The card headings
    follow the text, not the model's lang field (observed: lang "ko" on an English card)."""
    text = " ".join(str(card.get(k) or "") for k in ("label", "context", "problem", "what", "how", "outcome",
                                                       "caveat", "talk_to_me_if"))
    text += " " + _decision_text(card.get("decision"))
    letters = [c for c in text if c.isalpha()]
    hangul = sum(1 for c in letters if "가" <= c <= "힣" or "ㄱ" <= c <= "ㆎ")
    return "ko" if letters and hangul * 5 >= len(letters) else "en"


def _first_sentence(text: str) -> str:
    """The text up to its first sentence end (". ", "? ", "! ", or "다. "), or the text when it is one sentence."""
    for i, c in enumerate(text[:-1]):
        if c in ".?!" and text[i + 1] == " " and i > 20 and not text[i - 1].isdigit():
            return text[:i + 1]
    return text


def _clip(text: str, n: int) -> str:
    from .extract import clip
    return clip(text, max(n, 1))


def render_body(card: dict) -> str:
    """Card fields -> the fixed 30-second layout of `post.body`, at most BODY_MAX characters. Empty fields leave their
    line out; the project line is left out on a projects card (the card is the project) and when there is no project.
    The decision line reads "<chosen> (considered: a, b) — <why>". A card made before card-v4 (a `what` field, no
    `problem`) renders its `what` as the problem."""
    lang = card.get("lang") if card.get("lang") in CARD_HEADINGS else "en"
    h, words = CARD_HEADINGS[lang], CARD_STATUS_WORDS[lang]
    rows: list[tuple[str, str, str]] = []           # (key, heading, text)
    if _line(card.get("project")) and card.get("category") != "projects":
        rows.append(("project", h["project"], _line(card["project"])))
    if _line(card.get("context")):
        rows.append(("context", h["context"], _line(card["context"])))
    problem = _line(card.get("problem")) or _line(card.get("what"))
    if problem:
        rows.append(("problem", h["building"] if card.get("category") == "projects" else h["problem"], problem))
    decision = card.get("decision") if isinstance(card.get("decision"), dict) else None
    if decision and _line(decision.get("chosen")):
        alts = [_line(a) for a in decision.get("alternatives") or [] if _line(a)][:3]
        text = _line(decision["chosen"]) + (f" ({h['considered']}: {', '.join(alts)})" if alts else "")
        if _line(decision.get("why")):
            text += f" — {_line(decision['why'])}"
        rows.append(("decision", h["decision"], text))
    for k in ("how", "outcome", "caveat"):
        if _line(card.get(k)):
            rows.append((k, h[k], _line(card[k])))
    if card.get("status") in words:
        rows.append(("status", h["status"], words[card["status"]]))
    if _line(card.get("talk_to_me_if")):
        rows.append(("talk_to_me_if", h["talk_to_me_if"], _line(card["talk_to_me_if"])))

    def joined() -> str:
        return "\n".join(f"{head}: {text}" for _, head, text in rows)

    for key in _SHRINK_ORDER[:3]:   # first: keep only the first sentence of the side lines, in this order
        if len(joined()) <= BODY_MAX:
            break
        for i, (k, head, text) in enumerate(rows):
            first = _first_sentence(text)
            if k == key and first != text:
                rows[i] = (k, head, first)
    over = len(joined()) - BODY_MAX
    if over > 0:        # then shorten the long lines in proportion to their length above SHRINK_FLOOR, at word boundaries
        movable = {i: len(text) - SHRINK_FLOOR for i, (k, _h, text) in enumerate(rows)
                   if k in _SHRINK_ORDER and len(text) > SHRINK_FLOOR}
        room = sum(movable.values())
        if room:
            keep = max(0.0, 1 - (over + 2 * len(movable)) / room)    # a clipped line gains an ellipsis
            for i, extra in movable.items():
                k, head, text = rows[i]
                rows[i] = (k, head, _clip(text, SHRINK_FLOOR + int(extra * keep)))
    body = joined()
    return body if len(body) <= BODY_MAX else _clip(body, BODY_MAX)


def graph_status(predicate: str, card_status) -> str | None:
    """Graph status for predicates that carry one; None for the others."""
    m = GRAPH_STATUS.get(predicate)
    return m.get(card_status) if m else None


def shareable_only(note_items: list) -> list:
    """The noise rule in code: only cards the note model marked as the member's own work or a reusable engineering
    practice go on to the batch step (personal setup, environment issues and chores are dropped even if the model
    wrote them)."""
    return [i for i in note_items or [] if isinstance(i, dict) and i.get("about") in SHAREABLE]


def _filled(card: dict, key: str) -> bool:
    if key.startswith("link:"):
        role = key.split(":", 1)[1]
        return any(isinstance(lk, dict) and lk.get("role") == role and _line(lk.get("label"))
                   for lk in card.get("links") or [])
    if key == "problem":
        return bool(_line(card.get("problem")) or _line(card.get("what")))
    return bool(_line(card.get(key)))


def missing_fields(card: dict) -> list[str]:
    """The structure gate: the required fields of the card's category (and of an engineering_practice card) that are
    empty, in a fixed order. Empty list = the card passes."""
    keys = list(REQUIRED.get(card.get("category"), ()))
    if card.get("about") == "engineering_practice":
        keys += [k for k in REQUIRED_PRACTICE if k not in keys]
    return [k for k in keys if not _filled(card, k)]


def secondary(category: str, link: dict) -> tuple[str, str, str | None] | None:
    """One link -> (predicate, object type, graph status) of its vocabulary proposal, or None when the table has no
    row for that role, type and realised value in this category, or the row would be out of the graph's range."""
    if not isinstance(link, dict):
        return None
    otype, realised = link.get("type"), link.get("realised") is True
    row = SECONDARY.get(category, {}).get(link.get("role"), {}).get((otype, realised))
    if row is None:
        return None
    predicate, status = row
    if predicate == "CAN_HELP_WITH" or otype not in RANGES.get(predicate, ()):
        return None
    return predicate, otype, status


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


def repair_prompt(draft: dict, fields: list[str], notes: list[dict]) -> str:
    names = ", ".join(f"a link with role {f.split(':', 1)[1]}" if f.startswith("link:") else f for f in fields)
    return (f"{config.EXTRACTOR_SENTINEL}\n{REPAIR_INSTRUCTIONS.format(fields=names)}\n"
            f"SCHEMA:\n{json.dumps(REPAIR_SCHEMA)}\n\nREPAIR_NOTES:\n{json.dumps(notes, ensure_ascii=False)}\n\n"
            f"CARD:\n{json.dumps(draft, ensure_ascii=False)}\n")
