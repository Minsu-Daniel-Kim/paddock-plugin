"""`paddock bootstrap scan|queue`: profile setup (Stage 1). A short local look at the member's recent projects, a few
questions by their agent, and one profile draft (`kind: "bootstrap"`) that is always shown in full and shared only with
the member's own words and the channels they pick."""


def register(sub) -> None:
    from . import commands
    commands.register(sub)
