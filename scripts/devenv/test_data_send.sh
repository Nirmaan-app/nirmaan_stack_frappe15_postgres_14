#!/bin/bash
# Tests data.sh send's check of the box: before it copies or restores anything, the box checkout's scripts/devenv must
# be the same as the laptop's, entry for entry (each file's bytes and executable bit, each symlink's target, each
# folder), with __pycache__ folders and .DS_Store files as the only exceptions. Any other difference stops it, naming the paths.
# A temp laptop copy of scripts/devenv, a temp registry, stub ssh and scp that run the box side in a fake home. No
# network, no real box, nothing outside a fresh folder under $TMPDIR, which each run leaves in place.
# Run: /bin/bash scripts/devenv/test_data_send.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
T="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/test_data_send.XXXXXX")" && pwd -P)"
echo "scratch: $T"
OUT="" RC=0 N=0 F=0
fail() { F=$((F + 1)); echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT" | sed 's/^/      /'; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }
has() { case "$OUT" in *"$1"*) pass "$2" ;; *) fail "$2 (output lacks: $1)" ;; esac; }
lacks() { case "$OUT" in *"$1"*) fail "$2 (output has: $1)" ;; *) pass "$2" ;; esac; }
not_rc() { [ "$RC" != "$1" ] && pass "$2" || fail "$2 (exit $RC)"; }

BOXH="$T/boxes/t@r7-test"; LAP="$T/laptop/repo"; BOXCO="$BOXH/co"
mkdir -p "$T/bin" "$LAP/scripts" "$BOXH"
cat > "$T/bin/ssh" <<'EOF'
#!/bin/bash
echo "ssh $*" >> "$STUB_LOG"
while [ $# -gt 0 ]; do case "$1" in -o) shift 2 ;; -t|-q) shift ;; *) break ;; esac; done
home="$STUB_BOXES/$1"; shift
mkdir -p "$home/${STUB_START:-}"; cd "$home/${STUB_START:-}" && HOME="$home" exec bash -c "$*"   # $STUB_START: a cd at login
EOF
cat > "$T/bin/scp" <<'EOF'
#!/bin/bash
args=(); while [ $# -gt 0 ]; do case "$1" in -o) shift 2 ;; -q) shift ;; *) args+=("$1"); shift ;; esac; done
at() { case "$1" in *@*:*) p="${1#*:}"; echo "$STUB_BOXES/${1%%:*}/${p#\~/}" ;; *) echo "$1" ;; esac; }
cp "$(at "${args[0]}")" "$(at "${args[1]}")"
EOF
chmod +x "$T/bin/ssh" "$T/bin/scp"
export PATH="$T/bin:$PATH" STUB_BOXES="$T/boxes" STUB_LOG="$T/stub.log" DEVBOX_REGISTRY="$T/boxes.conf"
: > "$STUB_LOG"
git config -f "$DEVBOX_REGISTRY" box.r7.ssh t@r7-test
git config -f "$DEVBOX_REGISTRY" box.r7.checkout co

cp -R "$HERE" "$LAP/scripts/devenv"
rm -rf "$LAP/scripts/devenv/__pycache__"
echo "a made-up backup" > "$T/backup.tar.gz"

level_box() {   # the box's scripts/devenv made a fresh copy of the laptop's
  : > "$STUB_LOG"; rm -rf "$BOXCO" "$BOXH/incoming"; mkdir -p "$BOXCO/scripts"; cp -R "$LAP/scripts/devenv" "$BOXCO/scripts/devenv"
}
send() { run bash "$LAP/scripts/devenv/data.sh" send r7 "$T/backup.tar.gz"; }
stopped() {   # stopped <what>: the send stopped before it copied the backup or ran the box's restore
  not_rc 0 "$1: send fails"
  has "differs from this laptop's" "$1: the stop says the box's scripts/devenv differs"
  lacks "no bench at" "$1: the box's restore never ran"
  ! grep -q incoming "$STUB_LOG" && pass "$1: nothing copied to the box" || fail "$1: the backup was copied"
}

# ---- a level box: the check lets it through to the restore (which then fails here: the fake box has no bench)
level_box; send
has "no bench at" "a level box reaches the restore"
lacks "differ" "a level box is not called different"

# ---- a stale box: one file's bytes differ
level_box; echo "# older" >> "$BOXCO/scripts/devenv/devenv.sh"; send
stopped "a changed file"; has "devenv.sh" "a changed file is named"

# ---- a file only on the box
level_box; echo "x" > "$BOXCO/scripts/devenv/extra.sh"; send
stopped "a file only on the box"; has "extra.sh" "a file only on the box is named"

# ---- a file only on the laptop
level_box; rm "$BOXCO/scripts/devenv/dod.py"; send
stopped "a file the box lacks"; has "dod.py" "a file the box lacks is named"

