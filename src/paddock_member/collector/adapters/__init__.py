"""Per-agent adapters: session store discovery, metadata peek (for the folder policy check), delta parse."""
from . import antigravity, claude_code, codex, gemini_cli

ADAPTERS = {
    claude_code.AGENT: claude_code,
    codex.AGENT: codex,
    gemini_cli.AGENT: gemini_cli,
    antigravity.AGENT: antigravity,
}

# The headless CLI that extracts notes for sessions of each agent (P-1b design 4): the session's own agent, on the
# member's own subscription, so a session's text goes only to the provider that already has it (security-data §12.6
# item 2). Gemini CLI sessions go to agy (same provider): Gemini CLI headless is refused on individual accounts
# (P-1b, Daniel 2026-12-02).
NATIVE_RUNNER = {
    claude_code.AGENT: "claude",
    codex.AGENT: "codex",
    gemini_cli.AGENT: "agy",
    antigravity.AGENT: "agy",
}
