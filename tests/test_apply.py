#!/usr/bin/env python3
"""End-to-end check of the reconciler against a sandbox root (never touches $HOME).

Self-contained fixture (not config.example) so it can exercise auth, stdio, per-harness
opt-out and every skill tier regardless of what the example ships. Covers: rendering per
harness, idempotency, drift detection, merge-PRESERVATION (unrelated user keys survive),
and pruning of a removed MCP server. Plain asserts. Run from repo root.
"""
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from core import agentsync          # noqa: E402
from core.util import vscode_user_dir  # noqa: E402

FIXTURE_MCP = {"servers": {
    "context7": {"transport": "http", "url": "https://mcp.context7.com/mcp"},
    "db": {"transport": "stdio", "command": "npx", "args": ["-y", "db-mcp@latest"]},
    "secret": {"transport": "http", "url": "https://api.x.com/mcp",
               "auth": {"header": "x-key", "headersHelper": "~/.config/x/h.sh", "env": "X_KEY"},
               "opencode": {"enabled": False}},
}}
FIXTURE_SKILLS = {"skills": {"always": "on", "generic": "name-only",
                             "domain": "user-invocable-only", "dead": "off"}}


def write_config(cfg: Path):
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "instructions.md").write_text("# Global\nbe deterministic\n")
    (cfg / "mcp.json").write_text(json.dumps(FIXTURE_MCP))
    (cfg / "skills.json").write_text(json.dumps(FIXTURE_SKILLS))
    (cfg / "profile.json").write_text(json.dumps(
        {"harnesses": ["claude", "copilot", "opencode", "vscode"]}))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root, cfg = Path(tmp) / "home", Path(tmp) / "cfg"
        write_config(cfg)
        common = ["--root", str(root), "--config", str(cfg), "--no-mcp-import"]

        # Pre-seed live files with UNRELATED user content the tool must preserve.
        (root / ".claude").mkdir(parents=True)
        (root / ".claude/settings.json").write_text(json.dumps({
            "statusLine": {"type": "command", "command": "mine"},          # unrelated key
            "hooks": {"PreToolUse": [{"matcher": "AskUserQuestion",
                                      "hooks": [{"type": "command", "command": "notify"}]}]},
        }))
        (root / ".config/opencode").mkdir(parents=True)
        (root / ".config/opencode/opencode.json").write_text(json.dumps({
            "theme": "dark", "permission": {"bash": "ask"}}))            # unrelated keys

        assert agentsync.main(["apply", *common]) == 0, "apply failed"

        # --- rendering ---
        cm = json.loads((root / ".claude/mcp-servers.json").read_text())
        assert cm["context7"] == {"type": "http", "url": "https://mcp.context7.com/mcp"}
        assert cm["secret"]["headersHelper"] == "~/.config/x/h.sh"
        cs = json.loads((root / ".claude/settings.json").read_text())
        assert cs["skillOverrides"] == {"generic": "name-only", "domain": "user-invocable-only",
                                        "dead": "off"}, "tier 'on' must be omitted"
        gate = [h["command"] for g in cs["hooks"]["PreToolUse"] for h in g["hooks"]]
        assert any("guard-commit.sh" in c for c in gate)

        cop = json.loads((root / ".copilot/settings.json").read_text())
        assert cop["disabledSkills"] == ["dead", "domain"], cop["disabledSkills"]
        assert json.loads((root / ".copilot/mcp-config.json").read_text())["mcpServers"]["secret"]["headers"] \
            == {"x-key": "${X_KEY}"}

        oc = json.loads((root / ".config/opencode/opencode.json").read_text())
        assert oc["permission"]["skill"] == {"*": "allow", "domain": "deny", "dead": "deny"}
        assert oc["mcp"]["secret"]["enabled"] is False, "per-harness opt-out ignored"
        assert oc["mcp"]["db"]["command"] == ["npx", "-y", "db-mcp@latest"]
        assert (root / ".config/opencode/plugin/determinism.js").is_symlink()

        vs = json.loads((vscode_user_dir(root) / "settings.json").read_text())
        assert vs["github.copilot.chat.codeGeneration.instructions"][0]["text"].startswith("# Global")

        # --- merge PRESERVATION: unrelated user content survives ---
        assert cs["statusLine"] == {"type": "command", "command": "mine"}, "clobbered user key!"
        assert any(g.get("matcher") == "AskUserQuestion" for g in cs["hooks"]["PreToolUse"]), \
            "clobbered user's hook group!"
        assert oc["theme"] == "dark" and oc["permission"]["bash"] == "ask", "clobbered opencode keys!"

        # --- idempotency + drift ---
        assert agentsync.main(["verify", *common]) == 0, "verify dirty right after apply"
        cs["hooks"]["PreToolUse"] = []
        (root / ".claude/settings.json").write_text(json.dumps(cs))
        assert agentsync.main(["verify", *common]) == 1, "drift not detected"
        assert agentsync.main(["apply", *common]) == 0
        assert agentsync.main(["verify", *common]) == 0, "did not re-converge"

        # --- MCP prune: drop a server, artifact no longer lists it ---
        FIXTURE_MCP["servers"].pop("db")
        (cfg / "mcp.json").write_text(json.dumps(FIXTURE_MCP))
        assert agentsync.main(["apply", *common]) == 0
        assert "db" not in json.loads((root / ".claude/mcp-servers.json").read_text())

    enforcement_off()
    instruction_variants()
    codex_and_gemini()
    print("\ntest_apply: PASS")


