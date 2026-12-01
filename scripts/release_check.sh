#!/usr/bin/env bash
# Release check: did a site's migrate take the code it runs? Read-only. Prints every gap, then PASS or FAIL.
#
#   scripts/release_check.sh [--root <dir>] <runner> [runner args...]
#
# It lists every nirmaan_stack patches.txt entry with no `tabPatch Log` row that Frappe counts as run, and every
# data field of a doctype JSON with no column in its table (fields of Frappe's no-column types, `no_value_fields`,
# and Single doctypes aside). Fields added only as Custom Fields are not checked: the app ships none. The code read
# is the one where the site runs: the app folder there, or --root <dir> (a folder holding patches.txt and
# <module>/doctype/<name>/<name>.json, as the app folder does; a relative path is read from the runner's folder).
#
# <runner> is a command that runs a Python file with the site connected (frappe.init and frappe.connect done), given
# the file's path on this machine as its first argument and the file's own arguments after it; it must get the file
# to the site itself if the site runs elsewhere. On a dev box, the env of a task:
#   scripts/release_check.sh scripts/devenv/devenv.sh script <task>
# On production, from the laptop (needs a gcloud login; the session is read-only):
#   scripts/release_check.sh scripts/release_check_prod.sh
#
# Exit: 0 PASS, 1 FAIL (gaps listed), 2 the check did not run (a usage error, or the runner failed or printed no
# verdict as its last line).
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
usage() { sed -n '2,/^[^#]/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
ARGS=()
if [ "${1:-}" = --root ]; then [ $# -ge 2 ] || usage; ARGS=(--root "$2"); shift 2; fi
[ $# -gt 0 ] || usage

OUT="$("$@" "$HERE/release_check.py" "${ARGS[@]+"${ARGS[@]}"}" 2>&1)"; CODE=$?
printf '%s\n' "$OUT"
VERDICT="$(tail -n 1 <<<"$OUT")"
if [ "$CODE" = 0 ] && [ "$VERDICT" = PASS ]; then exit 0; fi
if [ "$CODE" = 1 ] && [ "$VERDICT" = FAIL ]; then exit 1; fi
echo "release check did not run (runner exit $CODE, no verdict line)" >&2
echo "FAIL"
exit 2
