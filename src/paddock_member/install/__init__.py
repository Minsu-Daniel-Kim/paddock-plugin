"""`paddock setup` / `paddock uninstall`: hooks for the four agents, shown as diffs first (member-agent §9, §13.7)."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
