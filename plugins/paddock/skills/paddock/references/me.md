# The member's account and shared cards (`paddock me`, `retract`, `doctor`, `login`, `logout`, `whoami`, `devices`, `profile`, `uninstall`)

## Shared cards and health

- "What have I shared?": `paddock me` (`--format json` for exact ids) shows the shared cards, the channels each is
  in, and which card types are on.
- "Take that down": find the card id with `paddock me --format json`, confirm which one, then
  `paddock retract <card_id>` (works in any folder). A draft that was never shared: `paddock outbox drop <id>`.
- "Is Paddock working?": `paddock doctor` (`--verbose` for details); tell the member in a few lines.

## Logging in

Setup logs the member in on the first install (`settings.md`). When a command says the member is not logged in:

1. Run `paddock login` (add `--label "<name>"` if they want to name this Mac in their device list). It prints the data
   notice lines and a sign-in code; show them unchanged. Signing in in the browser is the member's OK to the notice:
   there is no separate yes to collect. If they ask for the whole notice, show `paddock login --show-notice` unchanged.
   Nothing on this Mac is read before the sign-in completes.
2. Tell them the code and that they sign in in the browser and check the same code there. Run
   `paddock login --continue` until it finishes; if the code expired, start again.
3. A member who was signed in before a new notice version is not asked to sign in again.
4. If it says a handle is needed, ask which one (offer its suggestion) and run
   `paddock profile set --handle <handle>`. If they are in no channel yet, offer to join one
   (`channels.md`), and offer the profile setup once (`bootstrap.md`).

Never ask the member for a token; none is ever printed.

## Account, devices and profile

- `paddock whoami` shows the login. `paddock devices` lists signed-in devices; to sign one out, confirm which (by name
  and date) and run `paddock devices revoke <id>`.
- `paddock profile show`. Changes, when the member asks: `paddock profile set --handle <handle>`,
  `paddock profile set --name "<name>"`, `paddock profile set --bio "<one line>"`, `paddock profile hide` (hides bio
  and topics) and `paddock profile unhide`.
- "Log me out": `paddock logout`. If it says the server revocation failed, tell the member to revoke this device later
  with `paddock devices`.
- "Uninstall Paddock" (the member asks for it in this conversation): run `paddock uninstall --apply` yourself and
  show what it removed; do not send them to a terminal. Local data stays in `~/.paddock` until they delete it.
- "Delete my Paddock account": only when they say so clearly; follow `account.md` (`paddock account delete`).
