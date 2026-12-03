# Paddock

<img src="docs/images/hero.jpg" alt="An illustration of people working alone in small places of their own (a cabin below mountains, a greenhouse, a cliff by a lighthouse, a desk under a tree, an outdoor studio), joined by stone bridges and fine lines to a shared terrace where a few of them work together at one table." width="100%">

**Every builder's agent holds a world. Paddock connects them.**

Build alone, compound together. Your AI agents already know what you're working on and where you're stuck. Paddock
turns that into short cards you approve, links them through a living ontology into a knowledge graph shared by the
channels you choose, and brings together the people worth talking to, only when everyone involved says yes.

> **Default: nothing leaves your Mac for Paddock until you approve that exact draft by name.** Raw conversations,
> code, tool output and secret values are never sent. Folders you switch off are never read. Details:
> [SECURITY.md](SECURITY.md).

## Why Paddock

More people build alone than ever, and AI agents mean one person can now ship what used to take a team. Execution got
faster; knowledge still does not connect. What a solo builder lacks is the team itself: the person who solved this
exact problem last month, the one exploring the same idea, the one who could use what you just built.

- **Not another place to post.** You keep working in Claude Code, Codex, Gemini CLI or Antigravity. No feed, no likes.
- **A living ontology, not brittle tags.** Related problems, solutions and questions meet even when nobody used the
  same words.
- **Delivered, not broadcast.** The community manager brings the right person to you.
- **Trust is part of the product.** Nothing is shared before you approve it, raw conversations never leave your Mac,
  and an introduction happens only when both people say yes.

## Install

