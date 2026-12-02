"""Collector (ported from P-1b `experiments/p1b-collector`, member-agent §7): discover the four agents' session files,
settle, folder policy, digest, notes through the session's own agent CLI, drafts, outbox."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
