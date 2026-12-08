# How Paddock works

The [README](README.md) shows the loop in one picture: your agent turns real work into a card, you approve it, it
joins your channels' knowledge graph, and two agents on the server, a librarian and a community manager, turn that
graph back into answers, introductions and well-aimed questions. This page goes one level down: the card, the map on
your Mac, the graph and its ontology, the two agents, how people join a channel, and why sharing pays off. What leaves
your Mac, and the code behind each claim, is in [SECURITY.md](SECURITY.md).

## 1. The smallest loop

One introduction, from two cards to a solved problem:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-connects-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/how-it-connects-en-light.svg">
  <img src="docs/images/how-it-connects-en-light.svg" alt="Alex's agent shares a card saying Alex is looking for help with agent memory recall; Sam's agent shares a card saying Sam solved agent memory retrieval. The ontology recognises these as the same topic, so both cards meet on one node in the channel's knowledge graph, under the broader topic RAG. The community-manager agent reads the graph, sees that Alex's open problem is Sam's solved one, and introduces them. Both say yes, they talk, the problem is marked solved, and the fix stays in the graph." width="100%">
</picture>

Everything below makes that loop work for a whole channel, every day, without anyone writing a post.

## 2. On your Mac: from a session to a card

**Hooks that call no model.** Paddock installs small hooks into Claude Code, Codex, Gemini CLI and Antigravity. The
session-start and prompt hooks make one short request to the Paddock server to see what is new in your Paddock inbox
(and the session-start hook refreshes the channel map below, at most once a day); the others only leave a marker for
the local collector. None of them calls a model.

**A masked digest, drafted by your own agent.** When a session ends, the collector keeps a short digest of it: tool
output and file contents are dropped and secret-looking values are masked. It then asks the same agent you were
working with, through its own command-line tool and your own subscription, to draft a card. There is no other model
route in the client.

**card-v4: a lived experience another builder can reuse.** Every card has the same fields:

| Field | What it holds |
|---|---|
| `context` | what you were building, in general terms |
| `problem` | what got in the way |
| `decision` | what you chose, up to three alternatives you weighed, and why (or none) |
| `how` | the method, in a few lines |
| `outcome` | what changed, marked `measured`, `observed` or `not_yet` |
| `caveat` | where it breaks or what it costs |
| `status` | active, open, solved, paused or done |
| `talk_to_me_if` | who would get the most out of talking to you |
| `links` | up to three graph links to topics and technologies |

The model judges what is worth keeping and what role each link plays. Code decides everything structural:

- **Only real work.** Cards about your product, research or how you build (CI, tests, deploys, evals, agent
  engineering) go on; theme changes, login errors and dependency bumps do not.
- **One primary fact plus up to three graph links.** The card's own fact is one of `SOLVED`, `BUILDING`, `USED`,
  `EXPERIENCED_IN`, `EXPLORING`, `LOOKING_FOR` or `SHARED`. For each link, code picks the predicate from the link's
  role and type; the model never names one. `CAN_HELP_WITH` is never inferred from a session: only you can say it,
  in your own words, when you set up your profile.
- **A structure gate.** A card missing a required field gets one repair pass, then it is dropped as weak.
- **Numbers that travel.** Durations, ratios, percentages and failure counts are kept; money, customer or user counts,
  revenue and headcount are not, and no number is ever invented. Company, client and person names, private URLs and
  repository or folder names are generalized away.

**Your yes, to that exact text.** Drafts wait in a local outbox. You read the 30-second version, pick its channels and
approve that exact draft by name (`paddock outbox approve <id>@<hash8>`). A card you shared can be
taken down at any time (`paddock retract`), and its facts leave the graph with it.

## 3. On your Mac: the channel map and proactive asking

Paddock keeps a small index of your channels on your Mac, refreshed at most once a day by plain GET requests that
carry nothing from your sessions: which topics your channels have solved, which topics members are looking into, which
cards landed this week, and the open frontiers that listed channels publish. **Your agent does the comparing.** It
knows what you are working on; the Paddock server does not, and never learns it from this.

