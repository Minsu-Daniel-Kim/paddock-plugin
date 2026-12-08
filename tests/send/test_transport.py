"""MBR-13: the sending path (member-agent §13.5): one network module, a pinned origin, no redirects, no secrets."""
import ast
import os
import pathlib

import pytest

from fixtures.server import FakeServer
from fixtures.sessions import TOKEN_A, approve_without_sending, off, queue_request
from paddock_member import api, cli, wording
from paddock_member import config as member_config
from paddock_member.outbox import send, store

SRC = pathlib.Path(api.__file__).resolve().parent
NETWORK = {"urllib", "http", "socket", "ssl", "requests", "httpx", "httpx2", "urllib3", "aiohttp", "ftplib",
           "smtplib", "telnetlib", "xmlrpc", "websocket", "websockets", "asyncio"}
# urllib.parse only parses strings (no I/O); auth/keychain.py (M4-11) uses it for the origin host. Every other urllib
# submodule, and a bare `import urllib`, counts as network.
PARSING_ONLY = {"urllib.parse"}
GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"          # synthetic, built at runtime


def _imports(path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in (
                "import_module", "__import__") and node.args and isinstance(node.args[0], ast.Constant):
            yield str(node.args[0].value)


def test_MBR_13_network_only_in_api():
    """MBR-13: urllib, http.client, socket, ssl (and any other network library) are imported only by api.py."""
    offenders = {}
    for f in SRC.rglob("*.py"):
        bad = [m for m in _imports(f) if m.split(".")[0] in NETWORK and m not in PARSING_ONLY]
        if bad and f.name != "api.py":
            offenders[str(f.relative_to(SRC))] = bad
    assert offenders == {}
    assert {m.split(".")[0] for m in _imports(SRC / "api.py")} & NETWORK == {"http", "ssl", "urllib"}


def test_MBR_13_origin_pinned_in_release_build(env, monkeypatch):
    """MBR-13: a release build ignores PADDOCK_API_URL and the config file's api_url; the pinned origin is https.
    The token is asked for that origin only."""
    monkeypatch.setattr(api, "BUILD", "release")
    monkeypatch.setenv("PADDOCK_API_URL", "https://evil.example.com")
    member_config.write_json_atomic(member_config.config_path(), {"schema": 1, "api_url": "http://127.0.0.1:9"})
    assert api.api_origin() == api.RELEASE_ORIGIN and api.RELEASE_ORIGIN.startswith("https://")
    a = api.Api()
    assert a.origin == api.RELEASE_ORIGIN
    a.current_token_fp()
    assert env.auth.reads == [api.RELEASE_ORIGIN]
    monkeypatch.setattr(api, "BUILD", "dev")                    # a development build reads them
    assert api.api_origin() == "https://evil.example.com"
    monkeypatch.setenv("PADDOCK_API_URL", "http://evil.example.com")
    with pytest.raises(api.ApiError):                           # plain http only to the loopback address
        api.api_origin()


@pytest.mark.parametrize("target", ["other_host", "plain_http"])
def test_MBR_13_redirect_refused_no_auth_forwarded(env, server, monkeypatch, target):
    """MBR-13: a 302 to another origin or to http fails the request; the redirect target receives nothing, in
    particular no Authorization header; the approved draft stays unsent."""
    other = FakeServer()
    try:
        monkeypatch.chdir(env.project)
        ref = queue_request(monkeypatch)                 # queued (and its groups asked) before the redirects start
        server.redirect_to = other.url if target == "other_host" else other.url.replace("127.0.0.1", "localhost")
        with pytest.raises(api.ApiError) as e:
            api.Api().me()
        assert e.value.kind == "redirect" and e.value.status == 302
        results, _ = send.approve([ref])
        assert results[0][1] == "server_unreachable"
        assert other.requests == []
        assert all(r["headers"].get("authorization") == f"Bearer {TOKEN_A}" for r in server.requests)
        assert store.load(ref.split("@")[0])["state"] == "pending"
    finally:
        other.stop()


def test_MBR_13_offline_is_only_not_delivered(env, server, monkeypatch):
    """MBR-13 (M11-18): only a request that never reached the server (connection refused, TLS refused) is marked
    `offline` for the sandbox hint; a redirect, any 4xx or 5xx answer, and a POST whose answer was lost (it may have
    arrived: `unknown_result`) are not."""
    def kind(call):
        api.reset_offline()
        with pytest.raises(api.ApiError) as e:
            call()
        return e.value.kind, api.offline_seen()

    server.redirect_to = "https://elsewhere.invalid"
    assert kind(api.Api().me) == ("redirect", False)
    server.redirect_to = None
    for status, expected in ((403, "forbidden"), (404, "not_found"), (500, "unavailable"), (503, "unavailable")):
        server.raw_error = (status, {"error": {"code": "synthetic"}})
        assert kind(api.Api().me) == (expected, False)
    server.raw_error = None
    server.lose_next_response = True
    assert kind(lambda: api.Api().contribute({"schema": 1})) == ("unknown_result", False)
    tls = FakeServer(https=True)                          # its certificate is not trusted here: the handshake fails
    try:
        monkeypatch.setenv("PADDOCK_API_URL", tls.url)
        assert kind(api.Api().me) == ("offline", True)
    finally:
        tls.stop()
    server.go_offline()
    monkeypatch.setenv("PADDOCK_API_URL", server.url)
    assert kind(api.Api().me) == ("offline", True)
    api.reset_offline()


def test_MBR_13_secret_draft_not_sent(env, server, monkeypatch, capsys):
    """MBR-13: a fake key is refused when queued, refused when approved, and blocked right before sending even for a
    draft that was approved with that content (scanner run again before every request)."""
    monkeypatch.chdir(env.project)
    with pytest.raises(AssertionError):
        queue_request(monkeypatch, description=f"Rotate {GH} after the incident")
    ref = queue_request(monkeypatch)
    did = ref.split("@")[0]
    d = store.load(did)
    d["contribute_context"]["evidence"][0]["summary"] = f"token {GH}"
    store.save(d)
    results, _ = send.approve([store.ref(d, [])])
    assert results[0][1] == "blocked"
    d = store.load(did)                                        # as if approved by an older build without the check
    d["approval"] = {"content_hash": store.content_hash(d["contribute_context"]), "api_origin": server.url,
                     "member_id": None, "token_fp": api.token_fingerprint(TOKEN_A), "approved_at": 0, "by": "member"}
    d["state"] = "approved"
    store.save(d)
    send.send_due()
    assert server.contribution_posts() == [] and store.load(did)["state"] == "blocked"
    assert GH not in str(store.load(did)["reason"])


def test_MBR_13_me_and_retract_work_in_an_off_folder(env, server, monkeypatch, capsys):
    """MBR-13 / SEC-04 O-3: `me` and `retract` send no project content and work inside an off folder, where
    `contribute` refuses. Headers name this client and the source agent; no token is printed."""
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    assert cli.main(["outbox", "approve", ref]) == 0
    cid = store.load(ref.split("@")[0])["result"]["contribution_id"]
    off(env, env.project)
    capsys.readouterr()
    assert cli.main(["me", "--format", "json"]) == 0
    assert cid in capsys.readouterr().out
    assert cli.main(["retract", cid]) == 0 and "retracted" in capsys.readouterr().out
    assert cli.main(["contribute", "--input", os.devnull]) == 3
    last = server.requests[-1]
    assert last["path"] == f"/v1/contributions/{cid}/retract" and "idempotency_key" in last["body"]
    assert last["headers"]["x-paddock-client"].startswith("paddock_member/")
    assert TOKEN_A not in capsys.readouterr().out


def test_MBR_13_not_logged_in_sends_nothing(env, server, monkeypatch, capsys):
    monkeypatch.chdir(env.project)
    ref = queue_request(monkeypatch)
    env.auth.token = None
    before = len(server.requests)
    assert cli.main(["outbox", "approve", ref]) == 1
    assert wording.LOGIN_NEEDED in capsys.readouterr().out and server.requests[before:] == []


def test_MBR_13_request_keeps_only_contract_fields(env, server, monkeypatch, capsys):
    """Fresh-session trust review (M4-12): fields outside contribute_context v1 that an agent adds to the JSON are
    not queued or sent, so the text `outbox list` shows is everything that carries content."""
    import io
    import json
    import sys
    monkeypatch.chdir(env.project)
    body = {"scope": {"sharing_category": "interests", "extra": "HIDDEN-1"}, "hidden": "HIDDEN-2",
            "proposals": [{"proposal_id": "p1", "predicate": "EXPLORING", "note": "HIDDEN-3",
                           "object": {"new": {"type": "Topic", "label": "CRDT merge", "x": "HIDDEN-4"}},
                           "evidence_ids": ["e1"]}],
            "evidence": [{"evidence_id": "e1", "summary": "asked to share", "meta": "HIDDEN-5"}]}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(body)))
    assert cli.main(["contribute", "--input", "-"]) == 0
    [d] = store.all_drafts()
    assert "HIDDEN" not in json.dumps(d["contribute_context"])


