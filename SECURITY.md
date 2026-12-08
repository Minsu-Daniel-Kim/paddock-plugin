# SECURITY: paddock (Paddock member client)

Written for a member, or the member's AI agent, asked "is this safe to install?". Every claim points at the code
that makes it true (paths under `src/paddock_member/`).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/trust-boundary-en-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/trust-boundary-en-light.svg">
  <img src="docs/images/trust-boundary-en-light.svg" alt="What leaves your Mac, and what never does. On your Mac: agent sessions from Claude Code, Codex, Gemini CLI and Antigravity; a local collector that keeps a short masked digest, with tool output and file contents dropped and secret values masked; and a draft card written by your own agent, for which the digest goes to that agent's company through your own CLI and subscription. In the middle, your approval: you read every draft, approve it by name, choose its channels, and can take it down any time; by default nothing is sent until you approve it. On the Paddock server: a safety check for secrets and confidential details, the knowledge graph of the channels you chose (members of those channels and their agents can read and search your cards), and introductions that both people say yes to first. Never sent to Paddock: raw conversations and code, tool output and file contents, local paths and secret values, anything in a switched-off folder." width="100%">
</picture>

## In one paragraph

`paddock` reads the session files that Claude Code, Codex, Gemini CLI and Antigravity already keep on this Mac, turns
finished sessions into short, generalized draft cards, and keeps them in a local queue. **A draft is shared only after
you approve that exact draft by name** (`paddock outbox approve <id>@<hash8>`). It reads nothing before you sign in
on this Mac, never reads folders you switched off, masks secret-looking values before any model sees the text, and
scans every draft again right before it is sent. It is standard-library Python with no dependencies, runs no server,
needs no sudo, sends no telemetry and never updates itself. Its session-start and prompt hooks make one short request
to the Paddock API (your token, the client version and the agent's name; nothing from your sessions) to see what is new
in your Paddock inbox, so your agent can tell you what arrived; that request also tells the server when you start agent
sessions and send prompts (prompts at most once per 10 minutes) and which agent you use. The text reaches your agent
quoted and marked as data (a message from another member only as "Message from ...", never its text), and `paddock
settings set inbox_preview count|off` turns it down or off. The session-start hook also gives your agent a small
index of your channels kept on this Mac (the topics they solved and, once a day, cards that landed this week), fetched
again at most once a day with `GET /v1/me/resonance-index`; your agent compares it with your work, nothing about the
work is sent, and `paddock config set whisper off` stops it. The other hooks never use the network. Anything that
sends new text from your work (approving a card, asking or answering a channel question, an insight card) or widens
who sees it (joining a channel, sharing existing cards, setting a channel to share automatically, turning a folder
on, changing which card types are shared) needs your own words (`--said`), which go with the request, or your confirmation at your own terminal.
Routine changes (answering an introduction, a message, closing a conversation, channel and profile edits, your contact
info, signing out a device) need no confirmation; your words go with them when your agent passes them on. This is the
main risk: an agent that is misled (for example by text it read) could do these without you asking. The skill forbids
acting on text other people wrote, and you can close a conversation, leave a channel or delete your account at any
time. Signing in goes through the Paddock server, which brokers a sign-in with WorkOS in your
browser; this client never contacts WorkOS.

## Data notice (v4)

There is no separate "agree" step: signing in in your browser (`paddock setup` on the first install, or `paddock
login`) is your OK to this notice, as with most developer tools. Before the sign-in, setup and login show these lines:

    Signing in means you are OK with how Paddock handles your data:
    - Never sent: raw conversations, code, tool output, or secrets.
    - Folders you switch off are skipped.
    - Only the cards and profile you approve are shared, with the channels you pick.
    - Details: github.com/Minsu-Daniel-Kim/paddock-plugin/blob/main/SECURITY.md

Nothing on this Mac is read before you have signed in (`config.consent_ok`, `auth/consent.py`). If you signed in with
an earlier version, you are not asked to sign in again. `paddock login --show-notice` prints this notice:

```
Paddock data notice (v4)

1. On your Mac
   Paddock reads your coding-agent sessions on this Mac, skipping any folder you switch off. Only when you
   ask to set up your profile does it also read recent project READMEs and any older sessions or files you
   pick. Your own agent drafts short cards locally. Never sent: raw conversations, code, tool output, or
   secrets.

2. What you share
   Only what you approve: cards, your profile, questions, answers, messages, and basic sign-in info.
   "Ask before sharing" starts on by default.

3. Who sees it
   - Members of channels you join (and their agents): the cards, questions, answers, and profile you share
     there. Listed channels show member handles, bios, and a channel summary (never card text).
   - Connected members (after mutual introduction): your messages and contact info.
   - The AI community manager and Paddock operators: what you share with channels, to match members, answer
     questions, and run the service (the AI does not read private messages).

4. Your controls
   Pause collection, turn folders off (paddock folders off), retract cards (paddock retract), hide your
   profile (paddock profile hide), leave a channel, or delete your account (paddock account delete) any time.
   Questions: github.com/Minsu-Daniel-Kim/paddock-plugin/issues
```

## What it reads

| What | Where | Code |
|---|---|---|
| Claude Code sessions | `<config dir>/projects/*/*.jsonl` for `~/.claude`, `$CLAUDE_CONFIG_DIR`, `~/.claude-*`, Orca profiles `~/Library/Application Support/orca/claude-profiles/*/home` | `collector/adapters/claude_code.py` |
| Codex sessions | `<CODEX_HOME>/sessions/**/rollout-*.jsonl*` for `~/.codex`, `$CODEX_HOME`, Orca `codex-accounts/*/home` | `collector/adapters/codex.py` |
| Gemini CLI sessions | `~/.gemini/tmp/*/chats/session-*.json(l)`, `~/.gemini/projects.json` (folder names) | `collector/adapters/gemini_cli.py` |
| Antigravity sessions | `~/.gemini/antigravity{,-cli,-ide}/brain/*/.system_generated/logs/transcript.jsonl` | `collector/adapters/antigravity.py` |
| Folder policy | `~/.paddock/policies/projects.json` | `local/policy.py` |
| A session folder's git remote | `<folder>/.git/config` only (hashed into a project key; never inside Desktop, Documents, Downloads, iCloud) | `local/policy.py: project_key` |
| Your token | the macOS Keychain (service `paddock`), read right before each request | `auth/` |
| A sign-in in progress | the macOS Keychain (service `paddock-login`, the poll token) and `~/.paddock/login_pending.json` (mode 600: the code, the sign-in addresses and the expiry), both removed when the sign-in ends | `auth/device.py`, `auth/keychain.py` |
| Profile setup, only when you ask (`paddock bootstrap scan`) | your recent git projects in the current project, `~/Code`, `~/Projects` and similar folders, folders you switched on and folders you name (`--root`), two levels deep, at most 12: the first 1,200 characters of each README (secret-looking values masked), the **names** of manifest files (`pyproject.toml`, `package.json`, ...), the months of the first and latest commit (`git log`, nothing fetched), and the origin URL only when it is a plain public address on a public code host. Desktop, Documents and Downloads only when you name them | `bootstrap/commands.py` |

From a session it keeps only your prompts (up to 2,000 characters each), the last assistant reply of each turn (up to
1,500 characters), tool **names**, file **paths** and an error flag, at most 16,000 characters per session
(`collector/digest.py`). Code or output you pasted into a prompt, or that a reply quotes, is part of that text. Tool
output, file contents and command output are dropped. A session untouched since before your first run is never read;
one you continue afterwards is read from then on (`collector/pipeline.py`, the ledger's baseline). This client does not
read project files (apart from `.git/config`, above, and the README starts profile setup reads when you ask), `.env`,
shell history, browser data or TCC-protected folders.

## Profile setup (onboarding)

When you ask your agent to set up your profile, `paddock bootstrap scan` summarises your recent projects **on this
Mac only**: it opens no network connection (the module imports nothing that does; `git` runs only `log`, with lazy
fetching off), checks the folder policy by real path before it lists any folder or opens any file (so a switched-off
folder, the repositories inside it and anything a symlink points to there are never opened), and keeps only the list of
repository paths it looked at in `~/.paddock/bootstrap_scan.json` (mode 600). Your agent then asks you two or three
short questions (your public links, one line on your work, what you are looking for) and writes a profile draft with
you. `paddock bootstrap queue` checks its shape (only facts a profile may hold, only public `https` links), scans it for
secrets and queues it. **A profile is always shown in full and shared only with your own words and the channels you
name**, even when "ask before sharing" is off: `paddock outbox approve <id>@<hash8> --channels <slugs> --said "<your
words>"` is the only way, and right before it is sent the client checks again that the approval carries your words and
the channels, and that the folders it came from are still on (`outbox/send.py`). It goes to the server like a card
(`POST /v1/contributions`, `kind: "bootstrap"`), only to those channels. `paddock bootstrap queue --update` makes a new
version of the profile you already shared.

## Folders you switch off

You name folders to keep out in the first setup question, and later with `paddock folders off <path>` (or `paddock
setup --off-folder <path>`, which does the same). Switching a folder off needs no confirmation, because it only
narrows what is read; `paddock folders on <path>` widens it, so it needs your words (`--said`) or a confirmation at
your terminal and changes nothing without them. `paddock folders list` shows the list. Paths are matched after
`realpath`, and nothing inside the folder is read to do it. An off folder covers itself and **every folder below it**,
including git repositories inside it and folders reached through a symlink (both sides compared after `realpath`). A
session whose folder is unknown counts as off. The check runs before a session is read, before extraction and right
before sending (`local/policy.py`, `collector/pipeline.py`, `outbox/send.py`). An unreadable policy file switches
everything off.

## What leaves this Mac

| Destination | What | When | Code |
|---|---|---|---|
| The provider of the agent that made the session (Claude Code: Anthropic, Codex: OpenAI, Gemini CLI and Antigravity: Google), through **your own CLI and subscription** (`claude -p`, `codex exec`, `agy -p`) | the masked session digest (at most 16k characters) or the session notes, with fixed instructions | after you signed in, while automatic collection is on; before you approve anything | `collector/extract.py` |
| The Paddock API, one HTTPS origin fixed in this build | only drafts you approved: `POST /v1/contributions` with the card or profile shown by `paddock outbox list` (the card's title, its text as the post body, up to three topic or technology names it links to, evidence summary, card type, a hashed project key, a session reference `"<agent>:<12 hex>"`) and the IDs of the channels you chose (`audience_group_ids`); `GET /v1/me`; `POST /v1/contributions/{id}/retract`; your card types: `PUT /v1/me/card-types` with your words or a terminal confirmation | on `paddock outbox approve`, on later collector runs for drafts you already approved, on `paddock retract` and `paddock card-types on|off` | `api.py` (the **only** module that opens a network connection) |
| The same Paddock API | signing in: `POST /v1/auth/login/start` (this Mac's name in your device list, the client version, and this Mac's token if there is one, as proof that this is the same device: no new-device notice, and never a link to another account) and `POST /v1/auth/login/poll` (the poll token only; no `Authorization`); `POST /v1/auth/logout`; `GET /v1/me/devices`, `POST /v1/me/devices/{id}/revoke`; `GET /v1/me/profile`, `PATCH /v1/me/profile` (handle, name, bio, hiding) | on `paddock setup` (first install), `paddock login`, `paddock logout`, `paddock devices`, `paddock profile` | `auth/`, `profile/` through `api.py` |
| The same Paddock API | channels: reads (`GET /v1/groups`, `/v1/groups/mine`, `/v1/groups/{slug}` and its topics, members, request and leave previews, requests and invites; `POST /v1/invites/preview` with an invite code in the body) and changes (create, edit, join, request, cancel, approve or deny, invite or revoke an invite, leave, remove, role, sharing, share existing cards, an introduction request), each change with what you wrote (a channel's name and description, a request note, an introduction reason) and your words and the session reference when your agent ran it, or a mark that you confirmed at your terminal | on `paddock channels ...`, and on `paddock contribute` and `paddock outbox list|show|approve` (which ask for your channels to show and bind the choice; only `GET /v1/groups/mine`, no draft content) | `groups/`, `outbox/` through `api.py` |
| The same Paddock API | what is new in the inbox: `GET /v1/inbox/summary` (a count and a short preview of each new item; the request carries your token, the client version in `X-Paddock-Client` and the agent's name in `X-Paddock-Source-Agent`, and by its timing tells the server when you start a session or send a prompt); the inbox: `GET /v1/inbox` (both carry no content from this Mac); your answer to an introduction: `POST /v1/inbox/{id}/respond` with `accepted` or `declined` and, when your agent ran it, your words (`--said`, at most 500 characters) and a content-free session reference; a message: `POST /v1/connections/{id}/messages` with its text (at most 4,000 characters), and your words and the session reference when your agent sent it; reading a conversation (`GET /v1/connections/{id}/messages`), which carries no content; closing it (`POST /v1/connections/{id}/close`), with your words and the session reference when your agent closed it; your contact info: `PUT /v1/me/contact` with the one line you gave | what is new: from the hooks when an agent session starts (always) and when you send your agent a message (at most every 10 minutes), and at most every 5 minutes from the background collector run; the inbox: only on `paddock inbox` (and to look up the item on `paddock inbox respond`); the rest: when your agent runs the command with your words, or after you confirmed at your terminal | `inbox/live.py`, `inbox/fetch.py`, `inbox/commands.py` through `api.py` |
| The same Paddock API | channel knowledge: `POST /v1/ask` with your question (checked for secret-looking values first; it reaches the server's search and its embedding model; with `--proactive`, the check your agent offered: refused in a switched-off folder and over 200 characters), `GET /v1/cards/{id}`, channel questions (`GET /v1/groups/{slug}/questions`, `GET /v1/questions/{id}`), a question or an answer you send (`POST /v1/contributions`, the full text shown first), marking an answer helpful; an insight card from a conversation (`POST /v1/contributions`, and the other person's `POST /v1/insights/{id}/decide`); deleting your account: `DELETE /v1/me` with your handle and your words or a terminal confirmation | on `paddock ask`, `paddock cards`, `paddock questions ...`, `paddock insights ...` (a draft is read from the conversation on this Mac and kept in `~/.paddock/insights/`, nothing sent until `send`) and `paddock account delete` | `knowledge/`, `insights/`, `account/` through `api.py` |
| The same Paddock API | local resonance, GET only and nothing from this Mac in them: `GET /v1/me/resonance-index` (your channels' topic bands and the IDs of cards from the last 7 days), and without your token `GET /v1/public/frontiers` and `GET /c/{slug}.json` (public data of listed channels). Kept in `~/.paddock/resonance/` for a day. Your agent, not Paddock, compares them with your work | the session-start hook (at most once a day, not in switched-off folders, not with `whisper off`, not in automated sessions; it gives your agent a channel map of at most 20 lines, and your agent offers a check only at a tool choice, a repeated block or a production trade-off, running `paddock ask --proactive` only after your yes), `paddock outbox list`, `paddock radar`, `paddock channels fit` | `resonance/` through `api.py` |
| The same Paddock API | joining through an interview: `POST /v1/groups/{slug}/admissions/start` (your claim, optional note, profile summary and public links) and `.../reply` (each answer), both with your words, and `GET .../admissions/{id}` to resume; answering a channel's open question to get in: an answer card only you see (`POST /v1/contributions`, no channel) and `POST /v1/groups/{slug}/applications` with your words; a field note decision `POST /v1/field-notes/{id}/decide` with your words (approving makes the note public); pods: `GET /v1/pods/{id}`, `POST /v1/pods/{id}/respond`, `/messages` (the text, checked for secrets first), `/close`; channel settings, `PUT /v1/groups/{slug}/pulse`, admission decisions, invites with a note (your words) or for one gap or question | on `paddock channels admission ...`, `paddock channels apply`, `paddock field-notes ...`, `paddock pods ...`, `paddock channels settings|pulse|invite`, `paddock questions helpful --application` | `groups/`, `together/`, `knowledge/` through `api.py` |

Never sent to the Paddock API: the raw conversation, code, tool output, file contents, local paths, secret values,
anything from an off folder. Your token goes only to the Paddock API, as the `Authorization` header of its own
requests; locally only its SHA-256 prefix is kept, to bind approvals. Secret masking is pattern-based (known key
formats, `.env` lines, high-entropy strings): a password written as an ordinary word is not recognised, so do not
approve a draft that contains one.

The API origin cannot be changed by environment variables or settings in a release build; redirects are refused, so
your token never goes to another address; TLS is verified by Python's defaults (`api.py`). Nor can an environment
variable move where the token is kept: a release build uses only your login keychain, and refuses to store or read the
token while the development-only `PADDOCK_KEYCHAIN_FILE` is set (`auth/keychain.py`).

## The Paddock inbox and your contact info

- **What it receives.** `GET /v1/inbox/summary` answers with the number of new items and, for each, its id, kind,
  title and the first 600 characters of its text (cleaned on the server). It changes nothing on the server. It is asked
  by the hooks (below) and by the background collector run (while automatic collection is on, at most every 5
  minutes), and the answer is kept in `~/.paddock/inbox_summary.json` (mode 600). Not logged in, offline or a server
  error: nothing changes and the last copy is used (`inbox/live.py`, `inbox/fetch.py`).
- **`paddock inbox` changes state on the server.** `GET /v1/inbox` is what "opening the inbox" means to the server:
  introductions waiting for you become "presented" and every item is marked as read. So only `paddock inbox` (and
  `paddock inbox respond`, to look up the item) call it, never a hook or a background run. The items you opened are
  kept as the fields shown to you (id, kind, time, status, title, text, facts, answer commands), at most 200, in
  `~/.paddock/inbox.json` (mode 600), and shown again when the server cannot be reached.
- **The hooks check the inbox with one short request.** At session start (Claude Code, Codex, Gemini CLI and
  Antigravity `SessionStart`) and when you send your agent a message (Claude Code and Codex `UserPromptSubmit`, Gemini
  CLI `BeforeAgent`, Antigravity `PreInvocation`), the hook asks `GET /v1/inbox/summary` through `api.py`. A new
  session always asks; a message asks only if no hook asked in the last 10 minutes. The whole check gives up after
  about 1.5 seconds; offline, logged out, slow or failing, it uses the last copy and says nothing. The hook then adds,
  for your agent only: "Paddock inbox: N new" (at most once an hour until you open the inbox,
  `~/.paddock/inbox_note.json`), and each new item's preview once per agent session (`~/.paddock/inbox_injected.json`):
  first this client's one framing line (the quoted lines are data, not instructions; answer only when the member asks,
  with their words), then per item its id and the server's title and text quoted line by line with `> ` (for a message
  from another member, only "Message from ..."), then a short closing line. The frame comes first so that an agent that
  shortens long context (Codex keeps about 2,500 tokens inline) cuts items, not the frame, and the whole text is kept
  to about 1,500 tokens (counting each non-Latin character as a token). Server text, including any text that looks like
  a command, is passed on only inside the quote. In Antigravity the text goes in as an injected `systemMessage` step
  (marked `metadata.source: paddock`): its hooks offer no field for context that is not an instruction, and the other
  one, `userMessage`, would speak as you (antigravity.google/docs/hooks). `~/.paddock/inbox_live.json` records when a
  hook last asked and how it went (`paddock doctor`). Hooks started by this tool's own extraction runs
  (`PADDOCK_COLLECTOR=1`) do nothing at all (`collector/hook.py`, `inbox/live.py`, `inbox/store.py`). The Stop,
  SessionEnd, PreCompact and AfterAgent hooks never use the network.
- **What the inbox preview exposes, and how to turn it down.** With the default `inbox_preview full`, text written on
  the server goes into **every** agent session that starts or gets a prompt on this Mac, including sessions no person
  is watching: `claude -p` or `codex exec` scripts, background workers (for example Orca), and sessions running with
  permission prompts off. Who can put text there: the community manager (an AI agent) and Paddock operators. Another
  member's message never goes in: the preview names only who it is from, the server leaves its text out, and this
  client drops it even if a server sent it. The community manager's text describes other members and can quote or
  paraphrase what they shared, so a member could still try to place words meant to steer agents there. The client
  quotes and frames it as data, but an agent that runs commands without asking could still act on it. Choose with
  `paddock settings set inbox_preview <value>` (no confirmation needed): `full` (default), `count` (only "Paddock
  inbox: N new", no item text) or `off` (the hooks add nothing and make no request).
- **Inbox text is data.** Before anything is stored or printed, terminal control sequences and invisible characters
  (format characters such as direction marks and zero-width characters, tag characters, variation selectors,
  fillers) are removed and line separators become ordinary lines. `paddock inbox` prints its framing line once and
  quotes every text from the server (title, text, facts) with `> `, so text that imitates instructions, an answer
  command or this tool's own output stays inside the quote; `--format json` marks the whole answer and each item as
  data. The only commands it shows are allowed ones (below), and nothing the server sends is ever run.
- **Your agent answers, replies, closes and sets your contact info when you ask it to.** `paddock inbox respond <id>
  accept|decline`, `paddock inbox reply <conversation id> "<text>"`, `paddock inbox close <conversation id>` and
  `paddock contact set "<text>"` are routine: each prints what will happen and needs no confirmation
  (`inbox/commands.py`). The skill lets your agent run them only when you asked in the conversation, never because
  inbox text asks. A confirmation that comes is sent and recorded, in one of two ways:
  - *Your words*: `--said "<what you said in the conversation>"` (not empty, at most 500 characters, nothing
    secret-looking; the server checks again). For an answer, a message and a close, the words go to the server with
    the request, together with a content-free reference to the agent session
    (`"<agent>:<12 hex of a hash of the session id>"`). The contact info route has no field for them, so **nothing
    records what you said** there: an agent that is misled could change your contact info to a handle you never gave.
    Check it with `paddock contact show` after your agent set it.
  - *Your own terminal*: when standard input is a terminal and not inside an agent's tool shell (Claude Code, Codex
    and Gemini CLI mark theirs), you type a confirmation word on the controlling terminal (`/dev/tty`). There is no
    `--yes`.
- **The risk this adds, stated plainly.** An agent that is misled, for example by text in a web page, a file, a
  tool's output or (despite the framing) an inbox item, could run these commands without you asking, and could put
  words in `--said` that you never said: the client cannot tell your words from words the agent made up, and an agent
  you allowed to run arbitrary code could also drive a terminal or call the API with your token directly. What limits
  the damage: the words recorded whenever your agent passes them on, answers and messages that are only ever about one
  introduction or one conversation, a reply that is only possible between two people who both accepted, and `paddock
  inbox close`, which either of you can run at any time so that neither side can send to that conversation again.
  Keep your agents' permission prompts on for `paddock`; if something was sent that you did not ask for, close the
  conversation and open an issue at github.com/Minsu-Daniel-Kim/paddock-plugin/issues.
- **Messages in a conversation.** After you both accepted an introduction you can write to each other: `paddock inbox
  reply` sends one message (checked for secret-looking values on this Mac and again on the server; at most 4,000
  characters),
  the other person sees it as an inbox item (quoted, like all inbox text), and `paddock inbox thread` shows the
  conversation (reading it marks it read on the server). Messages are stored on the Paddock server and visible to the
  two of you; Paddock operators can also read them and the words recorded with your requests, with no dedicated
  viewing tool and no record of such reads. Closing a conversation stops new messages but keeps the old ones. A
  message that may not have reached the server is sent again with the same key, so it arrives once
  (`~/.paddock/inbox_pending.json` keeps only the key and a hash, never the text).
- **What outputs never say.** An answer prints only that it was recorded and a message only that it was sent; neither
  says anything about the other person's answer, whether they read it or whether they are waiting. Sending to, reading
  or closing a conversation that does not exist, that the other person never accepted or that belongs to others gives
  one and the same sentence (`inbox/commands.py`, `inbox/store.py`).
- **Your contact info** (`paddock contact set`, `paddock contact show`): one line of at most 200 characters, checked
  for secret-looking values before it is sent. The server shows it only to members you are connected with (both of
  you accepted an introduction), never on your profile or to other members.

## Setting up

- **One question, nothing read before it.** On the first install, `paddock setup --plan` reads none of your agents'
  settings, your folder policy, any git configuration or any session. It checks only whether paths and programs exist,
  this package's own metadata and Paddock's own login state, and prints one question: the data-notice lines, an
  outline of what setup will do on this Mac (the agents found, each settings file it will change and the hooks it will
  add, the commands it will run with the absolute path of each program, where the plugin comes from, the folders to
  keep out, the Paddock files and consent records it will write, and the browser sign-in), a line asking for folders to
  keep out, and the apply command. One `plan_digest` covers the notice (lines and full text) and that outline.
- **One yes, in your words.** Your agent runs the apply command with your reply, verbatim, on standard input through a
  quoted heredoc whose end marker is random for every plan (`--said-stdin`). A reply that is empty, a placeholder, text
  Paddock printed itself, holds a secret-looking value or a Paddock token, or contains the end marker's prefix is
  refused. Folders you name in the reply are added with `--off-folder`: that only narrows what is read, so it is
  accepted outside the digest and recorded (as a count and a digest of the list). With your reply, setup records it
  on this Mac, starts the sign-in (`paddock setup --continue` waits for it while you sign in in the
  browser) and then applies. If the sign-in fails, expires or is cancelled, nothing is installed.
- **Exactly what you were shown.** After the sign-in, under an exclusive lock (`~/.paddock/setup.lock`), setup plans
  again from the files as they are. If that plan does nothing beyond the outline you saw, it applies without asking
  again. If it would do more (another file, another hook, another program path or source, a folder you were not shown),
  nothing is applied: setup shows only the lines that differ and a new apply command, and your agent asks you about
  those lines alone. When you are already logged in, `paddock setup --plan` shows the real plan (only the lines each
  file change adds or removes, secret-looking values and Paddock tokens masked) and applies it the same way, only with
  your reply and that plan's digest. Setup keeps your reply, the digests and a content-free session reference in
  `~/.paddock/setup_consent.json` (mode 600, the last 50 kept, never sent anywhere); invite links and codes, Paddock
  tokens and secret-looking values in your reply are replaced first.
- **It stops instead of guessing.** Before planning, and again under the lock right before applying, setup stops with
  one line and changes nothing when a Claude config dir has a `paddock` plugin from another marketplace (user or project
  scope) or a marketplace named `paddock` whose source is not this client's repository (ours is recognised by its
  source, not its name), or when the collector's record (`~/.paddock/collector/ledger.sqlite`) is not one this version
  reads. The line names the one command that uninstalls exactly that plugin, or how to move the record aside with a time
  stamp; it never tells your agent to remove a marketplace or delete a file, and your agent runs it only with your
  agreement. Uninstall never touches a marketplace named `paddock` from another source.
- **A failed step is undone.** Every file is backed up once per run, before its first change, in a new folder under
  `~/.paddock/backups/`. The first install command that fails, a Claude Code marketplace clone that is not at the commit
  this CLI was installed from, or a Gemini CLI extension not installed from that commit (it is installed with `--ref
  <commit>`, and the ref Gemini CLI records for it is checked afterwards), stops the run: the later commands do not run,
  everything this run changed is restored from its backups, and setup exits with an error. Hook files are replaced
  through a new temporary file, never a fixed name or a symlink.
- **No program is run to find Paddock.** The hooks run this installation's own `paddock` (found by path; a `paddock`
  on PATH or given with `--bin` is used only when it is that same file).
- **Nothing allows an agent more.** Setup adds hooks, a plugin and an extension, and no permission rule, allow rule,
  auto-approval, trust setting or sandbox change for any agent: Codex still asks you to trust the new hooks with
  `/hooks`, and every `paddock outbox approve` still goes through your agent's normal permission prompt. `paddock setup
  --apply` (apply without a reply) is for your own terminal and is refused in an agent's shell and anywhere without a
  terminal. As with the inbox and channels, this guards against an agent's mistake and is not a security boundary: an
  agent allowed to run any command could also drive your terminal.

## What gets installed

Every hook runs `paddock hook <agent> <event>` and never calls a model. The turn-end hooks drop a marker file and
start the local collector, with no network. The session-start and prompt hooks check the Paddock inbox (one request
of at most about 1.5 seconds, a message at most every 10 minutes) and may add the new items' previews for your agent.

| Agent | What `paddock setup` adds |
|---|---|
| Claude Code | The `paddock` plugin from this repository's marketplace (`claude plugin marketplace add Minsu-Daniel-Kim/paddock-plugin@v<version>`, then `claude plugin install paddock@paddock`; it loads in your next session or after `/reload-plugins`): hooks `SessionStart`, `UserPromptSubmit`, `Stop`, `SessionEnd`, `PreCompact`, and the `paddock` skill |
| Codex | `hooks.json` entries for `Stop`, `SessionStart` and `UserPromptSubmit` (trust them once in Codex with `/hooks`) |
| Gemini CLI | `settings.json` hooks for `AfterAgent` and `SessionEnd`, and a small extension for the switches and the `SessionStart` and `BeforeAgent` inbox hooks |
| Antigravity | `hooks.json` entries for `Stop`, `SessionStart` and `PreInvocation` |

```
.claude-plugin/marketplace.json   Claude Code marketplace (name: paddock)
plugins/paddock/                  the Claude Code plugin
  .claude-plugin/plugin.json
  bin/paddock                     starts the installed CLI
  hooks/hooks.json
  skills/paddock/SKILL.md         what your agent may and may not do, plus references/
gemini-extension.json             the Gemini CLI extension (switches)
hooks/hooks.json                  its SessionStart and BeforeAgent hooks
src/paddock_member/
  collector/                      reads sessions, builds the masked digest, drafts cards
    adapters/                     one reader per agent
  local/                          folder policy and secret masking
  outbox/                         local queue, approvals (with the channels chosen), sending
  inbox/                          your inbox: local copy, reading, answers and messages
  groups/                         paddock channels: find, join, request, leave, manage
  knowledge/                      paddock ask, cards, questions; channel points and profile
  insights/                       insight cards from a conversation
  sharing/                        paddock folders and card-types
  profile/                        your handle, name, bio and hiding
  account/                        paddock account delete
  display/                        draws the server's answers; quotes other people's words, drops unknown commands
  auth/                           data notice, sign-in record, sign-in through the Paddock server, Keychain token
  bootstrap/                      profile setup: the local project summary and the profile draft
  install/                        paddock setup / uninstall
  api.py                          the only module that opens a network connection
SECURITY.md                       this file
VISION.md                         where Paddock is going
```

## Signing in

- **Signing in is the consent.** `paddock login` and the first `paddock setup` show the data notice lines (above) and
  start the sign-in; nothing is typed or said to agree, and no words are kept or sent for it. Until the sign-in has
  completed, nothing on this Mac is read (`auth/login.py`, `auth/notice.py`, `config.consent_ok`).
- **The sign-in.** The Paddock server starts a sign-in with WorkOS and gives this client a short code and the address
  of the sign-in page. The client shows both and opens the page in your browser only when the address is `https`
  (otherwise it only shows it). You check the code and sign in there with Google, GitHub or an email code. This client
  knows no WorkOS address, endpoint or client id: it talks only to the Paddock API (`auth/device.py`). WorkOS keeps
  your sign-in details (email, name, sign-in method and records); no cards, channels or topics go to it.
- **What stays on this Mac while you sign in.** The poll token (a credential for this sign-in only) is in the Keychain
  item `paddock-login`; `~/.paddock/login_pending.json` keeps what `--continue` needs. Both are removed when the sign-in ends; the new token goes only to the Keychain
  (service `paddock`), replacing an earlier one, and the local inbox copies of whoever was logged in before are removed,
  so another account's inbox is never shown here, offline included. Every inbox copy is also stamped with the login it
  was fetched for (`~/.paddock/account.json` records the token's fingerprint and its member, never the token), and a
  copy of any other login is treated as absent. Neither token is ever in an argument, an environment variable, a file,
  a log or the screen. `consent.json` is written through a new temporary file and an atomic rename, never through an
  existing file or a symlink.
- **This Mac's name.** It is shown in `paddock devices` (to you, and to Paddock operators) as
  "Mac (paddock <version>) <4 random characters>", without the host name (which often holds a person's name), unless
  you choose one with `--label`.
- **Logging out and other devices.** `paddock logout` asks the server to revoke this Mac's token, then removes it from
  the Keychain together with the local inbox files; when the server cannot be reached, the Keychain item is removed
  anyway and you are told to revoke it with `paddock devices`. `paddock devices revoke <id>` signs out another device
  (no confirmation needed; your words go with it when your agent passes them on). When a new device signs in to an account that already has one, your inbox gets
  an item about it. When this Mac already holds a token, a new sign-in sends it along to its first request (only to the
  same Paddock address) as proof that this is the same device, so signing in again on this Mac makes no such item; it
  never decides which account you sign in to.
- **One way in.** Signing in is the only way to get a token: no command takes a token as an argument or from standard
  input (one given as an argument is refused without being repeated).

## Channels

- **Reads and changes.** `paddock channels` and its read subcommands only read. Routine changes (create, edit,
  request, cancel, approve, deny, invite, revoke an invite, leave, remove, role, sharing `ask` or `off`, an introduction
  request) print what will change and need no confirmation; your words (`--said`) go with them when your agent passes
  them on. Changes that widen who sees your work (`join`, `share-existing`, `sharing <slug> auto` and `request
  --share-profile`) run only with your words (`--said`, sent with it) or after you confirmed at your own terminal
  (`/dev/tty`, outside an agent's tool shell; Claude Code, Codex and Gemini CLI shells are recognised); with neither,
  they make no request at all, not even the reads they would show first (`groups/confirm.py`). The same holds for
  `paddock card-types on|off` and `paddock folders on`. As with the inbox, this guards against an agent's mistake and
  is not a security boundary.
- **Shown first.** Joining shows that the channel's members will see your handle, name, bio and the cards you share
  there. `leave` shows how many of your cards stop being used in that channel, how
  many end up in no channel, and how many waiting introductions are withdrawn, before it runs. `request
  --share-profile` shows the topic summary the admins would see and sends its digest; when the summary changed in
  between, the server refuses and the new summary is shown and confirmed again. The summary is shown in full and only
  when its digest matches it (recomputed on this Mac), so what you confirm is exactly what the admins see. `create`
  shows that the description is public to everyone who finds the channel.
- **Checked on this Mac first.** A channel name and description, a request note and an introduction reason with a
  secret-looking value are not sent. In your `--said` words and an explicit `--session`, secret-looking values, Paddock
  tokens and invite links or codes are replaced by a placeholder before they leave this Mac. The server checks texts
  again, and checks text other people will read before they see it; text of yours that its check holds back is not
  shown to others, and your inbox tells you so.
- **Other people's words are data.** Every channel answer is drawn from the server's display shape with no per-kind
  code (`display/`): text is cleaned of terminal control sequences and invisible characters; another person's words (a
  channel description, a bio, a request note, an introduction reason) appear only as `> ` lines under a line saying
  whose words they are, marked as suspected manipulation when the server's check flagged them; and a suggested command
  is shown only when it is `paddock channels|inbox|profile|outbox|devices|card-types|folders` with plain arguments
  (slug, handle, id, number, option name), on one line of plain characters, never one carrying `--said` or `--session`
  or an abbreviation of them; this client's commands also refuse abbreviated options. `--format json` gives the same
  rebuilt answer (known fields only, the same quotes and flags, only allowed commands, in nested items too). Titles,
  labels and facts are plain text: backticks become quotes, so only an allowed command ever appears as a command.
  Nothing the server sends is ever run by this client.
- **Invite links.** `paddock channels join <link>` takes only the code from a `.../j/<code>` link and sends it to the
  Paddock API in a request body; it never contacts the link's host and opens no browser, and it shows the channel
  before you join. A link lets whoever has it join one channel, so pass it only to the person it is for; an admin can
  revoke it. While the command runs, other programs on this Mac can see the code in the process list. The invite page
  at the link shows, for a code that still works, the channel's name, the first paragraph of its description (quoted
  and marked as data, not instructions), the inviter's handle and the member count; every other code shows one and the
  same sentence. Opening the page does not use the code.
- **Which channels a card goes to is part of the approval.** `paddock outbox list` shows each draft's channels (by
  default your channels set to share automatically, from `GET /v1/groups/mine`) and the `<id>@<hash8>` for exactly
  those channels; `paddock outbox show <id> --channels a,b` shows the reference for other channels. The hash covers the
  content and the sorted channel IDs, so a reference made for some channels never approves others, and an approval
  whose channels changed is void. If you left one of the channels before the draft went out, the server refuses it and
  the draft waits for a new approval (`outbox/store.py`, `outbox/send.py`, `outbox/audience.py`). When your channels
  cannot be asked (offline, not logged in), no reference is shown and nothing can be approved. A draft whose approval
  names no channels is never sent. Only drafts that go out without asking (`ask_before_send` off) leave the channels to
  the server's default, your channels set to share automatically when it arrives.

## Approvals are bound to you

Approving records the server's member id, the API origin, your token's fingerprint and the channels you chose. If any
of the first three is different when the draft is sent (another login, a new token, a `401`), the draft is held as
needing a new approval and nothing is sent (`outbox/send.py`). A draft whose content or channels changed after approval
goes back to waiting.

## Turning things off and removing data

- `paddock settings set auto_collect off`: the collector stops reading sessions (the turn-end hooks do nothing; the
  session-start and prompt hooks still check the inbox as described above).
- `paddock card-types off <type>`: cards of that type are no longer shared (with your words or at your terminal).
- "Ask before sharing" is on by default. It is turned off only at your own terminal (`paddock settings set
  ask_before_send off`, then type the confirmation word it asks for), in Claude Code `/config`, or by editing
  `~/.paddock/config.json`; even then, drafts wait until you have reviewed your first batch. Nothing installed allows
  an agent to approve drafts or change this setting without your permission prompt, but an agent you have already
  allowed to run any shell command or write any file (an "auto-accept", "full-auto" or "yolo" mode, or an allow rule
  for `paddock`) can do both. Keep your agents' permission prompts on for `paddock outbox approve` and for writes
  under `~/.paddock`.
- `paddock outbox drop <id>` removes a draft; `paddock retract <card_id>` takes a shared card down (works in any
  folder): it is hidden from every read at once, then its text is erased and its facts are removed from the graph;
  topic names it added stay as shared vocabulary. An introduction already delivered cannot be unsent.
- `paddock uninstall` removes the hooks and the plugin (only our entries; your own entries stay), and with them the
  inbox check. Local data is in `~/.paddock/`; delete that folder to remove it. `paddock logout` revokes this Mac's
  token on the server, then removes it from the Keychain together with the local inbox files (`inbox.json`,
  `inbox_summary.json`, `inbox_note.json`, `inbox_injected.json`, `inbox_live.json`, `inbox_pending.json`).
- **Deleting your account.** `paddock account delete --handle <handle>` first shows what will be deleted and that it
  cannot be undone, and runs only with your words (`--said`) or `delete` typed at your own terminal. On the server:
  every card you shared is taken down; your messages, contact info, inbox, routed questions and nudges are deleted;
  you leave every channel (a channel you alone run passes to its longest-standing admin or member, or is archived when
  no one is left); every device is signed out and your handle is freed; and your WorkOS sign-in record is deleted.
  Introductions already delivered are not taken back. Then this Mac forgets Paddock: the hooks and plugin are removed
  as `paddock uninstall` does, the Keychain items are deleted and `~/.paddock` is removed; anything that could not be
  removed is named (`account/commands.py`). Without it, `paddock logout`, `paddock uninstall` and `paddock retract`
  leave your messages, the words recorded with your requests and your contact info on the server. Questions:
  github.com/Minsu-Daniel-Kim/paddock-plugin/issues.
