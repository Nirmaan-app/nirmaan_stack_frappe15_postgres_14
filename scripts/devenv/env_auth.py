"""May this env DB's __Auth table stay as it is? devenv.sh create, up and reset ask it right after the clone.

    python3 -I env_auth.py <db>    exit 0 when every __Auth row is of an allowed (doctype, field) pair; else exit 1
                                   and print each other pair (never a value) and how to rebuild the template

__Auth holds every Password field's value. An env DB is cloned from the template nirmaan_tpl, which template-build
makes without the AI provider keys (TPL_NO_AI_KEYS_SQL in devenv.sh). A template built by an older devenv.sh kept
them (#1806), so the clone is checked against an allowed list: the Password fields known to hold no AI provider key.
Any other pair is refused, the AI settings doctypes' keys and a field no one has listed yet alike. A DB whose __Auth
cannot be read is refused too. Only the doctype and fieldname columns are read: a value never reaches this script.
Runs inside the container (psql on PATH, PGHOST/PGUSER/PGPASSWORD set by devenv.sh). Standard library only.
"""

from __future__ import annotations

import json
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

QUERY = 'SELECT json_agg(DISTINCT jsonb_build_array(doctype, fieldname)) FROM "__Auth"'


def refused(pairs: list[list[str]]) -> list[tuple[str, str]]:
    return sorted({(d, f) for d, f in pairs if (d, f) not in ALLOWED})


def main(db: str) -> int:
    got = subprocess.run(
        ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-qAt", "-d", db, "-c", QUERY],
        capture_output=True,
        text=True,
    )
    if got.returncode != 0:
        print(f"could not read __Auth in {db}, so it cannot be shown to hold no AI provider key:", file=sys.stderr)
        print(f"  {got.stderr.strip()}", file=sys.stderr)
        return 1
    text = got.stdout.strip()
    try:
        rows = json.loads(text) if text else []
        if not all(isinstance(r, list) and len(r) == 2 and all(isinstance(x, str) for x in r) for r in rows):
            raise ValueError
    except ValueError:
        print(f"could not read __Auth in {db}: psql gave something other than (doctype, field) pairs", file=sys.stderr)
        return 1
    bad = refused(rows)
    if not bad:
        print(f"  keys: {db}'s __Auth holds only allowed fields (no AI provider key)")
        return 0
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
