#!/bin/bash
# Tests devenv.sh's run lock (one test or script per env at a time), test --detach and test-wait on a fake dev root
# (DEVENV_ROOT). A stub docker plays the container half: a test run sleeps $STUB_SLEEP per module, prints what the real
# one prints, and exits $STUB_RC; `busy` answers from $STUB_BUSY. No container, no env DB, nothing outside a fresh
# folder under $TMPDIR, which each run leaves in place. A failed check is counted and the run goes on.
# Run: /bin/bash scripts/devenv/test_run_lock.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
T="$(mktemp -d "${TMPDIR:-/tmp}/test_run_lock.XXXXXX")"; T="$(cd "$T" && pwd -P)"
echo "scratch: $T"
OUT="" RC=0 N=0 F=0 KIDS=""
trap 'for p in $KIDS; do kill -9 -- "-$p" "$p" 2>/dev/null; done; true' EXIT
fail() { F=$((F + 1)); echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT" | sed 's/^/      /'; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }
rc_is() { [ "$RC" = "$1" ] && pass "$2" || fail "$2 (exit $RC, want $1)"; }
has() { case "$OUT" in *"$1"*) pass "$2" ;; *) fail "$2 (output lacks: $1)" ;; esac; }
lacks() { case "$OUT" in *"$1"*) fail "$2 (output has: $1)" ;; *) pass "$2" ;; esac; }
same() { [ "$1" = "$2" ] && pass "$3" || fail "$3 (got '$1', want '$2')"; }
gone() { [ ! -e "$1" ] && pass "$2" || fail "$2 ($1 still exists)"; }
there() { [ -e "$1" ] && pass "$2" || fail "$2 ($1 is missing)"; }
until_true() {   # until_true <seconds> <command...>: poll every 0.1 s
  local n=0 max=$(($1 * 10)); shift
  until "$@"; do n=$((n + 1)); [ $n -lt $max ] || return 1; sleep 0.1; done
}

# ---- a fake dev root with one env, e1 (and e2, which never ran a detached test)
D="$T/dev"; S="$D/repo/scripts/devenv"; B="$D/benches/e1"; L="$B/.run.lock"
mkdir -p "$D/frappe-bench/apps/frappe" "$S" "$B/sites" "$B/logs" "$B/apps/nirmaan_stack" "$D/benches/e2/sites" "$T/bin"
cp "$HERE/devenv.sh" "$S/"
echo 'pass' > "$S/dod.py"
echo 'print("hello")' > "$T/check.py"
export DEVENV_ROOT="$D" STUB_LOG="$T/stub.log" STUB_BUSY="$T/busy"; : > "$STUB_LOG"
cat > "$T/bin/docker" <<'EOF'
#!/bin/bash
echo "docker $*" >> "$STUB_LOG"
a=("$@"); cmd=""; mods=()
for i in "${!a[@]}"; do
  [ "${a[$i]}" != _in ] || cmd="${a[$((i + 1))]}"
  [ "${a[$i]}" != --module ] || mods+=("${a[$((i + 1))]}")
