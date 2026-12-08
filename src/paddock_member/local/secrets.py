"""Secret scanner and redaction, on the device, always on; there is no switch to turn it off.

Pattern set v1 (`SCANNER_PATTERNS_VERSION`) is the union of two lists:
- the collector's redaction rules (vendor patterns from gitleaks config/gitleaks.toml, read 2026-12-01, plus own
  rules), used to mask a session digest before any model sees it (`redact`);
- the rules of Paddock's earlier member CLI scanner (secret_scanner:v1), copied here so that this package depends on nothing but
  the standard library.

Uses:
- `redact(text)`: every match becomes `[REDACTED:<type>]` before a digest is stored or shown to a model.
- `scan_payload(body)`: every string of a `contribute_context` body (free text, IDs, status, references) against both
  lists. Any hit blocks the request; it runs when a draft is made and again right before it is sent.
Neither returns or logs the matched value; callers only see rule names.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterator, Mapping

SCANNER_PATTERNS_VERSION = "secret_scanner:v1+p1b"

_BOUNDARY = r"(?:[`'\"\s;]|\\[nr]|$)"

# (type, pattern, group to replace: 0 = whole match, 1 = first group)
PATTERNS: list[tuple[str, "re.Pattern[str]", int]] = [
    ("openai-api-key", re.compile(
        r"\b(sk-(?:proj|svcacct|admin)-(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})T3BlbkFJ"
        r"(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})\b|sk-[a-zA-Z0-9]{20}T3BlbkFJ[a-zA-Z0-9]{20})" + _BOUNDARY), 1),
    ("anthropic-api-key", re.compile(r"\b(sk-ant-(?:api03|admin01)-[a-zA-Z0-9_\-]{93}AA)" + _BOUNDARY), 1),
    ("openrouter-api-key", re.compile(r"\bsk-or-v1-[0-9a-f]{64}\b"), 0),
    # own broad rule: any long sk- / sk_ key
    ("sk-prefixed-key", re.compile(r"\bsk[-_][A-Za-z0-9_-]{20,}"), 0),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9a-zA-Z]{36}"), 0),
    ("github-fine-grained-pat", re.compile(r"github_pat_\w{82}"), 0),
    ("aws-access-key", re.compile(r"\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b"), 1),
    ("slack-bot-token", re.compile(r"xoxb-[0-9]{10,13}-[0-9]{10,13}[a-zA-Z0-9-]*"), 0),
    ("slack-user-token", re.compile(r"xox[pe](?:-[0-9]{10,13}){3}-[a-zA-Z0-9-]{28,34}"), 0),
    ("slack-app-token", re.compile(r"(?i)xapp-\d-[A-Z0-9]+-\d+-[a-z0-9]+"), 0),
    ("slack-webhook-url", re.compile(
        r"(?:https?://)?hooks.slack.com/(?:services|workflows|triggers)/[A-Za-z0-9+/]{43,56}"), 0),
    ("stripe-key", re.compile(r"\b((?:sk|rk)_(?:test|live|prod)_[a-zA-Z0-9]{10,99})" + _BOUNDARY), 1),
    ("google-api-key", re.compile(r"\b(AIza[\w-]{35})" + _BOUNDARY), 1),
    # gitleaks private-key, widened so the whole PEM block is removed, not only the BEGIN line
    ("private-key", re.compile(
        r"(?is)-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END[ A-Z0-9_-]{0,100}-----|$)"), 0),
    ("jwt", re.compile(
        r"\b(ey[a-zA-Z0-9]{17,}\.ey[a-zA-Z0-9/\\_-]{17,}\.(?:[a-zA-Z0-9/\\_-]{10,}={0,2})?)" + _BOUNDARY), 1),
    # own rule: password inside a connection string (scheme://user:password@host); only the password goes
    ("connection-string-password", re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@'\"]+:([^\s@/'\"]+)@"), 1),
]

# .env style KEY=value. Redacted when the key names a secret-like thing or the value is high-entropy.
_ENV_ASSIGNMENT = re.compile(r"(?:^|(?<=\s))(?:export\s+)?([A-Za-z_][A-Za-z0-9_]{2,})\s*=\s*([^\s=]{4,})")
_SENSITIVE_KEY = re.compile(r"KEY|SECRET|TOKEN|PASS|PWD|AUTH|CRED|DSN|URL|COOKIE|PRIVATE", re.IGNORECASE)
# "/" left out so file paths are not one long token; "." left out so dotted names split.
_TOKEN_RE = re.compile(r"[A-Za-z0-9+=_\-]{32,}")
_PLACEHOLDER = re.compile(r"\[REDACTED:[a-z-]+\]")


def _shannon(s: str) -> float:
    counts: dict[str, int] = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in counts.values())


def _is_high_entropy(tok: str) -> bool:
    """Mixed upper, lower and digits with high entropy. Hex digests and UUIDs have no upper case: pass."""
    return bool(re.search(r"[A-Z]", tok) and re.search(r"[a-z]", tok) and re.search(r"[0-9]", tok)
                and _shannon(tok) >= 4.2)


def redact(text: str) -> tuple[str, list[str]]:
    """Replace every secret-looking value with [REDACTED:<type>]. Returns (text, types found)."""
    if not text:
        return text, []
    found: list[str] = []

    for name, rx, grp in PATTERNS:
        def _sub(m: "re.Match[str]", name=name, grp=grp) -> str:
            found.append(name)
            if grp == 0:
                return f"[REDACTED:{name}]"
            s, e = m.span(grp)
            ms, me = m.span(0)
            return m.group(0)[: s - ms] + f"[REDACTED:{name}]" + m.group(0)[e - ms:]
        text = rx.sub(_sub, text)

    def _env(m: "re.Match[str]") -> str:
        key, value = m.group(1), m.group(2)
        if _PLACEHOLDER.search(value):
            return m.group(0)
        if _SENSITIVE_KEY.search(key) or any(_is_high_entropy(t) for t in _TOKEN_RE.findall(value)):
            found.append("env-assignment")
            return m.group(0)[: m.start(2) - m.start(0)] + "[REDACTED:env-assignment]"
        return m.group(0)
    text = _ENV_ASSIGNMENT.sub(_env, text)

    def _ent(m: "re.Match[str]") -> str:
        tok = m.group(0)
        if "REDACTED" in tok or not _is_high_entropy(tok):
            return tok
        found.append("high-entropy-string")
        return "[REDACTED:high-entropy-string]"
    text = _TOKEN_RE.sub(_ent, text)
    return text, found


def scan(text: str) -> list[str]:
    """Names of the patterns that match. Never returns the matched text. Placeholders do not match."""
    if not text:
        return []
    _, found = redact(text)
    return sorted(set(found))


# --------------------------------------------------------------------------- server scanner rules (secret_scanner:v1)

_SERVER_RULES: tuple[tuple[str, "re.Pattern[str]"], ...] = (
    ("pem_private_key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("api_key_sk", re.compile(r"(?<![A-Za-z0-9])sk-(?:[A-Za-z0-9]+-)*[A-Za-z0-9_\-]{20,}")),
    ("github_token", re.compile(r"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("aws_access_key", re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])")),
    ("slack_token", re.compile(r"(?<![A-Za-z0-9])xox[abposr]-[A-Za-z0-9-]{10,}")),
    ("stripe_key", re.compile(r"(?<![A-Za-z0-9])(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}")),
    ("google_api_key", re.compile(r"(?<![A-Za-z0-9])AIza[0-9A-Za-z_\-]{35}")),
    ("jwt", re.compile(r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}")),
    ("connection_string_password", re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s:/@]+:[^\s@/]+@")),
    ("dotenv_secret", re.compile(
        r"(?<![A-Za-z0-9_])[A-Z_][A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY"
        r"|CREDENTIALS?)[A-Z0-9_]*\s*=\s*['\"]?[^\s'\"]{4,}")),
    ("url_credential_param", re.compile(
        r"[?&;](?:access_token|refresh_token|id_token|token|api_key|apikey|key|secret|client_secret|password|passwd"
        r"|auth|sig|signature|x-amz-signature)=[^&#\s]{6,}", re.IGNORECASE)),
)
_ENTROPY_CANDIDATE = re.compile(r"[A-Za-z0-9+/=_\-]{24,}")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX = re.compile(r"^[0-9a-fA-F]+$")


def _server_high_entropy(text: str) -> bool:
    for match in _ENTROPY_CANDIDATE.finditer(text):
        token = match.group(0).strip("-_=")
        if len(token) < 24 or _UUID.match(token) or (_HEX.match(token) and len(token) <= 40):
            continue
        classes = sum(bool(re.search(p, token)) for p in ("[a-z]", "[A-Z]", "[0-9]"))
        counts = Counter(token)
        entropy = -sum(c / len(token) * math.log2(c / len(token)) for c in counts.values())
        if classes >= 2 and entropy >= 4.0:
            return True
    return False


def _server_rules(text: str) -> list[str]:
    found = [name for name, pattern in _SERVER_RULES if pattern.search(text)]
    if _server_high_entropy(text):
        found.append("high_entropy")
    return found


def free_text_fields(body: Mapping) -> Iterator[tuple[str, str]]:
    """`(field path, text)` for every free-text field of a contribute_context body:
    labels, aliases, descriptions, evidence summaries, `source.ref`, the post body. IDs and enums are not scanned."""
    for i, proposal in enumerate(body.get("proposals") or []):
        obj = (proposal or {}).get("object") if isinstance(proposal, Mapping) else None
        new = obj.get("new") if isinstance(obj, Mapping) else None
        if isinstance(new, Mapping):
            if isinstance(new.get("label"), str):
                yield f"proposals[{i}].object.new.label", new["label"]
            for j, alias in enumerate(new.get("aliases") or []):
                if isinstance(alias, str):
                    yield f"proposals[{i}].object.new.aliases[{j}]", alias
            if isinstance(new.get("description"), str):
                yield f"proposals[{i}].object.new.description", new["description"]
    for i, evidence in enumerate(body.get("evidence") or []):
        if not isinstance(evidence, Mapping):
            continue
        if isinstance(evidence.get("summary"), str):
            yield f"evidence[{i}].summary", evidence["summary"]
        source = evidence.get("source")
        if isinstance(source, Mapping) and isinstance(source.get("ref"), str):
            yield f"evidence[{i}].source.ref", source["ref"]
    post = body.get("post")
    if isinstance(post, Mapping) and isinstance(post.get("body"), str):
        yield "post.body", post["body"]


def free_text(body: Mapping) -> str:
    return "\n".join(text for _, text in free_text_fields(body))


def scan_text(text: str) -> list[str]:
    """Rule names that match one free text, from both lists (the same check `scan_payload` makes on a card). Empty =
    clean. Used for every other text that leaves this Mac: `paddock ask`, questions, answers, insight cards and the
    public channel search."""
    if not text:
        return []
    return sorted(set(scan(text)) | set(_server_rules(text)))


def redact_text(text: str) -> str:
    """`text` with every part either list matches replaced: `redact` first, then each server rule's whole match (and
    each high-entropy token the server rules flag) becomes `[REDACTED:<rule>]`, repeated until nothing changes (at
    most three passes). Used where text goes back to a model (the collector's repair and rewrite requests); the caller
    still runs `scan_text` on the result and drops the text on any remaining hit."""
    if not text:
        return text
    for _ in range(3):
        before = text
        text, _found = redact(text)
        for name, pattern in _SERVER_RULES:
            text = pattern.sub(f"[REDACTED:{name}]", text)

        def _ent(m: "re.Match[str]") -> str:
            return "[REDACTED:high_entropy]" if _server_high_entropy(m.group(0)) else m.group(0)
        text = _ENTROPY_CANDIDATE.sub(_ent, text)
        if text == before:
            break
    return text


def string_values(value) -> Iterator[str]:  # noqa: ANN001
    """Every string anywhere in a body (free text, IDs, enums, references, status, dates): all of it is caller-supplied
    or derived from caller input, and all of it leaves this Mac."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from string_values(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from string_values(v)


def scan_payload(body: Mapping) -> list[str]:
    """Rule names that match any string field of the body (free text and every identifier, status or reference), from
    both lists. Empty = clean."""
    hits: set[str] = set()
    for text in string_values(body):
        hits.update(scan(text))
        hits.update(_server_rules(text))
    return sorted(hits)
