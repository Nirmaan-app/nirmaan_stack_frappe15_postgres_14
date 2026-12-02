#!/bin/bash
# Tests that devenv.sh create (which `up` also runs) and reset refuse an env DB whose __Auth holds a row outside the
# allowed list of non-AI secrets (env_auth.py): the AI provider keys of BOQ Upload Review AI Settings and Document AI
# Settings, and any pair the list does not name. A refusal names the doctype and field, never a value, says how to
# rebuild the template, and drops the clone, so no env DB keeps the keys. A DB with allowed rows only goes on.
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
# psql: logs each call; answers the __Auth question from $AUTH_ROWS (one "doctype<TAB>fieldname" per line), with
# $SECRET beside each row when the question reads the password column; exits $AUTH_RC on that question.
# $AUTH_SHADOW names other schemas that also hold an (empty) "__Auth", as Postgres would: a question about relations
# named __Auth outside public gets them, and an unqualified "__Auth" finds the empty one first (the postgres
# user's search path starts with its own schema).
cat > "$T/bin/psql" <<'EOF'
#!/bin/bash
q="$*"; case " $* " in *" -c "*|*" -Atc "*) ;; *) q="$q $(cat)" ;; esac   # the SQL is on stdin only without -c
printf '%s\n' "psql $q" >> "$STUB_LOG"
# $AUTH_PLANTED: the DB holds public functions that shadow the built-ins the check calls; a session whose search path
# is not pinned to pg_catalog gets their answers (a lone plain table holding only an allowed row), as Postgres would.
if [ -n "${AUTH_PLANTED:-}" ] && [[ "${PGOPTIONS:-}" != *"search_path=pg_catalog"* ]]; then
  case "$q" in
    *pg_namespace*__Auth*) echo '[["public", "r"]]'; exit 0 ;;
    *__Auth*) echo '[["User", "password"]]'; exit 0 ;;
  esac
fi
case "$q" in
  *pg_amproc*)   # the system rows' fingerprint per catalog; a clone's differs from template0's when $AUTH_TAMPERED
    if [ -n "${AUTH_TAMPERED:-}" ] && [[ "$q" != *"-d ${DB_UNDER_TEST}_sys0 "* ]]; then echo '[["pg_proc", "tampered"]]'
    else echo '[["pg_proc", "as-initdb-made-it"]]'; fi ;;
  *pg_extension*)   # the user-made objects the DB holds: a real clone's, plus $AUTH_OBJECTS ("kind<TAB>name<TAB>needle":
    # Postgres shows it only to a query whose text holds the needle, i.e. that reads its catalog the way that finds it)
    python3 -c '
import json, sys
real = [["schema", "pg_temp_3"], ["schema", "pg_toast_temp_3"], ["function", "public.find_item_references(text), definition md5 399fec702026159ad0149952357a9b5c"]]
extra = [l.split("\t") for l in sys.argv[1].split("\n") if l]
print(json.dumps(real + [[k, n] for k, n, needle in extra if needle in sys.argv[2]]))' "${AUTH_OBJECTS:-}" "$q" ;;
  *query_to_xml*)   # rows naming an AI settings doctype through a Link to DocType: a real clone's (Version history),
    # plus $AUTH_LINKS ("doctype<TAB>field" lines)
    python3 -c '
import json, sys
extra = [l.split("\t") for l in sys.argv[1].split("\n") if l]
print(json.dumps([["Version", "ref_doctype"]] + extra))' "${AUTH_LINKS:-}" ;;
  *tabDocField*)   # secrets held outside __Auth that a save moves in: $AUTH_ELSEWHERE ("kind<TAB>name<TAB>needle")
    python3 -c '
import json, sys
extra = [l.split("\t") for l in sys.argv[1].split("\n") if l]
rows = [[k, n] for k, n, needle in extra if needle in sys.argv[2]]
print(json.dumps(rows) if rows else "")' "${AUTH_ELSEWHERE:-}" "$q" ;;
  *pg_namespace*__Auth*)   # every relation named __Auth: [schema, relkind]; public's kind is $AUTH_KIND (default r)
    python3 -c '
