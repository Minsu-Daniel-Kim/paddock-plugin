# Switches, folders, card types and setup (`paddock settings`, `folders`, `card-types`, `setup`)

## Switches (`paddock settings`)

Stored on this Mac in `~/.paddock/config.json`; `paddock settings show` prints them. Confirm changes in one line.
- `auto_collect` (on): drafts cards from finished sessions. `paddock settings set auto_collect on|off`.
- `ask_before_send` (on): every draft waits for the member's yes. Never turn it off (SKILL.md); if the member wants
  it off, tell them to run `paddock settings set ask_before_send off` at their own terminal, or use Claude Code
  `/config`.
- `inbox_preview` (full): what agent sessions get from the inbox: `full`, `count` (only "N new") or `off` (no
  request). `paddock settings set inbox_preview full|count|off`.
- `whisper` (on): at session start, agent sessions get the channel resonance (the topics the member's channels
  solved, and once a day cards that landed this week, `references/resonance.md`). `paddock config set whisper off`
  (or `on`); `paddock config` is the same command as `paddock settings`. Run it at once when the member asks.

## Folders (`paddock folders`)

- `paddock folders list` shows the folders that are off. `paddock folders off <path>` stops reading that folder and
  everything below it: run it at once, it only narrows what is read.
- `paddock folders on <path> --said "..."` reads it again; it widens what is read, so only on the member's words.

## Card types (`paddock card-types`)

Types: `projects`, `open-problems`, `solved`, `interests`, `resources`, `availability`; a type that is off is never
shared. `paddock card-types` (or `list`) shows which are on. `paddock card-types off <type> --said "..."` and
`paddock card-types on <type> --said "..."` change the member's settings on the server: only on their words.

## Setting Paddock up again (`paddock setup`)

For a new agent on this Mac, a repair, or after a sign-out. The member only agrees in their own words.

1. Run `paddock setup --plan` (add `--off-folder <path>` for folders the member named) and show the output unchanged.
   Before a login it is one question with the data notice lines; show `paddock login --show-notice` if they ask for
   the whole notice. Signing in in the browser afterwards is their OK to it.
2. After their yes, run the apply command printed at the end with their reply, verbatim, on standard input in place
   of the bracketed line (heredoc and end marker exactly as printed), adding `--off-folder <path>` for any folder they
   named in the reply.
3. If it prints a sign-in code, tell the member and run `paddock setup --continue` until it finishes. After the first
   install it says Paddock is drafting a first card from this session: about a minute later run
   `paddock outbox list` and review it with the member (`references/review.md`). Then offer the profile setup once
   (`references/bootstrap.md`).
4. If it shows changed lines instead of applying, show only those, ask again and run the command it prints. If it
   stops with one line about another `paddock` plugin, a marketplace or the collector ledger, show that line and run
   the command it names only on the member's words. If an install command failed, setup restored what it changed:
   show the output.
5. Never use `paddock setup --apply` (it is for the member's own terminal). A new Claude Code plugin loads in a new
   session or after `/reload-plugins`; a new Codex hook runs after the member trusts it with `/hooks`.
