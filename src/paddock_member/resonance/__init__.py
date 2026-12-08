"""Local resonance (client v0.2.5, channel magnetism): the server's light indexes cached on this Mac and handed to
the member's own agent, which judges what matches their work. Only GETs; nothing about the work leaves this Mac."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
