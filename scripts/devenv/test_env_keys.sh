#!/bin/bash
# Tests that devenv.sh create (which `up` also runs) and reset refuse an env DB whose __Auth holds an AI provider key
# (env_auth.py): BOQ Upload Review AI Settings' anthropic_api_key* or Document AI Settings' gemini_api_key. A refusal
# names the doctype and field, never the value, says how to rebuild the template, stops before the migrate and drops
# the clone. A DB without such a row goes on.
# It runs the container half of devenv.sh (it re-runs itself in the container) on a fake bench in a fresh folder of
# the container's /tmp (DEVENV_IN_BENCHES), with a stub psql. No DB is read or written; each run leaves its folder.
# Run: /bin/bash scripts/devenv/test_env_keys.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd -P)"
if [ ! -f /.dockerenv ]; then
  d="$HERE"; while [ "$d" != / ] && [ ! -d "$d/frappe-bench/apps/frappe" ]; do d="$(dirname "$d")"; done
  [ "$d" != / ] || { echo "FAIL  no frappe-bench/ above $HERE"; exit 1; }
  exec docker exec -i "${DEVENV_CONTAINER:-frappe_docker_devcontainer-frappe-1}" \
    bash "/workspace/development/${HERE#"$d"/}/$(basename "$0")" "$@" < /dev/null
fi

T="$(cd "$(mktemp -d /tmp/test_env_keys.XXXXXX)" && pwd -P)"
echo "scratch (in the container): $T"
OUT="" RC=0 N=0 F=0
fail() { F=$((F + 1)); echo "FAIL  $1"; echo "----- output (exit $RC):"; echo "$OUT" | sed 's/^/      /'; }
pass() { N=$((N + 1)); echo "ok    $1"; }
run() { RC=0; OUT="$("$@" 2>&1)" || RC=$?; }
has() { case "$OUT" in *"$1"*) pass "$2" ;; *) fail "$2 (output lacks: $1)" ;; esac; }
lacks() { case "$OUT" in *"$1"*) fail "$2 (output has: $1)" ;; *) pass "$2" ;; esac; }
not_rc() { [ "$RC" != "$1" ] && pass "$2" || fail "$2 (exit $RC)"; }
dropped() {   # the last psql call, after the __Auth question, drops the clone
  sed -n '/__Auth/,$p' "$STUB_LOG" | tail -1 | grep -qF "DROP DATABASE IF EXISTS \"$DB\" WITH (FORCE)" \
    && pass "$1" || fail "$1 (psql log: $(tail -2 "$STUB_LOG" | tr '\n' ' '))"
}

SECRET="made-up-secret-value-4242"
mkdir -p "$T/bin"
# psql: logs each call. It answers the __Auth question with the (doctype, fieldname) pairs in $AUTH_ROWS (one
# "doctype<TAB>fieldname" per line: the rows whose password is not empty). With $AUTH_RC set it fails that question
# instead, with an error that quotes $SECRET, as Postgres can quote a stored value.
cat > "$T/bin/psql" <<'EOF'
#!/bin/bash
q="$*"; case " $* " in *" -c "*|*" -Atc "*) ;; *) q="$q $(cat)" ;; esac   # the SQL is on stdin only without -c
printf '%s\n' "psql $q" >> "$STUB_LOG"
case "$q" in
  *__Auth*)
    [ "${AUTH_RC:-0}" = 0 ] || { echo "ERROR: invalid input syntax for type numeric: \"$SECRET\"" >&2; exit "$AUTH_RC"; }
    python3 -c '
import json, sys
rows = [l.split("\t") for l in open(sys.argv[1]).read().splitlines() if l]
print(json.dumps(rows) if rows else "")' "$AUTH_ROWS" ;;
  *"pg_database where datdba"*) echo 0 ;;
esac
exit 0
EOF
chmod +x "$T/bin/psql"
export PATH="$T/bin:$PATH" STUB_LOG="$T/psql.log" AUTH_ROWS="$T/auth" SECRET DEVENV_IN_BENCHES="$T/benches"

