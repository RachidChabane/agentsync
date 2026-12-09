"""Cline adapter. Global rules are a directory of markdown files (~/Documents/Cline/Rules
— we link one agentsync-owned file into it); MCP in ~/.cline/mcp.json. Remote servers
need Cline's camelCase `"type": "streamableHttp"`. Project scope: AGENTS.md (supported
natively, preferred over .clinerules/).

Cline has no built-in memory; its documented practice is the Memory Bank, a
`memory-bank/` directory of markdown files in the project."""
from __future__ import annotations

from pathlib import Path

from . import FileHarness
from ..memory import PROJECT_SCOPE, NoteStore

MEMORY_BANK_DIR = "memory-bank"


class Cline(FileHarness):
    name = "cline"
    instructions_path = "Documents/Cline/Rules/agentsync.md"
    mcp_path = ".cline/mcp.json"

    def memory_stores(self, home: Path, roots: list) -> list:
        # The bank is part of the checkout: the working tree in use comes before the
        # repository's main one.
        banks = (r / MEMORY_BANK_DIR for r in reversed(roots))
        return [NoteStore(self.name, PROJECT_SCOPE, b) for b in banks if b.is_dir()][:1]

    def mcp_entry(self, s: dict) -> dict:
        if s["transport"] == "http":
            out = {"type": "streamableHttp", "url": s["url"]}
            if "auth" in s and "env" in s["auth"]:
                out["headers"] = {s["auth"]["header"]: "${%s}" % s["auth"]["env"]}
            return out
        return {"command": s["command"], "args": s["args"]}