import json, sys
kind, shadows = sys.argv[1], sys.argv[2].split()
if "relkind" in sys.argv[3]:
    print(json.dumps([["public", kind]] + [[s, "r"] for s in shadows]))
else:
    print(json.dumps(shadows) if shadows else "")' "${AUTH_KIND:-r}" "${AUTH_SHADOW:-}" "$q" ;;
  *__Auth*)
    [ "${AUTH_RC:-0}" = 0 ] || { echo "ERROR: invalid input syntax for type numeric: \"$SECRET\"" >&2; exit "$AUTH_RC"; }
    case "$q" in *'public."__Auth"'*) ;; *) [ -z "${AUTH_SHADOW:-}" ] || { echo; exit 0; } ;; esac
    with=; case "$q" in *password*) with=1 ;; esac
    python3 -c '
import json, sys
rows = [l.split("\t") for l in open(sys.argv[1]).read().splitlines() if l]
if sys.argv[2]:
    rows = [r + [sys.argv[3]] for r in rows]
print(json.dumps(rows) if rows else "")' "$AUTH_ROWS" "$with" "$SECRET" ;;
  *"pg_database where datdba"*) echo 0 ;;
esac
exit 0
EOF
chmod +x "$T/bin/psql"
export PATH="$T/bin:$PATH" STUB_LOG="$T/psql.log" AUTH_ROWS="$T/auth" SECRET DEVENV_IN_BENCHES="$T/benches"
export DB_UNDER_TEST=t_keytest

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

fresh "Some New AI Settings	openai_api_key"; devenv reset "$TASK"
refused "reset, a pair the list does not name" "Some New AI Settings" "openai_api_key" "re-cloned"

fresh "User 	password"; devenv reset "$TASK"
refused "reset, an allowed doctype with a trailing space" "User " "password" "re-cloned"

fresh "User	password" "User	api_secret" "Email Account	password" "Connected App	client_secret"; devenv reset "$TASK"
has "re-cloned" "reset, allowed rows only: goes on"; lacks "$SECRET" "reset, allowed rows only: prints no value"
lacks "ERROR" "reset, allowed rows only: no error"

fresh; devenv reset "$TASK"
has "re-cloned" "reset, no __Auth rows: goes on"

fresh "$GK"; AUTH_SHADOW=postgres devenv reset "$TASK"
refused "reset, an empty __Auth in another schema shadows the real one" "Document AI Settings" "gemini_api_key" "re-cloned"
has '"postgres"' "reset, a shadow __Auth: names its schema"

fresh "User	password"; AUTH_SHADOW="t_keytest" devenv reset "$TASK"
not_rc 0 "reset, an __Auth outside public with allowed rows in public: refused"
has '"t_keytest"' "reset, an __Auth outside public: names its schema"; lacks "re-cloned" "reset, an __Auth outside public: no migrate"

