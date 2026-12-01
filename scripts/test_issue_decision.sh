#!/bin/bash
# Tests issue_decision.sh, which posts an owner decision as an issue comment and keeps the issue body's
# "## Decisions (latest wins)" section current. A fake gh on PATH serves the issue body and records each comment and
# body edit to files; the real gh is never run. Nothing outside a fresh folder under $TMPDIR, which each run leaves.
# Run: bash scripts/test_issue_decision.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/test_issue_decision.XXXXXX")" && pwd -P)"
echo "scratch: $T"
export TMPDIR="$T"
OUT="" RC=0 N=0
fail() { echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT"; exit 1; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }
rc_is() { [ "$RC" = "$1" ] || fail "$2 (exit $RC, want $1)"; pass "$2"; }
has() { case "$OUT" in *"$1"*) pass "$2" ;; *) fail "$2 (output lacks: $1)" ;; esac; }
same_file() { cmp -s "$1" "$2" || { echo "--- got:"; cat -A "$1"; echo "--- want:"; cat -A "$2"; fail "$3"; }; pass "$3"; }
absent() { [ ! -e "$1" ] || fail "$2 ($1 exists)"; pass "$2"; }

mkdir -p "$T/bin"
cat > "$T/bin/gh" <<'EOF'
#!/bin/bash
# Fake gh: serves $STUB/body as the issue body, records a comment to $STUB/comment and a body edit to $STUB/edited.
printf '%s\n' "$*" >> "$STUB/calls"
file=""; prev=""
for a in "$@"; do [ "$prev" = "--body-file" ] && file="$a"; prev="$a"; done
case "$1 $2" in
  "issue view")
    python3 -I -c 'import json,sys; print(json.dumps({"body": open(sys.argv[1], newline="").read()}))' "$STUB/body" ;;
  "issue comment")
    cp "$file" "$STUB/comment"; echo "https://github.com/acme/widgets/issues/$3#issuecomment-4242" ;;
  "issue edit")
    [ -n "${STUB_EDIT_FAIL:-}" ] && { echo "HTTP 502: Bad Gateway" >&2; exit 1; }
    cp "$file" "$STUB/edited" ;;
  *) echo "fake gh: unexpected: $*" >&2; exit 2 ;;
esac
EOF
chmod +x "$T/bin/gh"
export PATH="$T/bin:$PATH"
TODAY="$(date +%F)"
LINK="https://github.com/acme/widgets/issues/77#issuecomment-4242"

# fresh <case>: a new fake issue folder, with the decision text the owner wrote
fresh() {
  export STUB="$T/$1"; mkdir -p "$STUB"
  printf 'Drop the re-scan step.\n\nThe upload already scans each file once.\n' > "$STUB/decision.md"
}
decide() { run bash "$HERE/issue_decision.sh" "$@"; }

# ---- a body with no Decisions section gains one at its end; the comment carries the dated heading
fresh no-section
printf '## Problem\n\nThe body goes stale.\n' > "$STUB/body"
decide 77 "$STUB/decision.md" --yes
rc_is 0 "no section: exits 0"
printf '## Decision (%s)\n\nDrop the re-scan step.\n\nThe upload already scans each file once.\n' "$TODAY" > "$STUB/want_comment"
same_file "$STUB/comment" "$STUB/want_comment" "no section: the comment is the decision under a dated heading"
printf '## Problem\n\nThe body goes stale.\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "no section: the body gains the section at its end, the rest unchanged"

# ---- a body with the section gains a new top line under its heading and keeps every other byte, CRLF included
fresh has-section
OLD='- 2026-11-30: Keep the re-scan. ([comment](https://github.com/acme/widgets/issues/77#issuecomment-1))'
printf '## Problem\r\n\r\nStale.  \r\n\r\n## Decisions (latest wins)\r\n\r\n%s\r\n\r\n## Notes\r\n\r\nNo newline at the end' \
  "$OLD" > "$STUB/body"
decide 77 "$STUB/decision.md" --yes
rc_is 0 "has section: exits 0"
printf '## Problem\r\n\r\nStale.  \r\n\r\n## Decisions (latest wins)\r\n\r\n- %s: Drop the re-scan step. ([comment](%s))\r\n%s\r\n\r\n## Notes\r\n\r\nNo newline at the end' \
  "$TODAY" "$LINK" "$OLD" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "has section: a new top line, the rest of the body byte for byte"

# ---- an empty section (heading only, another heading next) gains its first line
fresh empty-section
printf 'Intro\n\n## Decisions (latest wins)\n\n## Notes\n' > "$STUB/body"
decide 77 "$STUB/decision.md" --yes
printf 'Intro\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n\n## Notes\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "empty section: gains its first line, the next heading kept apart"

# ---- without --yes: the new body's diff is printed, and nothing is written
fresh dry-run
printf '## Problem\n\nThe body goes stale.\n' > "$STUB/body"
decide 77 "$STUB/decision.md"
rc_is 0 "no --yes: exits 0"
has "+## Decisions (latest wins)" "no --yes: prints the new body's diff"
has "+- $TODAY: Drop the re-scan step." "no --yes: the diff shows the new decision line"
has "--yes" "no --yes: says how to write it"
absent "$STUB/comment" "no --yes: no comment posted"
absent "$STUB/edited" "no --yes: the body is not edited"
grep -qv '^issue view' "$STUB/calls" && fail "no --yes: gh was asked to write: $(cat "$STUB/calls")"
pass "no --yes: gh was only asked to read"

# ---- a body edit that fails after the comment was posted says so, and its retry command writes the body
fresh edit-fails
printf '## Problem\n\nThe body goes stale.\n' > "$STUB/body"
STUB_EDIT_FAIL=1 decide 77 "$STUB/decision.md" --yes
rc_is 1 "edit fails: exits 1"
[ -e "$STUB/comment" ] || fail "edit fails: the comment was not posted"
has "$LINK" "edit fails: names the comment that was posted"
has "not updated" "edit fails: says the body was not updated"
RETRY="$(printf '%s\n' "$OUT" | grep -m1 '^  gh issue edit 77 --body-file ' || true)"
[ -n "$RETRY" ] || fail "edit fails: prints the retry command"
pass "edit fails: prints the retry command"
run bash -c "$RETRY"
rc_is 0 "edit fails: the retry command runs"
printf '## Problem\n\nThe body goes stale.\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "edit fails: the retry writes the body with the posted comment's link"

echo "PASS  $N checks"
