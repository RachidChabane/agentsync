"""Gemini CLI adapter. ~/.gemini/{settings.json, AGENTS.md, skills/}.

Gemini CLI writes what it is asked to remember into its global context file,
~/.gemini/GEMINI.md, so that file stays Gemini's and the user's: the instructions are
rendered beside it as AGENTS.md, and `context.fileName` lists both names. GEMINI.md
comes first because Gemini writes to the first name. settings.json also holds
`mcpServers` (`httpUrl` for streamable HTTP), `skills.disabled` and `hooks`: matcher
groups per event, timeouts in milliseconds, a BeforeTool hook blocks with exit 2, a
SessionStart hook adds context through `hookSpecificOutput.additionalContext`.

Memory: GEMINI.md for the user, and per project a private directory,
~/.gemini/tmp/<id>/memory/ indexed by MEMORY.md, where <id> is the name
~/.gemini/projects.json gives the project path."""
from __future__ import annotations

from pathlib import Path

from . import MEMORY_HOOK, Adapter, session_start_context
from ..memory import PROJECT_SCOPE, USER_SCOPE, NoteStore
from ..targets import HookSpec, Merge
from ..util import Ctx, HIDDEN_TIERS, load_json_source

GLOBAL_MEMORY_FILE = "GEMINI.md"
INSTRUCTIONS_FILE = "AGENTS.md"
CONTEXT_FILES = [GLOBAL_MEMORY_FILE, INSTRUCTIONS_FILE]
PROJECT_REGISTRY = "projects.json"
MEMORY_INDEX = "MEMORY.md"
SHELL_TOOL = "run_shell_command"
GATE_TIMEOUT_MS = 130_000   # the commit gate gives `verify` 120 s; Gemini's default is 60 s


def mcp_entry(s: dict) -> dict:
    if s["transport"] == "http":
        out = {"httpUrl": s["url"]}
        if "auth" in s and "env" in s["auth"]:
            out["headers"] = {s["auth"]["header"]: "${%s}" % s["auth"]["env"]}
        return out
    return {"command": s["command"], "args": s["args"]}


def _project_ids(home: Path, roots: list) -> list:
    """The names Gemini's registry gives this project's candidate directories."""
    try:
        projects = load_json_source(home / ".gemini" / PROJECT_REGISTRY).get("projects", {})
    except (ValueError, AttributeError):
        return []
    if not isinstance(projects, dict):
        return []
    return [projects[str(r)] for r in roots if isinstance(projects.get(str(r)), str)]


class Gemini(Adapter):
    name = "gemini"

    def capabilities(self) -> set:
        return {"instructions", "skills", "mcp", "enforcement", "memory", "project"}

    def memory_stores(self, home: Path, roots: list) -> list:
        base = home / ".gemini"
        return [NoteStore(self.name, USER_SCOPE, base / GLOBAL_MEMORY_FILE)] + [
            NoteStore(self.name, PROJECT_SCOPE, base / "tmp" / pid / "memory", MEMORY_INDEX)
            for pid in _project_ids(home, roots)]

    def memory_reply(self, text: str) -> str:
        return session_start_context(text)

    def _servers(self, ctx: Ctx) -> dict:
        return {n: mcp_entry(s) for n, s in ctx.servers.items()}

    def project_targets(self, ctx: Ctx) -> list:
        return [self._project_agents_md(ctx),
                Merge(ctx.root / ".gemini" / "settings.json",
                      owned=[(("context", "fileName"), CONTEXT_FILES),
                             (("mcpServers",), self._servers(ctx))],
                      hooks=[], label="settings")]

    def targets(self, ctx: Ctx) -> list:
        base = ctx.root / ".gemini"
        hidden = sorted(s for s, t in ctx.tiers_for(self.name).items() if t in HIDDEN_TIERS)
        nudge = str(ctx.enforce_dir / "session-nudge.sh")
        guard = str(ctx.enforce_dir / "guard-commit.sh")
        extra_owned, extra_hooks = self._passthrough(ctx)
        hooks = [HookSpec("SessionStart", f'"{nudge}" || true', "session-nudge.sh"),
                 HookSpec("BeforeTool", f'"{guard}"', "guard-commit.sh", matcher=SHELL_TOOL,
                          options={"timeout": GATE_TIMEOUT_MS})] \
            if ctx.enforcement else []
        if ctx.memory:
            hooks.append(HookSpec("SessionStart", f"{self._memory_hook_command(ctx)} || true",
                                  MEMORY_HOOK))
        return [
            self._instructions(ctx, base / INSTRUCTIONS_FILE),
            Merge(base / "settings.json",
                  # overrides first: one that sets a whole `context` or `skills` object
                  # must not drop the keys set inside it here
                  owned=extra_owned + [(("context", "fileName"), CONTEXT_FILES),
                                       (("mcpServers",), self._servers(ctx)),
                                       (("skills", "disabled"), hidden)],
                  hooks=hooks, extra_hooks=extra_hooks, label="settings"),
            *self._skill_links(ctx, base / "skills"),
        ]
