#!/bin/bash
# Tests that devenv.sh template-build, create, up and reset first prove the container runs the same scripts/devenv as
# the one called (devenv_tree.py: every entry the same, __pycache__ and .DS_Store aside), and otherwise stop before
# the container runs anything. The case: a checkout in a second dev tree (its own frappe-bench/) whose container half
# would run the file at the same path in the tree the container mounts, an older copy.
# Two fake dev trees and a stub docker (it maps /workspace/development to tree A). No container, no DB, nothing outside
# a fresh folder under $TMPDIR, which each run leaves in place.
# Run: /bin/bash scripts/devenv/test_devenv_container_copy.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/test_devenv_container_copy.XXXXXX")" && pwd -P)"
echo "scratch: $T"
OUT="" RC=0 N=0 F=0
fail() { F=$((F + 1)); echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT" | sed 's/^/      /'; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }
has() { case "$OUT" in *"$1"*) pass "$2" ;; *) fail "$2 (output lacks: $1)" ;; esac; }
lacks() { case "$OUT" in *"$1"*) fail "$2 (output has: $1)" ;; *) pass "$2" ;; esac; }
not_rc() { [ "$RC" != "$1" ] && pass "$2" || fail "$2 (exit $RC)"; }

mkdir -p "$T/bin"
cat > "$T/bin/docker" <<'EOF'
#!/bin/bash
# exec [-i] [-e X=Y]... <container> <program> <args>: /workspace/development/... means $TREE_A/...
[ "${1:-}" = exec ] || exit 0
shift; while [ $# -gt 0 ]; do case "$1" in -i) shift ;; -e|-w) shift 2 ;; *) break ;; esac; done
shift   # the container
args=(); for a in "$@"; do case "$a" in /workspace/development/*) args+=("$TREE_A/${a#/workspace/development/}") ;; *) args+=("$a") ;; esac; done
case " ${args[*]} " in
  *" _in "*) for i in "${!args[@]}"; do [ "${args[$i]}" != _in ] || echo "CONTAINER RAN _in ${args[$((i + 1))]}"; done ;;
  " python3 "*) exec "${args[@]}" ;;
  " df "*) printf 'Filesystem 1024-blocks Used Available\npg 99999999 1 99999999\n' ;;
esac
EOF
chmod +x "$T/bin/docker"
export PATH="$T/bin:$PATH" TREE_A="$T/A"
unset DEVENV_ROOT

tree() {   # tree <root>: a dev tree with a bench, a git checkout holding this scripts/devenv, and one env t1
  mkdir -p "$1/frappe-bench/apps/frappe" "$1/frappe-bench/apps/nirmaan_stack" "$1/repo/scripts" "$1/benches/t1/sites"
  cp -R "$HERE" "$1/repo/scripts/devenv"; rm -rf "$1/repo/scripts/devenv/__pycache__"
  git -C "$1/repo" init -q; git -C "$1/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
}
fresh() { rm -rf "$T/A" "$T/B"; tree "$T/A"; tree "$T/B"; }
dv() { run bash "$T/B/repo/scripts/devenv/devenv.sh" "$@"; }
up() { RC=0; OUT="$(cd "$T/B/repo" && bash scripts/devenv/devenv.sh up 2>&1)" || RC=$?; }
stopped() {   # stopped <what>
  not_rc 0 "$1: stops"; has "differs from the one the container runs" "$1: says why"
  has "devenv.sh" "$1: names the file that differs"; lacks "CONTAINER RAN" "$1: the container runs nothing"
}

# ---- the container mounts tree A; the checkout called is in tree B, level with A: each command reaches the container
fresh; dv template-build; has "CONTAINER RAN _in template-build" "template-build, level: runs"
fresh; dv reset t1; has "CONTAINER RAN _in reset" "reset, level: runs"
fresh; up; has "CONTAINER RAN _in create" "up, level: runs"
fresh; dv create t2; lacks "differs from the one" "create, level: not stopped by the check"

# ---- A's devenv.sh is older
stale() { printf '# an older copy\n' >> "$T/A/repo/scripts/devenv/devenv.sh"; }
fresh; stale; dv template-build; stopped "template-build, stale container copy"
fresh; stale; dv reset t1; stopped "reset, stale container copy"
fresh; stale; up; stopped "up, stale container copy"
fresh; stale; dv create t2; stopped "create, stale container copy"
[ ! -e "$T/B/benches/t2" ] && pass "create, stale: no env folder made" || fail "create, stale: made benches/t2"
fresh; printf 'x\n' > "$T/A/repo/scripts/devenv/extra.txt"; dv reset t1
has "only in the container's copy: extra.txt" "a file only the container has: named as the container's"
lacks "box" "a file only the container has: no box is named"

# ---- the container has no such folder at all (the checkout is outside the mounted tree)
fresh; rm -rf "$T/A/repo"; dv template-build; not_rc 0 "no container copy: stops"; lacks "CONTAINER RAN" "no container copy: runs nothing"

echo
if [ "$F" = 0 ]; then echo "PASS $N checks"; else echo "FAIL $F of $((N + F)) checks"; exit 1; fi
