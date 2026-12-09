#!/usr/bin/env bash
# One-command setup. Detects which AI coding harnesses are installed, creates your
# editable config/ from the example (first run only), applies it, and installs the
# scaffold-determinism CLI on PATH. Idempotent — safe to re-run after editing config/.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO"

echo "== Detect installed harnesses =="
detected=()
have() { command -v "$1" >/dev/null 2>&1; }
add() { detected+=("$1"); echo "  $1"; }
{ [ -d "$HOME/.claude" ]   || have claude;   } && add claude   || true
{ [ -d "$HOME/.copilot" ]  || have copilot;  } && add copilot  || true
{ [ -d "$HOME/.config/opencode" ] || have opencode; } && add opencode || true
{ [ -d "$HOME/Library/Application Support/Code" ] || [ -d "$HOME/.config/Code" ] || have code; } \
  && add vscode || true
{ [ -d "$HOME/.cursor" ]           || have cursor;   } && add cursor   || true
{ [ -d "$HOME/.codeium/windsurf" ] || have windsurf; } && add windsurf || true
{ [ -d "$HOME/.config/zed" ]       || have zed;      } && add zed      || true
{ [ -d "$HOME/.cline" ] || [ -d "$HOME/Documents/Cline" ] || have cline; } && add cline || true
{ [ -d "$HOME/.codex" ]    || have codex;    } && add codex    || true
{ [ -d "$HOME/.gemini" ]   || have gemini;   } && add gemini   || true
[ ${#detected[@]} -gt 0 ] || echo "  none detected — edit config/profile.json by hand"

echo "== Config =="
first_run=0
if [ ! -d config ]; then
  cp -R config.example config
  first_run=1
  echo "  created config/ from config.example (edit it; it's yours)"
else
  echo "  config/ exists — leaving it untouched"
fi
# Write the detected harness list into profile.json (only on first run / when empty).
if [ ${#detected[@]} -gt 0 ]; then
  python3 - "$REPO/config/profile.json" "${detected[@]}" <<'PY'
import json, sys
path, harnesses = sys.argv[1], sys.argv[2:]
d = json.load(open(path)) if __import__("os").path.exists(path) else {}
d["harnesses"] = harnesses
json.dump(d, open(path, "w"), indent=2); open(path, "a").write("\n")
print(f"  profile harnesses = {', '.join(harnesses)}")
PY
fi

echo "== Make scripts executable =="
chmod +x core/enforcement/*.sh core/memory/*.sh init.sh bin/agentsync 2>/dev/null || true

echo "== Install CLIs on PATH =="
mkdir -p "$HOME/.local/bin"
ln -sfn "$REPO/bin/agentsync" "$HOME/.local/bin/agentsync"
ln -sfn "$REPO/core/enforcement/scaffold.sh" "$HOME/.local/bin/scaffold-determinism"
echo "  $HOME/.local/bin/{agentsync, scaffold-determinism}"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "  note: add ~/.local/bin to PATH" ;; esac

if [ "$first_run" = 1 ]; then
  echo
  echo "config/ is fresh from the template — NOT applied yet (it still has placeholders)."
  echo "Next: edit config/{instructions.md, mcp.json, skills.json}, then run:  make apply"
  exit 0
fi

echo "== Apply config to harnesses =="
python3 -m core.agentsync apply

echo
echo "Done. Edit config/ and re-run ./init.sh (or 'make apply') to update."