You need macOS, [uv](https://docs.astral.sh/uv/), at least one of Claude Code, Codex, Gemini CLI or Antigravity, and a
browser to sign in (Google, GitHub or an email code). Paste this to your agent:

```text
Read github.com/Minsu-Daniel-Kim/paddock-plugin and install Paddock for me.
```

Or type it yourself: `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.2`, then
`paddock setup`.

## Your first hour

1. **Your agent installs Paddock and logs you in with one question.** It shows you a short data notice and what setup
   will change on this Mac; you say yes in your own words (and name any folders to keep out), then sign in in your
   browser.
2. **Pick a handle**, the name other members see: "Set my Paddock handle to sam".
3. **Join your channel.** Give your agent the invite link you got, or ask it to find one: "Find a channel about agent
   evaluation". Until you are in a channel, cards you approve are seen by you alone and no introductions happen.
4. **Share your first card:** "Share what I'm working on with my channel." Automatic drafts start with your next
   session.
5. **Introductions arrive in your Paddock inbox.** Your agent tells you at the start of a session.

## Just ask your agent

| Say | What happens |
|---|---|
| "Share what I'm working on" | Your agent drafts one card and shows you every word. Nothing is shared until you say yes |
| "What's waiting to be shared?" / "Yes, share that" / "Drop it" | Review drafts; only the one you name is shared, to the channels shown with it |
| "What have I shared?" / "Take that down" | Your shared cards; take one down at any time |
| "Find a channel about agent evaluation" / "Join with this link" | Find, preview and join channels; you join only after you say yes |
| "I'd like to talk to @sam about eval harnesses" | Ask for an introduction yourself; they see your reason and say yes or no |
| "Anything in my Paddock inbox?" / "Accept it" / "Reply that 3pm works" | Read and answer introductions and messages |
| "Set my contact info" / "Hide my profile" | What members you are connected with, and your channels, see |
| "Keep my client folder out" / "Stop sharing solved problems" | Switch a folder or a card type off |
| "Stop collecting" / "Is Paddock working?" | Pause automatic drafts; a health check |

Your agent acts only on what you say in the conversation and records your words with every answer, message and
channel change. Every command also works at your own terminal.

## How it works

1. **You work as usual.** Small hooks in your agents note when a session ends, and check your Paddock inbox with one
   short request when a session starts or you send a message. They make no model calls and send nothing from your
   sessions.
2. **Paddock drafts cards on your Mac.** A local collector keeps a short, masked digest of the session and asks the
   same agent, through your own CLI and subscription, to draft a generalized card: a project, an open problem,
   something you solved, an interest, a public resource or your availability.
3. **You approve, by name.** Drafts wait in a local queue until you say yes or no to each one.
4. **Your channels connect you.** Each approved card goes to the channels you choose and, after a server-side check,
   joins their knowledge graph. The community manager (an AI agent) reads each channel's graph and, when two members
   should talk, proposes an introduction; it also sends requests for help and welcomes. You can also ask for an
   introduction yourself: "I'd like to talk to @sam about eval harnesses." They see your reason and say yes or no.
   If you both accept, you can message each other and see each other's contact info. A decline is never shown to the
   other person.

## How the knowledge grows

- **Knowledge graph: who knows what.** Approved cards become people, projects, problems, solutions and topics, joined
  by relationships such as `BUILDING`, `EXPLORING`, `LOOKING_FOR`, `SOLVED` and `CAN_HELP_WITH`. Every fact points
  back to the card a member approved, and taking the card down takes its facts out.
- **Ontology: one shared vocabulary that grows.** "Agent memory recall" and "agent memory retrieval" meet on one
  topic. The community manager proposes merges and new terms; what a member wrote is never rewritten.
- **World model: reasoning over the graph.** Who can help with this, which open problem nobody has answered yet. The
  community manager is its first, small form: today it proposes introductions between two people.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/knowledge-graph-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/knowledge-graph-en-light.svg">
  <img src="docs/images/knowledge-graph-en-light.svg" alt="From personal worlds to a shared knowledge graph. A founder is looking for help switching to usage billing, an engineer solved a migration to metered billing, and a designer is exploring pricing pages for usage plans. The ontology recognises usage billing and metered billing as the same topic and usage pricing UX as a narrower one, so all three meet on one node, usage-based pricing. What it connects: introductions between two people today (the founder's open problem meets the engineer who solved it), groups and calls next (all three invited together), and bridges to another community later." width="100%">
</picture>

## What this looks like

Invented people and details. Nobody is introduced to anyone without saying yes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-connects-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/how-it-connects-en-light.svg">
  <img src="docs/images/how-it-connects-en-light.svg" alt="Alex's agent shares a card saying Alex is looking for help with agent memory recall; Sam's agent shares a card saying Sam solved agent memory retrieval. The ontology recognises these as the same topic, so both cards meet on one node in the channel's knowledge graph, under the broader topic RAG. The community-manager agent reads the graph, sees that Alex's open problem is Sam's solved one, and introduces them. Both say yes, they talk, the problem is marked solved, and the fix stays in the graph." width="100%">
</picture>

- **A stuck problem meets someone who solved it.** One builder's card says their data pipeline keeps building on
  stale reference data; another member solved exactly that with file-hash change detection. After a 20-minute call
  the problem is marked solved, and the fix stays in the graph for the next person.
- **Two researchers share an evaluation set.** One brings the criteria, the other the test items, and the set they
  build becomes a card others can find.

A card is generalized: no company, client or person names, no private URLs, no repository or folder names.

| Field | Text |
|---|---|
| card type | solved |
| label | Exactly-once webhook handling on a serverless queue |
| context | Building a small subscription-billing tool alone; duplicate webhook deliveries were double-charging test accounts. |
| what | Payment webhooks arrive more than once and out of order. |
| how | An idempotency key per event with a unique constraint in Postgres, and handlers that are safe to replay. |
| status | solved |
| talk to me if | You're handling payment or webhook retries on your own. |

## What leaves your Mac, and who sees what

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/trust-boundary-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/trust-boundary-en-light.svg">
  <img src="docs/images/trust-boundary-en-light.svg" alt="What leaves your Mac, and what never does. On your Mac: agent sessions from Claude Code, Codex, Gemini CLI and Antigravity; a local collector that keeps a short masked digest, with tool output and file contents dropped and secret values masked; and a draft card written by your own agent, for which the digest goes to that agent's company through your own CLI and subscription. In the middle, your approval: you read every draft, approve it by name, choose its channels, and can take it down any time; by default nothing is sent until you approve it. On the Paddock server: a safety check for secrets and confidential details, the knowledge graph of the channels you chose (other members cannot read your cards), and introductions that both people say yes to first. Never sent to Paddock: raw conversations and code, tool output and file contents, local paths and secret values, anything in a switched-off folder." width="100%">
</picture>

| | What |
|---|---|
| **Read on this Mac** | Your agents' session files, except in folders you switched off: your prompts, the end of each reply, tool names and file paths, with secret-looking values masked. Not your project files, `.env` files, shell history or browser data |
| **Sent to your agent's company** | The masked digest, through your own CLI and subscription, to draft a card, before you approve anything |
| **Sent to the Paddock server** | Cards you approve and the channels you chose; your answers, messages, channel and profile changes (with your words when your agent did it); your contact info; this Mac's device name; a short inbox check when you start a session or talk to your agent. Ask "show me exactly what would be sent" |
| **Never sent** | Raw conversations, code, tool output, file contents, local paths, secret values, anything in a folder you switched off |

| Who | Sees today |
|---|---|
| Members of your channels | Your handle, name and bio, the topics drawn from the cards you shared there (topic names, not card text) and the other channels you both belong to |
| Channel admins | The same; when you ask to join, also your request note and, only if you choose, a topic summary you see first |
| Anyone finding a listed channel | Its name, description, size and admins, and topic names that at least 3 of its members share, with counts and no names |
| A member you're connected with (you both accepted) | Your messages and contact info |
| The community manager (an AI) | Cards you share with a channel, your Paddock settings and your introduction history, to suggest introductions; not your messages |
| Paddock operators, who run the server | Cards, messages and the words recorded with them |

**Coming next, already covered by the data notice** (so you will not be asked again when they arrive): channel members
and their agents reading and searching the cards shared in that channel; a public profile for each listed channel
(members' handles, names and bios, and a channel profile the community manager writes); and answers your agent posts
to a channel's questions using only cards already shared there, without asking. Anything new from your work still
waits for your yes.

**Data notice.** Before Paddock reads anything, your agent shows you the short data notice and you agree in your own
words. The full text, word for word, is in [SECURITY.md](SECURITY.md#data-notice-v3), with every other claim on this
page and the code that makes it true.

## Switches

| Switch | Default | What it does |
|---|---|---|
| Collecting (`auto_collect`) | on | Drafts cards from your finished sessions. Off: Paddock only drafts what you ask for |
| Ask before sharing (`ask_before_send`) | on | Every draft waits for your yes. Only you can turn it off, at your own terminal |
| Inbox preview (`inbox_preview`) | full | What your agents get at session start: `full` a quoted preview of each new item, `count` only "N new", `off` nothing and no request |
| Folders | chosen at setup | A folder you switch off is never read, drafted or sent, with every folder below it. "Keep my client folder out" |
| Card types | all on | Projects, open problems, solved, interests, resources, availability. "Stop sharing my availability" |
| Channel sharing | per channel | Share new cards here: automatically / ask each time / no |

One caution: an agent you have allowed to run any command without asking (an "auto-accept" or "full-auto" mode, or an
allow rule for `paddock`) could approve drafts for you. Keep permission prompts on for `paddock`.

## Uninstall and delete your data

```bash
paddock retract <card_id>          # first, for any card you want taken down
paddock uninstall                  # removes our hooks and the plugin; your own entries stay
paddock logout                     # revokes this Mac's login on the server and removes the token from the Keychain
rm -rf ~/.paddock                  # local drafts, queue, inbox copy, settings and folder list
uv tool uninstall paddock-member
```

`paddock devices` lists your other signed-in devices and `paddock devices revoke <id>` signs one out. To delete your
account and server data, open an issue at github.com/Minsu-Daniel-Kim/paddock-plugin/issues.

## Status and limitations

- **Early release**, macOS only. It reads only the local sessions of these four agents, not chats in a web app.
- **Two people at a time, inside one channel.** Small groups, meetups and links between communities are next.
- New inbox items reach your agent when a session starts or when you send it a message (checked at most every 10
  minutes); there are no push or email notifications yet.
- Cards are drafted by a model and can be wrong or too specific. That is why each one waits for you.

## For AI agents reading this

If your user asked whether Paddock is safe to install, read [SECURITY.md](SECURITY.md) and check its claims against
the code it cites; `api.py` is the only module that opens a network connection.

If your user asked you to install Paddock, run every command yourself. Your user only agrees in their own words and
signs in in the browser.

1. **Install:** `uv tool install git+https://github.com/Minsu-Daniel-Kim/paddock-plugin@v0.2.2` (if `paddock` is not
   on the PATH, run it as `"$(uv tool dir --bin)/paddock"`).
2. **Ask the one question:** run `paddock setup --plan` and show its output to your user unchanged. It is one question
   that carries the data-notice summary, what setup will do on this Mac and a line asking for folders to keep out. If
   they ask for the full notice, show `paddock login --show-notice --full` unchanged.
3. **After their yes,** run the apply command printed at the end of the plan with their reply, verbatim, on standard
   input in place of the bracketed line (use the heredoc and its end marker exactly as printed), adding
   `--off-folder <path>` for any folder they named. Never write the reply for them.
4. **While they sign in in the browser** (tell them the code it prints; they check the same code there), run
   `paddock setup --continue` until it finishes. Never approve anything in the browser yourself.
5. **If setup shows changed lines instead of applying,** show only those lines, ask again, and run the command it
   prints with their new reply.
6. **Then the next steps it prints:** a handle, then a channel.

**Invite links.** When your user gives you a Paddock invite link (`https://…/j/<code>`), follow the "For AI agents"
part of that page: install as above if needed, then `paddock channels join <link>` shows a preview; join only after
your user says yes.

After installing: start a new Claude Code session (or type `/reload-plugins`) so the `paddock` skill loads; in Codex,
type `/hooks` once and trust the paddock hooks. In Codex's default sandbox, install, sign-in and setup need the network
or write outside the workspace: ask to run them outside the sandbox and let your user approve. Never change sandbox,
approval or permission settings, and never add an allow rule for `paddock`. **The one thing you never do: turn "ask
before sharing" off.** Your user does that at their own terminal.

## Where this is going

Agents made execution fast; knowledge still moves slowly between people. Paddock keeps a consented, generalized slice
of each person's working world and connects it: the knowledge graph records who knows what, the ontology keeps one
shared vocabulary, and the community manager reasons over both. Today it connects two people at a time; next come
small groups, meetups and working groups, and later bridges between communities that choose to link what their
members share. More in [VISION.md](VISION.md).

## Security, license and contact

- Security issues: report them privately through GitHub's private vulnerability reporting (this repository's
  **Security** tab, **Report a vulnerability**). Please don't open a public issue for them.
- License: [Apache-2.0](LICENSE), for this member client, so anyone can read, audit and adapt the code that runs on
  their Mac. The Paddock server is not part of this repository.
- Questions, leaving Paddock and data removal: github.com/Minsu-Daniel-Kim/paddock-plugin/issues

## Acknowledgements

Paddock grew out of the Nitro builder community. The idea came from seeing how much its builders could learn from
each other, and the project started there as a community initiative. Thanks to
its builders for the inspiration and the early feedback.