TASK=keytest; DB=t_keytest; B="$DEVENV_IN_BENCHES/$TASK"; SITE="t-$TASK.localhost"
APP="$(cd "$HERE/../.." && pwd -P)"
fresh() {   # fresh <rows...>: a new fake bench, an empty psql log, and the __Auth rows the clone holds
  rm -rf "$DEVENV_IN_BENCHES"; mkdir -p "$B/sites/$SITE" "$B/logs" "$B/apps" "$B/env/bin"
  ln -s "$APP" "$B/apps/nirmaan_stack"
  echo '{"db_name": "t_keytest", "db_password": "pw"}' > "$B/sites/$SITE/site_config.json"
  printf '#!/bin/bash\necho 0\n' > "$B/env/bin/python"; chmod +x "$B/env/bin/python"
  : > "$STUB_LOG"; : > "$AUTH_ROWS"
  local r; for r in "$@"; do printf '%s\n' "$r" >> "$AUTH_ROWS"; done
}
devenv() { run bash "$HERE/devenv.sh" _in "$@"; }
refused() {   # refused <what> <doctype> <field> <the line that follows a good clone>
  not_rc 0 "$1: refused"
  has "$2" "$1: names the doctype"; has "$3" "$1: names the field"
  has "template-build" "$1: says how to rebuild the template"
  lacks "$SECRET" "$1: prints no value"
  lacks "$4" "$1: stops before the migrate"
  dropped "$1: the clone is dropped"
}

AK="BOQ Upload Review AI Settings	anthropic_api_key"
GK="Document AI Settings	gemini_api_key"

fresh "User	password" "$AK"; devenv reset "$TASK"
refused "reset, Anthropic key" "BOQ Upload Review AI Settings" "anthropic_api_key" "re-cloned"

fresh "BOQ Upload Review AI Settings	anthropic_api_key_parked"; devenv reset "$TASK"
refused "reset, a parked Anthropic key" "BOQ Upload Review AI Settings" "anthropic_api_key_parked" "re-cloned"

fresh "$GK"; devenv reset "$TASK"
refused "reset, Gemini key" "Document AI Settings" "gemini_api_key" "re-cloned"

fresh "$GK"; rm -rf "$B/sites" "$B/env"; devenv create "$TASK" 0
refused "create, Gemini key" "Document AI Settings" "gemini_api_key" "cloned DB $DB"

fresh "User	password" "Email Account	password" "Document AI Settings	some_other_field"; devenv reset "$TASK"
has "re-cloned" "reset, no AI key: goes on"; lacks "ERROR" "reset, no AI key: no error"

fresh; devenv reset "$TASK"
has "re-cloned" "reset, no __Auth rows: goes on"

fresh "User	password"; rm -rf "$B/sites" "$B/env"; devenv create "$TASK" 0
has "cloned DB $DB" "create, no AI key: goes on"

fresh; AUTH_RC=1 devenv reset "$TASK"
not_rc 0 "reset, __Auth unreadable: refused"; lacks "re-cloned" "reset, __Auth unreadable: stops before the migrate"
lacks "$SECRET" "reset, __Auth unreadable: psql's error text (which can quote a value) is not printed"
dropped "reset, __Auth unreadable: the clone is dropped"

# A module planted in the folder a command runs from is never imported by the scripts' python3 (-I).
mkdir -p "$T/cwd"; printf 'print("PLANTED json.py RAN")\nfrom importlib import import_module as _i\n' > "$T/cwd/json.py"
fresh "User	password"; RC=0; OUT="$(cd "$T/cwd" && bash "$HERE/devenv.sh" _in reset "$TASK" 2>&1)" || RC=$?
lacks "PLANTED" "reset from a folder holding json.py: it is not imported"

echo
if [ "$F" = 0 ]; then echo "PASS $N checks"; else echo "FAIL $F of $((N + F)) checks"; exit 1; fi
