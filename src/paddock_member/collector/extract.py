"""Model calls for the session note and batch steps, through each agent's own headless CLI on the member's own
subscription. No other model route exists in this package.

Every call:
- argv is a fixed list (shell=False); the prompt goes on stdin (agy: argument).
- runs in config.extract_cwd() (inside the data directory, which the collector never collects);
- gets a minimal environment plus PADDOCK_COLLECTOR=1 (our hooks do nothing under it) and
  CLAUDE_CODE_SKIP_PROMPT_HISTORY=1; the member's PATH, HOME and locale only. Orca/plugin variables are
  not passed on.
- uses the flags that stop the run from saving a session, loading user hooks/plugins/MCP, or using tools
  (each flag checked against the agent's official docs and by running it; tests/collector/test_extract_argv.py
  locks the exact argv and environment).
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile

from . import config

_KEEP_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "SHELL", "TERM")


class ExtractError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(kind)
        self.kind = kind          # auth | limit | timeout | error | bad_output | missing | unsupported
        self.detail = detail[:200]


def child_env() -> dict:
    env = {k: os.environ[k] for k in _KEEP_ENV if k in os.environ}
    env[config.EXTRACTOR_ENV] = "1"
    env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
    return env


_CONV_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def forget_agy(conversation_id) -> bool:
    """agy -p always saves the conversation (observed, agy 1.5.21; no flag turns it off). Delete exactly the
    conversation this extraction created, with Antigravity's own command. The id comes from agy's JSON output."""
    if not isinstance(conversation_id, str) or not _CONV_ID.match(conversation_id):
        return False
    try:
        cp = subprocess.run(["agy", "conversations", "clean", "--yes", conversation_id], capture_output=True,
                            text=True, timeout=60, cwd=config.extract_cwd(), env=child_env())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return cp.returncode == 0


def classify(text: str) -> str:
    t = text.lower()
    if re.search(r"no longer supported|migrate to the antigravity", t):
        return "unsupported"     # observed: Gemini CLI on an individual Code Assist account (2026-12-02)
    if re.search(r"not logged in|log ?in|authenticat|unauthori[sz]ed|\b401\b|credential|api key", t):
        return "auth"
    if re.search(r"rate.?limit|usage limit|quota|\b429\b|limit reached|too many requests|overloaded", t):
        return "limit"
    return "error"


def _json_from_text(text: str) -> dict:
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ExtractError("bad_output", "no JSON object")
    try:
        obj = json.loads(text[start:end + 1])
    except ValueError:
        raise ExtractError("bad_output", "invalid JSON") from None
    if not isinstance(obj, dict):
        raise ExtractError("bad_output", "not an object")
    return obj


def argv_for(runner: str, model: str | None, schema: dict, prompt: str, tmpdir: str) -> tuple[list, str | None, str | None]:
    """(argv, stdin text, output file). Exposed so tests check the exact argv."""
    schema_json = json.dumps(schema)
    if runner == "claude":
        argv = ["claude", "-p", "--safe-mode", "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config",
                "--disable-slash-commands", "--tools", "", "--output-format", "json",
                "--json-schema", schema_json]
        if model:
            argv += ["--model", model]
        return argv, prompt, None
    if runner == "codex":
        sp = os.path.join(tmpdir, "schema.json")
        out = os.path.join(tmpdir, "last.json")
        with open(sp, "w", encoding="utf-8") as f:
            f.write(schema_json)
        argv = ["codex", "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--disable", "hooks",
                "--disable", "plugins", "--disable", "apps", "--skip-git-repo-check",
                "-s", "read-only", "-C", config.extract_cwd(), "--output-schema", sp, "-o", out]
        if model:
            argv += ["-m", model]
        return argv + ["-"], prompt, out
    if runner == "agy":
        argv = ["agy", "-p", prompt, "--output-format", "json", "--json-schema", schema_json,
                "--disable-slash-commands", "--mode", "plan"]
        if model:
            argv += ["--model", model]
        return argv, None, None
    raise ExtractError("missing", f"unknown runner {runner}")


def _run_group(argv, stdin, timeout, cwd, env) -> subprocess.CompletedProcess:
    """subprocess.run in its own process group, so a timeout kills the whole tree (observed: a
    timed-out child keep its request open, orphaned to launchd)."""
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         cwd=cwd, env=env, shell=False, start_new_session=True)
    try:
        out, err = p.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        raise
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


def call(runner: str, prompt: str, schema: dict, model: str | None = None,
         timeout: int = config.CLI_TIMEOUT_SECONDS) -> dict:
    """Run one extraction. Returns the parsed object (validate() checks it against the schema)."""
    with tempfile.TemporaryDirectory(dir=config.extract_cwd()) as tmpdir:
        argv, stdin, outfile = argv_for(runner, model, schema, prompt, tmpdir)
        try:
            cp = _run_group(argv, stdin, timeout, config.extract_cwd(), child_env())
        except FileNotFoundError:
            raise ExtractError("missing", argv[0]) from None
        except subprocess.TimeoutExpired:
            raise ExtractError("timeout") from None
        if runner == "agy" and cp.returncode != 0:
            try:
                forget_agy(json.loads(cp.stdout).get("conversation_id"))
            except (ValueError, AttributeError):
                pass
        if cp.returncode != 0:
            raise ExtractError(classify(cp.stderr + "\n" + cp.stdout[-2000:]), f"exit {cp.returncode}")
        if runner == "claude":
            env = _json_from_text(cp.stdout)
            if env.get("is_error"):
                raise ExtractError(classify(str(env.get("result", ""))), "is_error")
            obj = env.get("structured_output")
            if not isinstance(obj, dict):
                obj = _json_from_text(str(env.get("result") or ""))
            return obj
        if runner == "codex":
            try:
                text = open(outfile, encoding="utf-8").read()
            except OSError:
                raise ExtractError("bad_output", "no output file") from None
            return _json_from_text(text)
        if runner == "agy":
            env = _json_from_text(cp.stdout)
            forget_agy(env.get("conversation_id"))
            obj = env.get("structured_output")
            if not isinstance(obj, dict):
                obj = _json_from_text(str(env.get("response") or ""))
            return obj
    raise ExtractError("missing", runner)


# --------------------------------------------------------------------------- validation

def clip(text: str, n: int) -> str:
    """Cut to at most n characters at a word boundary, marked with an ellipsis (never mid-word)."""
    if len(text) <= n:
        return text
    cut = text[: n - 1]
    sp = cut.rfind(" ")
    if sp >= n // 2:
        cut = cut[:sp]
    return cut.rstrip(" ,;:") + "…"


def _check(obj, schema: dict, path: str = "$"):
    """Small JSON Schema subset: type, enum, required, properties, items, maxItems. Strings over maxLength
    are clipped at a word boundary. Raises ExtractError('bad_output') on a violation."""
    t = schema.get("type")
    types = t if isinstance(t, list) else [t] if t else []
    pymap = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
             "null": type(None), "boolean": bool}
    if types and not any(isinstance(obj, pymap[x]) and not (x in ("integer", "number") and isinstance(obj, bool))
                         for x in types):
        raise ExtractError("bad_output", f"{path}: type")
    if "enum" in schema and obj not in schema["enum"]:
        raise ExtractError("bad_output", f"{path}: enum")
    if isinstance(obj, str) and "maxLength" in schema and len(obj) > schema["maxLength"]:
        return clip(obj, schema["maxLength"])
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            if k not in obj:
                raise ExtractError("bad_output", f"{path}.{k}: missing")
        props = schema.get("properties", {})
        return {k: _check(v, props[k], f"{path}.{k}") for k, v in obj.items() if k in props}
    if isinstance(obj, list):
        items = schema.get("items", {})
        out = [_check(v, items, f"{path}[]") for v in obj]
        return out[: schema.get("maxItems", len(out))]
    return obj


def validate(obj: dict, schema: dict) -> dict:
    return _check(obj, schema)
