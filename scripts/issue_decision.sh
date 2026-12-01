#!/bin/bash
# Records an owner decision on a GitHub issue: posts the decision as a comment headed "Decision (YYYY-MM-DD)", and
# adds a dated line linking that comment to the top of the issue body's "## Decisions (latest wins)" section,
# creating the section at the end of the body when it is missing. No other byte of the body changes.
# Usage: scripts/issue_decision.sh <issue> <file> [--yes]
set -euo pipefail

ISSUE="$1" FILE="$2"
TODAY="$(date +%F)"
W="$(mktemp -d "${TMPDIR:-/tmp}/issue_decision.XXXXXX")"

# new_body <old body file> <summary> <link> > new body: the old body with the decision line added to its section.
new_body() {
  python3 -I - "$@" <<'PY'
import sys
body = open(sys.argv[1], newline="").read()
line = f"- {sys.argv[2]} ([comment]({sys.argv[3]}))"
if body and not body.endswith("\n"):
    body += "\n"
sys.stdout.write(body + ("\n" if body else "") + "## Decisions (latest wins)\n\n" + line + "\n")
PY
}

gh issue view "$ISSUE" --json body | python3 -I -c 'import json,sys; sys.stdout.write(json.load(sys.stdin)["body"])' > "$W/body"
SUMMARY="$TODAY: $(grep -m1 -v '^[[:space:]]*$' "$FILE")"
{ printf '## Decision (%s)\n\n' "$TODAY"; cat "$FILE"; } > "$W/comment"
URL="$(gh issue comment "$ISSUE" --body-file "$W/comment")"
new_body "$W/body" "$SUMMARY" "$URL" > "$W/new_body"
gh issue edit "$ISSUE" --body-file "$W/new_body"
