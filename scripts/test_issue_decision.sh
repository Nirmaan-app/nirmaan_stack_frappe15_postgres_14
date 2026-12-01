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
same_file() { cmp -s "$1" "$2" || { echo "--- got:"; cat -vet "$1"; echo "--- want:"; cat -vet "$2"; fail "$3"; }; pass "$3"; }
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
    # a second view sees $STUB/body.later when there is one: someone edited the body meanwhile
    [ -e "$STUB/viewed" ] && [ -e "$STUB/body.later" ] && cp "$STUB/body.later" "$STUB/body"
    [ -e "$STUB/viewed" ] && [ -n "${STUB_VIEW_FAIL_2:-}" ] && { echo "HTTP 502: Bad Gateway" >&2; exit 1; }
    touch "$STUB/viewed"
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

# ---- the second read of the body failing after the comment was posted also says so and prints a working retry
fresh reread-fails
printf '## Problem\n\nThe body goes stale.\n' > "$STUB/body"
STUB_VIEW_FAIL_2=1 decide 77 "$STUB/decision.md" --yes
rc_is 1 "re-read fails: exits 1"
[ -e "$STUB/comment" ] || fail "re-read fails: the comment was not posted"
has "not updated" "re-read fails: says the body was not updated"
absent "$STUB/edited" "re-read fails: the body is not written from the earlier read on its own"
case "$OUT" in *Traceback*) fail "re-read fails: prints a Python traceback" ;; esac
pass "re-read fails: no Python traceback"
RETRY="$(printf '%s\n' "$OUT" | grep -m1 '^  gh issue edit 77 --body-file ' || true)"
[ -n "$RETRY" ] || fail "re-read fails: prints the retry command"
pass "re-read fails: prints the retry command"
run bash -c "$RETRY"
rc_is 0 "re-read fails: the retry command runs"
printf '## Problem\n\nThe body goes stale.\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "re-read fails: the retry writes the body read before posting, with the link"

# ---- the script runs as the docs write it, by its path, not only through bash
[ -x "$HERE/issue_decision.sh" ] || fail "issue_decision.sh is not executable, so 'scripts/issue_decision.sh ...' fails"
pass "issue_decision.sh is executable"

# ---- refusals: a blank or missing decision file, or wrong arguments, say why and ask gh nothing
fresh refusals
printf '## Problem\n' > "$STUB/body"
printf '\n  \n' > "$STUB/blank.md"
decide 77 "$STUB/blank.md" --yes
rc_is 2 "blank file: refused"
has "is blank" "blank file: says why"
decide 77 "$STUB/nowhere.md" --yes
rc_is 2 "missing file: refused"
has "no such file" "missing file: says why"
decide 77
rc_is 2 "one argument: refused"
has "usage:" "one argument: prints the usage"
decide 77 "$STUB/decision.md" --force
rc_is 2 "unknown flag: refused"
absent "$STUB/calls" "refusals: gh was never run"

# ---- a CRLF decision file gives a summary with no stray carriage return
fresh crlf-decision
printf '## Problem\n' > "$STUB/body"
printf 'Drop the re-scan step.\r\n\r\nWhy.\r\n' > "$STUB/decision.md"
decide 77 "$STUB/decision.md" --yes
printf '## Problem\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "CRLF decision: the summary line carries no carriage return"

# ---- the heading quoted inside a code fence is not the section; a '* ' list gains a '* ' line
fresh fenced
printf '```\n## Decisions (latest wins)\n```\n\n## Decisions (latest wins)\n\n* old one\n' > "$STUB/body"
decide 77 "$STUB/decision.md" --yes
printf '```\n## Decisions (latest wins)\n```\n\n## Decisions (latest wins)\n\n* %s: Drop the re-scan step. ([comment](%s))\n* old one\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "fenced heading skipped; the new line joins the section's '* ' list"

# ---- a heading with a trailing space is still the section; prose under it stays above the list
fresh prose
printf '## Decisions (latest wins) \n\nNewest first.\n\n- old one\n' > "$STUB/body"
printf '# Drop the re-scan step.\n\nWhy.\n' > "$STUB/decision.md"
decide 77 "$STUB/decision.md" --yes
printf '## Decisions (latest wins) \n\nNewest first.\n\n- %s: Drop the re-scan step. ([comment](%s))\n- old one\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "prose kept above the list; a '#' heading as the summary loses its '#'"

# ---- a '#' with text right after it is an issue reference, not a heading mark: the summary keeps it
fresh issue-ref
printf '## Problem\n' > "$STUB/body"
printf '#1784 is superseded: drop the re-scan step.\n' > "$STUB/decision.md"
decide 77 "$STUB/decision.md" --yes
printf '## Problem\n\n## Decisions (latest wins)\n\n- %s: #1784 is superseded: drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "a '#1784' summary keeps its issue reference"

# ---- a first line that is only a heading mark has no text: the summary is the next line with text
fresh bare-heading
printf '## Problem\n' > "$STUB/body"
printf '##\n\n  ###   Drop the re-scan step.\n' > "$STUB/decision.md"
decide 77 "$STUB/decision.md" --yes
printf '## Problem\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "a bare '##' line is skipped; the summary is the next line with text"
printf '##\n#\n' > "$STUB/marks.md"
decide 77 "$STUB/marks.md" --yes
rc_is 2 "a file of heading marks only: refused as blank"

# ---- someone edits the body after the preview: the write builds on their edit, not on the first read
fresh moved-on
printf '## Problem\n' > "$STUB/body"
printf '## Problem\n\nAdded meanwhile.\n' > "$STUB/body.later"
decide 77 "$STUB/decision.md" --yes
printf '## Problem\n\nAdded meanwhile.\n\n## Decisions (latest wins)\n\n- %s: Drop the re-scan step. ([comment](%s))\n' \
  "$TODAY" "$LINK" > "$STUB/want_body"
same_file "$STUB/edited" "$STUB/want_body" "a body edited meanwhile: the write keeps that edit"

echo "PASS  $N checks"