- **Channel map.** At session start your agent gets up to 20 lines: the topics each of your channels has solved.
- **Proactive offer.** When you are choosing a tool or architecture, stuck on the same thing twice, or weighing a
  production trade-off, and the map clearly matches, your agent offers once: *"Your channels have solved things like
  this (connection pooling in #infra). Want me to check?"* Only after your yes does it run `paddock ask` with a few
  concept words (at most 200 characters; never code, error text, file, project or company names). At most two offers
  a session, one per topic, none after a no.
- **Whisper.** At most one line a day, when a card that landed in your channel clearly touches your work.
  `paddock config set whisper off` turns it off.
- **Demand in your outbox.** Next to a draft, `★ 3+ members in #infra are looking into this`, with the count shown
  only as a band (`1–2` or `3+`).
- **`paddock radar`** sets the open frontiers of listed channels next to your own cards: "#evals has been stuck on
  this for 9 days; you shipped something on it". **`paddock channels fit <slug>`** shows what a channel could give you
  and what you could give it, before you join. Neither joins nor sends anything.

None of this runs before you sign in, in a folder you switched off, or in an automated run.

## 4. The graph and its ontology

Each approved card becomes **typed facts** on one shared graph. Every channel sees only the part its members shared
with it.

- **Node types:** `Member`, `Project`, `Topic`, `Technology`, `Organization`, `Question`, `Resource`, `Publication`
  and `Gathering`. Cards write to `Project`, `Question`, `Resource`, `Topic` and `Technology`.
- **Predicates carry a modality.** `realised` facts are things that happened (`SOLVED`, `USED`, `BUILDING`,
  `EXPERIENCED_IN`, `SHARED`, and `BUILT`, `WORKED_AT`, `FOUNDED` from a profile). `EXPLORING` is something tried or
  considered; `LOOKING_FOR` is a request. Modality is what keeps someone who is looking for an answer from being
  recommended as the person who has it.
- **Facts keep their time and status.** Every fact has `valid_from` and `valid_to`. `BUILDING` is `active`, `paused`
  or `done`; `LOOKING_FOR` is `open`, `resolved` or `not_needed`. A fact whose `valid_to` has passed is history, not
  current experience.
- **Provenance.** Every fact points back to the card and the evidence it came from. Take the card down and its facts,
  and anything inferred from them, go with it.
- **A vocabulary that converges.** Topics and technologies live in one shared vocabulary: preferred and alternative
  labels, `HAS_BROADER` (narrower to broader, never a cycle) and `RELATED_TO` (symmetric). "Agent memory recall" and
  "agent memory retrieval" become one node instead of two strangers. When the evidence is split, the two stay apart: a
  wrong merge corrupts every match that touches either topic, while two nodes can always be merged later.
- **The map changes, your words do not.** Topic and technology nodes keep only a label and a one-line description,
  never your card text; the card stays the way you approved it.

## 5. The librarian: answers that follow the graph

`paddock ask` is not a vector search over posts. Each question starts a librarian run: an AI agent on the server that
reads your channels' part of the graph with tools, step by step, and writes an answer only from what it read.

- **A head start.** Before the model's first turn, the librarian is handed the best-matching cards with their facts,
  the nearest topics (with their broader, narrower and related neighbours) and the cards one hop away on the top two.
- **Six read tools, scoped to your channels:** `search_cards`, `read_card`, `topic_cards`, `ego_graph`,
  `member_context` and `search_nodes`. It follows the graph across several steps within a fixed budget of tool calls
  and time, then answers.
- **Every claim cites a card it read.** Citations are checked in code: a card the run was never shown cannot be cited,
  and a statement left with no card is dropped.
- **People, only for what they did.** A member is suggested only when one of their cards states a realised fact that
  is still current. Someone who is only looking for the answer, exploring it, or asking about it is never suggested as
  the person who has it, and a fact whose `valid_to` has passed counts as history.
- **In the language you asked in**, with the numbers and caveats of the cards kept.

Here is why the ontology matters, in one synthetic example. Riley's card is attached only to a technology, so a
question about timeouts would never reach it by words alone. A `RELATED_TO` link between that technology and
*Connection pooling* is the bridge:

```mermaid
flowchart TB
  Q["Alex asks the channel:<br/>background jobs time out under burst load,<br/>has anyone fixed this?"]
  T1(["Topic: Queue timeouts"])
  T2(["Topic: Database reliability"])
  T3(["Topic: Connection pooling"])
  X1(["Technology: a connection pooler"])
  C1["Sam's card · SOLVED<br/>pool exhaustion under burst load<br/>p95 wait from 2 s to 80 ms, one caveat"]
  C2["Riley's card · USED<br/>the pooler in production<br/>a different trade-off"]
  C3["Jordan's card · LOOKING_FOR<br/>the same problem, still open"]
  ANS["Answer to Alex<br/>cites Sam's and Riley's cards, numbers and caveats kept<br/>suggests Sam and Riley, not Jordan"]
  Q -- "1. start at the nearest topic" --> T1
  T1 -- "2. HAS_BROADER" --> T2
  T3 -- "3. HAS_BROADER, followed down" --> T2
  X1 == "RELATED_TO, the bridge" ==> T3
  C1 -- "about" --> T3
  C2 -- "about" --> X1
  C3 -. "about" .-> T3
  T3 -- "4. read the cards on both sides of the bridge" --> ANS
```

The librarian can enter at *Queue timeouts*, go up to the broader *Database reliability*, come down to the narrower
*Connection pooling*, and cross the bridge to the pooler. It reads both cards and suggests Sam and Riley. Jordan's
card is on the same topic, but looking for something is not having done it. All names and numbers are invented.

## 6. The community manager: a gardener with an attention budget

The community manager is a second AI agent on the server. It does not wait to be asked; it builds out each channel's
part of the graph on its own schedule, finding the gaps and going first to the member who can fill each one, and it
would rather stay silent than send a weak match.

**What it watches.** Every six hours a gardening pass reads each channel's graph with plain rules (no model, and no
card text) and finds four kinds of gaps:

