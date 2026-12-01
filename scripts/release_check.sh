#!/usr/bin/env bash
# Release check: did a site's migrate take the code it runs? Read-only. Prints every gap, then PASS or FAIL.
#
#   scripts/release_check.sh [--root <dir>] <runner> [runner args...]
#
# It lists every nirmaan_stack patches.txt entry with no `tabPatch Log` row that Frappe counts as run, and every
# data field of a doctype JSON with no column in its table (fields of Frappe's no-column types, `no_value_fields`,
# and Single doctypes aside). The code read is the one where the site runs: the app folder there, or --root <dir>
# (a folder holding patches.txt and <module>/doctype/<name>/<name>.json, as the app folder does).
#
# <runner> is a command that runs a Python file with the site connected, given the file's path as its first
# argument and the file's own arguments after it. On a dev box, this env:
#   scripts/release_check.sh scripts/devenv/devenv.sh script <task>
#
# Exit: 0 PASS, 1 FAIL (gaps listed), 2 the check did not run (the runner failed or printed no verdict).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ARGS=()
if [ "${1:-}" = --root ]; then ARGS=(--root "${2:?--root needs a folder}"); shift 2; fi
[ $# -gt 0 ] || { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

OUT="$("$@" "$HERE/release_check.py" "${ARGS[@]+"${ARGS[@]}"}" 2>&1)"; CODE=$?
printf '%s\n' "$OUT"
VERDICT="$(tail -n 1 <<<"$OUT")"
if [ "$CODE" = 0 ] && [ "$VERDICT" = PASS ]; then exit 0; fi
if [ "$CODE" = 1 ] && [ "$VERDICT" = FAIL ]; then exit 1; fi
echo "release check did not run (runner exit $CODE, no verdict line)" >&2
echo "FAIL"
exit 2