done
case "$cmd" in
  test)
    echo "  code  : stub"
    [ ${#mods[@]} -le 1 ] || echo "devenv: running ${#mods[@]} modules"
    i=0; for m in "${mods[@]}"; do
      i=$((i + 1)); sleep "${STUB_SLEEP:-0}"; echo "Ran 1 test"; echo OK
      [ ${#mods[@]} -le 1 ] || echo "devenv: module $i/${#mods[@]} PASS: $m"
    done
    if [ "${STUB_RC:-0}" = 0 ]; then echo "devenv: PASS ${#mods[@]}/${#mods[@]}"; else echo "devenv: FAIL 1/${#mods[@]}: ${mods[0]}"; fi
    exit "${STUB_RC:-0}" ;;
  script) echo "  script: stub"; sleep "${STUB_SLEEP:-0}"; exit "${STUB_RC:-0}" ;;
  busy) cat "$STUB_BUSY" 2>/dev/null || true ;;
esac
EOF
chmod +x "$T/bin/docker"
export PATH="$T/bin:$PATH"
dv() { run bash "$S/devenv.sh" "$@"; }
bg() {   # bg <out file> <devenv args...>: a run in the background; its pid in BG
  bash "$S/devenv.sh" "${@:2}" >"$1" 2>&1 & BG=$!; KIDS="$KIDS $BG"
}
owner_pid() { cut -d' ' -f1 "$L/owner" 2>/dev/null; }
held_by() { [ "$(owner_pid)" = "$1" ]; }
calls() { grep -c "_in $1 " "$STUB_LOG" || true; }

# ---- a second run on a held env is refused at once, naming the holder
STUB_SLEEP=3 bg "$T/first.out" test e1 --module a.test_x; P1=$BG
until_true 5 held_by "$P1" && pass "a test run holds the env's run lock under its own pid" || fail "a test run holds the env's run lock under its own pid"
OUT="$(cat "$L/owner" 2>/dev/null)"
echo "$OUT" | grep -qE "^$P1 test [0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z\$" && pass "owner says pid, what and since" || fail "owner says pid, what and since"
t0=$(date +%s); dv test e1 --module b.test_y
rc_is 75 "a second test on the held env exits 75"
[ $(( $(date +%s) - t0 )) -le 2 ] && pass "the refusal is at once" || fail "the refusal is at once"
has "busy" "the refusal says the env is busy"; has "pid $P1" "the refusal names the holder's pid"; has "'test'" "and what it runs"
dv script e1 "$T/check.py"
rc_is 75 "a script on the held env exits 75"; has "pid $P1" "the script's refusal names the holder"
RC=0; wait "$P1" || RC=$?; OUT="$(cat "$T/first.out")"
rc_is 0 "the holding run ends with its own exit code"
same "$(calls test) $(calls script)" "1 0" "the refused test and script never reached the container"
gone "$L" "the lock is released when the run ends"

# ---- a script holds the lock too
STUB_SLEEP=3 bg "$T/script.out" script e1 "$T/check.py"; P2=$BG
until_true 5 held_by "$P2" && pass "a script holds the run lock" || fail "a script holds the run lock"
dv test e1 --module a.test_x
rc_is 75 "a test while a script runs exits 75"; has "'script:check.py'" "the refusal names the script"
mkdir -p "$T/other"; echo 'print("refused")' > "$T/other/check.py"
dv script e1 "$T/other/check.py"
rc_is 75 "a second script of the same name exits 75"
same "$(cat "$B/tmp/check.py" 2>/dev/null)" 'print("hello")' "the refused script leaves the held script's file alone"
wait "$P2" 2>/dev/null; gone "$L" "the lock is released when the script ends"

# ---- a failing run releases the lock
STUB_RC=1 dv test e1 --module a.test_x
rc_is 1 "a failing run exits 1"; gone "$L" "the lock is released after a failing run"

# ---- a stale lock is taken over: its pid is gone, or is no longer a devenv process
(exit 0) & DEAD=$!; wait "$DEAD"
mkdir -p "$L"; echo "$DEAD test 2026-11-29T00:00:00Z" > "$L/owner"
dv test e1 --module a.test_x
rc_is 0 "a run takes over a lock whose pid is gone"; has "took over" "and says so"; has "$DEAD test" "naming the old holder"
gone "$L" "the taken-over lock is released at the end"
sleep 600 & SLEEPER=$!; KIDS="$KIDS $SLEEPER"
mkdir -p "$L"; echo "$SLEEPER test 2026-11-29T00:00:00Z" > "$L/owner"
dv test e1 --module a.test_x
rc_is 0 "a run takes over a lock whose pid now runs something else"; has "took over" "and says so"
kill "$SLEEPER" 2>/dev/null; wait "$SLEEPER" 2>/dev/null

# ---- a run still going inside the container refuses, though no host process holds the lock
echo "4242" > "$STUB_BUSY"
dv test e1 --module a.test_x
rc_is 75 "a run still going inside the container refuses a new one"; has "4242" "naming the container pid"
gone "$L" "the refused run leaves no lock"
: > "$STUB_BUSY"

# ---- test --detach returns at once; test-wait waits within its timeout
dv test-wait e2
rc_is 2 "test-wait with no detached run exits 2"; has "no detached test run" "and says so"
before="$(calls test)"
t0=$(date +%s); STUB_SLEEP=2 dv test e1 --module a.test_x --module b.test_y --detach; took=$(( $(date +%s) - t0 ))
rc_is 0 "test --detach"
[ "$took" -le 2 ] && pass "--detach returns at once (${took}s)" || fail "--detach returns at once (${took}s)"
LOG="$(echo "$OUT" | grep -oE "$B/logs/test-[0-9]{8}T[0-9]{6}Z[^ ]*\.log" | head -1)"
[ -n "$LOG" ] && pass "--detach prints the log path" || fail "--detach prints the log path"
there "${LOG:-$B/logs/none}" "the log exists"
STEM="${LOG%.log}"
DP="$(echo "$OUT" | sed -n 's/.*in the background as pid \([0-9]*\).*/\1/p' | head -1)"
[ -n "$DP" ] && held_by "$DP" && pass "the detached run holds the lock under its own pid" || fail "the detached run holds the lock under its own pid"
KIDS="$KIDS $DP"
dv test e1 --module c.test_z
rc_is 75 "a test while a detached run holds the env exits 75"; has "test-wait e1" "and is told to wait with test-wait"
dv test e1 --module c.test_z --detach
rc_is 75 "a second --detach on the held env exits 75 at once"
dv test-wait e1 --timeout 1
rc_is 75 "test-wait before the end exits 75"; has "still running" "and says the run is still going"
until_true 5 grep -q 'module 1/2' "${LOG:-/dev/null}"
dv test-wait e1 --timeout 0
rc_is 75 "test-wait with a 0 s timeout exits 75 at once"; has "1/2 modules done" "its progress counts the modules done"
dv test-wait e1 --timeout 30
rc_is 0 "test-wait after the end exits with the run's code, 0"
has "devenv: PASS 2/2" "it prints the run's verdict"; has "Ran 1 test" "and the run's last lines"
same "$(cat "$STEM.exit" 2>/dev/null)" 0 "the run wrote its exit code beside its log"
same "$(( $(calls test) - before ))" 1 "the detached run reached the container once"
gone "$L" "the detached run released the lock"
dv test-wait e1
rc_is 0 "test-wait again on the finished run answers at once"

STUB_RC=3 dv test e1 --module a.test_x --detach
rc_is 0 "a failing run detaches"
dv test-wait e1 --timeout 30
rc_is 3 "test-wait exits with a failing run's code"; has "devenv: FAIL" "and prints its verdict"
gone "$L" "the failing detached run released the lock"

# ---- a detached run that ends before it holds the lock is still the newest: test-wait reports it, not an older run
cp "$HERE/devenv_affected.py" "$S/"
git -C "$B/apps/nirmaan_stack" init -q
git -C "$B/apps/nirmaan_stack" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
dv test e1 --affected HEAD --detach
rc_is 0 "--affected with no module affected detaches and exits 0"; has "nothing to run" "and says there is nothing to run"
dv test-wait e1 --timeout 5
rc_is 0 "test-wait reports that run's 0, not the older run's 3"; has "no backend test module" "with that run's verdict"
lacks "devenv: FAIL" "and not the older run's FAIL"
dv test e1 --affected no-such-ref --detach; BAD=$RC
[ "$BAD" != 0 ] && pass "a bad base ref fails the detached run ($BAD)" || fail "a bad base ref fails the detached run"
dv test-wait e1 --timeout 5
rc_is "$BAD" "test-wait reports the failed run's own code, not the older run's 0"; lacks "no backend test module" "nor its verdict"

# ---- a refused caller is sent to test-wait only when the holder is the newest detached run
STUB_SLEEP=3 bg "$T/script2.out" script e1 "$T/check.py"; P3=$BG
until_true 5 held_by "$P3" || true
dv test e1 --module a.test_x
rc_is 75 "a test while a script runs exits 75"; lacks "test-wait" "and is not sent to test-wait, which cannot wait for a script"
has "wait for it to end" "it is told to wait for the holder"
dv test e1 --module a.test_x --detach
rc_is 75 "a --detach while a script runs exits 75"; lacks "test-wait" "and is not sent to test-wait either"
dv test-wait e1 --timeout 0
rc_is "$BAD" "test-wait still reports the newest detached run"; has "held now by pid $P3" "and says the env is held by another run now"
wait "$P3" 2>/dev/null; gone "$L" "the script released the lock"

# ---- the detached run outlives the shell that started it, even when its whole process group is killed
GRP_OUT="$T/group.out"
STUB_SLEEP=2 python3 -I -c 'import os, sys; os.setpgrp(); os.execvp(sys.argv[1], sys.argv[1:])' \
  bash -c 'bash "$1" test e1 --module a.test_x --detach; sleep 60' _ "$S/devenv.sh" >"$GRP_OUT" 2>&1 & GP=$!; KIDS="$KIDS $GP"
until_true 10 grep -q 'test-wait' "$GRP_OUT"
kill -TERM -- "-$GP" 2>/dev/null; wait "$GP" 2>/dev/null
dv test-wait e1 --timeout 30
rc_is 0 "a detached run whose caller's process group was killed still ends and reports"
has "devenv: PASS 1/1" "with its verdict"

# ---- a detached run killed outright: test-wait says so, and the next run takes its stale lock over
STUB_SLEEP=60 dv test e1 --module a.test_x --detach
LOG="$(echo "$OUT" | grep -oE "$B/logs/test-[^ ]*\.log" | head -1)"; KP="$(echo "$OUT" | sed -n 's/.*in the background as pid \([0-9]*\).*/\1/p' | head -1)"
KIDS="$KIDS $KP"
[ -n "$KP" ] && { kill -9 -- "-$KP" 2>/dev/null; sleep 0.5; }
dv test-wait e1 --timeout 5
rc_is 1 "test-wait on a killed detached run exits 1"; has "left no exit code" "and says it was killed"
dv test e1 --module a.test_x
rc_is 0 "the next run takes the killed run's lock over"; has "took over" "and says so"

dv test-wait e1 --timeout x
rc_is 1 "test-wait refuses a timeout that is not a number of seconds"

echo
echo "$N passed, $F failed"
[ "$F" = 0 ]