def enforcement_off():
    """profile {"enforcement": false} => config sync only: no gate/nudge hooks anywhere,
    no OpenCode plugin — while instructions/MCP/skills still render."""
    with tempfile.TemporaryDirectory() as tmp:
        root, cfg = Path(tmp) / "home", Path(tmp) / "cfg"
        write_config(cfg)
        (cfg / "profile.json").write_text(json.dumps(
            {"harnesses": ["claude", "copilot", "opencode", "vscode"], "enforcement": False}))
        common = ["--root", str(root), "--config", str(cfg), "--no-mcp-import"]
        assert agentsync.main(["apply", *common]) == 0

        for f in (root / ".claude/settings.json", root / ".copilot/settings.json",
                  root / ".config/agentsync/vscode-hooks.json"):
            s = json.loads(f.read_text())
            assert not any(m in json.dumps(s.get("hooks", {}))
                           for m in ("guard-commit", "session-nudge", "prompt-context")), \
                f"enforcement hook leaked into {f}"
        assert not (root / ".config/opencode/plugin/determinism.js").exists(), \
            "opencode plugin installed despite enforcement=false"
        # sync itself still works
        assert (root / ".claude/CLAUDE.md").read_text().startswith("# Global")
        assert (root / ".claude/mcp-servers.json").exists()
        assert agentsync.main(["verify", *common]) == 0, "verify dirty after apply"


def instruction_variants():
    """config/instructions.<harness>.md is appended for that harness only, in the
    rendered file that harness reads (OpenCode's rendered file included)."""
    with tempfile.TemporaryDirectory() as tmp:
        root, cfg = Path(tmp) / "home", Path(tmp) / "cfg"
        write_config(cfg)
        (cfg / "instructions.claude.md").write_text("## Claude-only\nuse rtk\n")
        common = ["--root", str(root), "--config", str(cfg), "--no-mcp-import"]
        assert agentsync.main(["apply", *common]) == 0

        cm = root / ".claude/CLAUDE.md"
        assert not cm.is_symlink() and cm.read_text().startswith("# Global"), "variant not rendered"
        assert "## Claude-only" in cm.read_text(), "variant not appended"
        assert (root / ".copilot/copilot-instructions.md").read_text() == "# Global\nbe deterministic\n", \
            "harness without a variant gets the shared text only"
        assert agentsync.main(["verify", *common]) == 0, "verify dirty after apply"

        (cfg / "instructions.opencode.md").write_text("## OC-only\n")
        assert agentsync.main(["verify", *common]) == 1, "new variant not seen as drift"
        assert agentsync.main(["apply", *common]) == 0
        oc = json.loads((root / ".config/opencode/opencode.json").read_text())
        rendered = Path(oc["instructions"][0])
        assert oc["instructions"] == [str(root / ".config/agentsync/opencode-instructions.md")]
        assert rendered.read_text().endswith("## OC-only\n"), "variant not appended for OpenCode"
        assert "## Claude-only" not in rendered.read_text(), "another harness's variant leaked"