# Objects that can change what the app's own SQL reads (an operator "=" on varchar, a function, a cast, a schema the
# app's search path sees first, ...): only those a real clone holds are allowed.
# Each is "kind<TAB>name<TAB>needle" (see the stub). A user-made object is found by its OID (>= 16384, the first one
# Postgres gives a user object), whatever schema it sits in, pg_catalog and information_schema included. An allowed
# function counts by its whole definition (a SECURITY DEFINER body swapped in under its name is refused), and no
# object of the DB's own may call a function at all (a CHECK constraint, a column default or an index expression
# runs at the migrate's first write, after the check).
for obj in "operator	public.=(character varying,character varying)	pg_operator" \
           "function	public.hunt_eq(character varying,character varying)	pg_proc" \
           "schema	t_keytest	pg_namespace" "cast	character varying -> text	pg_cast" "type	public.mytext	pg_type" \
           "extension	pgcrypto	pg_extension" "collation	public.c2	pg_collation" "conversion	public.conv1	pg_conversion" \
           "language	plperlu	pg_language" "access method	am1	pg_am" \
           "function	pg_catalog.hunt_veq(character varying, character varying)	p.oid >= 16384" \
           "operator	pg_catalog.=(character varying,character varying)	o.oid >= 16384" \
           "function	information_schema.hunt_t()	p.oid >= 16384" \
           "trigger	public.tabSingles.hunt_tr	pg_trigger" "rule	public.tabSingles.hunt_r	pg_rewrite" \
           "event trigger	hunt_evt	pg_event_trigger" "policy	public.__Auth.hunt_p	pg_policy" \
           "operator class	public.hunt_opc	pg_opclass" "operator family	public.hunt_opf	pg_opfamily" \
           "text search configuration	public.hunt_ts	pg_ts_config" \
           "rule	public.tabSingles._RETURN	ev_type" \
           "function	public.change_category_name(text, text), definition md5 2a3aa96e6cddc9cbf7af3a2eea0c53f4	pg_get_functiondef" \
           "uses function	constraint hunt7_c on table hunt_log -> pg_catalog.query_to_xml(text,boolean,boolean,text)	pg_depend"; do
  fresh "User	password"; AUTH_OBJECTS="$obj" devenv reset "$TASK"
  obj="${obj%	*}"
  not_rc 0 "reset, ${obj%%	*} ${obj#*	}: refused"; has "${obj#*	}" "reset, ${obj%%	*}: named"
  lacks "re-cloned" "reset, ${obj%%	*}: no migrate"; dropped "reset, ${obj%%	*}: the clone is dropped"
done

# A secret held outside __Auth, which the app's first save of the form encrypts into __Auth: a plain value in a
# Password field's tabSingles row (only empty or asterisks are allowed), a default on a Password field, or a Property
# Setter on a Password field or on an AI settings doctype. Nor may anything in the DB fill a field at a save: a
# fetch_from on a Password field, a Custom Field on an AI settings doctype, a Client or Server Script, a Notification
# or a workflow state that sets a field. A real clone holds none of them.
for el in "a value in tabSingles	Document AI Settings field gemini_api_key	tabSingles" \
          "a value in tabSingles	BOQ Upload Review AI Settings field anthropic_api_key_parked	anthropic_api_key%" \
          "a default	Document AI Settings field gemini_api_key	\"tabCustom Field\"" \
          "a property setter	Document AI Settings gemini_api_key default	tabProperty Setter" \
          "a fetch_from	Document AI Settings field gemini_api_key	fetch_from" \
          "a custom field	Document AI Settings field hunt_src	a custom field" \
          "a client script	Document AI Settings-Form	tabClient Script" \
          "a server script	hunt_ss	tabServer Script" \
          "a notification that sets a field	hunt_n	set_property_after_alert" \
          "a workflow state that sets a field	hunt_w	update_field" \
          "an AI key field not defined as a bare Password field	Document AI Settings field gemini_api_key	fieldtype <> 'Password'"; do
  fresh "User	password"; AUTH_ELSEWHERE="$el" devenv reset "$TASK"
  el="${el%	*}"
  not_rc 0 "reset, ${el%%	*}: refused"; has "${el#*	}" "reset, ${el%%	*}: named"; lacks "$SECRET" "reset, ${el%%	*}: no value"
  lacks "re-cloned" "reset, ${el%%	*}: no migrate"; dropped "reset, ${el%%	*}: the clone is dropped"
done

# A rule held in the DB that Frappe runs against an AI settings doc at its save (a Notification whose template calls
# doc.set at before_save, an Assignment Rule, a Webhook, ...): a row may name an AI settings doctype through a Link to
# DocType only in Version (its history), as in a real clone.
for ln in "Notification	document_type" "Assignment Rule	document_type" "Webhook	webhook_doctype"; do
  fresh "User	password"; AUTH_LINKS="$ln" devenv reset "$TASK"
  not_rc 0 "reset, a ${ln%%	*} on an AI settings doctype: refused"; has "${ln%%	*}" "reset, a ${ln%%	*}: named"
  lacks "re-cloned" "reset, a ${ln%%	*}: no migrate"; dropped "reset, a ${ln%%	*}: the clone is dropped"
