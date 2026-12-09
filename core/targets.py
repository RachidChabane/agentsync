"""Declarative targets: each adapter describes *what it manages* as a list of these, and
the reconciler interprets them for every verb — apply (converge), verify (drift), diff
(preview the exact change), uninstall (surgically remove only what we added). One
description, five behaviours; adapters hold no imperative I/O.

All convergence is idempotent: re-apply is a no-op, verify right after apply is clean,
and uninstall removes our keys/hooks/files while leaving the user's untouched.
"""
from __future__ import annotations

import copy
import difflib
import os
import subprocess
from pathlib import Path

from .util import Ctx, Report, backup_once, dump, load_json


def udiff(name: str, old: str, new: str) -> str:
    """Shared write-preview primitive — also imported by sibling concerns (plugpack)."""
    return "".join(difflib.unified_diff(old.splitlines(keepends=True),
                                        new.splitlines(keepends=True),
                                        fromfile=f"a/{name}", tofile=f"b/{name}")) or ""


def set_path(d: dict, path: tuple, value):
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = value


def del_path(d: dict, path: tuple):
    """Delete the leaf, then prune any ancestor dict left empty (so we don't orphan an
    empty `permission: {}` we created, but keep one that still holds the user's keys)."""
    stack, cur = [], d
    for k in path[:-1]:
        if not isinstance(cur, dict) or k not in cur:
            return
        stack.append((cur, k)); cur = cur[k]
    if isinstance(cur, dict):
        cur.pop(path[-1], None)
    for parent, k in reversed(stack):
        if isinstance(parent[k], dict) and not parent[k]:
            del parent[k]


class Target:
    label = ""
    def describe(self) -> str: return self.label
    def process(self, ctx: Ctx, rep: Report): raise NotImplementedError

    def record_entry(self) -> dict | None:
        """What this target puts in place, as the managed record keeps it (None: the
        target keeps its own state, or has nothing to release later)."""
        return None

    def _pending(self, ctx, rep, msg, name="", old="", new=""):
        rep.diff(msg)
        if ctx.verb == "diff" and (old or new):
            block = udiff(name, old, new)
            if block:
                rep.diffs.append(block)


class Link(Target):
    def __init__(self, path: Path, src: Path, label: str):
        self.path, self.src, self.label = path, src, label

    def record_entry(self) -> dict:
        return {"kind": "link", "src": str(self.src)}

    def process(self, ctx, rep):
        want = str(self.src)
        cur = os.readlink(self.path) if self.path.is_symlink() else None
        if ctx.verb == "uninstall":
            if cur == want:
                self.path.unlink()
                bak = self.path.with_name(self.path.name + ".bak")
                if bak.exists():
                    bak.replace(self.path)
                ctx.ledger.forget(self.path)
                rep.removed(f"{self.label}: {self.path}")
            else:
                rep.skipped(f"{self.label}: {self.path} not ours")
            return
        if cur == want:
            rep.ok(f"{self.label}: {self.path}")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} -> {want} not linked")
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            self.path.unlink()
        elif self.path.exists():
            backup_once(self.path, ctx.ledger); self.path.unlink()
        os.symlink(want, self.path)
        rep.linked(f"{self.label}: {self.path} -> {want}")


class File(Target):
    """A text file agentsync owns wholesale (e.g. rendered instruction variants,
    project-scope instruction files)."""
    def __init__(self, path: Path, content: str, label: str):
        self.path, self.content, self.label = path, content, label

    def record_entry(self) -> dict:
        return {"kind": "file"}

    def process(self, ctx, rep):
        new = self.content
        cur = self.path.read_text() if self.path.exists() and not self.path.is_symlink() else None
        if ctx.verb == "uninstall":
            if self.path.exists():
                self.path.unlink()
                bak = self.path.with_name(self.path.name + ".bak")
                if bak.exists():
                    bak.replace(self.path)
                ctx.ledger.forget(self.path)
                rep.removed(f"{self.label}: {self.path}")
            return
        if cur == new:
            rep.ok(f"{self.label}: {self.path}")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} would change",
                          self.path.name, cur or "", new)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backup_once(self.path, ctx.ledger)
        if self.path.is_symlink():
            self.path.unlink()
        self.path.write_text(new)
        rep.wrote(f"{self.label}: {self.path}")


class Json(File):
    """A JSON file agentsync owns wholesale (e.g. an MCP artifact)."""
    def __init__(self, path: Path, obj, label: str):
        super().__init__(path, dump(obj), label)
        self.obj = obj  # kept for introspection (gen_docs reads hook-file targets)