FAKE_CODEX = """#!/bin/sh
printf '%s\\n' "$*" >> "$CODEX_CALLS"
"""


def codex_and_gemini():
    """Codex: AGENTS.md, hooks.json merged beside the user's hooks, MCP through its CLI
    (a server needing a header is reported, not sent), hidden skills not linked.
    Gemini: instructions beside GEMINI.md (never written), settings.json keys and hooks."""
    import os
    from unittest import mock
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        root, cfg, bin_dir, calls = tmp / "home", tmp / "cfg", tmp / "bin", tmp / "calls.txt"
        write_config(cfg)
        for name in ("always", "dead"):
            (cfg / "skills" / name).mkdir(parents=True)
            (cfg / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
        (cfg / "skills.json").write_text(json.dumps({"skills": {
            "always": {"tier": "on", "source": str(cfg / "skills" / "always")},
            "dead": {"tier": "off", "source": str(cfg / "skills" / "dead")}}}))
        (cfg / "profile.json").write_text(json.dumps({"harnesses": ["codex", "gemini"]}))
        (cfg / "mcp.json").write_text(json.dumps({"servers": {
            "context7": {"transport": "http", "url": "https://mcp.context7.com/mcp"},
            "db": {"transport": "stdio", "command": "npx", "args": ["-y", "db-mcp@latest"]},
            "secret": {"transport": "http", "url": "https://api.x.com/mcp",
                       "auth": {"header": "x-key", "env": "X_KEY"}}}}))
        user_hook = {"hooks": [{"type": "command", "command": "status-reporter"}]}
        (root / ".codex").mkdir(parents=True)
        (root / ".codex/hooks.json").write_text(json.dumps({"hooks": {"SessionStart": [user_hook]}}))
        (root / ".gemini").mkdir(parents=True)
        (root / ".gemini/GEMINI.md").write_text("## Gemini Added Memories\n- prefers tabs\n")
        (root / ".gemini/settings.json").write_text(json.dumps({"security": {"auth": {"selectedType": "oauth-personal"}}}))
        bin_dir.mkdir()
        (bin_dir / "codex").write_text(FAKE_CODEX)
        (bin_dir / "codex").chmod(0o755)
        common = ["--root", str(root), "--config", str(cfg)]
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "CODEX_CALLS": str(calls)}

        with mock.patch.dict(os.environ, env), mock.patch.object(Path, "home", return_value=root):
            assert agentsync.main(["apply", *common]) == 0
            sent = calls.read_text().splitlines()
            assert "mcp add context7 --url https://mcp.context7.com/mcp" in sent, sent
            assert "mcp add db -- npx -y db-mcp@latest" in sent, sent
            assert not any("secret" in line for line in sent), "a server needing a header was sent"
            assert agentsync.main(["verify", *common]) == 0, "verify dirty right after apply"
            calls.write_text("")
            assert agentsync.main(["apply", *common]) == 0
            assert calls.read_text() == "", "an unchanged server set must not call the CLI again"

            assert (root / ".codex/AGENTS.md").read_text().startswith("# Global")
            ch = json.loads((root / ".codex/hooks.json").read_text())["hooks"]
            assert user_hook in ch["SessionStart"], "clobbered the user's Codex hook"
            assert [g["matcher"] for g in ch["PreToolUse"]] == ["^Bash$"]
            recall = [g["hooks"][0] for g in ch["SessionStart"] if "memory-recall.sh" in g["hooks"][0]["command"]]
            assert recall[0]["additionalContextLimit"] == 4000, recall
            assert "guard-commit.sh" in ch["PreToolUse"][0]["hooks"][0]["command"]
            assert (root / ".codex/skills/always").is_symlink()
            assert not (root / ".codex/skills/dead").exists(), "Codex cannot hide a skill: not linked"

            gs = json.loads((root / ".gemini/settings.json").read_text())
            assert gs["security"] == {"auth": {"selectedType": "oauth-personal"}}, "clobbered user key"
            assert gs["context"]["fileName"] == ["GEMINI.md", "AGENTS.md"]
            assert gs["mcpServers"]["context7"] == {"httpUrl": "https://mcp.context7.com/mcp"}
            assert gs["mcpServers"]["secret"]["headers"] == {"x-key": "${X_KEY}"}
            assert gs["mcpServers"]["db"] == {"command": "npx", "args": ["-y", "db-mcp@latest"]}
            assert gs["skills"]["disabled"] == ["dead"]
            gate = gs["hooks"]["BeforeTool"][0]
            assert gate["matcher"] == "run_shell_command" and gate["hooks"][0]["timeout"] == 130000
            assert (root / ".gemini/AGENTS.md").read_text().startswith("# Global")
            assert (root / ".gemini/GEMINI.md").read_text() == "## Gemini Added Memories\n- prefers tabs\n", \
                "Gemini's own memory file must never be written"
            assert (root / ".gemini/skills/dead").is_symlink(), "Gemini hides through settings"

            (cfg / "overrides.json").write_text(json.dumps({"codex": {"model": "x"}}))
            for verb in ("verify", "doctor", "docs"):
                try:
                    agentsync.main([verb, *common])
                    raise AssertionError("a Codex setting that cannot be rendered must be refused")
                except SystemExit as e:
                    assert "codex accepts only `hooks`" in str(e), (verb, e)

            (cfg / "overrides.json").write_text(json.dumps({"gemini": {
                "context": {"loadMemoryFromIncludeDirectories": True}, "skills": {"enabled": True}}}))
            assert agentsync.main(["apply", *common]) == 0
            gs = json.loads((root / ".gemini/settings.json").read_text())
            assert gs["context"] == {"loadMemoryFromIncludeDirectories": True,
                                     "fileName": ["GEMINI.md", "AGENTS.md"]}, gs["context"]
            assert gs["skills"] == {"enabled": True, "disabled": ["dead"]}, gs["skills"]
            assert agentsync.main(["verify", *common]) == 0
            (cfg / "overrides.json").unlink()
            assert agentsync.main(["apply", *common]) == 0

            (bin_dir / "codex").write_text(FAKE_CODEX + 'case "$*" in "mcp add db"*) exit 1;; esac\n')
            (cfg / "mcp.json").write_text(json.dumps({"servers": {
                "db": {"transport": "stdio", "command": "npx", "args": ["-y", "db-mcp@2"]}}}))
            assert agentsync.main(["apply", *common]) == 0
            assert agentsync.main(["verify", *common]) == 1, "a server Codex refused must stay pending"
            (bin_dir / "codex").write_text(FAKE_CODEX)
            assert agentsync.main(["apply", *common]) == 0
            assert agentsync.main(["verify", *common]) == 0

            calls.write_text("")
            assert agentsync.main(["uninstall", *common]) == 0
            assert calls.read_text().splitlines() == ["mcp remove db"]
        assert json.loads((root / ".codex/hooks.json").read_text()) == {"hooks": {"SessionStart": [user_hook]}}
        assert not (root / ".gemini/AGENTS.md").exists()
        assert (root / ".gemini/GEMINI.md").exists()


if __name__ == "__main__":
    main()
