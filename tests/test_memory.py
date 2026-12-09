#!/usr/bin/env python3
"""Cross-harness memory: a starting harness is told what the others remember.

- reading: each adapter finds its harness's notes for a project (Claude Code's
  per-repository directory, from a subdirectory and from a git worktree; VS Code's user
  notes and the workspace whose folder matches; Cline's memory bank), and a harness
  with no readable store contributes nothing;
- the digest: an index with provenance, the reader's own store left out, the most
  recently updated store first, a fixed size budget shared between stores, and nothing
  at all when there is no note;
- updates: a session already open is told, at its next prompt, the entries the others
  added and the notes they rewrote since, once each, whatever the budget, the project
  it moves to or the state of its record;
- delivery: the hook script prints each harness's own reply shape and never fails a
  session; the OpenCode plugin adds the digest to the system prompt through both
  plugin APIs; `apply` wires hook, plugin or instructions pointer per harness,
  `"memory": false` releases them all, and project scope gets none.

Sandbox dirs only; never touches $HOME. Plain asserts. Run from repo root.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from core import agentsync, memory                       # noqa: E402
from core.adapters import ADAPTERS, MEMORY_HOOK          # noqa: E402
from core.adapters.claude import project_slug            # noqa: E402
from core.memory import PROJECT_SCOPE, USER_SCOPE, NoteStore  # noqa: E402
from core.util import vscode_user_dir                    # noqa: E402

HOOK = REPO / "core" / "memory" / MEMORY_HOOK
PLUGIN = REPO / "core" / "memory" / "opencode-plugin.js"
ALL = list(ADAPTERS)
OLD, RECENT = 1_700_000_000, 1_750_000_000  # mtimes: 2023-11-14, 2025-06-15


def git(cwd: Path, *args: str):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True)


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    (path / "README.md").write_text("# shop\n")
    git(path, "add", "README.md")
    git(path, "commit", "-q", "-m", "init")
    return path.resolve()


def claude_notes(home: Path, repo: Path, mtime: int = RECENT) -> Path:
    store = home / ".claude" / "projects" / project_slug(repo) / "memory"
    store.mkdir(parents=True)
    (store / "MEMORY.md").write_text(
        "- [Staging database](project_staging_db.md) — listens on port 6543\n"
        "- [Release day](feedback_release_day.md) — Thursdays only\n")
    (store / "project_staging_db.md").write_text(
        "---\nname: project-staging-db\ndescription: staging port\n---\nPort 6543.\n")
    for f in store.iterdir():
        os.utime(f, (mtime, mtime))
    return store


def vscode_notes(home: Path, repo: Path) -> tuple:
    user_dir = vscode_user_dir(home)
    user = user_dir / "globalStorage" / "github.copilot-chat" / "memory-tool" / "memories"
    user.mkdir(parents=True)
    (user / "preferences.md").write_text("# Preferences\n\nAnswers in French, code in English.\n")
    ours, theirs = user_dir / "workspaceStorage" / "aaa111", user_dir / "workspaceStorage" / "bbb222"
    for ws, folder in ((ours, repo), (theirs, repo.parent / "another-project")):
        notes = ws / "github.copilot-chat" / "memory-tool" / "memories" / "repo"
        notes.mkdir(parents=True)
        (ws / "workspace.json").write_text(json.dumps({"folder": folder.as_uri()}))
        (notes / "build.md").write_text(f"Build notes for {folder.name}: run make verify.\n")
    for f in list(user.iterdir()) + list(ours.rglob("*.md")):
        os.utime(f, (OLD, OLD))
    return user, ours / "github.copilot-chat" / "memory-tool" / "memories" / "repo"


def reading():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        home, repo = tmp / "home", make_repo(tmp / "my work" / "shop_api")
        assert project_slug(Path("/Users/me/dev_env/0-git/shop.api")) == "-Users-me-dev-env-0-git-shop-api"

        # No harness holds a note: nothing is said, in any mode.
        assert memory.recall("opencode", home, repo) == ""
        assert memory.hook_reply("claude", home, repo, json.dumps({"cwd": str(repo)})) == ""

        store = claude_notes(home, repo)
        sub = repo / "src" / "deep"
        sub.mkdir(parents=True)
        tree = tmp / "my work" / "shop_api-feature"
        git(repo, "worktree", "add", "-q", str(tree))
        for cwd in (repo, sub, tree):  # one store per repository, whatever the entry point
            found = ADAPTERS["claude"].memory_stores(home, memory.project_roots(cwd))
            assert [s.path for s in found] == [store], f"Claude store not found from {cwd}"
        assert memory.project_roots(tree)[0] == repo, "a worktree resolves to its main tree first"
        outside = tmp / "plain"
        outside.mkdir()
        assert memory.project_roots(outside) == [outside], "no repository: the directory itself"
        assert ADAPTERS["claude"].memory_stores(home, [outside]) == []

        user, workspace = vscode_notes(home, repo)
        found = ADAPTERS["vscode"].memory_stores(home, memory.project_roots(sub))
        assert {(s.scope, s.path) for s in found} == {(USER_SCOPE, user), (PROJECT_SCOPE, workspace)}, \
            "VS Code: user notes plus this workspace's notes only"

        (repo / "memory-bank").mkdir()
        (repo / "memory-bank" / "activeContext.md").write_text(
            "# Active context\n\nMigrating the exporter to Parquet.\n")
        bank = ADAPTERS["cline"].memory_stores(home, memory.project_roots(repo))
        assert [s.entries() for s in bank] == [["- activeContext.md: Migrating the exporter to Parquet."]]

        (tree / "memory-bank").mkdir()
        (tree / "memory-bank" / "activeContext.md").write_text("Feature branch: export tests.\n")
        in_tree = ADAPTERS["cline"].memory_stores(home, memory.project_roots(tree))
        assert [s.path for s in in_tree] == [tree / "memory-bank"], \
            "a worktree's own bank comes before the main checkout's"

        codex = home / ".codex" / "memories"
        codex.mkdir(parents=True)
        (codex / "memory_summary.md").write_text("- User ships on Thursdays.\n")
        (codex / "MEMORY.md").write_text("# Memory\n\nLong form.\n")
        newer = home / ".codex" / "memories_v2"
        newer.mkdir()
        (newer / "memory_summary.md").write_text("- User ships on Thursdays.\n")
        os.utime(newer / "memory_summary.md", (1, 1))
        assert [s.path for s in ADAPTERS["codex"].memory_stores(home, [])] == [codex], \
            "two Codex directories hold the same notes: only the one updated last is read"
        os.utime(codex / "memory_summary.md", (0, 0))
        os.utime(codex / "MEMORY.md", (0, 0))
        assert [s.path for s in ADAPTERS["codex"].memory_stores(home, [])] == [newer]
        gem = home / ".gemini"
        (gem / "tmp" / "shop-api" / "memory").mkdir(parents=True)
        (gem / "projects.json").write_text(json.dumps({"projects": {str(repo): "shop-api", "/elsewhere": "other"}}))
        (gem / "tmp" / "shop-api" / "memory" / "MEMORY.md").write_text("- [CI](ci.md) — runs on push\n")
        (gem / "GEMINI.md").write_text("## Gemini Added Memories\n- Prefers concise answers.\n")
        found = ADAPTERS["codex"].memory_stores(home, memory.project_roots(sub))
        assert [(s.scope, s.entries()) for s in found] == [(USER_SCOPE, ["- User ships on Thursdays."])]
        found = ADAPTERS["gemini"].memory_stores(home, memory.project_roots(sub))
        assert [(s.scope, s.path) for s in found] == [
            (USER_SCOPE, gem / "GEMINI.md"), (PROJECT_SCOPE, gem / "tmp" / "shop-api" / "memory")]
        told = memory.recall("claude", home, sub)
        assert f"File: {gem / 'GEMINI.md'}" in told and "- Prefers concise answers." in told
        assert "- [CI](ci.md) — runs on push" in told and "- User ships on Thursdays." in told

        for cloud_or_none in ("copilot", "opencode", "cursor", "windsurf", "zed"):
            assert ADAPTERS[cloud_or_none].memory_stores(home, memory.project_roots(repo)) == []

        # --- the digest a starting harness gets ---
        text = memory.recall("opencode", home, sub)
        assert text.startswith(memory.PREAMBLE)
        assert "- [Staging database](project_staging_db.md) — listens on port 6543" in text
        assert f"Directory: {store}" in text, "the reader must be told where the full notes are"
        assert "## claude: project notes, updated 2025-06-15" in text
        assert "## vscode: user notes, updated 2023-11-14" in text
        assert "- preferences.md: Answers in French, code in English." in text
        assert "Build notes for shop_api" in text and "another-project" not in text
        assert text.index("## claude:") < text.index("## vscode:"), "most recently updated first"

        own = memory.recall("claude", home, repo)
        assert "## claude:" not in own and "## vscode:" in own, "a reader is not told its own notes"
        everything = memory.recall("", home, repo)
        assert all(f"## {h}:" in everything for h in ("claude", "vscode", "cline", "codex", "gemini"))

        assert agentsync.main(["memory", "--for", "opencode", "--cwd", str(sub), "--root", str(home)]) == 0

        # One unreadable store costs only itself.
        broken = vscode_user_dir(home) / "workspaceStorage"
        (broken / "ccc333").mkdir()
        (broken / "ccc333" / "workspace.json").write_text("[]")
        (broken / "ddd444").mkdir()
        (broken / "ddd444" / "workspace.json").write_text("{not json")
        (workspace / "build.md").chmod(0)   # a note that cannot be read
        survived = memory.recall("opencode", home, repo)
        (workspace / "build.md").chmod(0o644)
        assert "port 6543" in survived and "- preferences.md:" in survived, \
            "a broken store silenced the others"
        assert "Build notes" not in survived


def digest_budget():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        big, small = tmp / "big", tmp / "small"
        big.mkdir(); small.mkdir()
        (big / "MEMORY.md").write_text("".join(f"- [note {i}](n{i}.md) — {'x' * 150}\n" for i in range(200)))
        (small / "only.md").write_text("The one fact.\n")
        stores = [memory.read(NoteStore("claude", PROJECT_SCOPE, big, "MEMORY.md")),
                  memory.read(NoteStore("cline", PROJECT_SCOPE, small))]
        text = memory.digest(stores)
        assert len(text) <= memory.DIGEST_MAX_CHARS, f"digest over budget: {len(text)}"
        # Stores whose entries fill their share to the last character: still within budget.
        for count in (1, 2, 3):
            for cap in range(1500, 1560):
                exact = [memory.Listing(NoteStore(f"h{i}", PROJECT_SCOPE, tmp / "e"), ("x" * 9,) * 400, 0.0)
                         for i in range(count)]
                assert len(memory.digest(exact, cap)) <= cap, f"{count} stores overflow a {cap} budget"
        assert "- only.md: The one fact." in text, "a large store crowded a small one out"
        shown = text.count("- [note ")
        assert 0 < shown < 200
        assert f"({200 - shown} more entries in {big / 'MEMORY.md'})" in text, \
            "a cut list must say how much is left and where"
        assert memory.digest([]) == ""
        long_line = NoteStore("cline", PROJECT_SCOPE, tmp / "long")
        (tmp / "long").mkdir()
        (tmp / "long" / "a.md").write_text("y" * 5000 + "\n")
        assert all(len(e) <= memory.ENTRY_MAX_CHARS for e in long_line.entries())
        assert memory.read(NoteStore("cline", PROJECT_SCOPE, tmp / "absent")) is None


def run_hook(harness: str, home: Path, stdin: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(HOOK), harness], input=stdin, capture_output=True, text=True,
                          cwd=cwd, env={**os.environ, "HOME": str(home)})


def hook_script():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        home, repo = tmp / "home", make_repo(tmp / "my shop")
        claude_notes(home, repo)
        event = json.dumps({"cwd": str(repo), "hook_event_name": "SessionStart"})

        out = run_hook("vscode", home, event, tmp)
        assert out.returncode == 0, out.stderr
        reply = json.loads(out.stdout)["hookSpecificOutput"]
        assert reply["hookEventName"] == "SessionStart" and "port 6543" in reply["additionalContext"]

        for same_shape in ("codex", "gemini"):
            reply = json.loads(run_hook(same_shape, home, event, tmp).stdout)["hookSpecificOutput"]
            assert reply["hookEventName"] == "SessionStart" and "port 6543" in reply["additionalContext"]

        out = run_hook("copilot", home, event, tmp)
        assert "port 6543" in json.loads(out.stdout)["additionalContext"], \
            "Copilot CLI reads a top-level additionalContext"

        assert "port 6543" in run_hook("opencode", home, "", repo).stdout, \
            "no event: the directory the hook started in"
        shim = subprocess.run([str(REPO / "bin" / "agentsync"), "memory", "--for", "cline"],
                              capture_output=True, text=True, cwd=repo,
                              env={**os.environ, "HOME": str(home)})
        assert "port 6543" in shim.stdout, "the CLI must read the project from the caller's directory"
        assert "port 6543" in run_hook("vscode", home, "not json", repo).stdout, \
            "unreadable event: the directory the hook started in"
        for harness, stdin in (("claude", event),          # nothing but its own notes
                               ("nope", event), ("", event)):
            out = run_hook(harness, home, stdin, tmp)
            assert (out.returncode, out.stdout) == (0, ""), (harness, stdin, out)


def updates_while_open():
    """Two harnesses open on one project: a session is told at its next prompt what
    the other noted meanwhile, once, and nothing when nothing changed."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        home, repo = tmp / "home", make_repo(tmp / "shop")
        store = claude_notes(home, repo)

        def fire(harness, name, session="s1"):
            event = json.dumps({"cwd": str(repo), "hook_event_name": name, "session_id": session})
            out = run_hook(harness, home, event, tmp)
            assert out.returncode == 0, out.stderr
            return json.loads(out.stdout)["hookSpecificOutput"] if out.stdout else None

        assert fire("codex", "UserPromptSubmit") is None, "a session never told anything is not sent an update"
        assert "port 6543" in fire("codex", "SessionStart")["additionalContext"]
        assert fire("codex", "UserPromptSubmit") is None, "nothing changed: nothing said"

        (store / "deploy.md").write_text("Deploys freeze on Fridays.\n")
        with (store / "MEMORY.md").open("a") as index:
            index.write("- [Deploy freeze](deploy.md) — no deploy on Fridays\n")
        update = fire("codex", "UserPromptSubmit")
        assert update["hookEventName"] == "UserPromptSubmit"
        assert "no deploy on Fridays" in update["additionalContext"]
        assert "port 6543" not in update["additionalContext"], "only what is new is said again"
        assert f"Directory: {store}" in update["additionalContext"]
        assert fire("codex", "UserPromptSubmit") is None, "an update is said once"

        (store / "project_staging_db.md").write_text("Port 7000 since the migration.\n")
        os.utime(store / "project_staging_db.md", (time.time() + 60, time.time() + 60))
        rewritten = fire("codex", "UserPromptSubmit")["additionalContext"]
        assert "project_staging_db.md" in rewritten and "Deploy freeze" not in rewritten, \
            "a note rewritten under an unchanged index line is named again"

        assert fire("gemini", "BeforeAgent", "g1") is None
        fire("gemini", "SessionStart", "g1")
        (store / "MEMORY.md").write_text((store / "MEMORY.md").read_text() + "- [Owner](owner.md) — Dana\n")
        os.utime(store / "MEMORY.md", (time.time() + 120, time.time() + 120))
        said = fire("gemini", "BeforeAgent", "g1")
        assert said["hookEventName"] == "BeforeAgent" and "Dana" in said["additionalContext"]
        assert "Dana" in fire("codex", "UserPromptSubmit")["additionalContext"], "each session has its own record"
        fire("claude", "SessionStart", "c1")
        with (store / "MEMORY.md").open("a") as index:
            index.write("- [Own](own.md) — written by Claude itself\n")
        assert fire("claude", "UserPromptSubmit", "c1") is None, "its own notes are never told back"

        # A second note file whose name ends like another's must not drag that one along.
        (store / "db.md").write_text("Unrelated.\n")
        assert fire("codex", "UserPromptSubmit") is not None     # the Own entry, told once
        (store / "db.md").write_text("Unrelated, rewritten.\n")
        os.utime(store / "db.md", (time.time() + 300, time.time() + 300))
        assert fire("codex", "UserPromptSubmit") is None, "db.md is not project_staging_db.md"

        # A note rewritten while another file of the store is dated in the future.
        os.utime(store / "MEMORY.md", (time.time() + 3600, time.time() + 3600))
        fire("codex", "UserPromptSubmit")
        (store / "deploy.md").write_text("Deploys freeze on Fridays and Mondays.\n")
        assert "Deploy freeze" in fire("codex", "UserPromptSubmit")["additionalContext"]

        # Another project seen mid-session is told once, and coming back says nothing.
        other = make_repo(tmp / "other")
        (other / "memory-bank").mkdir()
        (other / "memory-bank" / "brief.md").write_text("A billing service.\n")
        def at(where):
            event = json.dumps({"cwd": str(where), "hook_event_name": "UserPromptSubmit", "session_id": "s1"})
            return run_hook("codex", home, event, tmp).stdout
        assert "A billing service." in at(other)
        assert (at(repo), at(other), at(repo)) == ("", "", ""), "moving between projects repeats nothing"

        # More new entries than one update holds: the rest follows, none is lost.
        with (store / "MEMORY.md").open("a") as index:
            for n in range(60):
                index.write(f"- [Fact {n}](fact_{n}.md) — {'x' * 80} {n}\n")
        told_facts = set()
        for _ in range(8):
            reply = fire("codex", "UserPromptSubmit")
            if reply is None:
                break
            assert len(reply["additionalContext"]) <= memory.UPDATE_MAX_CHARS
            told_facts |= set(re.findall(r"\[Fact (\d+)\]", reply["additionalContext"]))
        assert len(told_facts) == 60 and fire("codex", "UserPromptSubmit") is None

        # The record is bookkeeping: unreadable or unwritable, the session still gets its digest.
        records = home / ".cache" / "agentsync" / "memory-sessions"
        (records / "codex-s1.json").write_text("{not json")
        assert fire("codex", "UserPromptSubmit") is None
        with (store / "MEMORY.md").open("a") as index:
            index.write("- [After repair](after.md) — told again\n")
        assert "After repair" in fire("codex", "UserPromptSubmit")["additionalContext"], \
            "a broken record is replaced, not left to silence the session"
        records.chmod(0o500)
        try:
            assert "port 6543" in fire("codex", "SessionStart", "locked")["additionalContext"]
        finally:
            records.chmod(0o700)

        stale = records / "codex-old.json"
        stale.write_text("{}")
        os.utime(stale, (0, 0))
        fire("codex", "SessionStart", "s2")
        assert not stale.exists() and (records / "codex-s1.json").exists(), "old session records are dropped"


