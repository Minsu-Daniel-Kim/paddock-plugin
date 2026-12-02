# SECURITY: paddock (Paddock member client)

Written for a member, or the member's AI agent, asked "is this safe to install?". Every claim points at the code
that makes it true (paths under `src/paddock_member/`).

## In one paragraph

`paddock` reads the session files that Claude Code, Codex, Gemini CLI and Antigravity already keep on this Mac, turns
finished sessions into short, generalized contribution drafts, and keeps them in a local queue. **A draft is uploaded
only after you approve that exact draft by name** (`paddock outbox approve <id>@<hash8>`). It reads nothing before you
accept the data notice (`paddock login`), never reads folders you switched off, masks secret-looking values before any
model sees the text, and scans every draft again right before it is sent. It is standard-library Python with no
dependencies, runs no server, needs no sudo, sends no telemetry and never updates itself.

## What it reads

| What | Where | Code |
|---|---|---|
| Claude Code sessions | `<config dir>/projects/*/*.jsonl` for `~/.claude`, `$CLAUDE_CONFIG_DIR`, `~/.claude-*`, Orca profiles `~/Library/Application Support/orca/claude-profiles/*/home` | `collector/adapters/claude_code.py` |
| Codex sessions | `<CODEX_HOME>/sessions/**/rollout-*.jsonl*` for `~/.codex`, `$CODEX_HOME`, Orca `codex-accounts/*/home` | `collector/adapters/codex.py` |
| Gemini CLI sessions | `~/.gemini/tmp/*/chats/session-*.json(l)`, `~/.gemini/projects.json` (folder names) | `collector/adapters/gemini_cli.py` |
| Antigravity sessions | `~/.gemini/antigravity{,-cli,-ide}/brain/*/.system_generated/logs/transcript.jsonl` | `collector/adapters/antigravity.py` |
| Folder policy | `~/.nitro/policies/projects.json` | `local/policy.py` |
| A session folder's git remote | `<folder>/.git/config` only (hashed into a project key; never inside Desktop, Documents, Downloads, iCloud) | `local/policy.py: project_key` |
| Your token | the macOS Keychain (service `paddock`), read right before each request | `auth/` |

From a session it keeps only your prompts (up to 2,000 characters each), the last assistant reply of each turn (up to
1,500 characters), tool **names**, file **paths** and an error flag, at most 16,000 characters per session
(`collector/digest.py`). Code or output you pasted into a prompt, or that a reply quotes, is part of that text. Tool output, file contents and command output are dropped. Sessions older than the
first run are never read. It does not read project files, `.env`, shell history, browser data or TCC-protected folders.

## Folders you switch off

`paddock setup` asks which work folders to switch off. An off folder covers itself and **every folder below it**,
including git repositories inside it and folders reached through a symlink (both sides compared after `realpath`). A
session whose folder is unknown counts as off. The check runs before a session is read, before extraction and right
before sending (`local/policy.py`, `collector/pipeline.py`, `outbox/send.py`). An unreadable policy file switches
everything off.

## What leaves this Mac

| Destination | What | When | Code |
|---|---|---|---|
| The provider of the agent that made the session (Claude Code: Anthropic, Codex: OpenAI, Gemini CLI and Antigravity: Google), through **your own CLI and subscription** (`claude -p`, `codex exec`, `agy -p`) | the masked session digest (at most 16k characters) or the session notes, with fixed instructions | after you accepted the notice, while automatic collection is on; before you approve anything | `collector/extract.py` |
| The Paddock API, one HTTPS origin fixed in this build | only drafts you approved: `POST /v1/contributions` with the draft shown by `paddock outbox list` (label, description, evidence summary, sharing category, a hashed project key, a session reference `"<agent>:<12 hex>"`); `GET /v1/me`; `POST /v1/contributions/{id}/retract` | on `paddock outbox approve`, and on later collector runs for drafts you already approved | `api.py` (the **only** module that opens a network connection) |

Never sent to the Paddock API: the raw conversation, code, tool output, file contents, local paths, secret values,
anything from an off folder. Your token goes only to the Paddock API, as the `Authorization` header of its own
requests; locally only its SHA-256 prefix is kept, to bind approvals. Secret masking is pattern-based (known key
formats, `.env` lines, high-entropy strings): a password written as an ordinary word is not recognised, so do not
approve a draft that contains one.

The API origin cannot be changed by environment variables or settings in a release build; redirects are refused, so
your token never goes to another address; TLS is verified by Python's defaults (`api.py`).

## Approvals are bound to you

Approving records the server's member id, the API origin and your token's fingerprint. If any of them is different
when the draft is sent (another login, a new token, a `401`), the draft is held as "needs a new approval" and nothing
is sent (`outbox/send.py`). A draft whose content changed after approval goes back to waiting.

## Turning things off and removing data

- `paddock settings set auto_collect off`: the collector stops reading sessions (hooks do nothing).
- "Ask before sending" is on by default. It is turned off at a terminal (`paddock settings set ask_before_send off`,
  then type `끄기`), in Claude Code `/config`, or by editing `~/.nitro/paddock/config.json`. Nothing installed allows
  an agent to approve drafts or change this setting without your permission prompt, but an agent you have already
  allowed to run any shell command or write any file (an "auto-accept", "full-auto" or "yolo" mode, or an allow rule
  for `paddock`) can do both. Keep your agents' permission prompts on for `paddock outbox approve` and for writes
  under `~/.nitro`.
- `paddock outbox drop <id>` removes a draft; `paddock retract <contribution_id>` takes an uploaded one down (works in
  any folder).
- `paddock uninstall` removes the hooks and the plugin (only our entries; your own entries stay). Local data is in
  `~/.nitro/paddock/`; delete that folder to remove it. `paddock logout` removes the token from the Keychain; ask your
  community's Paddock contact to revoke it on the server.
