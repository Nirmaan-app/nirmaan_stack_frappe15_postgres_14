#!/bin/bash
# Records an owner decision on a GitHub issue: posts the decision as a comment headed "Decision (YYYY-MM-DD)", and
# adds a dated line linking that comment to the top of the issue body's "## Decisions (latest wins)" section,
# creating the section at the end of the body when it is missing. No other byte of the body changes.
# Usage: scripts/issue_decision.sh <issue> <file> [--yes]
set -euo pipefail

usage() { echo "usage: scripts/issue_decision.sh <issue> <file> [--yes]" >&2; exit 2; }
YES="" ARGS=()
for a in "$@"; do case "$a" in --yes) YES=1 ;; -*) usage ;; *) ARGS+=("$a") ;; esac; done
[ "${#ARGS[@]}" = 2 ] || usage
ISSUE="${ARGS[0]}" FILE="${ARGS[1]}"
TODAY="$(date +%F)"
W="$(mktemp -d "${TMPDIR:-/tmp}/issue_decision.XXXXXX")"
trap 'rm -rf "$W"' EXIT

# new_body <old body file> <summary> <link> > new body: the old body with the decision line added to its section.
new_body() {
  python3 -I - "$@" <<'PY'
import sys
HEADING = "## Decisions (latest wins)"
body = open(sys.argv[1], newline="").read()
nl = "\r\n" if "\r\n" in body else "\n"
line = f"- {sys.argv[2]} ([comment]({sys.argv[3]}))"
lines = body.splitlines(keepends=True)
at = next((i for i, l in enumerate(lines) if l.rstrip("\r\n") == HEADING), None)
if at is None:
    if body and not body.endswith("\n"):
        body += nl
    sys.stdout.write(body + (nl if body else "") + HEADING + nl + nl + line + nl)
    sys.exit()
if not lines[at].endswith("\n"):
    lines[at] += nl
i = at + 1
while i < len(lines) and not lines[i].strip():
    i += 1
if i == at + 1:
    lines.insert(i, nl)
    i += 1
first_item = i < len(lines) and lines[i].startswith("- ")
lines.insert(i, line + nl + ("" if first_item or i == len(lines) else nl))
sys.stdout.write("".join(lines))
PY
}

gh issue view "$ISSUE" --json body | python3 -I -c 'import json,sys; sys.stdout.write(json.load(sys.stdin)["body"])' > "$W/body"
SUMMARY="$TODAY: $(grep -m1 -v '^[[:space:]]*$' "$FILE")"
new_body "$W/body" "$SUMMARY" "<the new comment's link>" > "$W/preview"
diff -u --label "#$ISSUE body now" --label "#$ISSUE body after" "$W/body" "$W/preview" || true
if [ -z "$YES" ]; then
  echo "Nothing written. Run again with --yes to post the comment and edit the body."
  exit 0
fi
{ printf '## Decision (%s)\n\n' "$TODAY"; cat "$FILE"; } > "$W/comment"
URL="$(gh issue comment "$ISSUE" --body-file "$W/comment")"
echo "Posted the decision: $URL"
new_body "$W/body" "$SUMMARY" "$URL" > "$W/new_body"
if ! gh issue edit "$ISSUE" --body-file "$W/new_body"; then
  KEPT="$(mktemp "${TMPDIR:-/tmp}/issue_decision_body.XXXXXX")"
  cp "$W/new_body" "$KEPT"
  echo "The comment was posted ($URL), but the body of #$ISSUE was not updated. Retry the body edit alone with:" >&2
  echo "  gh issue edit $ISSUE --body-file $KEPT" >&2
  exit 1
fi
echo "Updated the Decisions section of #$ISSUE."
