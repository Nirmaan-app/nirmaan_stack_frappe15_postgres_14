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
  echo '{}' > "$d/s1.jsonl"; touch -d '1 hour ago' "$d/s1.jsonl"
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
done
wait_for nobody --timeout 1
rc_is 1 "wait on a task with no record STOPs"

[ "$FAILED" = 0 ] || { echo; echo "$FAILED checks failed, $N passed"; exit 1; }
echo; echo "all $N checks passed"
