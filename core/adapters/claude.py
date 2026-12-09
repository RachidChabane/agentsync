"""Claude Code adapter. ~/.claude/{CLAUDE.md, settings.json, mcp-servers.json}.
User-scope MCP lives in the stateful ~/.claude.json (can't be symlinked) → an artifact
file plus a CliMcp target that imports it via the `claude` CLI.

Auto memory: one directory per repository, ~/.claude/projects/<slug>/memory/, where
<slug> is the repository path with every non-alphanumeric character turned into `-`.
MEMORY.md indexes the notes one per line; each note is its own markdown file."""
from __future__ import annotations

import re
from pathlib import Path

from . import MEMORY_HOOK, Adapter, session_start_context
from ..memory import PROJECT_SCOPE, NoteStore
from ..targets import CliMcp, File, HookSpec, Json, Merge
from ..util import Ctx, dump

MEMORY_INDEX = "MEMORY.md"


def project_slug(root: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(root))


def mcp_entry(s: dict) -> dict:
    if s["transport"] == "http":
        out = {"type": "http", "url": s["url"]}
        if "auth" in s and "headersHelper" in s["auth"]:
            out["headersHelper"] = s["auth"]["headersHelper"]
        return out
    return {"type": "stdio", "command": s["command"], "args": s["args"], "env": {}}


class Claude(Adapter):
    name = "claude"

    def capabilities(self) -> set:
        return {"instructions", "skills", "mcp", "enforcement", "memory", "project"}

    def memory_stores(self, home: Path, roots: list) -> list:
        dirs = (home / ".claude" / "projects" / project_slug(r) / "memory" for r in roots)
        return [NoteStore(self.name, PROJECT_SCOPE, d, MEMORY_INDEX) for d in dirs if d.is_dir()]

    def memory_reply(self, text: str) -> str:
        return session_start_context(text)

    def project_targets(self, ctx: Ctx) -> list:
        # Committed, team-shared: CLAUDE.md + .mcp.json (Claude's project-MCP standard).
        # Teammates get env-based headers, not this machine's headersHelper; enforcement
        # stays user-scope — the $HOME hooks already gate every repo.
        def entry(s):
            if s["transport"] == "http":
                out = {"type": "http", "url": s["url"]}
                if "auth" in s and "env" in s["auth"]:
                    out["headers"] = {s["auth"]["header"]: "${%s}" % s["auth"]["env"]}
                return out
            return {"type": "stdio", "command": s["command"], "args": s["args"], "env": {}}
        return [
            File(ctx.root / "CLAUDE.md", self._instructions_text(ctx), "instructions"),
            Merge(ctx.root / ".mcp.json",
                  owned=[(("mcpServers",), {n: entry(s) for n, s in ctx.servers.items()})],
                  hooks=[], label="mcp"),
        ]

    def targets(self, ctx: Ctx) -> list:
        base = ctx.root / ".claude"
        servers = {n: mcp_entry(s) for n, s in ctx.servers.items()}
        overrides = {s: t for s, t in ctx.tiers_for(self.name).items() if t != "on"}  # 'on' = omit
        nudge = str(ctx.enforce_dir / "session-nudge.sh")
        guard = str(ctx.enforce_dir / "guard-commit.sh")
        extra_owned, extra_hooks = self._passthrough(ctx)
        hooks = [HookSpec("SessionStart", f'"{nudge}" || true', "session-nudge.sh"),
                 HookSpec("PreToolUse", f'"{guard}"', "guard-commit.sh", matcher="Bash")] \
            if ctx.enforcement else []
        if ctx.memory:
            hooks.append(HookSpec("SessionStart", f"{self._memory_hook_command(ctx)} || true",
                                  MEMORY_HOOK))
        return [
            self._instructions(ctx, base / "CLAUDE.md"),
            Json(base / "mcp-servers.json", servers, "mcp"),
            Merge(base / "settings.json",
                  owned=[(("skillOverrides",), overrides)] + extra_owned,
                  hooks=hooks, extra_hooks=extra_hooks, label="settings"),
            CliMcp("claude", servers, base / ".agentsync-mcp.json",
                   add=lambda name, spec: ["mcp", "add-json", name, dump(spec).strip(), "-s", "user"],
                   remove=lambda name: ["mcp", "remove", name, "-s", "user"]),
            *self._skill_links(ctx, base / "skills"),
        ]
