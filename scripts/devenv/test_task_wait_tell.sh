#!/bin/bash
# Tests task.sh wait (block until a task's report is final) and task.sh tell (add a note to the brief on the box and
# nudge the agent's terminal) against a temp laptop repo (the task records), a temp registry and stub boxes. Stub ssh
# runs the box side locally with the box folder as the box user's home; stub uname, pgrep and readlink answer from
# <home>/.stub/; stub orca (laptop) and orca-ide (box) log what they are asked. No network, no real box, nothing
# outside a fresh folder under $TMPDIR, which each run leaves in place.
# Run: /bin/bash scripts/devenv/test_task_wait_tell.sh
# SRC=<folder> takes the scripts from another folder (the base's, to see each case red there); KEEP_GOING=1 goes on
# past a failed check, so such a run names every case that fails.
set -euo pipefail

HERE="${SRC:-$(cd "$(dirname "$0")" && pwd -P)}"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/test_task_wait_tell.XXXXXX")" && pwd -P)"
echo "scratch: $T"
OUT="" ERR="" RC=0 N=0 FAILED=0
fail() {
  echo "FAIL  $1"; FAILED=$((FAILED + 1))
  [ -z "${KEEP_GOING:-}" ] || return 0
  echo "----- stdout (exit $RC):"; echo "$OUT"; echo "----- stderr:"; echo "$ERR"; exit 1
}
pass() { N=$((N + 1)); echo "ok    $1"; }
check() { if [ "$1" = 0 ]; then pass "$2"; else fail "$2${3:+ ($3)}"; fi; }   # check <0 or not> <what> [<why not>]
run() { RC=0; OUT="$("$@" 2>"$T/err")" || RC=$?; ERR="$(cat "$T/err")"; }
rc_is() { local r=0; [ "$RC" = "$1" ] || r=1; check $r "$2" "exit $RC, want $1"; }
same() { local r=0; [ "$1" = "$2" ] || r=1; check $r "$3" "got '$1', want '$2'"; }
has() { case "$OUT$ERR" in *"$1"*) check 0 "$2" ;; *) check 1 "$2" "output lacks: $1" ;; esac; }
log_has() { local r=0; grep -qF -- "$1" "$STUB_LOG" || r=1; check $r "$2" "stub log lacks: $1"; }
log_lacks() { local r=0; ! grep -qF -- "$1" "$STUB_LOG" || r=1; check $r "$2" "stub log has: $1"; }

