"""Fixtures for every client test."""
import pytest


@pytest.fixture(autouse=True)
def fresh_request_identity():
    """Each test starts as a new `paddock` process does: no request made yet in this thread, so no token fingerprint
    is carried over to the inbox copies a test writes (`api.last_request_token_fp`, `inbox/store.py`)."""
    from paddock_member import api
    api._this_thread.token_fp = None
    yield
    api._this_thread.token_fp = None
