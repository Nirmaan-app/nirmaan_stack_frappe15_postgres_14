"""The release check's work, run inside a site by scripts/release_check.sh (read that file's header first).

It reads the app's code where the site runs it (patches.txt and every doctype JSON under the app folder, or under
--root), compares them with the site's DB, and prints PASS or FAIL with every gap:
  - each patches.txt entry with no `tabPatch Log` row that Frappe counts as run (skipped = 0), and
  - each data field with no column in its doctype's table.
Read-only: everything runs inside one READ ONLY transaction, which Postgres refuses to write in, then is rolled back.

One self-contained file: a runner copies only this file, so nothing here imports a sibling module. The functions
above `main` import no frappe, so scripts/test_release_check.py tests them with plain unittest.
"""

import configparser
import glob
import json
import os
import sys

APP = "nirmaan_stack"


def expected_patch_log(patches_text):
    """The `tabPatch Log.patch` string each patches.txt entry leaves once it has run, in file order.

    The rules are Frappe's own (frappe/modules/patch_handler.py): the INI form is read with configparser, which drops
    whole-line comments (`#`, `;`) and strips the line but keeps an inline `#v2` suffix, and only its
    `[pre_model_sync]` and `[post_model_sync]` sections run. A `finally:` patch is logged with every `finally:` removed.
    A file with no section header is the old form (frappe.get_file_items): the file is stripped, then each line that
    does not start with `#` (tested before the line is stripped) is a patch.
    """
    parser = configparser.ConfigParser(allow_no_value=True, delimiters="\n")
    parser.optionxform = str
    try:
        parser.read_string(patches_text)
        entries = [p for s in ("pre_model_sync", "post_model_sync") if parser.has_section(s) for p in parser[s]]
    except configparser.MissingSectionHeaderError:
        lines = patches_text.strip().splitlines()
        entries = [p.strip() for p in lines if p.strip() and not p.startswith("#")]
    return [p.replace("finally:", "") if p.startswith("finally:") else p for p in entries]


def expected_columns(doctype, no_value_fieldtypes):
    """(table, [fieldname, ...]) for a doctype JSON's data fields, or None when the doctype has no table of its own.

    A Single doctype keeps its values in tabSingles and a virtual one has no table. A field of a type in
    `no_value_fieldtypes` (Frappe's `no_value_fields`: layout types and the child-table types) or a virtual field
    has no column.
    """
    if doctype.get("issingle") or doctype.get("is_virtual"):
        return None
    fields = [
        f["fieldname"]
        for f in doctype.get("fields", [])
        if f.get("fieldtype") not in no_value_fieldtypes and not f.get("is_virtual")
    ]
    return f"tab{doctype['name']}", fields


def find_gaps(patches_text, doctypes, logged_patches, columns_by_table, no_value_fieldtypes):
    """(patches not logged, [(doctype, fieldname), ...] with no column), each in a stable order."""
    logged = set(logged_patches)
    missing_patches = [p for p in expected_patch_log(patches_text) if p not in logged]
    missing_columns = []
    for doctype in sorted(doctypes, key=lambda d: d["name"]):
        expected = expected_columns(doctype, no_value_fieldtypes)
        if expected is None:
            continue
        table, fields = expected
        have = columns_by_table.get(table, set())
        missing_columns += [(doctype["name"], f) for f in fields if f not in have]
    return missing_patches, missing_columns


def render(missing_patches, missing_columns):
    """The report's lines; the last is the verdict, PASS or FAIL."""
    lines = [f"patch not in tabPatch Log: {p}" for p in missing_patches]
    lines += [f"field with no column: {dt}.{f}  (table `tab{dt}`)" for dt, f in missing_columns]
    gaps = len(missing_patches) + len(missing_columns)
    if gaps:
        lines.append(f"{len(missing_patches)} patch(es) not run, {len(missing_columns)} field(s) with no column")
    lines.append("FAIL" if gaps else "PASS")
    return lines


def read_code(root):
    with open(os.path.join(root, "patches.txt"), encoding="utf-8") as fh:
        patches_text = fh.read()
    doctypes = []
    for path in sorted(glob.glob(os.path.join(root, "*", "doctype", "*", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and data.get("doctype") == "DocType":
            doctypes.append(data)
    return patches_text, doctypes


def main(argv):
    import frappe
    from frappe.model import no_value_fields

    root = argv[argv.index("--root") + 1] if "--root" in argv else frappe.get_app_path(APP)
    patches_text, doctypes = read_code(root)

    frappe.db.rollback()  # a fresh transaction, so the next statement can make it read-only
    frappe.db.sql("SET TRANSACTION READ ONLY")
    try:
        logged = frappe.db.sql_list('select patch from "tabPatch Log" where skipped = 0')
        columns_by_table = {}
        for table, column in frappe.db.sql(
            "select table_name, column_name from information_schema.columns where table_schema = current_schema()"
        ):
            columns_by_table.setdefault(table, set()).add(column)
    finally:
        frappe.db.rollback()

    print(f"release check: site {frappe.local.site}, code {root}, {len(doctypes)} doctypes")
    lines = render(*find_gaps(patches_text, doctypes, logged, columns_by_table, set(no_value_fields)))
    print("\n".join(lines))
    sys.exit(0 if lines[-1] == "PASS" else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
