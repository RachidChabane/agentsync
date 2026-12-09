# agentsync

[![CI](https://github.com/RachidChabane/agentsync/actions/workflows/ci.yml/badge.svg)](https://github.com/RachidChabane/agentsync/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Dependencies: none](https://img.shields.io/badge/deps-stdlib%20only-brightgreen)

**One declarative config, rendered into every AI coding assistant — plus a
determinism-over-AI protocol that makes itself stick in every repo.**

You configure your AI coding setup *once* — instructions, MCP servers, skill
availability, enforcement — and `agentsync` renders it into each tool's native files
(Claude Code, GitHub Copilot CLI, OpenCode, VS Code Copilot, Codex CLI, Gemini CLI,
Cursor, Windsurf, Zed, Cline). It's LLM-agnostic, harness-agnostic, and token-efficient by design. What one
tool learns about a project is not locked into it either: a starting session is told
what the other tools remember ([cross-harness memory](#cross-harness-memory)).

```bash
# one-liner
curl -fsSL https://raw.githubusercontent.com/RachidChabane/agentsync/main/install.sh | bash

# or without cloning (CLI only; put your config in ~/.config/agentsync)
pipx install git+https://github.com/RachidChabane/agentsync   # or uvx --from git+... agentsync

# or by hand
git clone https://github.com/RachidChabane/agentsync && cd agentsync
./init.sh          # detects your harnesses, creates config/, installs the CLIs
#                    edit config/{instructions.md, mcp.json, skills.json} ...
make apply         # ... then render it into every tool
```

First run stops after creating `config/` (so placeholders never reach your live tools).
After that, edit `config/` and re-run `make apply` to update — idempotent.

## Repo map

```text
core/                 the engine — mechanism only, never holds personal data
  agentsync.py          reconciler CLI: apply / verify / diff / uninstall / doctor / docs
  targets.py            declarative convergence primitives (Link, File, Json, Merge, CliMcp)
  adapters/             one module per harness — the ONLY place per-harness knowledge lives
  enforcement/          determinism-protocol hooks (commit gate, session nudge, OpenCode plugin)
  memory/               cross-harness memory: digest of the other harnesses' notes + its hook and plugin
  plugpack.py           sibling concern: `agentsync pack` — plugin bundle → marketplace trees
  spec_watch.py         weekly drift check of the upstream docs the adapters' facts came from
  gen_docs.py           generates the inventory docs;  skills.py: skill sourcing + tiers
config/               YOUR policy — git-ignored, private; created by init.sh from …
config.example/       … this tracked template (instructions.md, mcp.json, skills.json, …)
skills/               agentsync's OWN Agent Skills (the LLM-judgment layer: add-harness,
                      author-verify, import-config) — NOT your skills; yours are
                      configured in config/skills.json and only linked from elsewhere
examples/demo-bundle/ canonical plugin bundle: input for `agentsync pack` and its tests
tests/                sandboxed suite behind `make verify`; golden/ pins rendered output
docs/                 ci.md is the only human doc — spec-sources.json + spec-snapshots/
                      are machine-managed state for spec_watch (generated; don't edit)
bin/agentsync         the CLI shim that init.sh symlinks onto your PATH
install.sh            curl-able one-liner: clones the repo, then runs …
init.sh               … clone-side setup: detect harnesses, create config/, apply
Makefile              deterministic front door (make help / init / apply / verify)
```

Three things are all called "skills"; they are different: `skills/` (this repo's own
judgment-layer skills), `config/skills.json` (which of *your* skills go to which
harness), and a bundle's `skills/` dir (content that `pack` ships verbatim).

## Commands

`init.sh` puts an `agentsync` CLI on your PATH; run it from anywhere (it operates on the
repo's `config/`):

| Command | What it does |
|---|---|
| `agentsync apply` | render config into every enabled harness (idempotent) |
| `agentsync verify` | read-only drift check; exit 1 if any harness diverged |
| `agentsync diff` | **preview the exact change** (unified diff) before touching anything |
| `agentsync uninstall` | remove only what agentsync added; restore `.bak` originals |
| `agentsync doctor` | health check: harnesses, runners, PATH, MCP auth, drift, broken links |
| `agentsync docs` | regenerate the inventory docs (also runs automatically on every `apply`) |
| `agentsync memory` | print what the other harnesses remember about the current project (`--for NAME` leaves that harness's own notes out) |
| `agentsync pack SRC` | package one plugin bundle into Claude Code + Copilot marketplace trees (`--check` gates CI) |

`--root DIR` targets a sandbox instead of `$HOME`; `--harness NAME` limits scope.
`verify --json` / `diff --json` emit machine-readable output (same exit codes) for CI
gating — a copy-paste GitHub Action lives in [`docs/ci.md`](docs/ci.md).

### Project scope (team-shared)

`agentsync apply --project [DIR]` reads config from the repo's own `.agentsync/`
(instructions.md, mcp.json, profile.json) and renders **committed** files teammates
share: `CLAUDE.md` + `.mcp.json`, `.github/copilot-instructions.md`, `opencode.json` +
`.opencode/agentsync-instructions.md`, `.vscode/mcp.json`, `AGENTS.md`,
`.cursor/mcp.json`, plus the capture ledger `.agentsync/originals.json`. Secrets stay out — remote-server
auth renders as `${ENV_VAR}` headers, never this machine's values. `verify --project
--json` in CI fails the PR when someone hand-edits a rendered file (see `docs/ci.md`).
User-scope concerns (skills, hooks, inventory docs) deliberately stay in `$HOME`.

### Plugin packaging (one bundle → every marketplace)

```bash
agentsync pack examples/demo-bundle           # -> examples/demo-bundle/dist/{claude,copilot}
agentsync pack examples/demo-bundle --check   # CI: exit 1 if dist/ drifted from the bundle
```

The same thesis applied to the emerging plugin/marketplace standards: one canonical
bundle — skills (Agent Skills standard, copied byte-for-byte), agents whose tool grants
are written **once** in a neutral vocabulary, optional commands and MCP servers —
renders into each tool's native plugin + marketplace format: Claude Code
(`.claude-plugin/`, bare-key `.mcp.json`) and GitHub Copilot CLI / VS Code
(`.github/plugin/`, `mcpServers`-wrapped). Each output tree is a directly installable
marketplace: `claude plugin marketplace add ./dist/claude`, `copilot plugin marketplace
add ./dist/copilot` (both CLIs need the `./` — a bare `a/b` parses as a GitHub repo). Lossy translations (a Claude-only `model` alias, VS-Code-only
`handoffs`, an unmappable tool id) always **warn**, never degrade silently; `--strict`
turns warnings into exit 2. Bundle layout and the neutral tool vocabulary are in
`core/plugpack.py`'s docstring; every format fact was verified against primary sources
and those pages are spec-watched (below).

## What agentsync owns vs preserves

agentsync edits *shared* config files (your `settings.json`) by **merge**: it owns a few
specific keys and leaves everything else alone. So `agentsync diff` before `apply` shows
exactly what moves, and anything not listed below is yours to hand-edit freely.

| Harness | Owned (set from `config/`, hand-edits overwritten) | Preserved |
|---|---|---|
| Claude | `CLAUDE.md`; `skillOverrides`; the SessionStart + PreToolUse[Bash] determinism hooks; the SessionStart + UserPromptSubmit memory hooks; `mcp-servers.json` + user-scope MCP | every other settings key/hook; its memory directory |
| Copilot | `copilot-instructions.md`; `disabledSkills`; the userPromptSubmitted + preToolUse hooks; the sessionStart memory hook; `mcp-config.json` | everything else |
| OpenCode | `opencode.json` keys `mcp`, `permission.skill`, `instructions`; the rendered `~/.config/agentsync/opencode-instructions.md`; the `determinism.js` and `agentsync-memory.js` plugin links | every other key |
| VS Code | the instructions block, `chat.useCustomAgentHooks`, its `chat.hookFilesLocations` + a dedicated `vscode-hooks.json` | everything else; its memory files |
| Codex | `~/.codex/AGENTS.md`; the SessionStart + PreToolUse[Bash] determinism hooks and the SessionStart + UserPromptSubmit memory hooks in `hooks.json`; the MCP servers added through `codex mcp add`; one link per visible skill in `skills/` | `config.toml`; every other hook; its memories |
| Gemini | `~/.gemini/AGENTS.md`; `settings.json` keys `context.fileName`, `mcpServers`, `skills.disabled`; the SessionStart + BeforeTool[run_shell_command] determinism hooks; the SessionStart + BeforeAgent memory hooks | every other settings key/hook; `GEMINI.md` and its project memory |
| Cursor | `mcpServers` in `~/.cursor/mcp.json` (global rules are settings-UI-only — no file to manage) | every other key |
| Windsurf | `global_rules.md`; `mcpServers` in `mcp_config.json` | every other key |
| Zed | `~/.config/zed/AGENTS.md` (its MCP lives in JSONC `settings.json` — untouched) | everything else |
| Cline | `Rules/agentsync.md`; `mcpServers` in `~/.cline/mcp.json` | every other key; a project's `memory-bank/` |

Owned hooks are keyed by script name, so a stale entry left after the repo moves is
replaced (not duplicated) and shows up in `verify`. Want to change an owned value? Edit
`config/`, not the tool's file.

What the config stops declaring is released: each adapter records what it put in place
(`~/.config/agentsync/managed.json`), and the next `apply` removes exactly that — a
dropped settings key, passthrough hook or skill link — while hooks and links agentsync
never wrote stay. `verify` reports a pending release as drift.

Originals are captured once, on first contact with a path: a `.bak` when a real file
was there, and an entry in `~/.config/agentsync/originals.json` either way, so a file
agentsync wrote itself is never mistaken for yours. `uninstall` restores each `.bak`
and forgets the path.

---

## Why

Every AI coding tool wants the same things configured — system instructions, which MCP
servers to load, which skills to expose, guardrails — but each in its own file format
and location. Keep them by hand and they drift. `agentsync` makes one source of truth
and a deterministic renderer, so:

- change a rule once → every tool gets it;
- a read-only `verify` proves no tool has drifted;
- the same config reproduces on a fresh machine in one command.

It ships with a second idea baked in as the reference feature: the **determinism
protocol** — *if a repeatable task can be made deterministic, it should be; use AI only
for work that needs judgment that can't be encoded.* It's on by default and genuinely
optional: set `"enforcement": false` in `config/profile.json` for config-sync only. See
below.

---

## Two pillars

### 1. Config sync (the engine)

```
config/ (yours)                core/ (the engine, harness-agnostic)
├── instructions.md            ├── agentsync.py    reconciler: apply/verify/diff/…
├── skills.json   (tiers       ├── targets.py      declarative target model
│                  + sources)  ├── adapters/       one per harness (the only
├── mcp.json      (servers)    │   ├── claude.py    per-harness knowledge)
├── profile.json  (enabled)    │   ├── copilot.py
└── overrides.json (passthru)  │   ├── opencode.py / vscode.py
                               ├── skills.py       skill source resolution (local/git)
                               └── util.py         context, report, fs primitives
```

You bring `config/`; the engine renders it. Each **adapter** translates the shared
config into one harness's dialect. Adding a new harness = one new adapter module + one
registry line — nothing else changes.

Two `config/` knobs make agentsync able to own your *whole* setup, not just four
concerns:
- **Skill sourcing** — a skill entry can carry a `source` (local dir or git URL) and
  agentsync symlinks it into Claude's & Copilot's skills dirs (cloning/pulling git
  sources on apply), so skills are managed declaratively, not by hand.
- **Per-harness tiers** — `tier` may also be a map from harness name to tier with a
  required `"default"` key: `{"tier": {"default": "on", "claude": "off"}}`. A harness
  uses its own entry, else `default`; unknown harnesses or tiers fail loudly. Linking
  is independent of tier: a skill is symlinked into every harness's skills dir, and a
  hidden tier is applied through that harness's settings.
- **Settings passthrough** (`overrides.json`) — own arbitrary per-harness settings keys
  (plugins, status line, model effort) and add your own hooks alongside the determinism
  ones. This is what lets agentsync replace a hand-maintained config wholesale.

| Concern | Claude Code | Copilot CLI | OpenCode | VS Code Copilot |
|---|---|---|---|---|
| Instructions | `~/.claude/CLAUDE.md` | `~/.copilot/copilot-instructions.md` | `opencode.json` ref → rendered file | inlined in settings |
| MCP servers | artifact + CLI import | `mcp-config.json` | `opencode.json` `mcp` | — (no surface) |
| Skill tiers | `skillOverrides` (4-way) | `disabledSkills` | `permission.skill` | — |
| Enforcement | hooks | hooks | JS plugin | own hooks file |
| Memory recall | SessionStart hook | sessionStart hook | JS plugin | own hooks file |

Dashes are honest **graceful degradation**: VS Code exposes no MCP/skill surface, so the
adapter declares it doesn't manage those (`capabilities()`) instead of faking it. The
same applies to the file-based harnesses (Cursor, Windsurf, Zed, Cline): instructions
and/or MCP where the tool has a real file surface, nothing faked where it doesn't.

Codex CLI and Gemini CLI take all five rows. Codex keeps settings and MCP servers in
`config.toml`, which is not rendered: its servers go through `codex mcp add`, a server
that needs a request header is reported and left out, `overrides.json` accepts only
`hooks` for it, and a skill tiered `user-invocable-only` or `off` is not linked (Codex has no setting that
hides a skill from the model alone). Codex runs a hook
once it is trusted: open `/hooks` in Codex after the first `apply`. Gemini CLI writes
what it is asked to remember into `~/.gemini/GEMINI.md`, so the instructions are
rendered beside it as `AGENTS.md` and `context.fileName` names both files.

Instructions are **rendered**, never symlinked: every harness gets its own copy (a
file, or an inline settings block), so an edit to `config/` reaches the tools on the
next `agentsync apply`, and `verify` reports a stale copy as drift.

- **Includes** — a line holding exactly `@include <path>` is replaced by that file's
  text in every harness, user and project scope. The path is relative to the file
  holding the directive and must stay inside the config dir. Keep a self-contained
  block of rules (one employer, one client, one machine) in its own file, such as
  `config/instructions/work.md`, and pull it in with one line: delete that line and
  re-apply, and the block leaves every harness. The same text inside a fenced code
  block, indented, or mid-sentence is not a directive. An included file cannot include
  another; a nested, cyclic or missing target aborts every verb with `file:line`
  before anything is written.
- **Layers** — when the target is a directory, it is a *layer*: a directory shaped
  like `config/` (`instructions.md`, `mcp.json`, `skills.json`, `overrides.json`, each
  optional). `@include layers/work/` splices the layer's text at that line and merges
  its JSON into the config, so one line brings in — and, once deleted, takes out —
  a whole context: rules, MCP servers, skills, settings and hooks. Server and skill
  names must be unique across the base and its layers; overrides merge recursively
  (objects merge, lists concatenate, scalars must agree), and any conflict aborts with
  the layer file and key path. A layer can only be included from `instructions.md`.
  A machine picks its layers in its local `profile.json`: `"layers": ["work"]` keeps
  only the listed layers, `[]` keeps none, and without the key every included layer
  applies. A layer left out leaves that machine like a deleted line would; a listed
  name that `instructions.md` does not include is refused.
- **Services** — a `services.json` (in `config/` or in a layer) declares background
  jobs the config keeps installed, each as two commands:
  `{"services": {"sync-agent": {"install": ["script/sync-agent", "install"],
  "uninstall": ["script/sync-agent", "uninstall"]}}}`. A first word holding a slash is
  resolved against the declaring directory, so a layer ships its own scripts. `apply`
  runs `install` once, and again only when the commands change (the old `uninstall`
  runs first); a service the config stops declaring — a deleted `@include` line
  included — has its recorded `uninstall` run on the next `apply`, and `agentsync
  uninstall` runs them all. A failing command keeps the record, exits non-zero and is
  retried. `verify` and `diff` execute nothing and report the difference as drift.
  Commands run only against the real `$HOME`; a `--root` sandbox and project scope
  (which refuses `services.json`) never run or record one.
- **Per-harness variants** — `config/instructions.<harness>.md` is appended to the
  shared instructions for that harness only (it may use `@include` too, for files).

### Cross-harness memory

Each harness keeps what it learns about a project in its own place and reads only its
own, so switching tools on a project starts from nothing. agentsync leaves every store
where it is and never writes to one. When a session starts, it tells the harness what
the *other* harnesses remember about the current project. Harnesses also run side by
side: an open session is told, at its next prompt, what the others have noted since it
was last told, and nothing when there is nothing new (Gemini CLI keeps such an update
for the turn it arrives in). The digest at the start:

```text
## claude: project notes, updated 2026-12-09
Directory: /Users/me/.claude/projects/-Users-me-dev-shop/memory
- [Staging database](project_staging_db.md) — listens on port 6543
- [Release day](feedback_release_day.md) — Thursdays only
```

It is an index, not a copy: one line per note, the directory that holds the full
notes (the agent opens the one it needs), who wrote it and when it last changed. A
store that is a single file (Gemini's `GEMINI.md`) is listed by its own lines. The
whole digest is capped at 8,000 characters, split evenly between stores; a list that
does not fit ends with how many entries remain and where to read them. A project
nobody has notes on adds nothing to the session.

| Harness | Its notes, read for the others | How it is told about the others' | Told again while open |
|---|---|---|---|
| Claude Code | `~/.claude/projects/<repo>/memory/` (`MEMORY.md` index + one file per note) | SessionStart hook | UserPromptSubmit hook |
| VS Code Copilot | memory-tool files in the extension's storage: user notes, and the notes of the workspace opened on the project | SessionStart hook in its hooks file (Local harness); its Copilot harness reads Copilot CLI's hooks | no |
| Copilot CLI | none — Copilot Memory is stored by GitHub, not on disk | sessionStart hook | no — it drops what a per-prompt hook prints |
| OpenCode | none — it keeps no notes | plugin (system prompt; OpenCode 2, and 1.18.29 or later) | the digest is rebuilt every five minutes |
| Codex CLI | `~/.codex/memories_v2/` or `~/.codex/memories/` (`memory_summary.md`; the one updated last), when its `memories` feature is on; one store for every project | SessionStart hook | UserPromptSubmit hook |
| Gemini CLI | `~/.gemini/GEMINI.md`, and the project's private memory directory `~/.gemini/tmp/<project>/memory/` (`MEMORY.md` index) | SessionStart hook | BeforeAgent hook |
| Cline | the project's `memory-bank/` directory | a paragraph in its rules file | no |
| Windsurf | none — the format of its generated memories is undocumented | a paragraph in `global_rules.md` | no |
| Zed | none — it keeps no notes | a paragraph in its `AGENTS.md` | no |
| Cursor | none | nothing — it has no user-scope file to carry the paragraph | no |

A harness without session hooks gets a paragraph in its instructions telling the agent
to run `agentsync memory --for <name>` when it starts work in a project; that one
depends on the agent doing it. `agentsync memory` prints the same digest for you.

Notes are background, and the digest says so: the request and the project's
instruction files come first, and when two harnesses disagree the list updated last
is the likelier to be current. Nothing is merged or deduplicated. Opt out with
`"memory": false` in `profile.json`; the next `apply` removes the hooks, the plugin
and the paragraph. Project scope (`--project`) never carries any of it: memory is
local to a machine.

### 2. The determinism protocol (the reference feature)

A portable convention + enforcement so repeatable work becomes scripts, not repeated AI
calls (cheaper, predictable, testable):

- **Convention** — the standard verb set `setup` / `verify` / `test` / `run`
  ([Scripts to Rule Them All](https://github.com/github/scripts-to-rule-them-all)),
  exposed through whatever **task runner** the repo uses — `make`, `mise`, `just`, or
  npm. The verbs are the standard; the runner is just a binding.
- **Adoption** — `scaffold-determinism` drops a front door (default: a `Makefile`) with
  the standard verbs into any repo, in one command.
- **Enforcement** (wired by `agentsync apply`, per harness; skip it all with
  `"enforcement": false` in `profile.json`):
  - a **session nudge** surfaces the repo's tasks (or tells the agent to scaffold);
  - a **commit gate** runs the repo's fast `verify` before any agent `git commit` and
    blocks on failure. It **fails open** — no runner, no `verify` verb, or a timeout all
    let the commit through, so it can never wedge a repo.

`verify` is the fast, read-only, commit-safe verb; slow suites go under `test`.

---

## vs. rulesync / mcpm

Different bets. [rulesync](https://github.com/dyoshikawa/rulesync) is *broad*: it
generates and imports config across 30+ tools, one-shot. [mcpm](https://github.com/pathintegral-institute/mcpm)
manages MCP servers only. agentsync is *narrow and stateful*: ten harnesses, but a full
reconciliation loop — `verify` (drift, exit 1), `diff` (preview), `uninstall` (surgical,
`.bak` restore) — plus the determinism enforcement layer, none of which either offers.
Pick agentsync when you want your AI config *controlled* (CI-gated drift, reversible
installs), not just generated.

No import converter, on purpose: agentsync's sources are already the open formats —
instructions are plain markdown (AGENTS.md-style), skills are standard
[Agent Skills](https://code.claude.com/docs/en/skills) (`SKILL.md`) directories linked
as-is — so existing files drop in, and rulesync can convert the exotic ones.

## Requirements

- **bash**, **python3** (stdlib only — no pip installs), **git**.
- For the determinism front door: any one of **make** / **mise** / **just** / **npm**
  (make is preinstalled almost everywhere; the scaffolder defaults to it).
- Node is only needed if you use the OpenCode plugin.

## Extending

- **New harness** → add `core/adapters/<name>.py` (subclass `Adapter`, implement
  `capabilities()` + `targets()`), then add it to `ADAPTERS` in `core/adapters/__init__.py`.
  The reconciler is closed for modification (Open/Closed). Or just run the `add-harness`
  skill.
- **New task runner** → extend the four `case` blocks in `core/enforcement/_runner.sh`
  (and the `detect()` table in `opencode-plugin.js`).

## Inventory docs (auto-maintained)

`config/docs/{skills,mcps,hooks,agents}.md` — one line per item — are **generated from
the sources** (each skill's/agent's `description:` frontmatter, `mcp.json`, the wired
hooks). They regenerate on every `agentsync apply` and are drift-checked by `agentsync
verify`, so they never go stale and nobody has to remember to update them. Don't hand-edit
them (each carries an AUTO-GENERATED banner).

## Skills — the LLM-judgment layer

The engine is deterministic; tasks that genuinely need judgment ship as Agent Skills in
`skills/`, each pairing a deterministic scaffold with forced judgment steps:

- **add-harness** — support a new harness. A script scaffolds + registers the adapter
  (deterministic); you read the harness's docs and fill its config/hook mapping (judgment).
- **author-verify** — fill a repo's `verify` verb. A script scans for fast checks
  (deterministic); you pick the read-only ones (judgment).
- **import-config** — migrate a hand-built config into `config/`. You synthesize it
  (judgment); `diff-prove.sh` proves nothing's lost (deterministic) before you switch.

That's the determinism principle applied to agentsync itself: deterministic where
encodable, AI only where it isn't — and the boundary is explicit, not blurred.

## Verify / test

```bash
make verify     # syntax-checks every source + runs the suite, writes nothing to $HOME
```

Tests run the reconciler into a temp dir (never your real config) and exercise the
commit gate in a throwaway git repo. See `ARCHITECTURE.md` for the design rationale.

## Project

- **Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) (extension points + roadmap).
- **Security:** [`SECURITY.md`](SECURITY.md) — and never push your private `config/`.
- **Changes:** [`CHANGELOG.md`](CHANGELOG.md) · **Conduct:** [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- **License:** [MIT](LICENSE).

> Status: early but fully tested. The engine is dependency-free and the API may still
> shift before 1.0 — pin a commit if you need stability.