PLUGIN_DRIVER = """
const plugin = (await import(process.argv[1])).default
const directory = process.argv[2]
let contextHook
await plugin.setup({ location: { directory },
                     session: { hook: async (name, fn) => { if (name === "context") contextHook = fn } } })
const event = { system: [] }
await contextHook(event)
const hooks = await plugin.server({ directory })
const output = { system: [] }
await hooks["experimental.chat.system.transform"]({}, output)
console.log(JSON.stringify({ id: plugin.id, v2: event.system, v1: output.system }))
"""


def opencode_plugin():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        home, repo, bare = tmp / "home", make_repo(tmp / "shop"), tmp / "bare"
        claude_notes(home, repo)
        bare.mkdir()
        link = tmp / "plugins" / "agentsync-memory.js"   # loaded through a symlink, as installed
        link.parent.mkdir()
        link.symlink_to(PLUGIN)

        def drive(directory: Path) -> dict:
            out = subprocess.run(["node", "--input-type=module", "-e", PLUGIN_DRIVER, str(link), str(directory)],
                                 capture_output=True, text=True, cwd=tmp,  # not the checkout
                                 env={**os.environ, "HOME": str(home)})
            assert out.returncode == 0, out.stderr
            return json.loads(out.stdout)

        got = drive(repo)
        assert got["id"] == "agentsync-memory"
        assert [p["type"] for p in got["v2"]] == ["text"] and "port 6543" in got["v2"][0]["text"]
        assert len(got["v1"]) == 1 and "port 6543" in got["v1"][0]
        assert drive(bare) == {"id": "agentsync-memory", "v2": [], "v1": []}, \
            "no notes: the system prompt is left alone"


