"""`paddock insights draft|send|approve|decline`: a card from a 1:1 conversation, and the other person's approval.

The conversation's messages are read on this Mac only (`GET /v1/connections/{id}/messages`, as `paddock inbox thread`
does); the server never reads them for this. The member's agent writes the card with the member, the draft waits in
`~/.paddock/insights/`, and it goes out only after the local secret check, with its full text shown and the member's
own words (`--said`). Approving a card someone else wrote from a conversation with the member is a new release of
their words: it needs one confirmation (the member's words, or the member at their own terminal)."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
