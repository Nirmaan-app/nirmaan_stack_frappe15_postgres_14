"""May this env DB's __Auth table stay as it is? devenv.sh create, up and reset ask it right after the clone.

    python3 -I env_auth.py <db>    exit 0 when every __Auth row is of an allowed (doctype, field) pair; else exit 1
                                   and print each other pair (never a value) and how to rebuild the template

__Auth holds every Password field's value. An env DB is cloned from the template nirmaan_tpl, which template-build
makes without the AI provider keys (TPL_NO_AI_KEYS_SQL in devenv.sh). A template built by an older devenv.sh kept
them (#1806), so the clone is checked against an allowed list: the Password fields known to hold no AI provider key.
Any other pair is refused, the AI settings doctypes' keys and a field no one has listed yet alike. A DB whose __Auth
cannot be read, or whose only __Auth is not the plain table public."__Auth" (RELATIONS below), is refused too. Only
the doctype and fieldname columns are read, and psql's error text is never shown: a value never reaches the screen.
Runs inside the container (psql on PATH, PGHOST/PGUSER/PGPASSWORD set by devenv.sh). Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# Each Password field of the Frappe apps on the bench and nirmaan_stack, as of #1806, except those of
# BOQ Upload Review AI Settings and Document AI Settings. A new Password field joins only once it is known to hold
# no AI provider key; one that holds such a key goes in TPL_NO_AI_KEYS_SQL instead.
ALLOWED = frozenset(
    {
        ("Asset Master", "asset_email_password"),
        ("Asset Master", "asset_pin"),
        ("Connected App", "client_secret"),
        ("Dropbox Settings", "app_secret_key"),
        ("Dropbox Settings", "dropbox_access_token"),
        ("Dropbox Settings", "dropbox_refresh_token"),
        ("Email Account", "password"),
        ("Google Calendar", "authorization_code"),
        ("Google Calendar", "next_sync_token"),
        ("Google Calendar", "refresh_token"),
        ("Google Contacts", "authorization_code"),
        ("Google Contacts", "next_sync_token"),
        ("Google Contacts", "refresh_token"),
        ("Google Settings", "client_secret"),
        ("LDAP Settings", "password"),
        ("Push Notification Settings", "api_secret"),
        ("S3 Backup Settings", "secret_access_key"),
        ("Social Login Key", "client_secret"),
        ("Token Cache", "access_token"),
        ("Token Cache", "refresh_token"),
        ("User", "api_secret"),
        ("User", "new_password"),
        ("User", "password"),
        ("Webhook", "webhook_secret"),
    }
)

# The app reads public."__Auth" (its role has no schema of its own). The one relation by that name (any case) a DB may
# hold is a plain table (relkind r) in public: every role then reads the same rows. Any other (a view, which can show
# this superuser one set of rows and the app's role another; a table in another schema, which an unqualified name
# could find first) refuses the clone. The rows are read only from that table, by its full name.
RELATIONS = (
    "SELECT json_agg(json_build_array(n.nspname::text, c.relkind::text)) FROM pg_class c "
    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE lower(c.relname) = lower('__Auth')"
)
PAIRS = 'SELECT json_agg(DISTINCT jsonb_build_array(doctype, fieldname)) FROM public."__Auth"'
THE_TABLE = ["public", "r"]

# What the app's own SQL means depends on more than __Auth: an operator "=" on (varchar, varchar) in public, say,
# matches the app's lookups exactly and can hand it another row as the Gemini key. So every object that can change how
# a query resolves, or that runs code later (a trigger, a rule, an event trigger, a policy), is listed. Postgres gives
# every object a user makes an OID of 16384 or more (FirstNormalObjectId), in whatever schema it sits, pg_catalog and
# information_schema included, so that is how they are found. Only those a clone of the dev data is known to hold are
# allowed: the five functions production keeps in public, a backend's temp schemas, and views (their _RETURN rules)
# and the row types of tables and views. Anything else refuses the clone.
OBJECTS = """SELECT json_agg(json_build_array(k, n)) FROM (
  SELECT 'schema', nspname::text FROM pg_namespace WHERE oid >= 16384
  UNION ALL SELECT 'extension', extname::text FROM pg_extension WHERE oid >= 16384
  UNION ALL SELECT 'function', n.nspname || '.' || p.proname || '(' || oidvectortypes(p.proargtypes) || '), '
      || CASE WHEN p.prokind IN ('f', 'p') THEN 'definition md5 ' || md5(pg_get_functiondef(p.oid))
              ELSE 'kind ' || p.prokind END
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.oid >= 16384
  UNION ALL SELECT 'uses function', pg_describe_object(d.classid, d.objid, d.objsubid) || ' -> '
      || d.refobjid::regprocedure::text
    FROM pg_depend d WHERE d.refclassid = 'pg_proc'::regclass AND d.objid >= 16384
  UNION ALL SELECT 'operator', n.nspname || '.' || o.oprname || '(' || format_type(o.oprleft, NULL) || ','
      || format_type(o.oprright, NULL) || ')'
    FROM pg_operator o JOIN pg_namespace n ON n.oid = o.oprnamespace WHERE o.oid >= 16384
  UNION ALL SELECT 'cast', format_type(castsource, NULL) || ' -> ' || format_type(casttarget, NULL)
    FROM pg_cast WHERE oid >= 16384
  UNION ALL SELECT 'type', n.nspname || '.' || t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
    WHERE t.oid >= 16384
      AND NOT EXISTS (SELECT 1 FROM pg_class r WHERE r.oid = t.typrelid AND r.relkind <> 'c')
      AND NOT EXISTS (SELECT 1 FROM pg_type e JOIN pg_class r ON r.oid = e.typrelid
                      WHERE e.oid = t.typelem AND e.typarray = t.oid AND r.relkind <> 'c')
  UNION ALL SELECT 'collation', n.nspname || '.' || c.collname FROM pg_collation c
    JOIN pg_namespace n ON n.oid = c.collnamespace WHERE c.oid >= 16384
  UNION ALL SELECT 'conversion', n.nspname || '.' || c.conname FROM pg_conversion c
    JOIN pg_namespace n ON n.oid = c.connamespace WHERE c.oid >= 16384
  UNION ALL SELECT 'language', lanname::text FROM pg_language WHERE oid >= 16384
  UNION ALL SELECT 'access method', amname::text FROM pg_am WHERE oid >= 16384
  UNION ALL SELECT 'operator class', opcname::text FROM pg_opclass WHERE oid >= 16384
  UNION ALL SELECT 'operator family', opfname::text FROM pg_opfamily WHERE oid >= 16384
  UNION ALL SELECT 'text search configuration', cfgname::text FROM pg_ts_config WHERE oid >= 16384
  UNION ALL SELECT 'text search dictionary', dictname::text FROM pg_ts_dict WHERE oid >= 16384
  UNION ALL SELECT 'text search parser', prsname::text FROM pg_ts_parser WHERE oid >= 16384
  UNION ALL SELECT 'text search template', tmplname::text FROM pg_ts_template WHERE oid >= 16384
  UNION ALL SELECT 'foreign data wrapper', fdwname::text FROM pg_foreign_data_wrapper WHERE oid >= 16384
  UNION ALL SELECT 'foreign server', srvname::text FROM pg_foreign_server WHERE oid >= 16384
  UNION ALL SELECT 'trigger', tgrelid::regclass::text || '.' || tgname FROM pg_trigger WHERE NOT tgisinternal
  UNION ALL SELECT 'rule', ev_class::regclass::text || '.' || rulename FROM pg_rewrite
    WHERE oid >= 16384 AND NOT (rulename = '_RETURN' AND ev_type = '1'
      AND EXISTS (SELECT 1 FROM pg_class r WHERE r.oid = ev_class AND r.relkind IN ('v', 'm')))
  UNION ALL SELECT 'event trigger', evtname::text FROM pg_event_trigger
  UNION ALL SELECT 'policy', polrelid::regclass::text || '.' || polname FROM pg_policy
) x(k, n)"""
# A function counts by its whole definition (pg_get_functiondef: body, language, SECURITY DEFINER, SET options), so a
# body swapped in under an allowed name is refused. And no object of the DB's own may depend on any function (a CHECK
# constraint, a column default, an index expression, ...): such code runs at the migrate's first write, after this
# check, and a dev-data clone holds none. The hashes are those of production's functions, the same in every env DB.
ALLOWED_OBJECTS = frozenset(
    [
        ("function", f"public.{f}, definition md5 {h}")
        for f, h in (
            ("change_category_name(text, text)", "42411039e5432c011eee0e2a0b8bc585"),
            ("find_item_references(text)", "399fec702026159ad0149952357a9b5c"),
            ("replace_and_update_item_references(text, text, text, text)", "e98a9fcdf0fb731c68e255641f1ca635"),
            ("replace_item_id(text, text)", "9dcaac6823145df47525eba9171411c7"),
            ("update_item_references(text, text, text)", "35afb129dd8f66facf77db6b9a94525a"),
        )
    ]
)
# A system object keeps its OID (below 16384) when changed in place: CREATE OR REPLACE on a built-in SQL function, or a
# superuser's UPDATE of a catalog row. So the system rows of every catalog that maps a name to code are fingerprinted
# and must equal those of a fresh copy of template0 (which no one connects to), made and dropped by the check.
SYSTEM = """SELECT json_agg(json_build_array(c, h) ORDER BY c) FROM (
  SELECT c, md5(string_agg(r, E'\\n' ORDER BY o)) AS h FROM (
    SELECT 'pg_proc' c, oid o, t::text r FROM pg_proc t WHERE oid < 16384
    UNION ALL SELECT 'pg_operator', oid, t::text FROM pg_operator t WHERE oid < 16384
    UNION ALL SELECT 'pg_cast', oid, t::text FROM pg_cast t WHERE oid < 16384
    UNION ALL SELECT 'pg_type', oid, t::text FROM pg_type t WHERE oid < 16384
    UNION ALL SELECT 'pg_aggregate', aggfnoid::oid, t::text FROM pg_aggregate t WHERE aggfnoid::oid < 16384
    UNION ALL SELECT 'pg_amop', oid, t::text FROM pg_amop t WHERE oid < 16384
    UNION ALL SELECT 'pg_amproc', oid, t::text FROM pg_amproc t WHERE oid < 16384
    UNION ALL SELECT 'pg_opclass', oid, t::text FROM pg_opclass t WHERE oid < 16384
    UNION ALL SELECT 'pg_opfamily', oid, t::text FROM pg_opfamily t WHERE oid < 16384
    UNION ALL SELECT 'pg_am', oid, t::text FROM pg_am t WHERE oid < 16384
    UNION ALL SELECT 'pg_language', oid, t::text FROM pg_language t WHERE oid < 16384
    UNION ALL SELECT 'pg_namespace', oid, t::text FROM pg_namespace t WHERE oid < 16384
    UNION ALL SELECT 'pg_rewrite', oid, t::text FROM pg_rewrite t WHERE oid < 16384
    UNION ALL SELECT 'pg_trigger', oid, t::text FROM pg_trigger t WHERE oid < 16384
    UNION ALL SELECT 'pg_collation', oid, t::text FROM pg_collation t WHERE oid < 16384
    UNION ALL SELECT 'pg_conversion', oid, t::text FROM pg_conversion t WHERE oid < 16384
    UNION ALL SELECT 'pg_extension', oid, t::text FROM pg_extension t WHERE oid < 16384
    UNION ALL SELECT 'pg_ts_config', oid, t::text FROM pg_ts_config t WHERE oid < 16384
    UNION ALL SELECT 'pg_ts_dict', oid, t::text FROM pg_ts_dict t WHERE oid < 16384
    UNION ALL SELECT 'pg_ts_parser', oid, t::text FROM pg_ts_parser t WHERE oid < 16384
    UNION ALL SELECT 'pg_ts_template', oid, t::text FROM pg_ts_template t WHERE oid < 16384
  ) x GROUP BY c
) y"""
# A secret can also wait outside __Auth: a Password field's value saved as plain text (a Single's tabSingles row, which
# Frappe leaves holding asterisks), a default on a Password field, or a Property Setter giving one a default. The app's
# first save of that form encrypts it into __Auth, after this check. A dev-data clone holds none of them, so each is
# refused: a Password field's tabSingles row may hold only nothing or asterisks (the AI key fields count as Password
# fields whatever the DocField rows say), no Password field has a default, and no Property Setter touches a Password
# field or an AI settings doctype. Nor may anything the DB holds fill a field at a save: no Password field fetches
# (fetch_from), no Custom Field sits on an AI settings doctype, and the DB holds no Client Script, no Server Script, no
# Notification that sets a field and no workflow state that sets one (a dev-data clone holds none of these). And each
# AI key field is defined as it ships, a Password field with no default and no fetch_from: one stored as Data with a
# default takes that value at a save, and the migrate's doctype sync turns it back into a Password field that the
# next save encrypts.
# Only names are read back, never a value.
ELSEWHERE = r"""WITH pw AS (
  SELECT parent AS dt, fieldname AS f FROM public."tabDocField" WHERE fieldtype = 'Password'
  UNION SELECT dt, fieldname FROM public."tabCustom Field" WHERE fieldtype = 'Password'
  UNION SELECT doctype, field FROM public."tabSingles"
    WHERE (doctype = 'BOQ Upload Review AI Settings' AND field LIKE 'anthropic_api_key%')
       OR (doctype = 'Document AI Settings' AND field = 'gemini_api_key')
)
SELECT json_agg(json_build_array(k, n)) FROM (
  SELECT 'a value in tabSingles', s.doctype || ' field ' || s.field FROM public."tabSingles" s
    JOIN pw ON pw.dt = s.doctype AND pw.f = s.field WHERE coalesce(s.value, '') !~ '^\**$'
  UNION ALL SELECT 'a default', parent || ' field ' || fieldname FROM public."tabDocField"
    WHERE fieldtype = 'Password' AND coalesce("default", '') <> ''
  UNION ALL SELECT 'a default', dt || ' field ' || fieldname FROM public."tabCustom Field"
    WHERE fieldtype = 'Password' AND coalesce("default", '') <> ''
  UNION ALL SELECT 'a property setter', doc_type || ' ' || coalesce(field_name, '') || ' ' || property
    FROM public."tabProperty Setter" p
    WHERE doc_type IN ('BOQ Upload Review AI Settings', 'Document AI Settings')
       OR EXISTS (SELECT 1 FROM pw WHERE pw.dt = p.doc_type AND pw.f = p.field_name)
  UNION ALL SELECT 'a fetch_from', parent || ' field ' || fieldname FROM public."tabDocField"
    WHERE fieldtype = 'Password' AND coalesce(fetch_from, '') <> ''
  UNION ALL SELECT 'a fetch_from', dt || ' field ' || fieldname FROM public."tabCustom Field"
    WHERE fieldtype = 'Password' AND coalesce(fetch_from, '') <> ''
  UNION ALL SELECT 'a custom field', dt || ' field ' || fieldname FROM public."tabCustom Field"
    WHERE dt IN ('BOQ Upload Review AI Settings', 'Document AI Settings')
  UNION ALL SELECT 'a client script', name FROM public."tabClient Script"
  UNION ALL SELECT 'a server script', name FROM public."tabServer Script"
  UNION ALL SELECT 'a notification that sets a field', name FROM public."tabNotification"
    WHERE coalesce(set_property_after_alert, '') <> ''
  UNION ALL SELECT 'a workflow state that sets a field', parent FROM public."tabWorkflow Document State"
    WHERE coalesce(update_field, '') <> ''
  UNION ALL SELECT 'an AI key field not defined as a bare Password field', parent || ' field ' || fieldname
    FROM public."tabDocField"
    WHERE ((parent = 'BOQ Upload Review AI Settings' AND fieldname LIKE 'anthropic_api_key%')
        OR (parent = 'Document AI Settings' AND fieldname = 'gemini_api_key'))
      AND (fieldtype <> 'Password' OR coalesce("default", '') <> '' OR coalesce(fetch_from, '') <> '')
) x(k, n)"""
# A rule held in the DB that Frappe runs against a doc at its save can set a field before the save encrypts it: a
# Notification whose template calls doc.set at before_save, an Assignment Rule's or Energy Point Rule's condition, a
# Webhook's. Each names its doctype through a Link to DocType. In a dev-data clone the only rows naming an AI settings
# doctype that way are its Version history, so that is all that is allowed (LINKS_ALLOWED); any other is refused.
LINKS = r"""WITH f AS (
  SELECT parent AS dt, fieldname FROM public."tabDocField" WHERE fieldtype = 'Link' AND options = 'DocType'
  UNION SELECT dt, fieldname FROM public."tabCustom Field" WHERE fieldtype = 'Link' AND options = 'DocType'
), t AS (
  SELECT f.dt, f.fieldname FROM f
  JOIN pg_class c ON c.relname = 'tab' || f.dt AND c.relkind = 'r'
  JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
  JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = f.fieldname AND NOT a.attisdropped
), counted AS (
  SELECT dt, fieldname, (xpath('/row/c/text()', query_to_xml(format(
    'SELECT count(*) AS c FROM public.%I WHERE %I IN (''BOQ Upload Review AI Settings'', ''Document AI Settings'')',
    'tab' || dt, fieldname), false, true, '')))[1]::text AS c FROM t
)
SELECT json_agg(json_build_array(dt, fieldname)) FROM counted WHERE c <> '0'"""
LINKS_ALLOWED = frozenset({("Version", "ref_doctype")})
DB_NAME = re.compile(r"[a-z0-9_]{1,50}")
TEMP_SCHEMA = re.compile(r"pg_(toast_)?temp_[0-9]+")  # a backend's own, empty in a clone; never searched for functions


def unknown_objects(objects: list[list[str]]) -> list[tuple[str, str]]:
    return sorted(
        {
            (k, n)
            for k, n in objects
            if (k, n) not in ALLOWED_OBJECTS and not (k == "schema" and TEMP_SCHEMA.fullmatch(n))
        }
    )


def refused(pairs: list[list[str]]) -> list[tuple[str, str]]:
    return sorted({(d, f) for d, f in pairs if (d, f) not in ALLOWED})


def is_pairs(value: list) -> bool:
    return all(isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r) for r in value)


def ask(db: str, query: str) -> list:
    """The query's one JSON value, a list of string pairs ([] for NULL). ValueError when psql fails or gives anything
    else. psql's error text is never passed on: it can quote a stored value."""
    # The search path is pg_catalog alone, set at connect: a function or operator the DB holds in public (one taking
    # the exact argument types wins over a built-in) can neither answer for the built-ins these queries call nor run
    # as this superuser. Every table is named with its schema.
    text = psql(db, query)
    try:
        value = json.loads(text) if text else []
    except ValueError:
        raise ValueError("psql gave something other than JSON") from None
    if not isinstance(value, list) or not is_pairs(value):
        raise ValueError("psql gave something other than a list of pairs")
    return value


