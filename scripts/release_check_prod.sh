#!/usr/bin/env bash
# The production runner for scripts/release_check.sh, run from the laptop. Read-only.
#
#   scripts/release_check.sh scripts/release_check_prod.sh
#
# It runs a Python file (its first argument; the file's own arguments after it) on production, inside the backend
# container, with the site connected and the DB session read-only. The file travels on stdin, so nothing is left on
# the server. It needs a working `gcloud` login (`gcloud auth login`).
set -euo pipefail
INSTANCE="${RELEASE_CHECK_INSTANCE:-nirmaan-instance-2}"
ZONE="${RELEASE_CHECK_ZONE:-asia-south1-c}"
CONTAINER="${RELEASE_CHECK_CONTAINER:-nirmaan-stack-backend-1}"
SITE="${RELEASE_CHECK_SITE:-stack.nirmaan.app}"
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: release_check_prod.sh <file.py> [args...]" >&2; exit 2; }
FILE="$1"; shift

payload() {
  python3 - "$FILE" "$SITE" "$@" <<'PY'
import base64, json, sys
path, site, args = sys.argv[1], sys.argv[2], sys.argv[3:]
src = base64.b64encode(open(path, "rb").read()).decode()
print(f"""import base64, os, sys
os.chdir("/home/frappe/frappe-bench/sites")
import frappe
frappe.init(site={site!r}); frappe.connect()
frappe.db.rollback()
frappe.db.sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
frappe.db.commit()  # ends the transaction holding only the SET, so the setting stays
assert frappe.db.sql("show transaction_read_only")[0][0] == "on"
sys.argv = [{path!r}] + {json.dumps(args)}
exec(compile(base64.b64decode({src!r}), {path!r}, "exec"), {{"__name__": "__main__"}})
""")
PY
}

payload "$@" | gcloud compute ssh "$INSTANCE" --zone "$ZONE" --quiet \
  --command "docker exec -i $CONTAINER /home/frappe/frappe-bench/env/bin/python -I -"
