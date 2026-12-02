"""Does this env DB hold an AI provider key? devenv.sh create, up and reset ask it right after the clone (#1806).

    python3 -I env_auth.py <db>    exit 0 when its __Auth holds no AI provider key; else exit 1, naming each doctype
                                   and field that holds one (never a value) and how to rebuild the template

An env DB is cloned from the template nirmaan_tpl, which template-build makes without the AI provider keys
(TPL_NO_AI_KEYS_SQL in devenv.sh). A template built by a stale devenv.sh kept them, so each clone is checked here.
Only the doctype and fieldname columns are read, and psql's error text is never shown (it can quote a stored value).
A DB whose __Auth cannot be read is refused too. Runs inside the container (psql on PATH, PGHOST/PGUSER/PGPASSWORD set
by devenv.sh). Standard library only.
"""

from __future__ import annotations

import json
import subprocess
import sys

PAIRS = """SELECT json_agg(DISTINCT jsonb_build_array(doctype, fieldname)) FROM "__Auth"
WHERE coalesce(password, '') <> ''"""


def is_ai_key(doctype: str, field: str) -> bool:
    """The rows TPL_NO_AI_KEYS_SQL deletes from the template."""
    return (doctype == "BOQ Upload Review AI Settings" and field.startswith("anthropic_api_key")) or (
        doctype == "Document AI Settings" and field == "gemini_api_key"
    )


def stored_pairs(db: str) -> list[tuple[str, str]]:
    """Every (doctype, fieldname) with a non-empty password. ValueError when psql fails or answers anything else."""
    got = subprocess.run(["psql", "-X", "-v", "ON_ERROR_STOP=1", "-qAt", "-d", db, "-c", PAIRS],
                         capture_output=True, text=True)
    if got.returncode != 0:
        raise ValueError(f"psql exited {got.returncode} (its message is not shown: it can quote a stored value)")
    try:
        rows = json.loads(got.stdout) if got.stdout.strip() else []
        return [(str(d), str(f)) for d, f in rows]
    except (ValueError, TypeError):
        raise ValueError("psql gave something other than a list of pairs") from None


def main(db: str) -> int:
    try:
        keys = sorted({p for p in stored_pairs(db) if is_ai_key(*p)})
    except ValueError as e:
        print(f"could not read __Auth in {db}, so it cannot be shown to hold no AI provider key: {e}", file=sys.stderr)
        return 1
    if not keys:
        print(f"  keys: {db}'s __Auth holds no AI provider key")
        return 0
    print(f"{db}'s __Auth holds AI provider keys (values not shown):", file=sys.stderr)
    for doctype, field in keys:
        print(f"  {json.dumps(doctype)} field {json.dumps(field)}", file=sys.stderr)
    print(
        "The template nirmaan_tpl was built with them by a stale devenv.sh. Rebuild it with this checkout's devenv.sh "
        "(devenv.sh template-drop; devenv.sh template-build), then run devenv.sh reset <task>.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
