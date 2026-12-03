"""`paddock setup` / `paddock uninstall`: hooks for the four agents, shown as diffs first."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
