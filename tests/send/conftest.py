"""Shared fixtures: tests/fixtures (synthetic sessions, fake agent CLIs, fake auth, fake server)."""
from fixtures.server import FakeServer, server  # noqa: F401
from fixtures.sessions import env, fake  # noqa: F401
