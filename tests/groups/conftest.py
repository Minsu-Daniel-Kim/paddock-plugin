"""Fixtures for `paddock groups` (GRP_22, GRP_23, MBR_13, see tests/README.md): the real client against the fake server
(`fixtures/server.py`, its group routes in `FakeGroups`), the fake login of member A, and a pseudo-terminal standing
in for the member's own terminal."""
import pytest

from fixtures.inbox import terminal  # noqa: F401
from fixtures.server import MEMBER_A, MEMBER_B, MEMBER_NEW, FakeServer, server  # noqa: F401
from fixtures.sessions import env, fake  # noqa: F401


@pytest.fixture
def world(env, server, monkeypatch):  # noqa: F811
    """Member A (@avery) is in `alpha` (owner) and `beta` (member, sharing ask off); B (@rowan) is in `alpha`; `gamma`
    is a request group nobody of them is in; `delta` a private group."""
    monkeypatch.delenv("GEMINI_CLI", raising=False)
    for k in ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_TOOL_CALL_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    server.profile_of(MEMBER_A).update({"handle": "avery", "display_name": "Avery Sample"})
    server.profile_of(MEMBER_B).update({"handle": "rowan", "display_name": "Rowan Example",
                                        "bio": "Builds synthetic retry queues"})
    server.profile_of(MEMBER_NEW).update({"handle": "sam", "display_name": "Sam Placeholder"})
    server.g.add("alpha", "Alpha Builders", "request", "We build synthetic evaluation harnesses.",
                 {MEMBER_A: "owner", MEMBER_B: "member"})
    server.g.add("beta", "Beta Circle", "open", "An open synthetic circle.", {MEMBER_A: ("member", "auto")})
    server.g.add("gamma", "Gamma Lab", "request", "Ask to join the synthetic lab.", {MEMBER_B: "owner"})
    server.g.add("delta", "Delta Private", "invite", "Private synthetic group.", {MEMBER_B: "owner"})
    return server