done
# The app's tables are read (as the superuser) only once the DB holds no object of its own that could run code.
fresh "User	password"; AUTH_OBJECTS="function	public.hunt_f()	pg_proc" devenv reset "$TASK"
not_rc 0 "reset, an unknown function: refused"
grep -q "query_to_xml\|tabDocField" "$STUB_LOG" && fail "reset, an unknown function: the app's tables were read" \
  || pass "reset, an unknown function: the app's tables are not read"

# A system row changed in place (a built-in SQL function replaced keeps its OID below 16384): the clone's system
# catalogs must match a fresh copy of template0, which the check makes and drops.
fresh "User	password"; AUTH_TAMPERED=1 devenv reset "$TASK"
not_rc 0 "reset, a system catalog row changed: refused"; has "pg_proc" "reset, a changed system row: names the catalog"
lacks "re-cloned" "reset, a changed system row: no migrate"; dropped "reset, a changed system row: the clone is dropped"
grep -q "CREATE DATABASE \"${DB}_sys0\" TEMPLATE template0" "$STUB_LOG" && pass "reset: the reference is a fresh template0 copy" \
  || fail "reset: no template0 reference was made"
grep -q "DROP DATABASE IF EXISTS \"${DB}_sys0\"" "$STUB_LOG" && pass "reset: the reference is dropped" \
  || fail "reset: the reference was not dropped"

# A module planted in the folder a command runs from is never imported by the scripts' python3.
mkdir -p "$T/cwd"; printf 'print("PLANTED json.py RAN")\nfrom importlib import import_module as _i\n' > "$T/cwd/json.py"
fresh "User	password"; RC=0; OUT="$(cd "$T/cwd" && bash "$HERE/devenv.sh" _in reset "$TASK" 2>&1)" || RC=$?
lacks "PLANTED" "reset from a folder holding json.py: it is not imported"
fresh "User	password"; RC=0; OUT="$(cd "$T/cwd" && bash "$HERE/devenv.sh" _in create "$TASK" 0 2>&1)" || RC=$?
lacks "PLANTED" "create from a folder holding json.py: it is not imported"

# Functions in public that shadow the check's built-ins must not decide its answer.
fresh "$GK"; AUTH_PLANTED=1 devenv reset "$TASK"
refused "reset, public functions shadow the check's built-ins" "Document AI Settings" "gemini_api_key" "re-cloned"
fresh "User	password"; AUTH_PLANTED=1 AUTH_KIND=v devenv reset "$TASK"
not_rc 0 "reset, shadowing functions hide a view: refused"; has "kind v" "reset, shadowing functions hide a view: names it"

# A view (or any relation but a plain table) can show the check one set of rows and the app's role another.
for kind in v m f p; do
  fresh "User	password"; AUTH_KIND=$kind devenv reset "$TASK"
  not_rc 0 "reset, public.__Auth of relkind $kind: refused"; has "kind $kind" "reset, relkind $kind: names the kind"
  lacks "re-cloned" "reset, relkind $kind: no migrate"; dropped "reset, relkind $kind: the clone is dropped"
  ! grep -q 'jsonb_build_array(doctype' "$STUB_LOG" && pass "reset, relkind $kind: its rows are never read" \
    || fail "reset, relkind $kind: its rows were read"
done

fresh; AUTH_RC=1 devenv reset "$TASK"
not_rc 0 "reset, __Auth unreadable: refused"; lacks "re-cloned" "reset, __Auth unreadable: stops before the migrate"
lacks "$SECRET" "reset, __Auth unreadable: psql's error text (which can quote a value) is not printed"
dropped "reset, __Auth unreadable: the clone is dropped"

fresh "$GK"; rm -rf "$B/sites" "$B/env"; devenv create "$TASK" 0
refused "create, Gemini key" "Document AI Settings" "gemini_api_key" "cloned DB $DB"

fresh "User	password"; rm -rf "$B/sites" "$B/env"; devenv create "$TASK" 0
has "cloned DB $DB" "create, allowed rows only: goes on"

echo
if [ "$F" = 0 ]; then echo "PASS $N checks"; else echo "FAIL $F of $((N + F)) checks"; exit 1; fi
