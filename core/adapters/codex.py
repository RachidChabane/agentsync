"""Codex CLI adapter. ~/.codex/{AGENTS.md, hooks.json, skills/}.

Codex keeps its settings and MCP servers in config.toml, which a stdlib-only engine
cannot merge, so MCP servers go through `codex mcp add` (a CliMcp target) and settings
passthrough is limited to hooks. hooks.json takes Claude Code's shape: matcher groups
per event, a PreToolUse hook blocks with exit 2, a SessionStart hook adds context
through `hookSpecificOutput.additionalContext`. Codex runs a hook only once the user
has trusted it in `/hooks`. No setting hides a skill, so a hidden tier is not linked.

Memories (`[features] memories = true`): generated markdown under ~/.codex/memories_v2/
or ~/.codex/memories/, one store for every project; memory_summary.md is the summary
Codex itself loads into a new session. A home being migrated holds both directories
with the same notes, so the one updated last is read.

Codex shows the model about 2,500 tokens of a hook's context and replaces a longer one
with a preview; `additionalContextLimit` on the handler raises that for the digest."""
from __future__ import annotations

from pathlib import Path

from . import MEMORY_HOOK, Adapter, session_start_context
from ..memory import USER_SCOPE, NoteStore
from ..targets import CliMcp, HookSpec, Merge
from ..util import ConfigError, Ctx

MEMORY_DIRS = ("memories_v2", "memories")
MEMORY_SUMMARY = "memory_summary.md"
SHELL_TOOL = "^Bash$"
NO_HEADERS = "`codex mcp add` takes no request header"
DIGEST_TOKEN_LIMIT = 4000   # above the 8,000-character digest at two characters a token


def mcp_add(name: str, s: dict) -> list:
    if s["transport"] == "http":
        return ["mcp", "add", name, "--url", s["url"]]
    return ["mcp", "add", name, "--", s["command"], *s["args"]]


class Codex(Adapter):
    name = "codex"

    def capabilities(self) -> set:
        return {"instructions", "skills", "mcp", "enforcement", "memory", "project"}

    def memory_stores(self, home: Path, roots: list) -> list:
        stores = [NoteStore(self.name, USER_SCOPE, home / ".codex" / d, MEMORY_SUMMARY)
                  for d in MEMORY_DIRS if (home / ".codex" / d).is_dir()]
        return sorted(stores, key=NoteStore.updated)[-1:]

    def memory_reply(self, text: str) -> str:
        return session_start_context(text)

    def project_targets(self, ctx: Ctx) -> list:
        return [self._project_agents_md(ctx)]  # Codex reads AGENTS.md natively

    def targets(self, ctx: Ctx) -> list:
        base = ctx.root / ".codex"
        extra_owned, extra_hooks = self._passthrough(ctx)
        if extra_owned:
            keys = ", ".join(path[0] for path, _ in extra_owned)
            raise ConfigError(f"overrides.json: codex accepts only `hooks` (its other "
                              f"settings live in config.toml, which is not rendered): {keys}")
        with_auth = {n: NO_HEADERS for n, s in ctx.servers.items() if "auth" in s}
        servers = {n: s for n, s in ctx.servers.items() if n not in with_auth}
        nudge = str(ctx.enforce_dir / "session-nudge.sh")
        guard = str(ctx.enforce_dir / "guard-commit.sh")
        hooks = [HookSpec("SessionStart", f'"{nudge}" || true', "session-nudge.sh"),
                 HookSpec("PreToolUse", f'"{guard}"', "guard-commit.sh", matcher=SHELL_TOOL)] \
            if ctx.enforcement else []
        if ctx.memory:
            hooks.append(HookSpec("SessionStart", f"{self._memory_hook_command(ctx)} || true",
                                  MEMORY_HOOK,
                                  options={"additionalContextLimit": DIGEST_TOKEN_LIMIT}))
        return [
            self._instructions(ctx, base / "AGENTS.md"),
            Merge(base / "hooks.json", owned=[], hooks=hooks, extra_hooks=extra_hooks,
                  label="hooks"),
            CliMcp("codex", servers, base / ".agentsync-mcp.json", add=mcp_add,
                   remove=lambda name: ["mcp", "remove", name], unsupported=with_auth),
            *self._skill_links(ctx, base / "skills", visible_only=True),
        ]
