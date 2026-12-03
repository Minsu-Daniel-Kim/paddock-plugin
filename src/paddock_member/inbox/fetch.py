"""Talk to the Paddock inbox routes through `api.py` and keep the local files.

- `refresh` (the background collector run): only `GET /v1/inbox/summary`, which changes nothing on the server, and
  stores the count and the previews (the agent hooks ask the same route through `inbox/live.py`). Neither
  ever fetches the items: `GET /v1/inbox` presents waiting Deliveries (taking them
  out of the operator's queue) and marks items read, which must happen only when the member looks.
- `get` (`paddock inbox`, `paddock inbox respond`): the live inbox, stored as the member's last opened copy.

Not logged in, offline, a server error or a malformed answer leaves the local files as they were.
"""
from __future__ import annotations

import time

from . import store

REFRESH_SECONDS = 5 * 60      # the background run asks at most this often


def get(api) -> list[dict]:
    """Live inbox items (normalised) and the local copy updated. Raises api.ApiError."""
    from ..api import ApiError
    doc = api.inbox()
    if not isinstance(doc.get("items"), list):
        raise ApiError("bad_response")
    items = store.normalize(doc)
    store.save(items)
    return items


def refresh(api=None, now: float | None = None) -> dict:
    """Background count of new items. Never raises; returns the count or why it was skipped (no item text)."""
    now = now if now is not None else time.time()
    try:
        last = (store.load_summary() or {}).get("checked_at")
        if last is not None and 0 <= now - last < REFRESH_SECONDS:
            return {"skipped": "recent"}
        if api is None:
            from ..api import Api
            api = Api()
        from ..api import ApiError
        try:
            raw = api.inbox_summary()
        except ApiError as e:
            return {"skipped": e.kind}
        new = raw.get("new") if isinstance(raw, dict) else None
        if not isinstance(new, int) or isinstance(new, bool) or new < 0:
            return {"skipped": "bad_response"}
        store.save_summary(new, now, raw.get("items"))
        return {"new": new}
    except Exception as e:  # noqa: BLE001  the inbox never stops a collector run
        return {"skipped": type(e).__name__}
