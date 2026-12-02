# What the member shared, taking it down, checking Paddock (`paddock me`, `paddock retract`, `paddock doctor`)

1. "What have I shared?": run `paddock me` (or `paddock me --format json` when you need the exact ids) and show
   the member their contributions and which sharing categories are on.
2. "Take that down": find the contribution id with `paddock me --format json`, confirm with the member which one
   they mean, then run `paddock retract <contribution_id>`. This works in any folder, including folders whose
   sharing is off. A draft that was never uploaded is removed with `paddock outbox drop <id>` instead.
3. "Is Paddock working?": run `paddock doctor` and tell the member in a few lines: login state, the two switches,
   drafts waiting, and anything stopped or needing a new approval. It never prints a token.
4. If a command says a login is needed, tell the member to run `paddock login` in their own terminal (it asks for
   their consent and the token there; you cannot do it for them).
5. Commands only the member runs, in their own terminal: `paddock setup` (install or repair the hooks and plugin),
   `paddock uninstall` (remove them; local data stays in ~/.nitro/paddock), `paddock logout` (remove the token from
   the Keychain; the member then asks their Paddock community's contact to revoke it). Tell them the command; do not run it.
