#!/usr/bin/env bash
# End-to-end tests of scripts/release_check.sh against a dev env's DB, through the devenv runner.
#
#   bash scripts/test_release_check.sh [task]     (default: the env of the worktree this file sits in)
#
# The env must be migrated (devenv.sh test or run migrate does it). Reads only; the one thing it writes is its own
# fixture folder under benches/<task>/tmp/, removed on exit.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$HERE/.." && pwd)"
DEVENV="$APP/scripts/devenv/devenv.sh"
B="$(cd "$APP/../.." && pwd)"
TASK="${1:-$(basename "$B")}"
FAILS=0

pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; FAILS=$((FAILS + 1)); }
run_check() { OUT="$(bash "$HERE/release_check.sh" "$@" "$DEVENV" script "$TASK" 2>&1)"; CODE=$?; }

# 1. A freshly migrated env: every patch is in tabPatch Log and every data field has its column.
run_check
if [ "$CODE" = 0 ] && grep -qx 'PASS' <<<"$OUT"; then pass "migrated env prints PASS and exits 0"
else fail "migrated env: exit $CODE, output:"; echo "$OUT"; fi

echo; [ "$FAILS" = 0 ] && echo "all passed" || { echo "$FAILS failed"; exit 1; }
