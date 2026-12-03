"""Member-facing sentences used by more than one command (English only, one set of terms).

A sentence the member or their agent reads in several places lives here once, so every surface says the same thing.
"""

from __future__ import annotations

__all__ = ["CARD_TYPES", "CARD_TYPE_LABELS", "CHANNEL_SHARING_LABELS", "INVITE_SEND_LINE", "JOIN_VISIBLE",
           "LOGIN_NEEDED", "NEED_CONFIRMATION", "NOTHING_CHANGED", "NOTHING_SENT", "NO_CHANNEL_CARD",
           "REQUEST_VISIBLE", "REQUEST_VISIBLE_SUMMARY", "ROLE_LABELS", "card_type_label", "not_typed", "outbox_header",
           "type_to_confirm"]

LOGIN_NEEDED = ("Not logged in to Paddock. Agent: run `paddock setup --plan` (first install) or "
                "`paddock login --show-notice`, show its output unchanged, and continue with the member's own words.")
"""What every command says when there is no login (review F3)."""

NEED_CONFIRMATION = ("Nothing was sent. This changes something on Paddock, so it needs the member's own words: run it "
                     "again with --said \"<what the member said>\" (or --said-stdin), or let the member run it at their "
                     "own terminal and confirm there.")
"""What a write that needs a confirmation says without `--said` and without a terminal (sharing existing cards with a
channel, channel sharing `auto`, a request with the topic summary, card types, folders on)."""

NOTHING_SENT = "Nothing was sent."

NOTHING_CHANGED = "Nothing changed."

# Who sees what. The server says the same sentences, byte for byte.
JOIN_VISIBLE = "Members of this channel will see your handle, name, bio and the cards you share here."
REQUEST_VISIBLE = ("Admins of this channel will see your handle, name, bio, your request note and the channels you are "
                   "both in.")
REQUEST_VISIBLE_SUMMARY = " They also see the topic summary shown above."
"""Appended to REQUEST_VISIBLE only when the member chose to show their topic summary."""

INVITE_SEND_LINE = "Send just this link; the other person's agent does the rest."

NO_CHANNEL_CARD = "You are in no channel yet: this card would reach nobody. Join a channel first."

# Labels for raw values.
ROLE_LABELS = {"owner": "admin (creator)", "admin": "admin", "member": "member"}
CHANNEL_SHARING_LABELS = {"auto": "Share new cards here: automatically", "ask": "Share new cards here: ask each time",
                          "off": "Share new cards here: no"}
# Card types: the member's name -> the server's `SharingCategoriesV1` field.
CARD_TYPES = {"projects": "projects", "open-problems": "technical_problems", "solved": "solved",
              "interests": "interests", "resources": "resources", "availability": "availability"}
CARD_TYPE_LABELS = {"projects": "projects", "technical_problems": "open problems", "solved": "solved",
                    "interests": "interests", "resources": "resources", "availability": "availability"}


def card_type_label(server_field: object) -> str:
    """The member's label of a server card type field (`technical_problems` -> "open problems")."""
    return CARD_TYPE_LABELS.get(server_field, str(server_field)) if isinstance(server_field, str) else "?"


def outbox_header(n: int) -> str:
    """The one-sentence header of `paddock outbox list`."""
    return (f"{n} draft{'' if n == 1 else 's'} waiting. Nothing is shared until the member approves one by name.")


def type_to_confirm(word: str) -> str:
    """The question at the member's own terminal before a change."""
    return f"Type '{word}' to go ahead (anything else cancels): "


def not_typed(word: str, outcome: str = NOTHING_SENT) -> str:
    return f"'{word}' was not typed. {outcome}"
