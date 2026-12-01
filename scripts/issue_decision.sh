#!/bin/bash
# Records an owner decision on a GitHub issue: posts the decision as a comment headed "Decision (YYYY-MM-DD)", and
# adds a dated line linking that comment to the top of the issue body's "## Decisions (latest wins)" section,
# creating the section at the end of the body when it is missing. No other byte of the body changes.
# Without --yes it only prints the new body's diff. The summary on the line is the file's first line
# with text, less any heading mark.
# Usage: scripts/issue_decision.sh <issue> <file> [--yes]
set -euo pipefail

usage() { echo "usage: scripts/issue_decision.sh <issue> <file> [--yes]" >&2; exit 2; }
refuse() { echo "issue_decision: $1" >&2; exit 2; }
YES="" ARGS=()
for a in "$@"; do case "$a" in --yes) YES=1 ;; -*) usage ;; *) ARGS+=("$a") ;; esac; done
[ "${#ARGS[@]}" = 2 ] || usage
ISSUE="${ARGS[0]}" FILE="${ARGS[1]}"
[ -f "$FILE" ] || refuse "no such file: $FILE"
# The summary: the first line with text once a Markdown heading mark ('#' to '######' then a space or the line's end)
# is taken off. A '#' with text right after it, as in '#1784', is kept: it is an issue reference, not a heading mark.
FIRST=""
while IFS= read -r LINE || [ -n "$LINE" ]; do
  LINE="${LINE%$'\r'}"
  LINE="${LINE#"${LINE%%[![:space:]]*}"}"
  [[ "$LINE" =~ ^#{1,6}([[:space:]]|$) ]] && LINE="${LINE#"${BASH_REMATCH[0]%[[:space:]]}"}"
  LINE="${LINE#"${LINE%%[![:space:]]*}"}"
  [ -z "$LINE" ] || { FIRST="$LINE"; break; }
done < "$FILE"
[ -n "$FIRST" ] || refuse "the decision file is blank: $FILE"
TODAY="$(date +%F)"
SUMMARY="$TODAY: $FIRST"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/issue_decision.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

# read_body > file: the issue body exactly as GitHub stores it (no trailing newline added or lost).
read_body() {
  gh issue view "$ISSUE" --json body | python3 -I -c '
import json, sys
try:
    body = json.load(sys.stdin)["body"]
except (ValueError, KeyError, TypeError):
    sys.exit("issue_decision: could not read the body of the issue")
sys.stdout.buffer.write(body.encode("utf-8"))'
}

# new_body <old body file> <summary> <link> > new body: the old body with the decision line added to its section.
new_body() {
  python3 -I - "$@" <<'PY'
import sys
HEADING = "## Decisions (latest wins)"
body = open(sys.argv[1], encoding="utf-8", newline="").read()
nl = "\r\n" if "\r\n" in body else "\n"
lines = body.splitlines(keepends=True)

def find_heading():
    fenced = False
    for i, l in enumerate(lines):
        if l.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and l.rstrip() == HEADING:
            return i
    return None

def item(l):
    return l.startswith(("- ", "* "))

at = find_heading()
if at is None:
    line = f"- {sys.argv[2]} ([comment]({sys.argv[3]}))"
    if body and not body.endswith("\n"):
        body += nl
    out = body + (nl if body else "") + HEADING + nl + nl + line + nl
else:
    if not lines[at].endswith("\n"):
        lines[at] += nl
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    first = next((i for i in range(at + 1, end) if item(lines[i])), None)
    bullet = lines[first][:2] if first is not None else "- "
    line = f"{bullet}{sys.argv[2]} ([comment]({sys.argv[3]}))" + nl
    if first is not None:
        lines.insert(first, line)
    else:
        i = at + 1
        while i < end and not lines[i].strip():
            i += 1
        if i == at + 1:
            lines.insert(i, nl)
            i += 1
        lines.insert(i, line + ("" if i == len(lines) else nl))
    out = "".join(lines)
sys.stdout.buffer.write(out.encode("utf-8"))
PY
}

read_body > "$WORK/body"
new_body "$WORK/body" "$SUMMARY" "<the new comment's link>" > "$WORK/preview"
diff -u --label "#$ISSUE body now" --label "#$ISSUE body after" "$WORK/body" "$WORK/preview" || true
if [ -z "$YES" ]; then
  echo "Nothing written. Run again with --yes to post the comment and edit the body."
  exit 0
fi
{ printf '## Decision (%s)\n\n' "$TODAY"; cat "$FILE"; } > "$WORK/comment"
URL="$(gh issue comment "$ISSUE" --body-file "$WORK/comment")"
echo "Posted the decision: $URL"
# Everything from here runs after the comment is posted, so no failure may end the script without saying so.
# Read the body again just before writing it, so an edit made since the preview is kept. If that read fails, write
# nothing (writing the earlier read could undo such an edit) and print a retry built from the earlier read.
NOT_UPDATED="The comment was posted ($URL), but the body of #$ISSUE was not updated."
if read_body > "$WORK/body.now"; then
  mv "$WORK/body.now" "$WORK/body"
  REREAD=1
else
  REREAD=""
fi
if ! new_body "$WORK/body" "$SUMMARY" "$URL" > "$WORK/new_body"; then
  echo "$NOT_UPDATED Add this line on top of its \"## Decisions (latest wins)\" section by hand:" >&2
  echo "  - $SUMMARY ([comment]($URL))" >&2
  exit 1
fi
if [ -n "$REREAD" ] && gh issue edit "$ISSUE" --body-file "$WORK/new_body"; then
  echo "Updated the Decisions section of #$ISSUE."
  exit 0
fi
KEPT="$(mktemp "${TMPDIR:-/tmp}/issue_decision_body.XXXXXX")"
cp "$WORK/new_body" "$KEPT"
echo "$NOT_UPDATED Retry the body edit alone with:" >&2
[ -n "$REREAD" ] || echo "(built from the body as read before posting: first check that no one edited it since)" >&2
echo "  gh issue edit $ISSUE --body-file $KEPT" >&2
exit 1
