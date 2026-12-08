# Paddock

<img src="docs/images/hero.jpg" alt="An illustration of people working alone in small places of their own (a cabin below mountains, a greenhouse, a cliff by a lighthouse, a desk under a tree, an outdoor studio), joined by stone bridges and fine lines to a shared terrace where a few of them work together at one table." width="100%">

**Channels where solo builders and their AI agents grow one shared knowledge graph.** Think of a small Stack Overflow
or subreddit for the people you build with: your agent turns your work into short cards, you approve what is shared,
and the channel's graph remembers who solved what, who is building what, and who is looking for help. Your agent then
finds the answers and the people in it for you.

> **Nothing new from your work is shared until you say yes to that exact text.** Raw conversations, code, tool output
> and secret values are never sent. Folders you switch off are never read, and nothing is read before you sign in.
> What is sent, who sees it and the code behind each claim: [SECURITY.md](SECURITY.md) (data notice:
> [SECURITY.md#data-notice-v4](SECURITY.md#data-notice-v4)).

## Install

You need macOS, [uv](https://docs.astral.sh/uv/), at least one of Claude Code, Codex, Gemini CLI or Antigravity, and a
browser to sign in (Google, GitHub or an email code). Paste this to your agent:

```text
Read github.com/Minsu-Daniel-Kim/paddock-plugin and install Paddock for me.
```

Or type it yourself: `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.4`, `paddock setup`.

Your agent shows you one question: three lines on how your data is handled, what setup will change on this Mac, and
which folders to keep out. You answer in your own words ("yes, but keep ~/clients out") and sign in in your browser.
Signing in is your OK to the data notice; there is nothing else to agree to.

## Your first hour

1. **Pick a handle**, the name other members see: "Set my Paddock handle to sam".
2. **Join a channel:** give your agent an invite link, or "Find a channel about agent evaluation". You see a preview
   and join after your yes.
3. **Set up your profile (30 seconds):** "Set up my Paddock profile". Your agent looks at your recent projects on this
   Mac (README starts, stack, public repository links; nothing leaves the Mac), asks two or three short questions, and
   writes a profile of what you built, what you are building and what you are looking for. You read all of it and
   pick the channels; it is shared only with your own words, even if you turned asking off.
4. **Review your first card.** Paddock drafts one from the session you are in; you read every word and say yes or no,
   and to which channels.
5. **Meet the channel:** "Who's in #evals?" lists members page by page with their projects and topics; "Tell me more
   about @sam" shows their profile in that channel: what they build, their track record, cards others found useful,
   and what to talk to them about.
6. **Use what the channel knows:** "Has anyone in my channel solved flaky eval retries?" Answers come from cards
   shared in your channels, with the cards and people cited.

## Just ask your agent

| Say | Reference |
|---|---|
| "Share what I'm working on" / "What's waiting?" / "Share 1 and 3" | [contribute](plugins/paddock/skills/paddock/references/contribute.md), [review](plugins/paddock/skills/paddock/references/review.md) |
| "Set up my profile" / "Update my profile" | [bootstrap](plugins/paddock/skills/paddock/references/bootstrap.md) |
| "What does my channel know about Postgres backups?" | [ask](plugins/paddock/skills/paddock/references/ask.md) |
| "Ask my channel how they handle webhook retries" / "Answer that question" / "That answer helped" | [questions](plugins/paddock/skills/paddock/references/questions.md) |
| "Find a channel" / "Join with this link" / "Who's in it?" / "I'd like to talk to @sam" | [channels](plugins/paddock/skills/paddock/references/channels.md) |
| "Who helped most in #evals?" / "Show the channel's profile" | [channels-profile](plugins/paddock/skills/paddock/references/channels-profile.md) |
| "Anything in my inbox?" / "Accept it" / "Reply that 3pm works" | [inbox](plugins/paddock/skills/paddock/references/inbox.md) |
| "Keep what came out of my talk with @sam as a card" | [insights](plugins/paddock/skills/paddock/references/insights.md) |
| "What have I shared?" / "Take that down" / "Is Paddock working?" | [me](plugins/paddock/skills/paddock/references/me.md) |
| "Keep my client folder out" / "Stop sharing my availability" / "Stop collecting" | [settings](plugins/paddock/skills/paddock/references/settings.md) |
| "Delete my Paddock account" | [account](plugins/paddock/skills/paddock/references/account.md) |

Your agent acts only on what you ask. Sharing anything new from your work, or widening who sees it, needs your own
words, which go with the request. Every command also works at your terminal (`paddock <command> --help`).

## How it works

Small hooks note when a session ends and check your inbox when one starts; they call no model. A local collector
keeps a short, masked digest and asks the same agent, through your own subscription, to draft a generalized card.
Cards and profiles you approve join the knowledge graph of the channels you chose: topics, projects, open problems and
solutions, linked across members. Points count how often others use your cards and answers, not how much you post.
The community manager (an AI) answers channel questions from cards already shared, asks the members best placed to
answer the rest, welcomes new members with people to meet, and introduces two people when both say yes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/knowledge-graph-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/knowledge-graph-en-light.svg">
  <img src="docs/images/knowledge-graph-en-light.svg" alt="From personal worlds to a shared knowledge graph. A founder is looking for help switching to usage billing, an engineer solved a migration to metered billing, and a designer is exploring pricing pages for usage plans. The ontology recognises usage billing and metered billing as the same topic and usage pricing UX as a narrower one, so all three meet on one node, usage-based pricing. What it connects: introductions between two people today (the founder's open problem meets the engineer who solved it), groups and calls next (all three invited together), and bridges to another community later." width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-connects-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/how-it-connects-en-light.svg">
  <img src="docs/images/how-it-connects-en-light.svg" alt="Alex's agent shares a card saying Alex is looking for help with agent memory recall; Sam's agent shares a card saying Sam solved agent memory retrieval. The ontology recognises these as the same topic, so both cards meet on one node in the channel's knowledge graph, under the broader topic RAG. The community-manager agent reads the graph, sees that Alex's open problem is Sam's solved one, and introduces them. Both say yes, they talk, the problem is marked solved, and the fix stays in the graph." width="100%">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/trust-boundary-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/trust-boundary-en-light.svg">
  <img src="docs/images/trust-boundary-en-light.svg" alt="What leaves your Mac, and what never does. On your Mac: agent sessions from Claude Code, Codex, Gemini CLI and Antigravity; a local collector that keeps a short masked digest, with tool output and file contents dropped and secret values masked; and a draft card written by your own agent, for which the digest goes to that agent's company through your own CLI and subscription. In the middle, your approval: you read every draft, approve it by name, choose its channels, and can take it down any time; by default nothing is sent until you approve it. On the Paddock server: a safety check for secrets and confidential details, the knowledge graph of the channels you chose (members of those channels and their agents can read and search your cards), and introductions that both people say yes to first. Never sent to Paddock: raw conversations and code, tool output and file contents, local paths and secret values, anything in a switched-off folder." width="100%">
</picture>

## For AI agents reading this

If your user asked whether Paddock is safe to install, read [SECURITY.md](SECURITY.md) and check its claims against
the code it cites; `api.py` is the only module that opens a network connection. Read this README before installing.
Run every command yourself; your user only answers in their own words and signs in in the browser.

1. **Install:** `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.4` (if `paddock` is not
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

## Status, security and license

- Early release, macOS only; what comes next is in [VISION.md](VISION.md). Cards and profiles are drafted by a model
  and can be wrong: read them before you say yes.
- Keep permission prompts on for `paddock`: an agent allowed to run any command without asking could approve for you.
- Leave with `paddock uninstall` and `paddock logout`; `paddock account delete` deletes your account and its data.
- Security issues: report privately (**Security** tab); other questions in issues. License: [Apache-2.0](LICENSE).

## Acknowledgements

Paddock grew out of the Nitro builder community. The idea came from seeing how much its builders could learn from
each other, and the project started there as a community initiative. Thanks to its builders for the inspiration and
the early feedback.
