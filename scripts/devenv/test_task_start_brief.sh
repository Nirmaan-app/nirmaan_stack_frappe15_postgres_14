#!/bin/bash
# Tests that task.sh start refuses a brief whose first line names no issue, and a brief naming a skill only a person
# can start, before it touches the box or git.
# A temp laptop repo, a temp registry with one stub box whose ssh only logs and fails, and a fake Claude home.
# No network, no real box, nothing outside a fresh folder under $TMPDIR, which each run leaves in place.
# Run: /bin/bash scripts/devenv/test_task_start_brief.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
T="$(mktemp -d "${TMPDIR:-/tmp}/test_task_start_brief.XXXXXX")"
echo "scratch: $T"
OUT="" RC=0 N=0
fail() { echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT"; exit 1; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }

mkdir -p "$T/bin"
cat > "$T/bin/ssh" <<'EOF'
#!/bin/bash
echo "ssh $*" >> "$SSH_LOG"
exit 255
EOF
cp "$T/bin/ssh" "$T/bin/scp"
cat > "$T/bin/gh" <<'EOF'
#!/bin/bash
echo "gh $*" >> "$GH_LOG"
[ -z "${STUB_GH_FAIL:-}" ] || { echo "HTTP 401: Bad credentials" >&2; exit 1; }
[ "${STUB_GH_FAIL_ON:-}" != "$3" ] || { echo "GraphQL: Could not resolve to an issue" >&2; exit 1; }
printf '# Ticket #1234: the stub ticket\n'
EOF
chmod +x "$T/bin/"*
export GH_LOG="$T/gh.log"
export PATH="$T/bin:$PATH" SSH_LOG="$T/ssh.log" XDG_STATE_HOME="$T/state"

R="$T/boxes.conf"; export DEVBOX_REGISTRY="$R"
git config -f "$R" devbox.default air
git config -f "$R" box.air.ssh me@air-test
git config -f "$R" box.air.checkout work/y/variants/master

CH="$T/claude"; P="$T/cache/tools/1.0/skills"
mkdir -p "$CH/plugins" "$P/build-all" "$P/test-first"
printf -- '---\nname: build-all\ndescription: x\ndisable-model-invocation: true\n---\n' > "$P/build-all/SKILL.md"
printf -- '---\nname: test-first\ndescription: x\n---\n' > "$P/test-first/SKILL.md"
echo '{"enabledPlugins": {"tools@market": true}}' > "$CH/settings.json"
echo "{\"plugins\": {\"tools@market\": [{\"installPath\": \"$T/cache/tools/1.0\"}]}}" > "$CH/plugins/installed_plugins.json"
export DEVBOX_CLAUDE_HOME="$CH"

L="$T/laptop"; mkdir -p "$L/scripts/devenv"
cp "$HERE/boxes.sh" "$HERE/task.sh" "$HERE/landed.sh" "$HERE/develop.sh" "$HERE/brief_skills.py" "$HERE/dod.py" "$L/scripts/devenv/"
git -C "$L" init -q -b master
git -C "$L" add -A
git -C "$L" -c user.name=test -c user.email=test@example.com commit -q --no-verify -m base
git init -q --bare "$T/github.git"; git -C "$T/github.git" fetch -q "$L" master:develop   # the org repo's develop
git -C "$L" config devbox.org-repo "$T/github.git"
start() { : > "$SSH_LOG"; run /bin/bash "$L/scripts/devenv/task.sh" start "$@"; }

untitled() {
  start "$1" --box air --brief "$2" --no-agent
  [ "$RC" = 1 ] || fail "$3 exits 1 (exit $RC)"; pass "$3 exits 1"
  echo "$OUT" | grep -q 'names no issue' || fail "$3: it says why"; pass "$3: it says why"
  [ ! -s "$SSH_LOG" ] || fail "$3: it never reaches the box ($(cat "$SSH_LOG"))"; pass "$3: it never reaches the box"
  ! git -C "$L" rev-parse -q --verify "refs/heads/box/$1" >/dev/null || fail "$3: it makes no branch"
  pass "$3: it makes no branch"
}
printf 'Build the thing.\n# Task: build ticket #1234\n' > "$T/no_title.md"
untitled t0 "$T/no_title.md" "a brief whose first line is no '# Task:' title"
printf '# Task: fix the experimental filter\n' > "$T/word.md"
untitled t0b "$T/word.md" "a title with 'experimental' and no issue"
printf '# Task: redo step #2\n' > "$T/step.md"
untitled t0c "$T/step.md" "a title with a step number, not an issue"

printf '# Task: experiment: pool walk\nRun the walk twice.\n' > "$T/experiment.md"
start t3 --box air --brief "$T/experiment.md" --no-agent
! echo "$OUT" | grep -q 'names no issue' || fail "an experiment's title passes the check"
pass "an experiment's title passes the check"
[ -s "$SSH_LOG" ] || fail "and goes on to the box"; pass "and goes on to the box"

printf '# Task: build ticket #1234\nCall the Skill tool with `tools:build-all` to run the build.\n' > "$T/bad.md"
start t1 --box air --brief "$T/bad.md" --no-agent
[ "$RC" = 1 ] || fail "a brief naming a user-only skill exits 1 (exit $RC)"; pass "a brief naming a user-only skill exits 1"
echo "$OUT" | grep -q '^tools:build-all$' || fail "it names the skill"; pass "it names the skill"
echo "$OUT" | grep -q 'only a person can start' || fail "it says why"; pass "it says why"
[ ! -s "$SSH_LOG" ] || fail "it never reaches the box ($(cat "$SSH_LOG"))"; pass "it never reaches the box"
! git -C "$L" rev-parse -q --verify refs/heads/box/t1 >/dev/null || fail "it makes no branch"; pass "it makes no branch"
[ -z "$(git -C "$L" config devbox-task.t1.box || true)" ] || fail "it records no task"; pass "it records no task"

printf '# Task: build ticket #1234\nCall the Skill tool with `tools:test-first` before the first test.\n' > "$T/good.md"
start t2 --box air --brief "$T/good.md" --no-agent
! echo "$OUT" | grep -q 'only a person can start' || fail "a brief naming an agent skill passes the check"
pass "a brief naming an agent skill passes the check"
[ -s "$SSH_LOG" ] || fail "and goes on to the box"; pass "and goes on to the box"

# #1834: a blocker brief names its threat, accident or attacker, or start refuses it before anything changes.
unthreatened() {
  start "$1" --box air --brief "$2" --no-agent
  [ "$RC" = 1 ] || fail "$3 exits 1 (exit $RC)"; pass "$3 exits 1"
  echo "$OUT" | grep -q "Threat: accident" || fail "$3: it says what to write"; pass "$3: it says what to write"
  [ ! -s "$SSH_LOG" ] || fail "$3: it never reaches the box ($(cat "$SSH_LOG"))"; pass "$3: it never reaches the box"
  ! git -C "$L" rev-parse -q --verify "refs/heads/box/$1" >/dev/null || fail "$3: it makes no branch"
  pass "$3: it makes no branch"
}
printf '# Task: build ticket #1234\n\n## Blocker\nBlocker: yes\n' > "$T/no_threat.md"
unthreatened t5 "$T/no_threat.md" "a blocker brief with no Threat: line"
printf '# Task: build ticket #1234\n\n## Blocker\nBlocker: yes\nThreat: mistakes\n' > "$T/odd_threat.md"
unthreatened t6 "$T/odd_threat.md" "a blocker brief with an unknown threat"
for threat in accident attacker; do
  printf '# Task: build ticket #1234\n\n## Blocker\nBlocker: yes\nThreat: %s\n' "$threat" > "$T/$threat.md"
  start "t7-$threat" --box air --brief "$T/$threat.md" --no-agent
  ! echo "$OUT" | grep -q "Threat: accident" || fail "Blocker: yes with Threat: $threat passes the check"
  [ -s "$SSH_LOG" ] || fail "Blocker: yes with Threat: $threat goes on to the box"
  pass "Blocker: yes with Threat: $threat passes the check and goes on to the box"
done
printf '# Task: build ticket #1234\n\n## Blocker\nBlocker: no\n' > "$T/not_blocker.md"
start t8 --box air --brief "$T/not_blocker.md" --no-agent
[ -s "$SSH_LOG" ] || fail "Blocker: no needs no threat"; pass "Blocker: no needs no threat"

: > "$GH_LOG"
start t3b --box air --brief "$T/experiment.md" --no-agent
[ ! -s "$GH_LOG" ] || fail "an experiment's brief reads no issue ($(cat "$GH_LOG"))"; pass "an experiment's brief reads no issue"

STUB_GH_FAIL=1 start t4 --box air --brief "$T/good.md" --no-agent
[ "$RC" = 1 ] || fail "an issue gh cannot read exits 1 (exit $RC)"; pass "an issue gh cannot read exits 1"
echo "$OUT" | grep -q 'could not read issue #1234 with gh' || fail "it says why"; pass "it says why"
[ ! -s "$SSH_LOG" ] || fail "it never reaches the box ($(cat "$SSH_LOG"))"; pass "it never reaches the box"
! git -C "$L" rev-parse -q --verify refs/heads/box/t4 >/dev/null || fail "it makes no branch"; pass "it makes no branch"

printf '# Task: build tickets #1234, #1235\n' > "$T/two.md"
STUB_GH_FAIL_ON=1235 start t9 --box air --brief "$T/two.md" --no-agent
[ "$RC" = 1 ] || fail "a second ticket gh cannot read exits 1 (exit $RC)"; pass "a second ticket gh cannot read exits 1"
echo "$OUT" | grep -q 'could not read issue #1235 with gh' || fail "it names that ticket"; pass "it names that ticket"
[ ! -s "$SSH_LOG" ] || fail "it never reaches the box ($(cat "$SSH_LOG"))"; pass "it never reaches the box"
! git -C "$L" rev-parse -q --verify refs/heads/box/t9 >/dev/null || fail "it makes no branch"; pass "it makes no branch"

# #1835: start cannot tell the tickets from a spec when the title names several issues but no 'build ticket(s)' list,
# nor read every ticket of a range: it refuses both before anything changes, so the box never gets the wrong ticket.
ambiguous() {
  printf '# Task: %s\n' "$2" > "$T/$1.md"; : > "$GH_LOG"
  start "$1" --box air --brief "$T/$1.md" --no-agent
  [ "$RC" = 1 ] || fail "$3 exits 1 (exit $RC)"; pass "$3 exits 1"
  echo "$OUT" | grep -q "$4" || fail "$3: it says why"; pass "$3: it says why"
  echo "$OUT" | grep -q "build tickets #A, #B" || fail "$3: it says what to write"; pass "$3: it says what to write"
  [ ! -s "$GH_LOG" ] || fail "$3: it reads no issue ($(cat "$GH_LOG"))"; pass "$3: it reads no issue"
  [ ! -s "$SSH_LOG" ] || fail "$3: it never reaches the box ($(cat "$SSH_LOG"))"; pass "$3: it never reaches the box"
  ! git -C "$L" rev-parse -q --verify "refs/heads/box/$1" >/dev/null || fail "$3: it makes no branch"
  pass "$3: it makes no branch"
}
ambiguous t10 'build spec #1812 (tickets #1813 to #1825) on one integration branch' \
  "a title naming several issues with no 'build tickets' list" "names several issues (#1812 #1813 #1825)"
ambiguous t11 'build tickets #1813 to #1825' "a 'build tickets' range" "names a range of tickets"
# The short form, with no '#' on the range's end, is a range too (it read #1813 alone and exited 0).
ambiguous t11b 'build tickets #1813-1825' "a 'build tickets #A-B' range" "names a range of tickets"
ambiguous t11c 'build tickets #1813 to 1825' "a 'build tickets #A to B' range" "names a range of tickets"
# An end cut to its last digits, and a '..' range, are ranges too (each read #1813 alone and went on to the box).
ambiguous t11d 'build tickets #1813-25' "a 'build tickets #A-B' range with a shortened end" "names a range of tickets"
ambiguous t11e 'build tickets #1813 to 25' "a 'build tickets #A to B' range with a shortened end" "names a range of tickets"
ambiguous t11f 'build tickets #1813..1825' "a 'build tickets #A..B' range" "names a range of tickets"
ambiguous t11g 'build tickets #1801, #1813-25 & more' "a list ending in a shortened range" "names a range of tickets"
# Any digit after the list, before a word or ':', reads as a range, whatever joins it ('--', '~'): the list is an
# allowed form, so a spelling no one listed is refused rather than read as one ticket.
ambiguous t11h 'build tickets #1813 -- 1825' "a 'build tickets #A -- B' range" "names a range of tickets"
ambiguous t11i 'build tickets #1813 ~ 1825' "a 'build tickets #A ~ B' range" "names a range of tickets"
ambiguous t11j 'build ticket #1834 - 300 ms budget' "a number right after the list" "names a range of tickets"
# 'and' joins the list, so a ticket after it with no '#' is refused too (each read the tickets before it alone and
# went on to the box, dropping the last one with no note).
ambiguous t11k 'build tickets #1813 and 1814' "a 'build tickets #A and B' list" "names a range of tickets"
ambiguous t11l 'build tickets #1813, #1814, and 1815' "a 'build tickets #A, #B, and C' list" "names a range of tickets"
# A ':' ends the list, so a number after it is the title's text.
printf '# Task: build ticket #1834: 300 ms budget for the walk\n' > "$T/t12.md"; : > "$GH_LOG"
start t12 --box air --brief "$T/t12.md" --no-agent
! echo "$OUT" | grep -q 'names a range' || fail "'#1834: 300 ms' is no range"; pass "'#1834: 300 ms' is no range"
[ "$(grep -c 'issue view' "$GH_LOG")" = 1 ] && grep -q 'issue view 1834 ' "$GH_LOG" \
  || fail "it reads #1834 alone ($(cat "$GH_LOG"))"; pass "it reads #1834 alone"
[ -s "$SSH_LOG" ] || fail "and goes on to the box"; pass "and goes on to the box"

echo "PASS  $N checks"
