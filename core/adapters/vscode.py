"""VS Code Copilot adapter. Code/User/settings.json + a dedicated agentsync hooks file.

VS Code has no MCP/skills surface we manage, and (unlike Claude/Copilot) it reads hooks
from FILES listed in `chat.hookFilesLocations`, not from its settings' own hooks key.
That setting and the memory tool belong to VS Code's Local harness; its Copilot harness
shares Copilot CLI's hooks (~/.copilot/settings.json, the copilot adapter). So
we give it its own hooks file (determinism gate + session nudge + the user's VS-Code
hooks like `rtk hook copilot`) and point it there — instead of borrowing Claude's hook
file, which would feed it Claude-only hooks (wrong rtk processor, Claude desktop-notify).

Memory tool: markdown files the Copilot Chat extension keeps in its own storage. Notes
about the user sit in globalStorage/<extension>/memory-tool/memories/; notes about one
workspace in workspaceStorage/<id>/<extension>/memory-tool/memories/repo/, where the
<id> directory's workspace.json names the folder it belongs to.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import Adapter, hook_context
from ..memory import PROJECT_SCOPE, USER_SCOPE, NoteStore
from ..targets import Json, Merge
from ..util import Ctx, load_json_source, vscode_user_dir

MEMORY_DIR = Path("github.copilot-chat") / "memory-tool" / "memories"
WORKSPACE_MEMORY_SUBDIR = "repo"
WORKSPACE_FILE = "workspace.json"


def _workspace_folder(meta: Path) -> Path | None:
    """The local folder a workspaceStorage entry belongs to, read from the `file://`
    URI in its workspace.json (None for a remote, multi-root or unreadable entry)."""
    try:
        meta_json = load_json_source(meta)
    except ValueError:
        return None
    folder = meta_json.get("folder", "") if isinstance(meta_json, dict) else ""
    uri = urlsplit(folder) if isinstance(folder, str) else None
    return Path(unquote(uri.path)) if uri and uri.scheme == "file" and uri.path else None


class VSCode(Adapter):
    name = "vscode"

    def capabilities(self) -> set:
        return {"instructions", "enforcement", "memory", "project"}

    def memory_stores(self, home: Path, roots: list) -> list:
        user_dir = vscode_user_dir(home)
        stores = [NoteStore(self.name, USER_SCOPE, user_dir / "globalStorage" / MEMORY_DIR)]
        for meta in sorted((user_dir / "workspaceStorage").glob(f"*/{WORKSPACE_FILE}")):
            if _workspace_folder(meta) in roots:
                stores.append(NoteStore(self.name, PROJECT_SCOPE,
                                        meta.parent / MEMORY_DIR / WORKSPACE_MEMORY_SUBDIR))
        return stores

    def memory_reply(self, text: str, event: str = "") -> str:
        return hook_context(text, event)

    def project_targets(self, ctx: Ctx) -> list:
        # Project MCP only (.vscode/mcp.json, top-level key `servers` — VS Code's own
        # dialect). Project instructions (.github/copilot-instructions.md) are owned by
        # the copilot adapter — same file, one owner.
        def entry(s):
            if s["transport"] == "http":
                out = {"type": "http", "url": s["url"]}
                if "auth" in s and "env" in s["auth"]:
                    out["headers"] = {s["auth"]["header"]: "${env:%s}" % s["auth"]["env"]}
                return out
            return {"type": "stdio", "command": s["command"], "args": s["args"]}
        return [Merge(ctx.root / ".vscode" / "mcp.json",
                      owned=[(("servers",), {n: entry(s) for n, s in ctx.servers.items()})],
                      hooks=[], label="mcp")]

    def targets(self, ctx: Ctx) -> list:
        text = self._instructions_text(ctx)
        ov = dict(ctx.overrides.get("vscode", {}))
        user_hookloc = ov.pop("chat.hookFilesLocations", {})  # user's extra (workspace) locations
        user_hooks = ov.pop("hooks", {})                      # user's VS Code hooks (e.g. rtk copilot)
        ov.pop("chat.useCustomAgentHooks", None)              # owned below
        extra_owned = [((k,), v) for k, v in ov.items()]      # remaining passthrough keys

        nudge = str(ctx.enforce_dir / "session-nudge.sh")
        guard = str(ctx.enforce_dir / "guard-commit.sh")
        hooks_file = ctx.root / ".config" / "agentsync" / "vscode-hooks.json"
        def group(command):
            return {"hooks": [{"type": "command", "command": command}]}
        vscode_hooks = {"hooks": {
            "SessionStart": [group(f'"{nudge}"')],
            "PreToolUse": [group(f'"{guard}"')],
        } if ctx.enforcement else {}}  # file still carries the user's own VS Code hooks
        if ctx.memory:
            vscode_hooks["hooks"].setdefault("SessionStart", []).append(
                group(self._memory_hook_command(ctx)))
        for ev, groups in user_hooks.items():                 # merge user hooks (rtk copilot) in
            vscode_hooks["hooks"].setdefault(ev, []).extend(groups)

        # Own the agentsync hooks file location; keep the user's (workspace-relative) ones.
        hookloc = {str(hooks_file): True, **user_hookloc}

        return [
            Json(hooks_file, vscode_hooks, "vscode-hooks"),
            Merge(vscode_user_dir(ctx.root) / "settings.json",
                  owned=[(("github.copilot.chat.codeGeneration.instructions",), [{"text": text}]),
                         (("chat.useCustomAgentHooks",), True),
                         (("chat.hookFilesLocations",), hookloc)] + extra_owned,
                  hooks=[], label="settings"),
        ]
