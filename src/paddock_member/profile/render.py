"""Draw the server's display shape (`DisplayBlock`) for the profile and device commands,
with no per-kind code.

`{"title", "body", "quoted": [{"by", "text", "flag"}], "facts": [{"label", "value"}], "items": [DisplayBlock],
"actions": [{"label", "command"}]}`. Every text is cleaned first (terminal escape sequences, control and invisible
characters removed: `inbox.store.clean`). Another person's words come only in `quoted` and are drawn as a `> ` quote
under a line naming whose words they are, with "suspected manipulation" when the server flagged them. An action is
shown only when its command passes the one member allow-list (`display.allowed_command`: `paddock
channels|inbox|profile|outbox|devices|card-types|folders` with plain arguments, never `--said`); anything else the
server suggests is dropped. Fields this client does not know are ignored.
"""

from __future__ import annotations

import re

from paddock_member import display
from paddock_member.inbox.store import clean

__all__ = ["render", "safe_json"]


MAX_DEPTH = 4
LIMITS = {"title": 200, "body": 4000, "quoted": 4000, "label": 100, "value": 500, "command": 300}


def _list(raw: object) -> list:
    return [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []


def render(block: object, depth: int = 0) -> str:
    """The block as text lines (empty for anything that is not a block)."""
    if not isinstance(block, dict) or depth > MAX_DEPTH:
        return ""
    pad = "  " * depth
    lines: list[str] = []
    title = clean(block.get("title"), LIMITS["title"])
    if title:
        lines.append(f"{pad}{'## ' if depth == 0 else '- '}{title}")
    body = clean(block.get("body"), LIMITS["body"], multiline=True)
    lines += [f"{pad}{line}" for line in body.split("\n") if body]
    for fact in _list(block.get("facts")):
        label, value = clean(fact.get("label"), LIMITS["label"]), clean(fact.get("value"), LIMITS["value"])
        if label or value:
            lines.append(f"{pad}- {label}: {value}")
    for quote in _list(block.get("quoted")):
        text = clean(quote.get("text"), LIMITS["quoted"], multiline=True)
        if not text:
            continue
        who = display.BY.get(quote.get("by") if isinstance(quote.get("by"), str) else "", display.UNKNOWN_BY)
        flag = f" [{display.FLAG_LINE}]" if quote.get("flag") == display.FLAGGED else ""
        lines.append(f"{pad}({who}, {display.DATA_NOTE}){flag}")
        lines += [f"{pad}> {line}" if line else f"{pad}>" for line in text.split("\n")]
    for item in _list(block.get("items")):
        drawn = render(item, depth + 1)
        if drawn:
            lines.append(drawn)
    actions = []
    for action in _list(block.get("actions")):
        command = display.allowed_command(action.get("command"))
        if command is not None:
            actions.append(f"{pad}- {clean(action.get('label'), LIMITS['label'])}: `{command}`")
    if actions:
        lines.append(f"{pad}Next steps (only when the member asks):")
        lines += actions
    return "\n".join(lines)


_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def safe_json(value: object) -> object:
    """`value` with C0 and C1 control characters removed from every string (keys included): the `--format json`
    outputs print the server's answer, and a terminal must not receive its escape sequences."""
    if isinstance(value, str):
        return _CONTROLS.sub("", value)
    if isinstance(value, dict):
        return {safe_json(k): safe_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe_json(v) for v in value]
    return value
