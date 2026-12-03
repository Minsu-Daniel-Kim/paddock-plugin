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
| `inbox/` | the Paddock inbox: hooks, local copy, answers (by the member's agent with the member's words, or at the member's terminal), messages between connected members |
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
| `GRP_22` | The channel commands (`paddock channels ...`, no `groups` alias) draw the server's display shape with no per-kind code and show only suggested commands on the allow-list; every change, and `paddock card-types on|off`, makes no request without the member's words or their terminal; the outbox binds each approval to its channels |
| `ACT_26` | Answering an introduction (`paddock inbox respond`) runs only with the member's own words (`--said`, run by their agent) or when the member types the confirmation at their own terminal; without either, nothing is sent, also from an agent's tool shell |
| `ACT_28` | Outputs say only what happened to the member's own request (recorded, sent, closed), never anything about the other person's answer, whether they read a message or whether they are waiting |
