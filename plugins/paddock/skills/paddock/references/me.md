# The member's account and what they shared (`paddock me`, `paddock retract`, `paddock doctor`, `paddock login`, `paddock whoami`, `paddock devices`, `paddock profile`, `paddock logout`)

## What they shared, taking it down, checking Paddock

1. "What have I shared?": run `paddock me` (or `paddock me --format json` when you need the exact ids) and show
   the member their contributions, the groups each one is shared with, and which sharing categories are on.
2. "Take that down": find the contribution id with `paddock me --format json`, confirm with the member which one
   they mean, then run `paddock retract <contribution_id>`. This works in any folder, including folders whose
   sharing is off. A draft that was never uploaded is removed with `paddock outbox drop <id>` instead.
3. "Is Paddock working?": run `paddock doctor` and tell the member in a few lines: login state, the two switches,
   drafts waiting, and anything stopped or needing a new approval. It never prints a token.

## Logging in ("Paddock 로그인해 줘", "log me in to Paddock", or a note or command says `paddock login`)

Logging in needs the member's consent to the Paddock data notice, then the member signs in in their browser. You
can run the commands; the consent and the browser sign-in are the member's.

1. Run `paddock login --show-notice`. Show the member the whole notice exactly as printed, every line: do not shorten,
   summarize, translate or reword it. Ask whether they agree.
2. Only if the member says they agree in this conversation, run
   `paddock login --notice-digest <the notice_digest printed under the notice> --said "<the member's reply, verbatim>"`.
   If they do not agree, or say nothing about it, stop: nothing has been sent. Never write consent words for them.
   If the member wants to name this Mac in their device list, add `--label "<name>"` (up to 40 characters; without it
   the name is "Mac (paddock <version>) <4 random characters>").
3. The command prints a code and a link and opens the browser. Tell the member both: they sign in in the browser and
   check that the browser shows the same code before approving. Never approve anything in the browser yourself.
4. Then run `paddock login --continue`. It waits up to about 100 seconds. If it says the member has not approved yet,
   ask them and run it again; the code lasts about 5 minutes. If it says the code expired, start again at step 1.
5. If the login says the member still needs a handle, ask which handle they want (offer the suggestion it printed),
   then run `paddock profile set --handle <handle> --said "<their words>"`.

No token ever appears in the output, and you never need one: never ask the member for a token. A member who prefers
can run `paddock login` in their own terminal instead (it shows the notice there and asks them to type 동의). Members
who logged in before the login existed are asked once a day by the session-start note to connect a login; until they
do, Paddock does not collect their sessions.

## Account, devices and profile

1. "Who am I logged in as?": run `paddock whoami`.
2. "Which devices are logged in?": run `paddock devices`. "Log out my other Mac": confirm with the member which
   device they mean (by its name and date), then run `paddock devices revoke <id> --said "<their words>"`.
3. "Show my profile": run `paddock profile show`. Members of the member's groups see the handle, name and one-line bio.
4. Change it only when the member asked for that change in this conversation, with their words verbatim in `--said`:
   `paddock profile set --handle <handle>`, `paddock profile set --name "<name>"`,
   `paddock profile set --bio "<one line>"`, `paddock profile hide` (hides the bio and topic profile) or
   `paddock profile unhide`. If you wrote or polished the bio or name, show the exact text first and run the command
   only after they say yes. Never put a secret, or another person's or company's name, in it.
5. "Log me out": run `paddock logout` only when the member asked to log out in this conversation. It revokes this
   Mac's token on the server and removes it from the Keychain. If it says the server revocation failed, tell the
   member to log in again later and revoke the old device with `paddock devices`.

## Commands only the member runs, in their own terminal

`paddock setup` (install or repair the hooks and plugin) and `paddock uninstall` (remove them; local data stays in
~/.nitro/paddock). Tell them the command; do not run it.