CARD = {"category": "solved", "label": "Webhook retry storms", "project": "Webhook delivery service",
        "context": "Part of a webhook delivery service that must not flood slow receivers.",
        "what": "Retry storms sent duplicate deliveries when a receiver slowed down.",
        "how": "Exponential backoff with jitter and an idempotency key per event.",
        "status": "solved", "talk_to_me_if": "you run webhooks and see retry storms", "public_url": None,
        "evidence_summary": "The member asked to share how they fixed retry storms."}


def test_request_card_looks_like_a_collector_card(env, server, monkeypatch, capsys):
    """M4-12 (card-v2): a card the member asks to share is built by the collector's own code, so its description has
    the same fixed layout as an automatic draft, and it is queued like any draft."""
    import io
    import json
    import sys
    from paddock_member.collector import batch, prompts
    monkeypatch.chdir(env.project)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(CARD)))
    assert cli.main(["contribute", "--input", "-", "--agent", "codex"]) == 0
    [d] = store.all_drafts()
    new = d["contribute_context"]["proposals"][0]["object"]["new"]
    expected = batch.card_to_draft(dict(CARD, predicate="SOLVED", object_type="Question", lang="en"))["body"]
    assert "description" not in new and expected.startswith("Project: Webhook delivery service\nContext: ")
    assert d["contribute_context"]["post"]["body"] == expected     # a card written before card-v4 (`what`) still fits
    assert d["state"] == "pending" and d["source_agent"] == "codex" and "card" not in d["contribute_context"]
    assert d["contribute_context"]["evidence"][0]["source"]["ref"].startswith("codex:")
    assert prompts.PROMPT_VERSION not in json.dumps(d["contribute_context"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(dict(CARD, status="maybe"))))
    assert cli.main(["contribute", "--input", "-"]) == 2
