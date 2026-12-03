"""`paddock ask`, `paddock cards show`, `paddock questions ...`: what the member's channels know.

Reads (`ask`, `cards show`, `questions`, `questions show`) and the "helpful" mark run at once. A question or an answer is
the member's new text going out to a channel, so it goes only after the local secret check, with the full text shown,
and with the member's own words from the conversation (`--said`): otherwise no request is made at all."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
