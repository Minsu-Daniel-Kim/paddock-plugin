"""Shared fixtures: tests/fixtures (synthetic sessions, fake agent CLIs, fake auth, fake server)."""
import pytest

from fixtures.server import FakeServer, server  # noqa: F401
from fixtures.sessions import env, fake  # noqa: F401
from paddock_member.inbox.commands import AGENT_ENV_MARKERS


@pytest.fixture(autouse=True)
def outside_agent_shell(monkeypatch):
    """Each test starts outside an agent's tool shell, also when the suite itself runs inside one (`paddock setup`
    behaves differently there); a test that needs an agent shell sets the markers itself."""
    for k in (*AGENT_ENV_MARKERS, "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def member_terminal(monkeypatch):
    """Stands in for the member at their own terminal (`install.commands._at_terminal`): pytest's standard input is
    not one, and `paddock setup --apply` is refused without it (GRP-23)."""
    from paddock_member.install import commands
    monkeypatch.setattr(commands, "_at_terminal", lambda: True)
