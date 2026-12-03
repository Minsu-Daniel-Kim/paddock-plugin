# Review the waiting drafts (`paddock outbox`, `paddock preview`)

Drafts are made on this Mac from the member's AI agent sessions, or queued on request. Nothing leaves the Mac until the
member approves a draft by name.

1. Run `paddock outbox list`. Show the member every draft exactly as printed: its `<id>@<hash8>`, state, the groups
   it would go to, and all the text that would be uploaded. `paddock preview` shows the exact upload body and which kinds of secrets were
   masked, if the member wants to see that. `paddock outbox list --all` also shows sent, dropped and blocked
   drafts; `--format json` gives the same list as JSON.
2. Ask the member about each draft. Approve only a draft the member explicitly says yes to.
3. For a yes, run `paddock outbox approve <id>@<hash8>` with the id and hash exactly as printed in step 1 (the
   member's permission prompt will appear; that is expected). If it answers that the content changed, run step 1
   again and ask again.
   The reference also names the groups: the one in step 1 sends the draft to the groups shown with it. If the member
   wants other groups ("이건 alpha에만 올려", "share this only with that group"), run
   `paddock outbox show <id> --groups <slug>,<slug>`, show its output, and after their yes run
   `paddock outbox approve <id>@<hash8> --groups <slug>,<slug>` with the reference it printed. `--groups none` keeps a
   card in no group (only the member sees it). Groups listed as "매번 묻는 그룹" are left out unless the member asks
   for them. If a draft shows no reference because the member's groups could not be checked, nothing can be approved
   now: say so and try `paddock outbox list` again later. See `groups.md`.
4. For a no, run `paddock outbox drop <id>`.
5. A draft marked "다시 승인 필요" (needs a new approval) was approved under another login or before the server
   refused the token; ask the member again before approving it. A draft marked "이미 올라갔을 수 있음" may already be
   on the server: check with `paddock me` (see `me.md`) before approving it again. A draft that says one of its groups
   is no longer the member's (they left it) went nowhere: show its groups again and ask before approving it again.
6. Tell the member in one line what was approved, dropped, or is still waiting.
