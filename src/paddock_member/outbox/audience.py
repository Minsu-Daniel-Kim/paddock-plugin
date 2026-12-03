"""The groups a draft may be shared with (its audience), from `GET /v1/groups/mine`.

- default audience: the member's groups whose sharing is `auto` (what the server would choose without a list);
- `ask` groups: left out of the default; `paddock outbox list` names them so the member can add them on purpose;
- `--groups a,b`: exactly those of the member's groups, by slug.

The approval binds the groups' IDs (`store.audience_hash`). When the server's list carries no usable ID for a group, no
audience can be bound and nothing is approved.
"""

from __future__ import annotations

import re

__all__ = ["Groups", "fetch", "is_slug", "parse_slugs"]

_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MODES = ("auto", "ask", "off")


class Groups:
    """The member's active groups: slug -> (group_id or None, sharing mode)."""

    def __init__(self, rows: list[tuple[str, str | None, str]]):
        self.rows = rows
        self.by_slug = {slug: (gid, mode) for slug, gid, mode in rows}

    @property
    def ids_known(self) -> bool:
        return all(gid is not None for _, gid, _ in self.rows)

    def default(self) -> tuple[list[str], list[str]] | None:
        """(sorted IDs, slugs) of the `auto` groups, or None when an ID is missing."""
        if not self.ids_known:
            return None
        picked = [(gid, slug) for slug, gid, mode in self.rows if mode == "auto"]
        return sorted(g for g, _ in picked), sorted(s for _, s in picked)

    def ask(self) -> list[str]:
        return sorted(slug for slug, _, mode in self.rows if mode == "ask")

    def resolve(self, slugs: list[str]) -> tuple[tuple[list[str], list[str]] | None, str | None]:
        """((sorted IDs, slugs), None) for these groups, or (None, why): `unknown_group` (not one of the member's
        active groups) or `no_group_ids` (the server gave no ID to bind)."""
        out = []
        for slug in slugs:
            if slug not in self.by_slug:
                return None, "unknown_group"
            gid = self.by_slug[slug][0]
            if gid is None:
                return None, "no_group_ids"
            out.append((gid, slug))
        return (sorted(g for g, _ in out), sorted(s for _, s in out)), None


def is_slug(value: object) -> bool:
    """A group slug as the server sends it (`none` included: only the command line gives `none` a meaning)."""
    return isinstance(value, str) and _SLUG.fullmatch(value) is not None


def parse_slugs(raw: str | None) -> list[str] | None:
    """`a,b` -> ["a", "b"] (lower case, `@` dropped, no duplicates); None for anything malformed. An empty list
    means no group at all (only the member sees the card)."""
    if raw is None:
        return None
    text = raw.strip()
    if text in ("", "none", "-"):
        return []
    out: list[str] = []
    for part in text.split(","):
        slug = part.strip().lstrip("@").lower()
        if not _SLUG.fullmatch(slug):
            return None
        if slug not in out:
            out.append(slug)
    return out


def from_response(doc: object) -> Groups | None:
    data = doc.get("data") if isinstance(doc, dict) else None
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return None
    rows = []
    for g in groups:
        if not isinstance(g, dict) or not isinstance(g.get("slug"), str) or not _SLUG.fullmatch(g["slug"]):
            continue
        gid = g.get("group_id")
        gid = gid.lower() if isinstance(gid, str) and _UUID.fullmatch(gid.lower()) else None
        mode = g.get("sharing_mode") if g.get("sharing_mode") in MODES else "off"
        rows.append((g["slug"], gid, mode))
    return Groups(rows)


def fetch(api) -> tuple[Groups | None, str | None]:  # noqa: ANN001  api.Api
    """(the member's groups, None) or (None, why): `login_required` | `server_unreachable` | `bad_response`."""
    from ..api import ApiError
    try:
        doc = api.groups_mine()
    except ApiError as e:
        return None, "login_required" if e.kind in ("no_token", "unauthenticated") else "server_unreachable"
    groups = from_response(doc)
    return (groups, None) if groups is not None else (None, "bad_response")
