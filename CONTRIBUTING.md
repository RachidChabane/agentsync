# Contributing to agentsync

Thanks for your interest! agentsync is small, dependency-free, and meant to stay that
way. Please read this before opening a PR.

## Principles

- **Stdlib only.** No third-party Python deps. Hooks are bash; the OpenCode plugin is
  plain JS. If you reach for a dependency, reconsider.
- **Mechanism vs policy.** The engine (`core/`) holds zero personal data. Anything
  user-specific belongs in `config/` (git-ignored) or `config.example/`.
- **Determinism over AI.** Repeatable work is a script + a `make`/`mise`/`just`/npm verb,
  never a thing a human must remember. The repo dogfoods this (`make verify`, generated
  docs). Judgment-only work lives in `skills/` as Agent Skills.

## Dev loop

```bash
make verify     # syntax-checks every source + runs the full test suite. Must pass.
```

`make verify` writes nothing to your `$HOME` — tests run against temp sandboxes. CI runs
the same command on every PR.

## Extension points (the common contributions)

- **Add a harness** → use the `add-harness` skill, or by hand: add
  `core/adapters/<name>.py` (subclass `Adapter`, implement `capabilities()` +
  `targets()`), register it in `core/adapters/__init__.py`, add detection in `init.sh`,
  and an assertion in `tests/test_apply.py`. If the harness keeps notes on disk,
  return them from `memory_stores()`; if it can inject context at session start, wire
  `core/memory/memory-recall.sh` and implement `memory_reply()`; if a hook on its
  per-prompt event can too, name that event in `memory_update_event`. `core/adapters/claude.py` (full) and
  `vscode.py` (instructions-only + its own hooks file) are the two ends to copy from —
  and if the tool is just "one instructions file + one MCP JSON", subclass `FileHarness`
  instead (`windsurf.py` is the model: paths + an MCP entry renderer).
- **Add a task runner** for the determinism protocol → extend the four `case` blocks in
  `core/enforcement/_runner.sh` and the `detect()` table in
  `core/enforcement/opencode-plugin.js`.

## Pull requests

- One focused change per PR. Keep diffs minimal.
- `make verify` green, with a test for new logic.
- Match the surrounding style (comment density, naming).

## Roadmap / good first issues

These are wanted but deliberately not built until there's real demand — pick one up:

- **More harnesses** via the `add-harness` skill (Cursor, Windsurf, Zed and Cline
  shipped on the `FileHarness` base; most new tools are ~10 lines. Codex CLI and Gemini
  CLI, which have hooks and skills, subclass `Adapter`).
- **Homebrew tap** — needs a tagged release plus a separate tap repo; `pipx install`
  (see `pyproject.toml`) covers no-clone installs meanwhile.

## Known limitations (documented, not bugs)

- **Cursor global rules are unmanageable** — they live in Cursor's settings UI, not a
  file; only its MCP (and project-scope AGENTS.md) can be rendered.
- **Zed MCP is unmanaged** — `context_servers` lives inside Zed's JSONC `settings.json`;
  a stdlib-json merge would destroy user comments, so the adapter is instructions-only.
- **No Aider adapter** — Aider has no native MCP and its only persistent config is YAML
  (`~/.aider.conf.yml`), which a stdlib-only engine can't merge safely.
- **OpenCode has no rtk integration** — `rtk hook` has no OpenCode processor, so the
  token-killer proxy can't auto-run there. Not fixable from agentsync.
- **Codex's `config.toml` is not rendered** — a stdlib-only engine cannot merge TOML.
  MCP servers go through `codex mcp add`, which takes no request header, so a server
  with `auth` is left out for Codex; `overrides.json` accepts only `hooks` for it. A
  hook agentsync installs runs once the user has trusted it in Codex's `/hooks`.
- **An open session hears of new notes only where a per-prompt hook can add context**:
  Claude Code, Codex and Gemini CLI (OpenCode's plugin rebuilds the digest every five
  minutes). Copilot CLI drops what such a hook prints, and the harnesses without hooks
  have none, so those sessions see new notes when they next start. Gemini CLI keeps
  what its BeforeAgent hook adds for that turn only.
- **Some memory cannot be read.** Copilot Memory is stored by GitHub and Windsurf's
  generated memories have no documented format, so those harnesses are told what the
  others remember but contribute nothing. A harness without session hooks (Windsurf,
  Zed, Cline) is only pointed at `agentsync memory` by its instructions, and Cursor has
  no user-scope file to carry even that. Claude Code's notes are read from their
  default place: a store moved with `autoMemoryDirectory`, `CLAUDE_CONFIG_DIR` or
  `CLAUDE_CODE_PROJECT_DIR_NAME` is not found. VS Code's workspace notes are matched
  for a single-folder workspace, not a multi-root one. Codex's memories are one store
  for every project and exist only when its `memories` feature is on; they are read
  from `~/.codex`, not from another `CODEX_HOME`.
- **The determinism gate is advisory for agents.** It blocks an agent's `git commit` when
  `verify` fails, but a human's manual commit is not gated (by design — see
  `ARCHITECTURE.md`).