class HookSpec:
    """One command hook, identified by a stable `marker` (the script basename) so an
    entry left behind after the repo moves is recognised and replaced, not duplicated."""
    def __init__(self, event, command, marker, matcher=None, key="command", options=None):
        self.event, self.command, self.marker = event, command, marker
        self.matcher, self.key, self.options = matcher, key, options or {}

    def entry(self) -> dict:
        if self.key == "bash":
            e: dict = {"type": "command", "bash": self.command, "timeoutSec": 130}
        else:
            e = {"hooks": [{"type": "command", "command": self.command}]}
            e["hooks"][0].update(self.options)  # handler fields in the harness's own dialect
        if self.matcher:
            e["matcher"] = self.matcher
        return e

    def _mine(self, entry: dict) -> bool:
        if self.marker in (entry.get("command") or "") or self.marker in (entry.get("bash") or ""):
            return True
        return any(self.marker in (h.get("command") or "") for h in entry.get("hooks", []))

    def sync(self, hooks_block: dict):
        arr = hooks_block.setdefault(self.event, [])
        mine = [e for e in arr if self._mine(e)]
        if len(mine) == 1 and mine[0] == self.entry():
            return  # already correct — idempotent no-op
        arr[:] = [e for e in arr if not self._mine(e)] + [self.entry()]

    def strip(self, hooks_block: dict):
        if self.event in hooks_block:
            hooks_block[self.event][:] = [e for e in hooks_block[self.event] if not self._mine(e)]


def release(d: dict, entry: dict, keep_owned=(), keep_markers=(), keep_hooks=None):
    """Remove from `d` what a recorded Merge entry put there, except what is still
    wanted. Touches only recorded key paths, recorded marker hooks and recorded hook
    groups — never anything agentsync did not write."""
    keep_hooks = keep_hooks or {}
    for path in entry.get("owned", []):
        if tuple(path) not in keep_owned:
            del_path(d, tuple(path))
    hb = d.get("hooks")
    if not isinstance(hb, dict):
        return
    touched = set()
    for event, marker in entry.get("markers", []):
        if (event, marker) not in keep_markers and event in hb:
            HookSpec(event, "", marker).strip(hb)
            touched.add(event)
    for event, groups in entry.get("hooks", {}).items():
        if event in hb:
            gone = [g for g in groups if g not in keep_hooks.get(event, [])]
            hb[event][:] = [e for e in hb[event] if e not in gone]
            touched.add(event)
    for event in touched:
        if event in hb and not hb[event]:
            del hb[event]
    if not hb:
        del d["hooks"]


class Merge(Target):
    """A file shared with the user. We own specific key-paths (replaced wholesale) and
    specific hooks (kept exactly-once); everything else is preserved."""
    def __init__(self, path: Path, owned: list, hooks: list, label: str, extra_hooks: dict | None = None):
        self.path, self.owned, self.hooks, self.label = path, owned, hooks, label
        self.extra_hooks = extra_hooks or {}   # event -> [user hook groups], merged additively

    def record_entry(self) -> dict:
        return {"kind": "merge", "owned": [list(p) for p, _ in self.owned],
                "markers": [[s.event, s.marker] for s in self.hooks],
                "hooks": self.extra_hooks}

    def _release_stale(self, d: dict, prev: dict | None):
        """Drop what the previous apply owned here that the config no longer asks for."""
        if prev:
            release(d, prev, keep_owned={p for p, _ in self.owned},
                    keep_markers={(s.event, s.marker) for s in self.hooks},
                    keep_hooks=self.extra_hooks)

    def _desired(self, cur: dict, prev: dict | None = None) -> dict:
        d = copy.deepcopy(cur)
        self._release_stale(d, prev)
        for path, value in self.owned:
            set_path(d, path, value)
        if self.hooks or self.extra_hooks:
            hb = d.setdefault("hooks", {})
            for spec in self.hooks:
                spec.sync(hb)
            for ev, groups in self.extra_hooks.items():
                arr = hb.setdefault(ev, [])
                for g in groups:
                    if g not in arr:
                        arr.append(g)
        return d

    def _without(self, cur: dict, prev: dict | None = None) -> dict:
        d = copy.deepcopy(cur)
        self._release_stale(d, prev)
        for path, _ in self.owned:
            del_path(d, path)
        hb = d.get("hooks", {})
        for spec in self.hooks:
            spec.strip(hb)
        for ev, groups in self.extra_hooks.items():
            if ev in hb:
                hb[ev][:] = [e for e in hb[ev] if e not in groups]
        for ev in [k for k, v in hb.items() if not v]:
            del hb[ev]
        if "hooks" in d and not d["hooks"]:
            del d["hooks"]
        return d

    def process(self, ctx, rep):
        cur = load_json(self.path) or {}
        prev = ctx.record.entry(self.path)
        target = self._without(cur, prev) if ctx.verb == "uninstall" else self._desired(cur, prev)
        if target == cur:
            (rep.skipped if ctx.verb == "uninstall" else rep.ok)(f"{self.label}: {self.path}")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} managed keys differ",
                          self.path.name, dump(cur), dump(target))
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if ctx.verb == "uninstall":
            ctx.ledger.forget(self.path)  # what remains is the user's own file again
        else:
            backup_once(self.path, ctx.ledger)
        if self.path.is_symlink():
            self.path.unlink()
        self.path.write_text(dump(target))
        (rep.removed if ctx.verb == "uninstall" else rep.wrote)(f"{self.label}: {self.path}")