def psql(db: str, sql: str) -> str:
    got = subprocess.run(
        ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-qAt", "-d", db, "-c", sql],
        capture_output=True,
        text=True,
        env={**os.environ, "PGOPTIONS": "-c search_path=pg_catalog"},
    )
    if got.returncode != 0:
        raise ValueError(f"psql exited {got.returncode} (its message is not shown: it can quote a stored value)")
    return got.stdout.strip()


def changed_system_rows(db: str) -> list[str]:
    """The catalogs whose system rows differ from those of a fresh copy of template0."""
    ref = f"{db}_sys0"
    psql("postgres", f'DROP DATABASE IF EXISTS "{ref}"')
    try:
        psql("postgres", f'CREATE DATABASE "{ref}" TEMPLATE template0')
        want = dict(map(tuple, ask(ref, SYSTEM)))
    finally:
        psql("postgres", f'DROP DATABASE IF EXISTS "{ref}"')
    got = dict(map(tuple, ask(db, SYSTEM)))
    return sorted(c for c in set(want) | set(got) if want.get(c) != got.get(c))


def main(db: str) -> int:
    if not DB_NAME.fullmatch(db):
        print(f"not an env DB name: {json.dumps(db)}", file=sys.stderr)
        return 1
    try:
        system = changed_system_rows(db)
        strange = unknown_objects(ask(db, OBJECTS))
        relations = ask(db, RELATIONS)
        rows = ask(db, PAIRS) if THE_TABLE in relations else []
        # The app's tables are read as this superuser only once nothing in the DB can run code at a read.
        clean = not system and not strange
        elsewhere = sorted({(k, n) for k, n in ask(db, ELSEWHERE)}) if clean else []
        links = sorted({(d, f) for d, f in ask(db, LINKS)} - LINKS_ALLOWED) if clean else []
    except ValueError as e:
        print(f"could not read __Auth in {db}, so it cannot be shown to hold no AI provider key: {e}", file=sys.stderr)
        return 1
    others = sorted(tuple(r) for r in relations if r != THE_TABLE)
    bad = refused(rows)
    if relations == [THE_TABLE] and not bad and not strange and not system and not elsewhere and not links:
        print(f"  keys: {db}'s __Auth holds only allowed fields (no AI provider key), and no object changes how it reads")
        return 0
    if system:
        print(f"{db}'s system catalogs differ from template0's in: {', '.join(system)}; a built-in changed in place "
              "can change what the app's queries read", file=sys.stderr)
    if strange:
        print(f"{db} holds objects a clone of the dev data does not (ALLOWED_OBJECTS in env_auth.py); any of them can "
              "change what the app's queries read:", file=sys.stderr)
        for kind, name in strange:
            print(f"  {kind} {json.dumps(name)}", file=sys.stderr)
    if THE_TABLE not in relations:
        print(f'{db} has no plain table public."__Auth", so its rows are not read', file=sys.stderr)
    for schema, kind in others:
        print(f"{db} holds a relation named __Auth that is not the plain table public.\"__Auth\": schema "
              f"{json.dumps(schema)}, kind {kind}", file=sys.stderr)
    if elsewhere:
        print(f"{db} holds a secret outside __Auth that the app's first save of the form moves into it:", file=sys.stderr)
        for kind, name in elsewhere:
            print(f"  {kind}: {json.dumps(name)}", file=sys.stderr)
    if links:
        print(f"{db} holds rules that name an AI settings doctype, which Frappe can run at its save (only Version "
              "history may name one):", file=sys.stderr)
        for doctype, field in links:
            print(f"  {json.dumps(doctype)} field {json.dumps(field)}", file=sys.stderr)
    if bad:
        print(f"{db}'s __Auth holds secrets outside the allowed list (scripts/devenv/env_auth.py):", file=sys.stderr)
        for doctype, field in bad:
            print(f"  {json.dumps(doctype)} field {json.dumps(field)}", file=sys.stderr)
    print(
        "The template nirmaan_tpl was built with them. Rebuild it with this checkout's devenv.sh "
        "(devenv.sh template-drop; devenv.sh template-build), then run devenv.sh reset <task>. A field that is not an "
        "AI provider key joins ALLOWED in env_auth.py; one that is goes in devenv.sh's TPL_NO_AI_KEYS_SQL.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
