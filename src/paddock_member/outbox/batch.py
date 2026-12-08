"""The numbered batch of waiting drafts, approved with one sentence of the member's.

`paddock outbox list` numbers the drafts that wait for the member (pending or needing a new approval) 1..N in the order
it shows them and prints a batch reference: 8 hex of sha256 over the drafts' IDs and content hashes in that order and
the IDs of the member's default channels (the `auto` ones). The member answers once ("1 and 3 to alpha"), and the agent
runs `paddock outbox approve --batch <b8> --said "<the member's words>" 1 3 --channels alpha`:

- the batch must still be the one shown (same drafts, same order, same content, same default channels), else nothing
  is approved and the list is shown again;
- the words must agree with the selection: when they hold card numbers, exactly the numbers chosen; when they hold
  none, only the whole batch may be chosen. Every channel of the member's that the words name must be the chosen
  channels (`--channels`), and `--channels` must name only channels the words name; without `--channels` the words may
  name no channel or exactly the default ones. A channel the words mark with `#` (`#gamma`) that is not one of the
  member's active channels stops the approval too, naming it. Otherwise nothing is approved;
- each chosen draft is then approved through `send.approve` with its `<id>@<hash8>` for the chosen channels, and the
  approval record keeps that reference, the channel IDs and the member's words (`member_words`, secret-looking values
  replaced). Drafts not chosen stay waiting.

The words check compares structure (numbers, channel slugs), not meaning: it stops an agent's slip (a card or channel
the member did not name); it is not a security boundary against an agent allowed to run arbitrary code (SECURITY.md).
"""
from __future__ import annotations

import re

from . import store

APPROVABLE = ("pending", "quarantined")
# A card number in the member's words: 1-3 digits, not part of a word, a slug, a version or a decimal ("1, 3을" and
# "#2" count; "alpha2", "v3", "2.5" do not).
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.-])(\d{1,3})(?![A-Za-z0-9_]|\.\d)")
_PLACEHOLDER = re.compile(r"<[^<>\n]{1,200}>")
# A channel the member marks with `#` in their words ("only to #gamma"): a slug, not a card number ("#2").
_HASH_SLUG = re.compile(r"(?<![A-Za-z0-9_])#([a-z0-9][a-z0-9-]{1,28}[a-z0-9])(?![a-z0-9-])")


def items(drafts: list[dict]) -> list[dict]:
    """The drafts of the batch, in the order `outbox list` shows them. A profile draft (`kind: bootstrap`) is never in
    a batch: it is approved on its own, by reference, with named channels and the member's words."""
    return [d for d in drafts if d.get("state") in APPROVABLE
            and (d.get("contribute_context") or {}).get("kind") != "bootstrap"]


def batch_id(batch_items: list[dict], default_ids: list[str] | None) -> str:
    doc = {"default_group_ids": sorted(default_ids) if default_ids is not None else None,
           "items": [[d["draft_id"], store.content_hash(d["contribute_context"])] for d in batch_items]}
    return store.content_hash(doc)[:8]


def numbers_in(words: str) -> set[int]:
    return {int(m) for m in _NUMBER.findall(words or "")}


def channels_in(words: str, slugs: list[str]) -> set[str]:
    low = (words or "").lower()
    return {s for s in slugs if re.search(rf"(?<![a-z0-9-]){re.escape(s)}(?![a-z0-9-])", low)}


def unknown_channels(words: str, slugs: list[str]) -> list[str]:
    """`#<slug>` names in the member's words that are not among their active channels (pure numbers excluded)."""
    mine = set(slugs)
    return sorted({s for s in _HASH_SLUG.findall((words or "").lower()) if not s.isdigit() and s not in mine})


def parse_picks(tokens: list[str], total: int) -> list[int] | None:
    """`1 3` / `1,3` / `all` -> sorted card numbers, or None (not numbers, a repeat, or outside 1..total)."""
    if [t.strip().lower() for t in tokens] == ["all"]:
        return list(range(1, total + 1)) if total else None
    out: list[int] = []
    for tok in tokens:
        for part in tok.split(","):
            part = part.strip()
            if not part:
                continue
            if not part.isdigit() or not 1 <= int(part) <= total or int(part) in out:
                return None
            out.append(int(part))
    return sorted(out) or None


def words_problem(words: str, picks: list[int], total: int, chosen: list[str] | None, default_slugs: list[str],
                  my_slugs: list[str]) -> str | None:
    """Why the member's words do not match the selection, or None when they do."""
    if _PLACEHOLDER.search(words):
        return "--said holds a placeholder, not the member's words"
    unknown = unknown_channels(words, my_slugs)
    if unknown:
        return (f"the member's words name {', '.join('#' + s for s in unknown)}, which "
                f"{'is not a channel' if len(unknown) == 1 else 'are not channels'} you are an active member of "
                "(`paddock channels` lists yours)")
    named = numbers_in(words)
    if named and named != set(picks):
        return (f"the member's words name card{'s' if len(named) > 1 else ''} {_nums(named)}, but the selection is "
                f"{_nums(picks)}")
    if not named and set(picks) != set(range(1, total + 1)):
        return (f"the member's words name no card number, so they cover only the whole batch (1-{total}); ask the "
                "member which numbers they mean")
    said = channels_in(words, my_slugs)
    if chosen is not None:
        if set(chosen) != said:
            want = ", ".join(f"@{s}" for s in sorted(said)) or "no channel"
            return (f"the member's words name {want}, but --channels is "
                    + (", ".join(f"@{s}" for s in sorted(chosen)) or "none")
                    + (" (leave --channels out for the default channels)" if not said else ""))
    elif said and said != set(default_slugs):
        return (f"the member's words name {', '.join('@' + s for s in sorted(said))}: pass exactly those with "
                "--channels")
    return None


def _nums(ns) -> str:
    return ", ".join(str(n) for n in sorted(ns))
