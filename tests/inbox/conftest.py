"""Shared fixtures: tests/fixtures (synthetic sessions, fake agent CLIs, fake auth, fake server, inbox items and a
pseudo-terminal for the member's own terminal)."""
from fixtures.inbox import terminal  # noqa: F401
from fixtures.server import FakeServer, server  # noqa: F401
from fixtures.sessions import env, fake  # noqa: F401
