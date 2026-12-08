# Review the waiting drafts (`paddock outbox`, `paddock preview`)

1. Run `paddock outbox list` and show it as printed: the batch line, and every draft with its number (`#1`, `#2`, ...),
   `<id>@<hash8>`, state, channels and all the text that would be shared. `paddock preview` shows the exact body and
   which kinds of secrets were masked; `paddock outbox list --all` also shows sent, dropped and blocked drafts.
2. Ask once for the whole batch. The member answers with numbers, and channels if not the default ones ("1 and 3 to
   alpha", "all of them", "only 2"). Then run, with their words verbatim and exactly the numbers and channels they
   named:
   `paddock outbox approve --batch <b8> --said "<the member's words>" 1 3 --channels alpha`
   (leave out `--channels` for the default channels shown with the drafts; `--channels none` keeps the cards in no
   channel, only the member sees them; `all` instead of numbers when they said all). The permission prompt is
   expected. Cards not named keep waiting.
3. Do not: approve without the member's words; add a number or a channel their words do not name; turn "the first
   one" into a number yourself (ask them to say the number). If the command says the words and the selection differ,
   or that the drafts changed since they saw them, show the new list and ask again; nothing was approved.
4. A "profile (setup)" draft is never in the batch: it needs the channels and the member's words on its own
   (`references/bootstrap.md`). Channels set to ask each time are listed separately; ask about them. One draft for other channels also works by
   reference: `paddock outbox show <id> --channels alpha` prints its reference, and after the member's yes,
   `paddock outbox approve <id>@<hash8> --channels alpha --said "<their words>"`. If the channels could not be checked,
   no reference or batch is shown and nothing can be approved now: say so and list again later.
5. For a no, run `paddock outbox drop <id>` for the cards they do not want (`drop` takes ids, not numbers). A draft
   that needs a new approval (another login, a refused token, no channels named, or a channel the member has left) is
   in the next batch again. A draft that may already be shared: check with `paddock me` first.
6. Tell the member in one line what was approved, dropped or is still waiting.

After the member's first yes to Paddock's setup, Paddock drafts a first card from the session they are in. About a
minute later run `paddock outbox list` and review it the same way.
