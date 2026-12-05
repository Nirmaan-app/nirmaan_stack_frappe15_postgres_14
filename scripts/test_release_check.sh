#!/usr/bin/env bash
# End-to-end tests of scripts/release_check.sh against a dev env's DB, through the devenv runner.
#
#   bash scripts/test_release_check.sh [task]     (default: the env of the worktree this file sits in)
#
# The env must be migrated (devenv.sh test or run migrate does it). Reads the DB only. It writes its fixture folder
# under benches/<task>/tmp/, removed on exit; the runner also leaves its copy of release_check.py there, as every
# `devenv.sh script` run does with the file it runs.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$(cd "$HERE/.." && pwd -P)"
DEVENV="$APP/scripts/devenv/devenv.sh"
# The env is found as devenv finds it, not from the path this file was called by: a `devenv up` worktree (under
# .claude/worktrees/) is not inside its bench, only linked from benches/<task>/apps/nirmaan_stack.
ROOT="$APP"; while [ "$ROOT" != / ] && [ ! -d "$ROOT/frappe-bench/apps/frappe" ]; do ROOT="$(dirname "$ROOT")"; done
[ "$ROOT" != / ] || { echo "no frappe-bench/ above $APP: run this from a checkout under frappe_docker/development"; exit 2; }
TASK="${1:-}"
if [ -z "$TASK" ]; then
  for d in "$ROOT"/benches/*/apps/nirmaan_stack; do
    [ -e "$d" ] && [ "$(cd "$d" && pwd -P)" = "$APP" ] && { TASK="$(basename "$(dirname "$(dirname "$d")")")"; break; }
  done
  [ -n "$TASK" ] || { echo "no env for $APP: run devenv.sh up in it, or give a task"; exit 2; }
fi
B="$ROOT/benches/$TASK"
[ -d "$B/sites" ] || { echo "no env named $TASK (no $B/sites)"; exit 2; }
FAILS=0

pass() { echo "ok   - $1"; }
fail() { echo "FAIL - $1"; FAILS=$((FAILS + 1)); }
run_check() { OUT="$(bash "$HERE/release_check.sh" "$@" "$DEVENV" script "$TASK" 2>&1)"; CODE=$?; }

# 1. A freshly migrated env: every patch is in tabPatch Log and every data field has its column.
run_check
if [ "$CODE" = 0 ] && grep -qx 'PASS' <<<"$OUT"; then pass "migrated env prints PASS and exits 0"
else fail "migrated env: exit $CODE, output:"; echo "$OUT"; fi

# 2. Code the DB has not taken: a made-up patch never run, and a made-up field on a real doctype with no column.
#    The fixture lives in the env's own tmp/, which the runner sees as ../tmp from the site folder it runs in.
FIX_NAME="rc-fixture-$$"
FIX="$B/tmp/$FIX_NAME"
trap 'rm -rf "$FIX" "$B/tmp/same_as_frappe.py"' EXIT   # the runner copies a script it runs into tmp/
mkdir -p "$FIX/core_mod/doctype/patch_log" "$FIX/core_mod/doctype/rc_single"
cat >"$FIX/patches.txt" <<'EOF'
[pre_model_sync]
[post_model_sync]
# a comment line is not a patch
execute:frappe.db.get_value("Patch Log", {}, "name") #rc-made-up-never-run
EOF
cat >"$FIX/core_mod/doctype/patch_log/patch_log.json" <<'EOF'
{"doctype": "DocType", "name": "Patch Log", "fields": [
  {"fieldname": "patch", "fieldtype": "Code"},
  {"fieldname": "rc_made_up_field", "fieldtype": "Data"},
  {"fieldname": "rc_made_up_break", "fieldtype": "Section Break"},
  {"fieldname": "rc_made_up_rows", "fieldtype": "Table"}]}
EOF
cat >"$FIX/core_mod/doctype/rc_single/rc_single.json" <<'EOF'
{"doctype": "DocType", "name": "RC Made Up Single", "issingle": 1, "fields": [
  {"fieldname": "rc_single_value", "fieldtype": "Data"}]}
EOF
run_check --root "../tmp/$FIX_NAME"
if [ "$CODE" = 1 ] && grep -qx 'FAIL' <<<"$OUT"; then pass "gaps print FAIL and exit 1"
else fail "gaps: exit $CODE, output:"; echo "$OUT"; fi
grep -qF 'patch not in tabPatch Log: execute:frappe.db.get_value("Patch Log", {}, "name") #rc-made-up-never-run' <<<"$OUT" \
  && pass "names the unrun patch as Patch Log would store it" || fail "unrun patch not named"
grep -qF 'field with no column: Patch Log.rc_made_up_field' <<<"$OUT" \
  && pass "names the field with no column" || fail "missing column not named"
if grep -qE 'rc_made_up_break|rc_made_up_rows|rc_single_value|Patch Log\.patch ' <<<"$OUT"; then
  fail "listed a field that has no column by design, or one that has its column"
else pass "no-column field types, Single doctypes and present columns are not listed"; fi

# 3. A runner that cannot run the check is not a PASS.
OUT="$(bash "$HERE/release_check.sh" false 2>&1)"; CODE=$?
[ "$CODE" = 2 ] && [ "$(tail -n 1 <<<"$OUT")" = FAIL ] && pass "a failing runner exits 2 with FAIL" \
  || { fail "failing runner: exit $CODE"; echo "$OUT"; }
OUT="$(bash "$HERE/release_check.sh" --root 2>&1)"; CODE=$?
[ "$CODE" = 2 ] && pass "--root with no folder exits 2" || { fail "--root with no folder: exit $CODE"; echo "$OUT"; }
OUT="$(bash "$HERE/release_check.sh" 2>&1)"; CODE=$?
[ "$CODE" = 2 ] && grep -q '^Exit: 0 PASS' <<<"$OUT" && pass "no runner prints the whole usage and exits 2" \
  || { fail "no runner: exit $CODE"; echo "$OUT"; }

# 4. The checker reads the app's patches.txt exactly as Frappe's migrate does.
cat >"$FIX/same_as_frappe.py" <<'EOF'
import sys
sys.path.insert(0, "../apps/nirmaan_stack/scripts")
import frappe
from frappe.modules.patch_handler import get_patches_from_app
from release_check import expected_patch_log
with open(frappe.get_app_path("nirmaan_stack", "patches.txt"), encoding="utf-8") as fh:
    ours = expected_patch_log(fh.read())
theirs = [p.replace("finally:", "") for p in get_patches_from_app("nirmaan_stack")]
print(f"SAME {len(ours)}" if ours == theirs else f"DIFFERENT ours={len(ours)} frappe={len(theirs)}")
from frappe.model import no_value_fields
import test_release_check
print("NO_VALUE SAME" if set(no_value_fields) == test_release_check.NO_VALUE else f"NO_VALUE DIFFERENT {sorted(no_value_fields)}")
EOF
OUT="$("$DEVENV" script "$TASK" "$FIX/same_as_frappe.py" 2>&1)"
grep -qE '^SAME [1-9]' <<<"$OUT" && pass "patches.txt parsed as Frappe parses it ($(grep -oE '^SAME [0-9]+' <<<"$OUT" | cut -d' ' -f2) entries)" \
  || { fail "patches.txt parse differs from Frappe's:"; echo "$OUT"; }
grep -qx 'NO_VALUE SAME' <<<"$OUT" && pass "the unit tests' no-column field types are Frappe's no_value_fields" \
  || { fail "the unit tests' NO_VALUE differs from Frappe's:"; echo "$OUT"; }

echo; [ "$FAILS" = 0 ] && echo "all passed" || { echo "$FAILS failed"; exit 1; }
