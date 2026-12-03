"""Fixtures for `paddock folders` and `paddock card-types` (MBR_11, GRP_22, M11-20): the real client, the collector's
synthetic sessions and fake headless agent, the fake server, and a pseudo-terminal for the member's own terminal."""
from fixtures.inbox import terminal  # noqa: F401
from fixtures.server import FakeServer, server  # noqa: F401
from fixtures.sessions import env, fake  # noqa: F401
