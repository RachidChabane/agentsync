"""GitHub Copilot CLI adapter. ~/.copilot/{copilot-instructions.md, mcp-config.json,
settings.json}. Fail-closed harness; the nudge runs on userPromptSubmitted.

Copilot Memory is stored by GitHub's service, not on disk, so this harness declares no
memory store: it is told what the others remember (a sessionStart hook whose stdout
`{"additionalContext": ...}` joins the session) but has nothing local to share."""
from __future__ import annotations

import json

from . import MEMORY_HOOK, Adapter
from ..targets import HookSpec, Json, Merge
from ..util import Ctx, HIDDEN_TIERS


def mcp_entry(s: dict) -> dict:
    if s["transport"] == "http":
        out = {"tools": ["*"], "type": "http", "url": s["url"]}
        if "auth" in s and "env" in s["auth"]:
            out["headers"] = {s["auth"]["header"]: "${%s}" % s["auth"]["env"]}
        return out
    return {"tools": ["*"], "type": "local", "command": s["command"], "args": s["args"]}


class Copilot(Adapter):
    name = "copilot"

    def capabilities(self) -> set:
        return {"instructions", "skills", "mcp", "enforcement", "memory", "project"}

    def memory_reply(self, text: str, event: str = "") -> str:
        return json.dumps({"additionalContext": text})

    def project_targets(self, ctx: Ctx) -> list:
        # .github/copilot-instructions.md is read by both Copilot CLI and VS Code Copilot,
        # so it's owned here once (the vscode adapter contributes project MCP instead).
        from ..targets import File
        return [File(ctx.root / ".github" / "copilot-instructions.md",
                     self._instructions_text(ctx), "instructions")]

    def targets(self, ctx: Ctx) -> list:
        base = ctx.root / ".copilot"
        servers = {"mcpServers": {n: mcp_entry(s) for n, s in ctx.servers.items()}}
        hidden = sorted(s for s, t in ctx.tiers_for(self.name).items() if t in HIDDEN_TIERS)
        nudge = str(ctx.enforce_dir / "prompt-context.sh")
        guard = str(ctx.enforce_dir / "guard-commit.sh")
        extra_owned, extra_hooks = self._passthrough(ctx)
        hooks = [HookSpec("userPromptSubmitted", nudge, "prompt-context.sh", key="bash"),
                 HookSpec("preToolUse", guard, "guard-commit.sh", matcher="bash", key="bash")] \
            if ctx.enforcement else []
        if ctx.memory:
            hooks.append(HookSpec("sessionStart", self._memory_hook_command(ctx), MEMORY_HOOK,
                                  key="bash"))
        return [
            self._instructions(ctx, base / "copilot-instructions.md"),
            Json(base / "mcp-config.json", servers, "mcp"),
            Merge(base / "settings.json",
                  owned=[(("disabledSkills",), hidden)] + extra_owned,
                  hooks=hooks, extra_hooks=extra_hooks, label="settings"),
            *self._skill_links(ctx, base / "skills"),
        ]
