"""Harness adapters — the only place per-harness knowledge lives.

Each adapter declares, via `targets()`, *what it manages* in one harness's native files
(instructions, skills, MCP, enforcement, memory recall). The reconciler interprets those
targets for every verb. `memory_stores()` says where the harness keeps its own notes, so
the other harnesses can be told about them (core/memory). Adding a harness = a new
module + one line in ADAPTERS; no existing adapter or the reconciler changes
(Open/Closed). `capabilities()` lets the reconciler degrade gracefully when a harness
lacks a surface (e.g. VS Code has no MCP/skills).
"""
from __future__ import annotations

import json
from pathlib import Path

from ..instructions import expand
from ..util import Ctx

MEMORY_HOOK = "memory-recall.sh"


SESSION_START = "SessionStart"


def hook_context(text: str, event: str = "") -> str:
    """The hook reply Claude Code, VS Code, Codex and Gemini CLI read context from, for
    the event that fired (the session's start when the harness names none)."""
    return json.dumps({"hookSpecificOutput": {"hookEventName": event or SESSION_START,
                                              "additionalContext": text}})


class Adapter:
    name = ""
    # The event this harness fires at each prompt, when a hook on it can add context:
    # the memory hook then also tells an open session what the others have just noted.
    memory_update_event = ""

    def capabilities(self) -> set:
        """Subset of {"instructions", "skills", "mcp", "enforcement", "memory", "project"}.
        "memory": a session is handed the other harnesses' notes."""
        return set()

    def memory_stores(self, home: Path, roots: list) -> list:
        """Where this harness keeps its own notes for the project whose candidate root
        directories are `roots` (core.memory.NoteStore items). Empty: the harness keeps
        none, or keeps them where a file read cannot reach."""
        return []

    def memory_reply(self, text: str, event: str = "") -> str:
        """`text` as this harness's hook on `event` must print it to put it in the
        session's context."""
        return text

    def _memory_hook_command(self, ctx: Ctx) -> str:
        return f'"{ctx.memory_dir / MEMORY_HOOK}" {self.name}'

    def _memory_hooks(self, ctx: Ctx, options: dict | None = None) -> list:
        """The memory hook on the session's start and on `memory_update_event`, for a
        harness whose hooks are matcher groups; none when memory is off."""
        from ..targets import HookSpec
        events = [SESSION_START, self.memory_update_event] if ctx.memory else []
        return [HookSpec(event, f"{self._memory_hook_command(ctx)} || true", MEMORY_HOOK,
                         options=options) for event in events if event]

    def targets(self, ctx: Ctx) -> list:
        raise NotImplementedError

    def project_targets(self, ctx: Ctx) -> list:
        """Targets rendered into a repo (`--project`): committed files a team shares.
        Empty = the harness has no project-scope surface (graceful degradation)."""
        return []

    def _variant(self, ctx: Ctx):
        """Optional per-harness instruction variant: config/instructions.<name>.md is
        appended to the shared instructions for this harness only."""
        p = ctx.config / f"instructions.{self.name}.md"
        return p if p.exists() else None

    def _shared_text(self, ctx: Ctx) -> str:
        """The shared instructions with every `@include` expanded (no variant)."""
        return expand(ctx.instructions, ctx.config)

    def _instructions_text(self, ctx: Ctx) -> str:
        var = self._variant(ctx)
        base = self._shared_text(ctx)
        return base.rstrip() + "\n\n" + expand(var, ctx.config) if var else base

    def _instructions(self, ctx: Ctx, dest):
        """Own a rendered instructions file: the shared text with every `@include`
        expanded, plus this harness's variant. Always a file, never a symlink — a
        symlink would expose raw directives, and flipping between the two would leave
        a rendered copy behind as a false `.bak` original."""
        from ..targets import File
        return File(dest, self._instructions_text(ctx), "instructions")

    def _passthrough(self, ctx: Ctx):
        """User's arbitrary settings for this harness (config/overrides.json): scalar/
        object keys owned wholesale, plus optional additive `hooks`."""
        ov = ctx.overrides.get(self.name, {})
        owned = [((k,), v) for k, v in ov.items() if k != "hooks"]
        return owned, ov.get("hooks", {})

    def _skill_links(self, ctx: Ctx, skills_dir, visible_only: bool = False):
        """One link per sourced skill. `visible_only`: for a harness with no setting
        that hides a skill, a hidden tier is applied by not linking it."""
        from ..targets import Link
        from ..util import HIDDEN_TIERS
        tiers = ctx.tiers_for(self.name)
        return [Link(skills_dir / name, p, f"skill:{name}")
                for name, p in ctx.skill_paths.items()
                if p and not (visible_only and tiers.get(name) in HIDDEN_TIERS)]

    def _project_agents_md(self, ctx: Ctx):
        """The repo-root AGENTS.md (the open standard). Shared base text only — several
        adapters own this one file, so no per-harness variants here (they'd fight over
        the content)."""
        from ..targets import File
        return File(ctx.root / "AGENTS.md", self._shared_text(ctx), "instructions")


class FileHarness(Adapter):
    """Generic base for the common harness shape: one instructions file + one MCP JSON,
    no hook/skill surface. A subclass is just paths + an MCP entry renderer (~10 lines);
    leave `mcp_path` empty for instructions-only harnesses."""
    instructions_path = ""  # relative to root
    mcp_path = ""           # relative to root; "" = no MCP surface
    mcp_key = "mcpServers"  # top-level key in the MCP file

    def mcp_entry(self, s: dict) -> dict:
        raise NotImplementedError

    def capabilities(self) -> set:
        return ({"instructions", "memory"} if self.instructions_path else set()) \
            | ({"mcp"} if self.mcp_path else set()) | {"project"}

    def targets(self, ctx: Ctx) -> list:
        out: list = [self._user_instructions(ctx)] if self.instructions_path else []
        if self.mcp_path:
            out.append(self._mcp_merge(ctx, ctx.root / self.mcp_path))
        return out

    def _user_instructions(self, ctx: Ctx):
        """The rendered instructions file. These harnesses run no session hook, so the
        file also carries the paragraph that points the agent at `agentsync memory`."""
        from ..memory import pointer
        from ..targets import File
        text = self._instructions_text(ctx)
        if ctx.memory:
            text = text.rstrip() + "\n\n" + pointer(self.name)
        return File(ctx.root / self.instructions_path, text, "instructions")

    def _mcp_merge(self, ctx: Ctx, path):
        """Own only the servers key in the harness's (user-shared) MCP file."""
        from ..targets import Merge
        servers = {n: self.mcp_entry(s) for n, s in ctx.servers.items()}
        return Merge(path, owned=[((self.mcp_key,), servers)], hooks=[], label="mcp")

    def project_targets(self, ctx: Ctx) -> list:
        # All FileHarness tools read a repo-root AGENTS.md.
        return [self._project_agents_md(ctx)]


from .claude import Claude          # noqa: E402
from .cline import Cline            # noqa: E402
from .codex import Codex            # noqa: E402
from .copilot import Copilot        # noqa: E402
from .cursor import Cursor          # noqa: E402
from .gemini import Gemini          # noqa: E402
from .opencode import OpenCode      # noqa: E402
from .vscode import VSCode          # noqa: E402
from .windsurf import Windsurf      # noqa: E402
from .zed import Zed                # noqa: E402

ADAPTERS = {a.name: a for a in (Claude(), Copilot(), OpenCode(), VSCode(),
                                Cursor(), Windsurf(), Zed(), Cline(), Codex(), Gemini())}