# ---- the executable bit differs
level_box; chmod a-x "$BOXCO/scripts/devenv/devenv.sh"; send
stopped "an executable bit"; has "devenv.sh" "a changed executable bit is named"

# ---- a symlink in place of a same-content file
level_box; mv "$BOXCO/scripts/devenv/devenv.sh" "$BOXH/devenv.sh"; ln -s "$BOXH/devenv.sh" "$BOXCO/scripts/devenv/devenv.sh"; send
stopped "a symlink to the same bytes"; has "devenv.sh" "the symlink is named"

# ---- the same symlink on both sides, leading out of scripts/devenv to different files: no symlink is allowed at all
mkdir -p "$LAP/scripts/shared"; echo "print('laptop')" > "$LAP/scripts/shared/x.py"
ln -s ../shared/x.py "$LAP/scripts/devenv/x.py"
level_box; mkdir -p "$BOXCO/scripts/shared"; echo "print('stale')" > "$BOXCO/scripts/shared/x.py"; send
not_rc 0 "the same outward symlink on both sides: send fails"; has "symlink" "the stop says a symlink is not allowed"
has "x.py" "the symlink is named"; lacks "no bench at" "the same outward symlink: the box's restore never ran"
! grep -q incoming "$STUB_LOG" && pass "the same outward symlink: nothing copied" || fail "the same outward symlink: copied"
rm "$LAP/scripts/devenv/x.py"

# ---- the box shell starts outside home (a cd in its startup file): the copy listed must be the one the restore runs,
# ~/<checkout>, not <checkout> under wherever the shell starts
level_box; mkdir -p "$BOXH/work/co/scripts"; cp -R "$LAP/scripts/devenv" "$BOXH/work/co/scripts/devenv"
echo "# older" >> "$BOXCO/scripts/devenv/data.sh"; STUB_START=work send
stopped "a level copy where the shell starts, a stale one at ~/co"; has "data.sh" "the stale copy's file is named"
rm -rf "$BOXH/work"

# ---- a folder only on the box (empty)
level_box; mkdir "$BOXCO/scripts/devenv/sub"; send
stopped "an empty folder only on the box"; has "sub" "the folder is named"

# ---- __pycache__ on either side is the one thing allowed to differ
level_box; mkdir -p "$BOXCO/scripts/devenv/__pycache__"; echo junk > "$BOXCO/scripts/devenv/__pycache__/dod.cpython-310.pyc"; send
has "no bench at" "a __pycache__ on the box does not stop the send"

# ---- a Finder .DS_Store file on the laptop is allowed too; anything else by that name is not
level_box; echo junk > "$LAP/scripts/devenv/.DS_Store"; send
has "no bench at" "a .DS_Store file on the laptop does not stop the send"
rm "$LAP/scripts/devenv/.DS_Store"
level_box; mkdir "$BOXCO/scripts/devenv/.DS_Store"; send
stopped "a .DS_Store folder"
level_box; echo x > "$BOXCO/scripts/devenv/.other"; send
stopped "another dotfile"; has ".other" "the dotfile is named"

# ---- a checkout the box's shell would read two ways: listed as written, run after a glob or a $ expands. Only
# letters, digits, '.', '_', '-' and '/' are taken; every other character is refused before SSH.
for co in 'co[x]' 'co?' 'co*' 'c$HOME' 'co x' "co'x" 'co;x' 'co\x'; do
  level_box; mkdir -p "$BOXH/$co/scripts" "$BOXH/cox/scripts"
  cp -R "$LAP/scripts/devenv" "$BOXH/$co/scripts/devenv"; cp -R "$LAP/scripts/devenv" "$BOXH/cox/scripts/devenv"
  printf '#!/bin/bash\necho OTHER-COPY-RAN\n' > "$BOXH/cox/scripts/devenv/data.sh"
  git config -f "$DEVBOX_REGISTRY" box.r7.checkout "$co"; send
  not_rc 0 "checkout '$co': refused"; lacks "OTHER-COPY-RAN" "checkout '$co': no other copy runs"
  has "checkout" "checkout '$co': the stop names the checkout"
  ! grep -q incoming "$STUB_LOG" && pass "checkout '$co': nothing copied" || fail "checkout '$co': the backup was copied"
  rm -rf "$BOXH/$co" "$BOXH/cox"
done
git config -f "$DEVBOX_REGISTRY" box.r7.checkout co

# ---- no scripts/devenv on the box at all
level_box; rm -rf "$BOXCO/scripts/devenv"; send
stopped "a box with no scripts/devenv"

echo
if [ "$F" = 0 ]; then echo "PASS $N checks"; else echo "FAIL $F of $((N + F)) checks"; exit 1; fi
