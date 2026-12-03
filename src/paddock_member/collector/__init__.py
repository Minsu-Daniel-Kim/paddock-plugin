"""Collector: discover the four agents' session files,
settle, folder policy, digest, notes through the session's own agent CLI, drafts, outbox."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
