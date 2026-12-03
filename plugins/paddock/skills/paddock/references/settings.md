# Usage switches (`paddock settings`)

Two switches and one inbox setting, stored in one local file (~/.nitro/paddock/config.json):
- `auto_collect` (default on): Paddock reads finished AI agent sessions on this Mac and drafts contributions.
- `ask_before_send` (default on): every draft waits until the member approves it by name.
- `inbox_preview` (default `full`): what agent sessions get from the Paddock inbox when they start and on the
  member's messages: `full` the count and a quoted preview of each new item, `count` only "Paddock inbox: N new",
  `off` nothing (and no request to the server). For "인박스 미리보기 꺼줘", "소개 내용은 넣지 말고 개수만",
  "stop showing inbox previews": run `paddock settings set inbox_preview <full|count|off>`.
Sharing on request (`contribute.md`) works whatever the switches say, and also waits for the member's approval.

1. Map what the member said to one switch and a value. If it is ambiguous, ask one short question.
2. Run `paddock settings set <auto_collect|ask_before_send> <on|off>` (or
   `paddock settings set inbox_preview <full|count|off>`)
   (or `paddock settings show` to show the current values).
3. Turning `ask_before_send` OFF is something only the member does, at their own terminal: do not try it. Tell them to
   run `paddock settings set ask_before_send off` in a terminal themselves (it asks them to type "끄기"), or to use
   Claude Code `/config`.
4. Confirm in one line what is now on and off, in the member's language, for example
   "자동 수집은 켜져 있고, 올리기 전에 먼저 물어볼게요." / "Automatic collection stays on; I'll ask before anything is shared."
