#!/usr/bin/env bash
# Memory recall: tells a harness what the other harnesses remember about this project, at session start and, at each prompt, what they noted since.
#
#   memory-recall.sh <harness>      hook event JSON on stdin, the harness's hook reply on stdout
#
# The reply is built by `agentsync memory --for <harness> --hook` (core/memory), which
# wraps the digest the way that harness reads hook context. Prints nothing when no
# other harness holds a note, or none that is new. Always exits 0: a session never fails on its memory.
set +e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ -n "${1:-}" ] || exit 0
started_in="$PWD"
cd "$DIR/../.." && python3 -m core.agentsync memory --for "$1" --hook --cwd "$started_in" 2>/dev/null
exit 0