| Gap | When it opens |
|---|---|
| `unanswered_question` | a channel question has had no member answer for a day |
| `unmatched_need` | a member's `LOOKING_FOR` has found nobody who can help for a day |
| `thin_topic` | two or more members are looking into a topic and nobody in the channel has a realised fact on it |
| `unlinked_cluster` | two or more members build or have done the same thing, and some of them are not yet connected |

A gap closes by itself when its condition goes away, for example when someone shares a card that solves it.

**What it does.**

- **Asks one person.** For the first three kinds, it sends one short request to the member best placed to fill the
  gap, ranked from the graph, never to the person who asked or someone who is only looking too.
- **Connects people.** An `unlinked_cluster` wakes the community manager's model run for those members. It can propose
  an introduction (sent only when both say yes) or open a **7-day pod**: three to five members invited around one
  topic, opening once two accept. The other invitees are shown only to those who accept, and the server does not read
  the pod's thread.
- **Answers channel questions.** When a member asks the channel, the community manager writes a first answer from
  cards already shared, checks that each claim is supported by them, and routes the question to up to three members
  best placed to answer.
- **Welcomes newcomers** with the people in the channel worth meeting.
- **Grows the shared vocabulary.** Relations it is confident about are linked as cards arrive; names held for review are
  merged, relabelled or placed under a broader topic by the community manager.
- **Drafts the channel's profile** once a week, for its admins to approve.

**The attention budget.** A channel can only stay useful if its requests stay rare:

- at most one request per member per channel a day, and only one open at a time;
- a request expires after seven days;
- after two requests in a row expire unanswered, the community manager leaves that member alone for 14 days.

## 7. How people join

- **Invite links.** A member shares a link (optionally with a note); the invitee sees a preview and joins after their
  yes.
- **Open, request and invite channels.** Anyone can open a channel and choose how people get in: an open channel takes
  anyone who asks, a request channel waits for an admin's yes, an invite channel takes invited people only.
- **Admission interviews (each channel's choice, off unless an admin turns them on).** People who come to a request
  channel without an invite answer two short questions: a fixed first one about the problem they dug deepest into, and
  a second one grounded in the channel's graph, checked by a guard so it never reveals members or card details. The
  answers decide whether they join at once, wait for an admin, or wait longer. Builders whose cards were already
  confirmed in another listed channel skip the second question.
- **Answer as application.** A listed channel publishes its open frontier. Someone who has really solved one of its
  open questions can answer it before joining; only the member who asked sees the answer, and if they mark it
  helpful, the newcomer is in.
- **A public front door.** A listed channel has a public page (`/c/<slug>`, also as `.json` and `.md`) with its
  terrain and open frontier, so a visitor's agent can tell whether the channel fits before asking to join
  (`paddock channels fit <slug>`).

## 8. Why sharing pays off

```mermaid
flowchart LR
  share["You share what you solved<br/>your words, your yes"]
  echo["Echo<br/>up to two related cards come back"]
  kg[("Your facts join<br/>the channel graph")]
  cited["Peers ask<br/>the answer cites your card"]
  receipt["Receipt and points<br/>counted by use, not volume"]
  demand["Demand in your outbox<br/>Rare here on your profile"]
  gardener["Community manager<br/>finds a gap, asks one best-placed member"]
  share --> echo --> kg --> cited --> receipt --> demand --> share
  kg -.-> gardener
  gardener -.-> share
```

- **Depth.** In an open channel, a member who has shared nothing yet reads each card's label and a 240-character
  excerpt. Their first card, or another member marking their answer helpful or citing their card, opens whole cards.
  People who join by invite, or by an admin's approval without an interview, read whole cards from the start; people
  admitted through an interview or an answer open them with their first helpful mark or citation.
- **Echo.** When your card is released, up to two related cards by other members come back with a one-line reason, at
  most once a day per channel.
- **Receipts.** The first time someone else's answer cites your card, you hear about it; once a week, a short note
  says how many different people's questions your cards helped.
- **Points count use.** A citation in a search or an answer, an answer marked helpful, a gap closed, a topic you were
  first to bring that others then connected to, and an invitee of yours who closes a gap. Posting alone earns nothing.
- **Rare here.** Your profile in a channel shows the topics where you are the only member with realised experience,
  and whether anyone is looking for it.
- **Demand.** Your outbox marks drafts that members of your channels are looking into, so you know a card will land.

## 9. What runs where

- **On your Mac:** the `paddock` command and its hooks, standard-library Python with no dependencies; the collector,
  the outbox and the channel map. Drafting runs through your own agent's command-line tool and subscription.
- **On the Paddock server:** the graph, the librarian, the community manager and the public channel pages.
- **Between them:** your token and the cards, profiles, questions and answers you approved, plus the small daily GET
  for the channel map. The full list, and the code behind each claim: [SECURITY.md](SECURITY.md).
