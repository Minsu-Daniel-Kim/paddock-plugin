# Review the waiting drafts (`paddock outbox`, `paddock preview`)

1. Run `paddock outbox list` and show every draft as printed: its `<id>@<hash8>`, state, channels and all the text
   that would be shared. `paddock preview` shows the exact body and which kinds of secrets were masked;
   `paddock outbox list --all` also shows sent, dropped and blocked drafts.
2. For an explicit yes, run `paddock outbox approve <id>@<hash8>` exactly as printed (the permission prompt is
   expected). If it says the content changed, list again and ask again. For a no, run `paddock outbox drop <id>`.
3. The reference also names the channels: the one from the list shares to the channels shown with it. Channels set to
   ask each time are listed separately; ask about them. For other channels ("share this only with alpha"), run
   `paddock outbox show <id> --channels alpha`, show it, and after the member's yes run
   `paddock outbox approve <id>@<hash8> --channels alpha` with the reference it printed. `--channels none` keeps the
   card in no channel (only the member sees it). If the channels could not be checked, no reference is shown and
   nothing can be approved now: say so and list again later.
4. A draft that needs a new approval (another login, a refused token, no channels named, or a channel the member has
   left) is shown again and asked about again. A draft that may already be shared: check with `paddock me` first.
5. Tell the member in one line what was approved, dropped or is still waiting.