# ---- stubs
mkdir -p "$T/bin" "$T/boxes"
ln -s /bin/bash "$T/bin/bash"
cat > "$T/bin/ssh" <<'EOF'
#!/bin/bash
echo "ssh $*" >> "$STUB_LOG"
while [ $# -gt 0 ]; do case "$1" in -o) shift 2 ;; -t|-q) shift ;; *) break ;; esac; done
home="$STUB_BOXES/$1"; shift
[ ! -e "$home/.stub/down" ] || exit 255
cd "$home" && HOME="$home" exec bash -c "$*"
EOF
cat > "$T/bin/uname" <<'EOF'
#!/bin/bash
echo Linux
EOF
# <home>/.stub/procs: one process per line, "<pid> <comm> <cwd>"
cat > "$T/bin/pgrep" <<'EOF'
#!/bin/bash
awk -v re="$1" '$2 ~ re {print $1; f=1} END {exit !f}' "$HOME/.stub/procs" 2>/dev/null
EOF
cat > "$T/bin/readlink" <<'EOF'
#!/bin/bash
case "$1" in
  /proc/*/cwd) p="${1#/proc/}"; awk -v p="${p%/cwd}" '$1 == p {sub(/^[^ ]+ [^ ]+ /, ""); print; f=1} END {exit !f}' "$HOME/.stub/procs" ;;
  *) exec /usr/bin/readlink "$@" ;;
esac
EOF
chmod +x "$T/bin/ssh" "$T/bin/uname" "$T/bin/pgrep" "$T/bin/readlink"
export PATH="$T/bin:$PATH" STUB_BOXES="$T/boxes" XDG_STATE_HOME="$T/state" STUB_LOG="$T/stub.log"
export DEVBOX_WAIT_EVERY=1
: > "$STUB_LOG"

R="$T/boxes.conf"; export DEVBOX_REGISTRY="$R"
git config -f "$R" box.contabo.ssh t@contabo-test
git config -f "$R" box.contabo.checkout work/x/variants/master
CH="$T/boxes/t@contabo-test"
mkdir -p "$CH/.stub" "$CH/work/x/variants/master"
: > "$CH/.stub/procs"
CROOT="$(cd "$CH/work/x" && pwd -P)"
wt() { echo "$CROOT/benches/$1/apps/nirmaan_stack"; }
report() {   # report <task> <first line under ## Status>, or no second argument for no report
  local d="$CH/claude-artifacts/dod/box-$1"; mkdir -p "$d"
  [ $# -ge 2 ] || { rm -f "$d/REPORT.md"; return; }
  printf '# Report: %s\n\nBase: abc1234\n\n## Status\n\n%s\n\n## What changed\nTODO: what\n' "$1" "$2" > "$d/REPORT.md"
}
alive() { mkdir -p "$(wt "$1")"; echo "$((4100 + $(wc -l < "$CH/.stub/procs"))) claude $(wt "$1")" >> "$CH/.stub/procs"; }
dead() { grep -vF " $(wt "$1")" "$CH/.stub/procs" > "$T/p" || true; mv "$T/p" "$CH/.stub/procs"; }

L="$T/laptop"; mkdir -p "$L/scripts/devenv"
cp "$HERE/boxes.sh" "$HERE/task.sh" "$HERE/landed.sh" "$HERE/develop.sh" "$HERE/box_launch.py" "$L/scripts/devenv/"
git -C "$L" init -q -b master
git -C "$L" add -A
git -C "$L" -c user.name=test -c user.email=test@example.com commit -q --no-verify -m base
task() { git -C "$L" config "devbox-task.$1.box" "${2:-contabo}"; }
wait_for() { run /bin/bash "$L/scripts/devenv/task.sh" wait "$@"; }

# ---- wait: a final report ends it
task d1; alive d1; report d1 "DONE: the wait command blocks until the report is final."
wait_for d1 --timeout 5
rc_is 0 "a DONE report ends wait with exit 0"
same "$OUT" "DONE: the wait command blocks until the report is final." "wait prints the report's Status, and only that, on stdout"

# ---- wait: the timeout
task w1; alive w1; report w1 "TODO: DONE or BLOCKED, then one line on the outcome"
wait_for w1 --timeout 2
rc_is 2 "a working agent past --timeout exits 2"
has "w1: still working after 2 s" "the timeout says what the task was doing"
same "$OUT" "" "a timeout prints no Status"

# ---- wait: a report that is not final yet keeps it waiting
task p1; alive p1; report p1 "DONE (provisional: the affected tests are still running)."
wait_for p1 --timeout 2
rc_is 2 "a provisional DONE report is not final"
task i1; alive i1; report i1 "DONE, review In
Progress: the separate review has not run."
wait_for i1 --timeout 2
rc_is 2 "a DONE report saying in progress (any case, across a wrapped line) is not final"
task b0; alive b0; report b0 "BLOCKED."
wait_for b0 --timeout 2
rc_is 2 "a BLOCKED report with no reason is not final"

# ---- wait: BLOCKED with a reason is final
task b1; alive b1; report b1 "BLOCKED: the owner must pick the rate source."
wait_for b1 --timeout 5
rc_is 0 "a BLOCKED report with a reason ends wait with exit 0"
same "$OUT" "BLOCKED: the owner must pick the rate source." "wait prints the BLOCKED Status"

# ---- wait: a stalled agent (alive, its session log quiet for DEVBOX_STALL_SECONDS) with a final report is finished.
# Its Definition of Done passes (a stub dod.py in its env); its session log is an hour old.
quiet() {   # quiet <task>: a session log for the task's env, written an hour ago
  local d; d="$CH/.claude/projects/$(wt "$1" | sed 's/[^A-Za-z0-9]/-/g')"; mkdir -p "$d"
  echo '{}' > "$d/s1.jsonl"   # BSD touch (macOS, where task.sh runs) has no -d '1 hour ago'
  touch -t "$(date -v-1H '+%Y%m%d%H%M.%S' 2>/dev/null || date -d '1 hour ago' '+%Y%m%d%H%M.%S')" "$d/s1.jsonl"
}
dod() { mkdir -p "$(wt "$1")/scripts/devenv"; printf 'import sys\nsys.exit(%s)\n' "$2" > "$(wt "$1")/scripts/devenv/dod.py"; }
task s1; alive s1; quiet s1; dod s1 0; report s1 "TODO: DONE or BLOCKED, then one line on the outcome"
run /bin/bash "$L/scripts/devenv/task.sh" watch
case "$OUT" in *$'\n's1*stalled*) check 0 "(setup) watch counts s1, unfinished and this quiet, as stalled" ;;
  *) check 1 "(setup) watch counts s1, unfinished and this quiet, as stalled" ;; esac
report s1 "DONE: written an hour ago, then the agent sat idle."
wait_for s1 --timeout 5
rc_is 0 "a stalled agent with a final report ends wait with exit 0"
same "$OUT" "DONE: written an hour ago, then the agent sat idle." "and wait prints its Status"

# A final report whose Definition of Done check fails (a stale proof, say) still ends wait once the agent is no longer
# working: stalled, or gone. It exits 0 with the Status and WARNs that the check fails (code review of #1807).
task s2; alive s2; quiet s2; dod s2 1; report s2 "DONE: the agent wrote this, then stalled before its last test run."
wait_for s2 --timeout 5
rc_is 0 "a stalled agent with a final report but a failing Definition of Done ends wait with exit 0"
same "$OUT" "DONE: the agent wrote this, then stalled before its last test run." "and wait prints its Status"
has "WARN  s2: its Definition of Done check fails in its env" "and warns that the check fails"
task g1; dod g1 1; report g1 "BLOCKED: the owner must choose the backup."
wait_for g1 --timeout 5
rc_is 0 "a gone agent with a final report ends wait with exit 0, not as crashed"
task g2; alive g2; dod g2 1; report g2 "DONE: still running its tests."
wait_for g2 --timeout 2
rc_is 2 "a working agent with a final report but a failing check is still waited for"
task h1; alive h1; report h1 "DONE (tests in-progress)."
wait_for h1 --timeout 2
rc_is 2 "a report saying in-progress, hyphenated, is not final"
# "login progress" holds "in progress" mid-word, so a report naming it is final.
task f2; alive f2; quiet f2; dod f2 0; report f2 "DONE: login progress is saved per user."
wait_for f2 --timeout 5
rc_is 0 "a stalled agent's DONE report naming login progress is final"
task f3; alive f3; report f3 "DONE provisional: the affected tests are still running."
wait_for f3 --timeout 2
rc_is 2 "a report whose qualifier before the colon says provisional is not final"
# The words anywhere else in the report, in any case, also make it a draft: after the colon, in a later sentence,
# inside a parenthetical past a ";", "." or ":", and as the state name "In Progress" or the BoQ's "provisional sums"
# (#1807 review: each of these ended wait early; the spec exempts no domain name).
n=0
for r in "DONE: provisional, the affected tests are still running." "DONE. Still in progress: the review has not run." \
  "DONE (tests green; review in progress)." "DONE (8 of 9 tests pass; provisional until the 9th runs)" \
  "DONE (v1.2 provisional)" "DONE (review In Progress): the separate review has not run." \
  "DONE: tests green. Review In Progress." "DONE. In Progress: the browser walk of the PO screen." \
  "DONE: tests In Progress" "DONE In Progress, tests running" "DONE: all done. Still provisional sums pending." \
  "DONE: the PO list now hides requests In Progress (workflow state)."; do
  n=$((n + 1)); task "q$n"; alive "q$n"; report "q$n" "$r"
  wait_for "q$n" --timeout 2
  rc_is 2 "a report saying provisional or in progress anywhere is not final: $r"
  same "$OUT" "" "and wait prints no Status for it: $r"
done
# A later paragraph of Status counts too: the reader shows the first paragraph, but a draft word further down the
# Status section still makes the report a draft (#1807 review, round 4).
task s2p; alive s2p; report s2p "DONE: the wait command is built."$'\n\n'"Provisional: the separate review has not run."
wait_for s2p --timeout 2
rc_is 2 "a report whose second Status paragraph says provisional is not final"
# The section ends only at a Markdown heading outside a code fence: a line starting "#1807" (no space) or a
# "# comment" in a fence is still Status, so a draft word after it is seen (#1807 review, round 5).
task hr1; alive hr1; report hr1 "DONE: built."$'\n'"#1807 review is provisional."
wait_for hr1 --timeout 2
rc_is 2 "a Status line starting with an issue ref (#1807) is read, so its provisional is seen"
task hr2; alive hr2; report hr2 "DONE: built."$'\n\n'"#1807: the review is still in progress."
wait_for hr2 --timeout 2
rc_is 2 "a Status paragraph starting with #1807 saying in progress is not final"
task fe1; alive fe1; report fe1 "DONE: built."$'\n\n'"\`\`\`"$'\n'"# the probe output"$'\n'"\`\`\`"$'\n\n'"Provisional: the review has not run."
wait_for fe1 --timeout 2
rc_is 2 "a '# comment' inside a code fence does not end Status, so a later provisional is seen"
# BLOCKED alone, its reason in the next paragraph (dod.py accepts it): final, also for a stalled agent.
task b2; alive b2; quiet b2; dod b2 0; report b2 "BLOCKED"$'\n\n'"The owner must pick the rate source."
wait_for b2 --timeout 5
rc_is 0 "a stalled agent's BLOCKED report with its reason in the next paragraph ends wait with exit 0"
same "$OUT" "BLOCKED The owner must pick the rate source." "wait prints BLOCKED with its reason"
run /bin/bash "$L/scripts/devenv/task.sh" watch
case "$OUT" in *$'\n'p1*working*) check 0 "watch shows a provisional DONE report's agent as working, not finished" ;;
  *) check 1 "watch shows a provisional DONE report's agent as working, not finished" ;; esac
case "$OUT" in *$'\n'b0*working*) check 0 "watch shows a BLOCKED report with no reason as not finished" ;;
  *) check 1 "watch shows a BLOCKED report with no reason as not finished" ;; esac

# ---- wait: a crashed agent (none in its env) with no final report
task c1; report c1 "DONE (provisional): tests next."
wait_for c1 --timeout 5
rc_is 1 "a crashed agent with no final report exits 1"
has "c1: crashed" "it says the agent crashed"
same "$OUT" "" "a crash prints no Status"

# ---- wait: a box that does not answer is retried, not taken as finished or crashed
task u1; report u1 "TODO: DONE or BLOCKED, then one line on the outcome"
touch "$CH/.stub/down"
wait_for u1 --timeout 2
rc_is 2 "a box that never answers runs into the timeout"
has "u1: still unreachable after 2 s" "the timeout says the box did not answer"
: > "$STUB_LOG"
( sleep 2; alive u1; report u1 "DONE: the box came back."; rm "$CH/.stub/down" ) &
wait_for u1 --timeout 20
wait
rc_is 0 "wait outlasts a box that comes back, and ends on its final report"
same "$OUT" "DONE: the box came back." "it prints the Status read after the box came back"
has "u1: unreachable" "it said the box was unreachable meanwhile"
r=0; [ "$(grep -c '^ssh ' "$STUB_LOG")" -ge 2 ] || r=1; check $r "it asked the box again"

# ---- wait: usage
for bad in "--timeout" "--timeout 0" "--timeout soon" "--timeout 5 --timeout 5" "--box contabo"; do
  # shellcheck disable=SC2086
  wait_for d1 $bad
  rc_is 1 "wait d1 $bad is a usage error"
  has "STOP  usage: task.sh wait <name> [--timeout <seconds>]" "wait d1 $bad prints wait's usage"
done
wait_for nobody --timeout 1
rc_is 1 "wait on a task with no record STOPs"
has "STOP  task nobody has no box record" "it says the task has no record"

# ---- tell: a box reached through the laptop's Orca (box.<box>.orca). Stub orca logs each call and lists one terminal
# per env folder that exists on the box.
cat > "$T/bin/orca" <<'EOF'
#!/bin/bash
echo "laptop-orca $*" >> "$STUB_LOG"
case "$1 $2" in
  "terminal list") for a in "$@"; do case "$a" in path:*) [ ! -d "${a#path:}" ] || echo "term_t1  claude" ;; esac; done ;;
esac
EOF
chmod +x "$T/bin/orca"
git config -f "$R" box.contabo.orca env:test-orca
brief() { mkdir -p "$CH/claude-artifacts/dod/box-$1"; printf '# Task: %s\n\nThe brief.\n' "$1" > "$CH/claude-artifacts/dod/box-$1/BRIEF.md"; }
BRIEF_OF() { cat "$CH/claude-artifacts/dod/box-$1/BRIEF.md"; }
tell() { run /bin/bash "$L/scripts/devenv/task.sh" tell "$@"; }
printf 'Use the 2026-11-17 backup.\nIt has `$HOME` and "quotes" in it.\n' > "$T/note.md"
NUDGE="Read the new note at the end of BRIEF.md"

task t1; alive t1; brief t1; : > "$STUB_LOG"
tell t1 "$T/note.md"
rc_is 0 "tell exits 0"
case "$(BRIEF_OF t1)" in
  "# Task: t1"$'\n\n'"The brief."$'\n\n'"## Note from the laptop, "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]" "[0-9][0-9]:[0-9][0-9]$'\n\n'"$(cat "$T/note.md")")
    check 0 "the brief keeps its text and gains the note, byte for byte, under a dated heading" ;;
  *) check 1 "the brief keeps its text and gains the note, byte for byte, under a dated heading" "$(BRIEF_OF t1)" ;;
esac
log_has "laptop-orca terminal list --environment test-orca --worktree path:$(wt t1)" "tell finds the env's terminal on the box's Orca server"
log_has "laptop-orca terminal send --environment test-orca --terminal term_t1 --text $NUDGE --enter" "tell types the nudge into it, with Enter"

# ---- tell: a box that starts its agents itself (box.<box>.launch = box): box_launch.py on the box types the nudge
# through the box's orca-ide, as it launched the agent. Stub orca-ide (on the box's PATH) logs each call.
cat > "$T/bin/orca-ide" <<'EOF'
#!/bin/bash
echo "orca-ide $*" >> "$STUB_LOG"
case "$1 $2" in
  "terminal list") for a in "$@"; do case "$a" in path:*) [ ! -d "${a#path:}" ] || echo "term_b1  $(basename "$(dirname "$(dirname "${a#path:}")")")  connected" ;; esac; done ;;
esac
EOF
chmod +x "$T/bin/orca-ide"
git config -f "$R" box.r7.ssh t@r7-test
git config -f "$R" box.r7.checkout work/x/variants/master
git config -f "$R" box.r7.launch box
RH="$T/boxes/t@r7-test"; mkdir -p "$RH/.stub" "$RH/work/x/variants/master"; : > "$RH/.stub/procs"
RROOT="$(cd "$RH/work/x" && pwd -P)"
task r1 r7; mkdir -p "$RROOT/benches/r1/apps/nirmaan_stack"
mkdir -p "$RH/claude-artifacts/dod/box-r1"; printf '# Task: r1\n' > "$RH/claude-artifacts/dod/box-r1/BRIEF.md"
: > "$STUB_LOG"
tell r1 "$T/note.md"
rc_is 0 "tell on a box-launch box exits 0"
case "$(cat "$RH/claude-artifacts/dod/box-r1/BRIEF.md")" in
  "# Task: r1"$'\n\n'"## Note from the laptop, "*$'\n\n'"$(cat "$T/note.md")") check 0 "its brief gains the note" ;;
  *) check 1 "its brief gains the note" ;;
esac
log_has "orca-ide terminal list --worktree path:$RROOT/benches/r1/apps/nirmaan_stack" "the box's orca-ide finds the env's terminal"
log_has "orca-ide terminal send --terminal term_b1 --text $NUDGE --enter" "the box's orca-ide types the nudge into it, with Enter"
log_lacks "laptop-orca" "the laptop's Orca is not used"

# ---- tell: a second note goes after the first; a note without a final newline still ends the brief with one
printf 'Second note, no newline at its end.' > "$T/note2.md"
tell t1 "$T/note2.md"
rc_is 0 "a second tell exits 0"
same "$(grep -c '^## Note from the laptop, ' "$CH/claude-artifacts/dod/box-t1/BRIEF.md")" 2 "the brief holds both notes"
same "$(tail -n 1 "$CH/claude-artifacts/dod/box-t1/BRIEF.md")" "Second note, no newline at its end." "the newer note is last"
same "$(tail -c 1 "$CH/claude-artifacts/dod/box-t1/BRIEF.md" | od -An -c | tr -d ' ')" '\n' "the brief ends with a newline"

# ---- tell: refusals. Each changes nothing on the box, or says what it already changed.
sum() { find "$CH/claude-artifacts" -type f -print0 | sort -z | xargs -0 cat | cksum; }
before="$(sum)"
task t2; alive t2; : > "$STUB_LOG"
tell t2 "$T/note.md"
rc_is 1 "tell with no brief on the box STOPs"
has "no brief at contabo:~/claude-artifacts/dod/box-t2/BRIEF.md; nothing was changed" "it names the missing brief"
log_lacks "terminal send" "no brief, no nudge"
r=0; [ ! -e "$CH/claude-artifacts/dod/box-t2/BRIEF.md" ] || r=1; check $r "no brief is made"
tell t1 "$T/missing.md"
rc_is 1 "tell with a note file that does not exist STOPs"
has "STOP  no note at $T/missing.md" "it names the missing note"
printf 'secret\n' > "$T/unreadable.md"; chmod 000 "$T/unreadable.md"
tell t1 "$T/unreadable.md"
rc_is 1 "tell with a note it cannot read STOPs"
has "STOP  cannot read the note at $T/unreadable.md" "it says it cannot read the note"
: > "$T/empty.md"; tell t1 "$T/empty.md"
rc_is 1 "tell with an empty note STOPs"
has "STOP  no note at $T/empty.md (an empty file is none)" "it calls an empty note none"
mkdir -p "$T/notedir"; echo x > "$T/notedir/a"; : > "$STUB_LOG"
tell t1 "$T/notedir"
rc_is 1 "tell with a directory as the note STOPs"
has "STOP  cannot read the note at $T/notedir" "it says it cannot read the note"
log_lacks "terminal send" "a note it cannot read, no nudge"
tell t1
rc_is 1 "tell with no note file is a usage error"
has "STOP  usage: task.sh tell <name> <file>" "it prints tell's usage"
tell t1 "$T/note.md" "$T/note2.md"
rc_is 1 "tell with two note files is a usage error"
has "STOP  usage: task.sh tell <name> <file>" "it prints tell's usage for two files too"
git config -f "$R" --unset box.contabo.orca
tell t1 "$T/note.md"
rc_is 1 "tell on a box with no way to its terminals STOPs"
has "nothing was changed" "and says nothing changed"
git config -f "$R" box.contabo.orca env:test-orca
touch "$CH/.stub/down"
tell t1 "$T/note.md"
rc_is 3 "tell on a box that does not answer exits 3"
rm "$CH/.stub/down"
same "$(sum)" "$before" "the refusals changed nothing on the box"

task t3; brief t3; : > "$STUB_LOG"
tell t3 "$T/note.md"
rc_is 1 "tell when the env has no terminal STOPs"
has "the note is in the brief, but no terminal in env t3 took the nudge" "it says the note is in, and the nudge is not"
same "$(grep -c '^## Note from the laptop, ' "$CH/claude-artifacts/dod/box-t3/BRIEF.md")" 1 "that brief holds the note"
log_lacks "terminal send" "nothing is typed anywhere"

# ---- wait after tell (#1837): the report from before the note is a draft until the agent writes it again. On #1806
# wait ended minutes after a tell, on the old BLOCKED report, while the agent was reworking.
task k1; alive k1; brief k1; report k1 "BLOCKED: the owner must pick the rate source."
touch -t 202601010000 "$CH/claude-artifacts/dod/box-k1/REPORT.md"
tell k1 "$T/note.md"
rc_is 0 "tell on a task with a final report exits 0"
wait_for k1 --timeout 2
rc_is 2 "after a tell, the unchanged final report does not end wait"
same "$OUT" "" "and wait prints no Status"
report k1 "DONE: reworked as the note said."
touch -t 299901010000 "$CH/claude-artifacts/dod/box-k1/REPORT.md"
wait_for k1 --timeout 5
rc_is 0 "once the report is written again with a final Status, wait ends with exit 0"
same "$OUT" "DONE: reworked as the note said." "wait prints the new Status"
task k2; alive k2; brief k2; report k2 "BLOCKED: the owner must pick the rate source."
touch -t 202601010000 "$CH/claude-artifacts/dod/box-k2/REPORT.md"
wait_for k2 --timeout 5
rc_is 0 "a task never told ends wait on its old final report, as before"

# ---- the header usage, which task.sh prints when run without a command, names both
run /bin/bash "$L/scripts/devenv/task.sh"
has "#   task.sh wait <name> [--timeout <seconds>]" "the usage names wait"
has "#   task.sh tell <name> <file>" "the usage names tell"
has "# The brief and the report live on the box" "the usage runs to the end of the header"

[ "$FAILED" = 0 ] || { echo; echo "$FAILED checks failed, $N passed"; exit 1; }
echo; echo "all $N checks passed"