class Stale(Target):
    """A path an adapter managed on its last apply that the config no longer asks for.
    Apply and uninstall release exactly what the record says agentsync put there — a
    link still pointing at its recorded source, an owned file, the recorded keys and
    hooks of a shared file; verify and diff report it as drift."""

    def __init__(self, path: Path, entry: dict):
        self.path, self.entry = path, entry
        self.label = f"stale-{entry.get('kind', '?')}"

    def process(self, ctx, rep):
        kind = self.entry.get("kind")
        if kind == "link":
            self._link(ctx, rep)
        elif kind == "file":
            self._file(ctx, rep)
        elif kind == "merge":
            self._merge(ctx, rep)

    def _link(self, ctx, rep):
        ours = self.path.is_symlink() and os.readlink(self.path) == self.entry["src"]
        if not ours:
            rep.ok(f"{self.label}: {self.path} already released")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} is no longer configured")
            return
        self.path.unlink()
        self._restore(ctx)
        rep.removed(f"{self.label}: {self.path}")

    def _file(self, ctx, rep):
        if not self.path.exists() or self.path.is_symlink():
            rep.ok(f"{self.label}: {self.path} already released")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} is no longer configured",
                          self.path.name, self.path.read_text(), "")
            return
        self.path.unlink()
        self._restore(ctx)
        rep.removed(f"{self.label}: {self.path}")

    def _merge(self, ctx, rep):
        cur = load_json(self.path) or {}
        target = copy.deepcopy(cur)
        release(target, self.entry)
        if target == cur:
            rep.ok(f"{self.label}: {self.path} already released")
            return
        if ctx.check:
            self._pending(ctx, rep, f"{self.label}: {self.path} holds keys no longer configured",
                          self.path.name, dump(cur), dump(target))
            return
        self.path.write_text(dump(target))
        rep.removed(f"{self.label}: {self.path} released keys no longer configured")

    def _restore(self, ctx):
        bak = self.path.with_name(self.path.name + ".bak")
        if bak.exists():
            bak.replace(self.path)
        ctx.ledger.forget(self.path)


class CliMcp(Target):
    """User-scope MCP servers a harness keeps in a file agentsync cannot merge (Claude's
    stateful ~/.claude.json, Codex's TOML config), so they go through the harness's own
    CLI. The adapter supplies the argv that adds one server and the argv that removes
    one. Idempotent: a sidecar records the imported set; unchanged => no CLI churn;
    dropped servers are pruned. Skipped unless writing into the real $HOME with the CLI.
    `unsupported` names servers the CLI cannot express, each with the reason."""
    label = "mcp-import"

    def __init__(self, cli: str, servers: dict, sidecar: Path, add, remove,
                 unsupported: dict | None = None):
        self.cli, self.servers, self.sidecar = cli, servers, sidecar
        self.add, self.remove = add, remove
        self.unsupported = unsupported or {}

    def _prev(self) -> dict:
        return load_json(self.sidecar) or {}

    def _run(self, argv: list) -> bool:
        return subprocess.run([self.cli, *argv], capture_output=True).returncode == 0

    def process(self, ctx, rep):
        import shutil
        for name, reason in self.unsupported.items():
            rep.skipped(f"mcp-import: {name} left out ({reason})")
        have_cli = bool(shutil.which(self.cli))
        manageable = ctx.root == Path.home() and have_cli
        prev = self._prev()
        if ctx.check:
            if not manageable:
                rep.skipped(f"mcp-import: not manageable here (sandbox or no `{self.cli}` CLI)")
            elif prev != self.servers:
                self._pending(ctx, rep, f"mcp-import: {self.cli} MCP servers differ",
                              f"{self.cli}-mcp", dump(prev), dump(self.servers))
            else:
                rep.ok("mcp-import: up to date")
            return
        if ctx.verb == "uninstall":
            if have_cli:
                for name in prev:
                    self._run(self.remove(name))
            if self.sidecar.exists():
                self.sidecar.unlink()
            rep.removed(f"mcp-import: removed {self.cli} MCP servers")
            return
        # apply
        if not manageable:
            rep.skipped(f"mcp-import: sandbox or no `{self.cli}` CLI — import skipped")
            return
        if prev == self.servers:
            rep.ok("mcp-import: up to date")
            return
        for name in set(prev) - set(self.servers):
            self._run(self.remove(name))
            rep.removed(f"mcp-import: prune {name}")
        added = {}
        for name, spec in self.servers.items():
            self._run(self.remove(name))
            if self._run(self.add(name, spec)):
                added[name] = spec
                rep.wrote(f"mcp-import: {name}")
            else:  # left out of the record, so verify reports it and the next apply retries
                rep.skipped(f"mcp-import: {name} (`{self.cli}` refused it)")
        self.sidecar.parent.mkdir(parents=True, exist_ok=True)
        self.sidecar.write_text(dump(added))
