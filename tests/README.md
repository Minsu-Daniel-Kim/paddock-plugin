# Tests

Run them from this folder:

```
uv run --frozen pytest -q
```

Every test uses synthetic data only: made-up sessions, fake agent CLIs, a throw-away Keychain file and a fake Paddock
server on a local `http.server` (`fixtures/`). No test talks to the real Paddock server or calls a model.

| Folder | What it covers |
|---|---|
| `auth/` | `paddock login` / `logout`: the data notice, consent and the Keychain token |
| `collector/` | session discovery, digests, folder policy, extraction (argv and environment of the agent CLIs), drafts, switches |
| `send/` | approving and sending drafts: transport, pinned origin, identity binding, retries |
| `inbox/` | the Paddock inbox: hooks, local copy, `--peek`, answers, messages between connected members |
| `knowledge/` | `paddock ask`, `paddock cards show`, channel questions and answers, insight cards |
| `account/` | `paddock account delete`: the account on the server, then the hooks, the Keychain items and `~/.paddock` on this Mac |
| `install/` | `paddock setup` / `uninstall`, the plugin layout, the skill, member-facing wording, what the public source may contain |

## Test names with an ID

Some test names start with the ID of the requirement they check, for example `test_MBR_10_no_upload_without_approval`.
The IDs come from Paddock's own planning documents, which are not part of this repository; this table says what each
one means, so the names stay meaningful here.

| ID | What the tests check |
|---|---|
| `MBR_03` | The two usage switches (`auto_collect`, `ask_before_send`): each of the four combinations behaves as documented, and the settings command, Claude Code `/config` and editing `config.json` give the same result |
| `MBR_04` | Sending is robust: the same draft processed twice, a run killed while sending, or offline then online still makes one contribution on the server; a `401` stops sending and shows in `paddock doctor`; two runs at once, only one works |
| `MBR_05` | `paddock setup` shows the exact change for each of the four agents, backs files up and applies it; `paddock uninstall` restores each file except for changes the member made since |
| `MBR_09` | `paddock login`: without consent or without a terminal nothing is stored; the token comes only from a hidden prompt or standard input, goes only to the Keychain, and never shows in process arguments, files or output; `logout` removes it |
| `MBR_10` | Ask before sending: on from the first hook; no draft is uploaded without the member's approval by name; a changed draft needs a new approval; no permission rule is installed that would let an agent approve on its own; turning it off needs a person at a terminal; a broken settings file reads as "ask" |
| `MBR_11` | Folder policy and consent: nothing from a folder switched off (or below it, or of unknown origin) is read, extracted or sent; without consent to this build's notice nothing is scanned; every draft comes from one project; `paddock folders off` applies at once, `paddock folders on` changes nothing without the member's words or their terminal |
| `MBR_12` | A draft approved while logged in as one member, or with one token, is never sent as another; a draft whose earlier request has an unknown result is resent only with the same token |
| `MBR_13` | The network path: only `api.py` opens connections; a release build talks only to its pinned origin; redirects are refused and the token never follows one; a draft with a secret in it is not sent; only the contract fields are sent; not logged in, nothing is sent; `me` and `retract` (which carry no project content) still work in a switched-off folder |
| `GRP_22` | The channel commands (`paddock channels ...`, no `groups` alias) draw the server's display shape with no per-kind code and show only suggested commands on the allow-list; routine changes go without a confirmation (never a made-up terminal one), while joining, sharing existing cards, channel sharing `auto` and `paddock card-types on|off` make no request without the member's words or their terminal; the outbox binds each approval to its channels |
| `ACT_26` | Answering an introduction (`paddock inbox respond`): the member's own words (`--said`) or the confirmation typed at their own terminal are sent when given; from an agent's tool shell without them the answer goes with no confirmation field, never a claimed terminal one |
| `CK_24` | The channel knowledge commands (`paddock ask`, `cards show`, `questions`) draw the server's display shape, with other members' text only as quotes; `questions ask` and `questions answer` make no request at all without the member's words or when the text looks like a secret, and send exactly one contribution of the right card kind otherwise |
| `CK_25` | Insight cards and deleting the account: `insights draft` reads the conversation on this Mac and shows the other person's text only as quotes; `insights send` makes no request without the member's words or with a secret-looking text, and otherwise sends one insight card bound to the conversation (the other person approves first with `--counterpart-content`); `insights approve` makes no request without a confirmation; after `account delete` succeeds the Keychain items and `~/.paddock` are gone |
| `ACT_28` | Outputs say only what happened to the member's own request (recorded, sent, closed), never anything about the other person's answer, whether they read a message or whether they are waiting |
| `CMAG_23` | Local resonance: the session-start hook gives the agent the cached channel index as data (solved topics; recent cards at most once a day, never the same card twice) and fetches it at most once a day; with a switched-off folder, no folder known, `whisper off` or no sign-in on this Mac it fetches and reads nothing; `radar`, `channels fit` and the outbox demand lines make only their GETs (no token on public routes, no body, nothing from this Mac) and leave out drafts of switched-off folders |
| `CMAG_24` | The Mission 14 commands: the applicant's interview, an application, a field note decision and an invite note make no request without the member's words or with a secret-looking text, and otherwise send the contract bodies (interview resumable after a break); admin settings, pulse, contextual invites (one use by default) and admission decisions send their bodies; an unknown notice kind is drawn; the skill keeps the "never invent experience" norm; the version is 0.2.5 |
| `CMAG_30` | card-v4 and the bodies sent: ten synthetic digests with recorded real model answers keep five engineering experiences (passing the structure gate) and drop theme, login error, alias, dependency bump and Paddock setup; one card is p1 plus code-chosen vocabulary proposals (Buildkite: SOLVED Topic, USED Technology, EXPERIENCED_IN Topic), all citing the same evidence, the card text in `post.body` and none in `description`, never CAN_HELP_WITH; an out-of-range link drops only itself; a missing field gets one repair, then no draft; explicit `contribute` names the missing field and moves card text into `post.body`; a question cites `e1`; the bootstrap example cites evidence on every proposal |
| `CMAG_31` | Proactive asking: the session-start channel map (data framing, at most 20 lines, clean names, highest band first, no extra request, nothing from this Mac), none before sign-in, in a switched-off folder, with `whisper off`, in an automated session or at a prompt event; `ask --proactive` sends one ask in a switched-on folder and nothing before sign-in, in a switched-off folder or over 200 characters; the skill description, rule 7 and the question template |