def write_cfg(cfg: Path, **profile):
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "instructions.md").write_text("# Global\nbe deterministic\n")
    (cfg / "profile.json").write_text(json.dumps({"harnesses": ALL, **profile}))


def wiring():
    with tempfile.TemporaryDirectory() as tmp:
        root, cfg, proj = Path(tmp) / "home", Path(tmp) / "cfg", Path(tmp) / "proj"
        write_cfg(cfg, enforcement=False)   # memory recall does not depend on enforcement
        common = ["--root", str(root), "--config", str(cfg), "--no-mcp-import"]
        assert agentsync.main(["apply", *common]) == 0

        claude = root / ".claude/settings.json"
        copilot = root / ".copilot/settings.json"
        vscode = root / ".config/agentsync/vscode-hooks.json"
        plugin = root / ".config/opencode/plugins/agentsync-memory.js"
        pointed = {h: root / ADAPTERS[h].instructions_path for h in ("windsurf", "zed", "cline")}

        def hooked(path: Path, event: str) -> list:
            return [json.dumps(e) for e in json.loads(path.read_text()).get("hooks", {}).get(event, [])
                    if MEMORY_HOOK in json.dumps(e)]

        assert len(hooked(claude, "SessionStart")) == 1 and f"{MEMORY_HOOK}\\\" claude" in hooked(claude, "SessionStart")[0]
        assert len(hooked(copilot, "sessionStart")) == 1 and f"{MEMORY_HOOK}\\\" copilot" in hooked(copilot, "sessionStart")[0]
        assert len(hooked(vscode, "SessionStart")) == 1 and f"{MEMORY_HOOK}\\\" vscode" in hooked(vscode, "SessionStart")[0]
        assert os.readlink(plugin) == str(PLUGIN)
        codex, gemini = root / ".codex/hooks.json", root / ".gemini/settings.json"
        assert len(hooked(codex, "SessionStart")) == 1 and f"{MEMORY_HOOK}\\\" codex" in hooked(codex, "SessionStart")[0]
        assert len(hooked(gemini, "SessionStart")) == 1 and f"{MEMORY_HOOK}\\\" gemini" in hooked(gemini, "SessionStart")[0]
        for path, event in ((claude, "UserPromptSubmit"), (codex, "UserPromptSubmit"), (gemini, "BeforeAgent")):
            assert len(hooked(path, event)) == 1, f"{path.name}: no memory hook on {event}"
        for harness, path in pointed.items():
            assert path.read_text().endswith(memory.pointer(harness)), f"{harness}: no pointer"
            assert f"agentsync memory --for {harness}" in path.read_text()
        assert "agentsync memory" not in (root / ".claude/CLAUDE.md").read_text(), \
            "a harness with a hook needs no pointer"
        assert agentsync.main(["verify", *common]) == 0, "verify dirty right after apply"
        assert agentsync.main(["apply", *common]) == 0
        assert len(hooked(claude, "SessionStart")) == 1, "re-apply duplicated the hook"
        assert [len(hooked(p, e)) for p, e in ((claude, "UserPromptSubmit"), (codex, "UserPromptSubmit"),
                                               (gemini, "BeforeAgent"))] == [1, 1, 1], "re-apply duplicated a hook"

        # Opt out: everything memory put in place is released, and verify sees it pending.
        write_cfg(cfg, enforcement=False, memory=False)
        assert agentsync.main(["verify", *common]) == 1, "pending release not reported as drift"
        assert agentsync.main(["apply", *common]) == 0
        assert not (hooked(claude, "SessionStart") or hooked(copilot, "sessionStart")
                    or hooked(vscode, "SessionStart") or hooked(codex, "SessionStart")
                    or hooked(gemini, "SessionStart") or hooked(claude, "UserPromptSubmit")
                    or hooked(codex, "UserPromptSubmit") or hooked(gemini, "BeforeAgent"))
        assert not plugin.is_symlink() and not plugin.exists()
        for harness, path in pointed.items():
            assert path.read_text() == "# Global\nbe deterministic\n", f"{harness}: pointer left behind"
        assert agentsync.main(["verify", *common]) == 0

        # Back on, then uninstall takes it all away again.
        write_cfg(cfg)
        assert agentsync.main(["apply", *common]) == 0 and hooked(claude, "SessionStart")
        assert agentsync.main(["uninstall", *common]) == 0
        assert not hooked(claude, "SessionStart") and not plugin.exists()
        assert not (hooked(claude, "UserPromptSubmit") or hooked(codex, "UserPromptSubmit")
                    or hooked(gemini, "BeforeAgent")), "uninstall left a per-prompt memory hook"

        # Project scope renders files a team commits: no machine-local memory wiring.
        (proj / ".agentsync").mkdir(parents=True)
        (proj / ".agentsync" / "instructions.md").write_text("# Team rules\n")
        (proj / ".agentsync" / "profile.json").write_text(json.dumps({"harnesses": ALL}))
        assert agentsync.main(["apply", "--project", str(proj)]) == 0
        rendered = "".join(p.read_text() for p in proj.rglob("*") if p.is_file())
        assert "agentsync memory" not in rendered and MEMORY_HOOK not in rendered


def main():
    reading()
    digest_budget()
    hook_script()
    updates_while_open()
    opencode_plugin()
    wiring()
    print("test_memory: PASS")


if __name__ == "__main__":
    main()
