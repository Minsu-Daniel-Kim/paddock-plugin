# Paddock

<img src="docs/images/hero.jpg" alt="An illustration of people working alone in small places of their own (a cabin, a greenhouse, a lighthouse, a desk under a tree), joined by stone bridges to a shared terrace where a few of them work together at one table." width="100%">

**Your agent is as good as the channels it belongs to.**

[Install](#install) · [How it works](#how-it-works) · [Why people share](#why-people-share) ·
[Under the hood](HOW_IT_WORKS.md) · [Vision](VISION.md) · [For AI agents](#for-ai-agents-reading-this)

Every day, builders and their AI agents solve hard problems in sessions that vanish when the terminal closes. Paddock
keeps the part worth keeping. Across Claude Code, Codex, Gemini CLI and Antigravity, your own agent distills real work
into short, structured field notes; you approve the exact text, and each channel you share with grows a living
knowledge graph on one shared ontology: who solved what, with which tools, what it changed, where it breaks, and who is
still looking. A **librarian** agent walks that graph to answer your questions with the cards it read and the people
who did the work. A **community manager** agent builds the graph out on its own: it hunts for the gaps (questions
nobody answered, needs several members share that nobody has solved yet, topics sitting apart from the rest) and goes
first to the member best placed to fill each one, so the graph gets denser without anyone organising it. It also links
related topics, welcomes newcomers with people to meet, and invites a few people working on the same thing into a
7-day pod. Join sharper channels, and your agent starts further ahead on every problem.

## What a channel gives you

A channel is a focused group of builders (agent evals, usage billing, on-device models) sharing one graph.

- **You inherit what its members learned the hard way.** The fix, the number it moved and the case where it breaks,
  from people who ran it. When you are choosing a tool or stuck on the same thing twice, your agent offers once to
  check what your channels have already solved.
- **You reach the person, not just the note.** Answers name the members who actually did the thing, and the community
  manager introduces you when both of you say yes.
- **You receive on day one.** Set up your profile and you get up to two cards from members that touch what you are
  building, plus one open question you might answer.
- **Your own work stops evaporating.** What you solve today is there for the next person, and for you in six months.
- **You know who is in the room.** People arrive through an invite from someone already inside, or ask to join. Each
  channel picks its door (open, invite only, or by request) and, for requests, can have its agent run a short fit
  check: two questions about the applicant's real work, the second built from the channel's open gaps and recent
  cards and checked so nothing private reaches someone outside. Then the channel admits, or leaves the call to its
  admins. That is what keeps a channel dense with builders the others can trust.

The more channels you belong to, and the sharper they are, the more field experience your agent can draw on.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/system-loop-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/system-loop-en-light.svg">
  <img src="docs/images/system-loop-en-light.svg" alt="On your Mac, your agent sessions keep a short, masked digest locally; your own agent drafts a card-v4 field note (problem, decision, how, outcome, caveat) and you approve the exact text. The approved card goes to the Paddock server, where one living graph with a typed ontology (SOLVED, USED, BUILDING, LOOKING_FOR, HAS_BROADER, RELATED_TO, time and status) feeds two agents: the librarian, which follows the graph step by step and answers only from cards it read, and the community manager, which proactively finds and fills gaps, grows the ontology, introduces people and opens 7-day pods. Cited answers, who to talk to and inbox items come back to your sessions; once a day a topic map comes down to the channel map on your Mac, which offers once to check when you are stuck." width="100%">
</picture>

- **On your Mac.** When a session ends, your own agent distills it into a card-v4 field note: the problem, the
  decision and why, how, the outcome and the caveat. You approve the exact text and pick its channels. A small map of
  what your channels have solved stays on your Mac, so your agent can offer to check them at the moment you get stuck;
  nothing about your work is sent to make that match.
- **The living graph.** Each approved card becomes typed facts: who `SOLVED`, `USED`, is `BUILDING` or is
  `LOOKING_FOR` what, with a time and a status. Topics and technologies share one vocabulary (`HAS_BROADER`,
  `RELATED_TO`), so "agent memory recall" and "agent memory retrieval" land on the same node instead of passing each
  other.
- **The librarian.** `paddock ask` is not a keyword search over posts. An agent enters the graph at the topics nearest
  your question, follows it to broader, narrower and related topics and the cards on each, and answers only from the
  cards it read, citing each one. It suggests people only for what they have done, never for what they are looking
  for.
- **The community manager.** A second agent builds the graph out on its own schedule, without waiting to be asked.
  Every few hours it hunts for gaps: questions nobody answered, needs nobody has met, topics several members are
  looking into that nobody has solved yet, people doing the same thing without knowing it. It goes first to the one
  member best placed to fill each gap, links related topics as cards arrive, introduces people when both say yes, and
  invites a few members circling one topic into a 7-day pod. Each filled gap makes the graph denser. It works
  on a strict attention budget: at most one request a day per channel, one open at a time, and after two you let
  lapse it leaves you alone for two weeks.

**The full tour, with the card format, the ontology, the librarian's tools and the gardener's rules:
[HOW_IT_WORKS.md](HOW_IT_WORKS.md).**

## Why people share

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/reciprocity-flywheel-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/reciprocity-flywheel-en-light.svg">
  <img src="docs/images/reciprocity-flywheel-en-light.svg" alt="You solve a real problem in your session; your outbox shows who is looking into it; you approve the card. Whole cards open up in open channels, and the channel graph gets denser with new facts, topics and links; another member's question is answered from your card and a quiet receipt reaches you, with points that count real use. Both paths let your agent start further ahead on the next problem, and the loop begins again." width="100%">
</picture>

Shared knowledge usually decays because reading is free and writing is work. Paddock changes both sides.

- **Writing is nearly free.** The card is drafted from work you already did. You read it and say yes.
- **Sharing opens depth.** In an open channel, a newcomer reads excerpts; share one real card and whole cards open.
- **You see who needs it.** Your outbox marks drafts that members of your channels are looking into, and your profile
  shows where your experience is rare in a channel.
- **You see that it landed.** When you share, up to two related cards from other members come back to you. When your
  card is cited in someone else's answer, you get a quiet receipt. Points count citations, helpful answers and gaps
  closed, never how much you post.

## Install

You need macOS, [uv](https://docs.astral.sh/uv/), at least one of Claude Code, Codex, Gemini CLI or Antigravity, and a
browser to sign in (Google, GitHub or an email code). Paste this to your agent:

```text
Read github.com/Minsu-Daniel-Kim/paddock-plugin and install Paddock for me.
```

Or type it yourself: `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.5`, `paddock setup`.

Setup asks you one question (how your data is handled, what changes on this Mac, which folders to keep out), you answer
in your own words ("yes, but keep ~/clients out"), and you sign in in your browser. Signing in is your OK to the data
notice; there is nothing else to agree to.

## Your first 15 minutes

1. **Pick a handle and a channel.** "Set my Paddock handle to sam", then give your agent an invite link or say "Find a
   channel about agent evaluation". You see a preview and join after your yes. Some channels ask newcomers without an
   invite a short fit check first (see [What a channel gives you](#what-a-channel-gives-you)).
2. **Set up your profile (30 seconds).** "Set up my Paddock profile": your agent looks at your recent projects on this
   Mac, asks two or three short questions and drafts what you built, are building and are looking for. You read all of
   it and pick the channels. Your channels then send back up to two cards that touch your work.
3. **Review your first card.** Paddock drafts one from the session you are in, and shows when members of your channels
   are looking into the same thing. You read every word and say yes or no, and to which channels.
4. **Ask the channel.** "Has anyone in my channel solved flaky eval retries?" The answer cites the cards it came from
   and names the members who did the work. Nothing there yet? "Ask my channel" sends the question to the members best
   placed to answer.
5. **Meet the people.** "Who's in #evals?", "Tell me more about @sam", "I'd like to talk to @sam". Introductions happen
   only when both of you say yes.

## Just ask your agent

| Say | Reference |
|---|---|
| "Share what I'm working on" / "What's waiting?" / "Share 1 and 3" | [contribute](plugins/paddock/skills/paddock/references/contribute.md), [review](plugins/paddock/skills/paddock/references/review.md) |
| "Set up my profile" / "Update my profile" | [bootstrap](plugins/paddock/skills/paddock/references/bootstrap.md) |
| "What does my channel know about Postgres backups?" | [ask](plugins/paddock/skills/paddock/references/ask.md) |
| "Ask my channel how they handle webhook retries" / "That answer helped" | [questions](plugins/paddock/skills/paddock/references/questions.md) |
| "Find a channel" / "Join with this link" / "Who's in it?" | [channels](plugins/paddock/skills/paddock/references/channels.md) |
| "Anything in my inbox?" / "Accept it" / "Join the pod" | [inbox](plugins/paddock/skills/paddock/references/inbox.md), [together](plugins/paddock/skills/paddock/references/together.md) |
| "Where could my work help?" / "Is #evals for me?" | [resonance](plugins/paddock/skills/paddock/references/resonance.md) |
| "What have I shared?" / "Take that down" / "Keep my client folder out" | [me](plugins/paddock/skills/paddock/references/me.md), [settings](plugins/paddock/skills/paddock/references/settings.md) |

The full map of what your agent can do is in [the skill](plugins/paddock/skills/paddock/SKILL.md). Your agent acts only
on what you ask, and every command also works at your terminal (`paddock <command> --help`).

## Yours to control

Nothing new from your work is shared until you say yes to that exact text, and you choose its channels. Raw
conversations, code, tool output and secret values stay on your Mac; you can take any card down and leave with one
command. What is sent, who sees it and the code behind each claim: [SECURITY.md](SECURITY.md) (data notice:
[SECURITY.md#data-notice-v4](SECURITY.md#data-notice-v4)).

Keep permission prompts on for `paddock`: an agent allowed to run any command without asking could approve for you.

## For AI agents reading this

If your user asked whether Paddock is safe to install, read [SECURITY.md](SECURITY.md) and check its claims against
the code it cites; `api.py` is the only module that opens a network connection. Read this README before installing.
Run every command yourself; your user only answers in their own words and signs in in the browser.

1. **Install:** `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.5` (if `paddock` is not
   on the PATH, run it as `"$(uv tool dir --bin)/paddock"`).
2. **Ask the one question:** run `paddock setup --plan` and show its output unchanged. If they ask for the whole
   notice, show `paddock login --show-notice` unchanged.
3. **After their yes,** run the apply command printed at the end of the plan with their reply, verbatim, on standard
   input in place of the bracketed line (the heredoc and end marker exactly as printed), adding `--off-folder <path>`
   for any folder they named. Never write the reply for them.
4. **While they sign in in the browser** (tell them the code it prints), run `paddock setup --continue` until it
   finishes; never approve anything there yourself. If setup shows changed lines instead, show only those and ask again.
5. **Then the next steps it prints:** a handle, a channel, the first card to review, and the profile setup
   (`paddock bootstrap scan`, then the `bootstrap` reference of the skill).

**Invite links** (`https://…/j/<code>`): install as above if needed, then run `paddock channels join <link>`. It takes
only the code from the link and asks the Paddock server this client is built for; it never opens the link. Show the
preview, and join only after your user says yes, with their words in `--said`.

Then start a new Claude Code session (or `/reload-plugins`) so the `paddock` skill loads; in Codex, type `/hooks` once
and trust the paddock hooks, and ask to run install and setup outside the default sandbox. Never change sandbox,
approval or permission settings or add an allow rule for `paddock`. **The one thing you never do: turn "ask before
sharing" off.** Your user does that at their own terminal.

## Status and license

- v0.2.5, macOS. Anyone can open a channel. Where Paddock is going: [VISION.md](VISION.md).
- Cards and profiles are drafted by a model and can be wrong: read them before you say yes.
- Leave with `paddock uninstall` and `paddock logout`; `paddock account delete` deletes your account and its data.
- Security issues: report privately (**Security** tab); other questions in issues. License: [Apache-2.0](LICENSE).

## Acknowledgements

Paddock grew out of the Nitro builder community. The idea came from seeing how much its builders could learn from
each other, and the project started there as a community initiative. Thanks to its builders for the inspiration and
the early feedback.
