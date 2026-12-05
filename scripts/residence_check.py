#!/usr/bin/env python3
"""Residence ratchet — enforce ADR-0010 module-residence rules by trend, not by fiat.

ADR-0010 (docs/adr/0010-module-residence-rules.md) defines the "residence" rules:
a concept (a business calculation, a JSON/child-table shape, a document's
``workflow_state``, a write path) must have ONE owning module and not scatter across
call sites.

The 2026-11-18 amendment keeps two of its counters here (B1, B3); its other rules are review rules.

A RATCHET fixes the drift in one direction. Each check counts the current violations
of one rule and compares against a committed baseline in ``residence_baseline.json``.
The policy (see ``compare`` below) fails only when a count INCREASES — you cannot add
violation N+1 — while a count that DROPS tightens the baseline automatically, so retired
debt can never silently creep back. Old debt is paid down incrementally; new debt is
blocked at the door.

Usage:
    python3 scripts/residence_check.py --init   # (re)generate the baseline file
    python3 scripts/residence_check.py          # check current tree against baseline
    python3 scripts/residence_check.py --list   # ... and print each counted violation (P1)
    python3 scripts/residence_check.py --check --only ci     # CI: the CI_SUBSET checks, baseline never rewritten
    python3 scripts/residence_check.py --check --only S1,R1  # named checks (check or rule ids), check-only
    python3 scripts/residence_check.py --prune-disable-comments  # D1: lower the frozen disable-comment counts

W1's code is in walk_graduation.py. D1's code is in disable_comment_check.py; what J1, D1 and L2 share (TypeScript's parser run by node) in
frozen_counts.py. Stdlib only, plus node for J1, D1 and L2 (frontend/scripts/json_calls.mjs, disable_comments.mjs
and socket_listeners.mjs, with
frontend/node_modules); run from anywhere (repo root is resolved from __file__).
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, NamedTuple

import frozen_counts
from disable_comment_check import DISABLE_SUPPRESSIONS, PRUNE_FLAG, disable_comments_unfrozen, prune_disable_comments
from frozen_counts import TsParserError, frozen_drift, node_cannot_run, read_frozen, run_ts_parser
from walk_graduation import LEDGER as GRADUATION_LEDGER, graduation_gaps

# Repo root = the parent of this scripts/ directory (NOT the cwd).
REPO_ROOT = Path(__file__).resolve().parent.parent
BASELINE_PATH = Path(__file__).resolve().parent / "residence_baseline.json"

# Directories never worth walking (generated / vendored / compiled output).
SKIP_DIRS = {"node_modules", "dist", "__pycache__", "public", ".git"}

# --- Rule B1 -----------------------------------------------------------------
# Modules DECLARED pure: no frappe.db / get_all / get_doc / sql. Extend this list
# as more domain rules are extracted into pure modules.
# services/finance.py is deliberately NOT here: it makes live frappe.get_all calls.
PURE_MODULES = [
    "nirmaan_stack/services/procurement_approval.py",
    # The two BCS column-confirmation rules (BCS-S1a relocation). Pure by contract: its
    # ONE framework touch is frappe.throw, which this check does not count.
    "nirmaan_stack/services/boq_bcs/sources.py",
    # The Non Project Inflows type rule (#1266): read by the doctype validate and the import service.
    "nirmaan_stack/services/non_project_inflows.py",
    # The refund link rule (#1399): how much of each Received refund settles a PO Adjustment.
    "nirmaan_stack/services/refund_links.py",
    # The waiting-refund suggestion rule (#1402): which waiting Vendor Refund a bank credit line may be.
    "nirmaan_stack/services/outflow_import/refund_suggestion.py",
    # The date a money row counts on, and its range clauses (#1451 review): project money and vendor paid.
    "nirmaan_stack/services/money_dates.py",
    # The cashflow CEO Hold rule (#1508 review): the hold check and the WO recount patch's preview.
    "nirmaan_stack/services/ceo_hold/rules.py",
]


# --- file walking + counting helpers -----------------------------------------

def iter_files(subpath: str, exts: tuple[str, ...]) -> list[Path]:
    """All files under REPO_ROOT/subpath with one of ``exts``, skipping SKIP_DIRS."""
    base = REPO_ROOT / subpath
    if not base.exists():
        return []
    out = []
    for p in base.rglob("*"):
        if p.suffix not in exts or not p.is_file():
            continue
        if SKIP_DIRS & set(p.parts):
            continue
        out.append(p)
    return out


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def count_lines(files: list[Path], pattern: re.Pattern) -> int:
    """Number of LINES (across all files) that contain a pattern match."""
    total = 0
    for p in files:
        for line in read(p).splitlines():
            if pattern.search(line):
                total += 1
    return total


_DB_ACCESS = {"db", "qb", "sql", "get_all", "get_list", "get_doc", "get_cached_doc", "get_cached_value", "get_single"}
_DB_ACCESS_TEXT = re.compile(r"frappe\.(db|qb|sql|get_all|get_list|get_doc|get_cached_doc|get_cached_value|get_single)\b")


def db_access_lines(src: str) -> list[int]:
    """Lines of a Python source that reach the database through ``frappe`` (``frappe.db``, ``frappe.qb``,
    ``frappe.get_all``, ``frappe.get_cached_value``, ...), under an alias or a ``from frappe import``.
    Strings and comments never count."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return [i + 1 for i, line in enumerate(src.splitlines()) if _DB_ACCESS_TEXT.search(line)]
    frappe_names = {"frappe"}
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            frappe_names |= {a.asname for a in node.names if a.name == "frappe" and a.asname}
        elif isinstance(node, ast.ImportFrom) and node.module == "frappe":
            imported |= {a.asname or a.name for a in node.names if a.name in _DB_ACCESS}
    return sorted({
        node.lineno for node in ast.walk(tree)
        if (isinstance(node, ast.Attribute) and node.attr in _DB_ACCESS
            and isinstance(node.value, ast.Name) and node.value.id in frappe_names)
        or (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in imported)
    })


def pure_module_impurities() -> list[str]:
    return [f"{rel}:{n}" for rel in PURE_MODULES if (REPO_ROOT / rel).exists()
            for n in db_access_lines(read(REPO_ROOT / rel))]


# --- Rule P1: adding up Project Payments to show a paid figure (ADR-0034) ------
# The rule's code lives here, ahead of the registry, because its measure is more than one regex.

# A payment row's amount added to a running total: `sum + parseNumber(p.amount)`,
# `total += payment.amount`. Payment rows are called p / pp / pay / payment across the app.
_TS_PAYMENT_SUMS = (
    re.compile(r"\+=?\s*(?:parseNumber|Number|parseFloat)?\(?\s*(?:p|pp|pay|payment)\??\.amount\b"),
    # The shared helpers that add up payment rows: each CALL is a copy (a definition has no `(`).
    re.compile(r"\bgetTotalAmountPaid\("),
    re.compile(r"\buseOrderPayments\("),
)

# A payment cap inside a screen file (the WO page's Request Payment limit) is an allowed owner: it ignores
# refunds on purpose (ADR-0032). It says so with this text on the line, or on a comment line right above it.
CAP_MARKER = "ADR-0034 payment cap"


def _is_comment_line(line: str) -> bool:
    return line.strip().startswith(("//", "*", "/*", "{/*"))


def payment_sum_lines_ts(src: str) -> list[int]:
    """1-based lines of a TS/TSX source that add up Project Payments amounts."""
    lines = src.splitlines()
    out = []
    for i, line in enumerate(lines):
        if _is_comment_line(line) or not any(p.search(line) for p in _TS_PAYMENT_SUMS):
            continue
        above = lines[i - 1] if i > 0 else ""
        if CAP_MARKER in line or (_is_comment_line(above) and CAP_MARKER in above):
            continue
        out.append(i + 1)
    return out


_PAYMENTS = "Project Payments"
_FETCHERS = {"get_all", "get_list", "get_value", "get_values"}


def _is_payment_fetch(node: ast.AST) -> bool:
    """`frappe.get_all("Project Payments", ...)` and its get_list / get_value cousins."""
    if not (isinstance(node, ast.Call) and node.args):
        return False
    name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
    first = node.args[0]
    return name in _FETCHERS and isinstance(first, ast.Constant) and first.value == _PAYMENTS


def _reads_amount(expr: ast.AST, var: str) -> bool:
    """`var.amount`, `var["amount"]` or `var.get("amount")` somewhere inside `expr`."""
    for n in ast.walk(expr):
        if isinstance(n, ast.Attribute) and n.attr == "amount" and getattr(n.value, "id", None) == var:
            return True
        if (isinstance(n, ast.Subscript) and getattr(n.value, "id", None) == var
                and isinstance(n.slice, ast.Constant) and n.slice.value == "amount"):
            return True
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                and getattr(n.func.value, "id", None) == var and n.args
                and isinstance(n.args[0], ast.Constant) and n.args[0].value == "amount"):
            return True
    return False


_JINJA_PAYMENT_LOOP = re.compile(r'\{%-?\s*for\s+(\w+)\s+in\s+frappe\.get_all\(\s*["\']' + _PAYMENTS)
_JINJA_ENDFOR = re.compile(r"\{%-?\s*endfor")


def payment_sum_lines_jinja(src: str) -> list[int]:
    """1-based lines of a Jinja print format that add up the rows of a Project Payments loop."""
    out, var = [], None
    for i, line in enumerate(src.splitlines()):
        loop = _JINJA_PAYMENT_LOOP.search(line)
        if loop:
            var = loop.group(1)
        elif var and _JINJA_ENDFOR.search(line):
            var = None
        elif var and re.search(r"\+\s*\(?\s*" + var + r"\.amount\b", line):
            out.append(i + 1)
    return out


# SUM(amount), SUM(pp.amount), SUM(CAST(amount AS numeric)), COALESCE inside or out. Group 1: the alias.
_SQL_SUM_AMOUNT = re.compile(r'SUM\(\s*(?:(?:CAST|COALESCE)\(\s*)*(?:"?(\w+)"?\.)?"?amount"?\b', re.IGNORECASE)
_SQL_FIRST_FROM = re.compile(r'FROM\s+[`"]?tab([^`"]+)[`"]?', re.IGNORECASE)


def _sql_payment_sums(sql: str) -> list[int]:
    """Offsets of each SUM over a Project Payments amount in one SQL string. With an alias the alias must
    name the payments table; without one, the first FROM after the SUM must be the payments table."""
    out = []
    for m in _SQL_SUM_AMOUNT.finditer(sql):
        alias = m.group(1)
        if alias:
            hit = re.search(r'tab' + _PAYMENTS + r'[`"]?\s+(?:AS\s+)?' + re.escape(alias) + r'\b', sql, re.IGNORECASE)
        else:
            nxt = _SQL_FIRST_FROM.search(sql, m.end())
            hit = nxt is not None and nxt.group(1) == _PAYMENTS
        if hit:
            out.append(m.start())
    return out


def _string_values(node: ast.AST, str_names: dict[str, list[str]]) -> list[str]:
    """String constants inside `node`, with a bare Name read through its assignments (`fields=[sum_field]`)."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.Name):
            out.extend(str_names.get(n.id, []))
    return out


def payment_sum_lines_py(src: str) -> list[int]:
    """1-based lines of a Python source that add up Project Payments amounts."""
    tree = ast.parse(src)

    # Docstrings are prose, not SQL.
    docstrings = {
        id(body[0].value) for body in (getattr(n, "body", None) for n in ast.walk(tree))
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)
    }
    str_names: dict[str, list[str]] = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    str_names.setdefault(t.id, []).append(n.value.value)

    # Names that hold fetched payment rows: `x = get_all("Project Payments")`, `x.extend(get_all(...))`.
    row_names: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and _is_payment_fetch(n.value):
            row_names.update(t.id for t in n.targets if isinstance(t, ast.Name))
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "extend"
                and isinstance(n.func.value, ast.Name) and n.args and _is_payment_fetch(n.args[0])):
            row_names.add(n.func.value.id)

    def is_rows(it: ast.AST) -> bool:
        return _is_payment_fetch(it) or (isinstance(it, ast.Name) and it.id in row_names)

    lines: set[int] = set()
    for n in ast.walk(tree):
        # SQL: SUM over the payments table, in a plain or f-string literal.
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings:
            lines.update(n.lineno + n.value[:at].count("\n") for at in _sql_payment_sums(n.value))
        # get_all("Project Payments", fields=["sum(amount) ..."])
        if _is_payment_fetch(n):
            fields = [kw.value for kw in n.keywords if kw.arg in ("fields", "fieldname")] + n.args[2:3]
            if any(re.search(r"sum\s*\(.*amount", s, re.IGNORECASE)
                   for f in fields for s in _string_values(f, str_names)):
                lines.add(n.lineno)
        # sum(<amount of p> for p in <payment rows>)
        if (isinstance(n, ast.Call) and getattr(n.func, "id", None) == "sum" and n.args
                and isinstance(n.args[0], (ast.GeneratorExp, ast.ListComp))):
            gen = n.args[0].generators[0]
            if is_rows(gen.iter) and isinstance(gen.target, ast.Name) and _reads_amount(n.args[0].elt, gen.target.id):
                lines.add(n.lineno)
        # for p in <payment rows>: total += <amount of p>
        if isinstance(n, ast.For) and is_rows(n.iter) and isinstance(n.target, ast.Name):
            for s in ast.walk(n):
                if (isinstance(s, ast.AugAssign) and isinstance(s.op, (ast.Add, ast.Sub))
                        and _reads_amount(s.value, n.target.id)):
                    lines.add(s.lineno)
                    break
    return sorted(lines)


# The allowed owners of a payment sum (ADR-0034), and why. Anything else that adds up payments to show a
# paid figure must read the order's stored `amount_paid` / `amount_due` instead.
PAYMENT_SUM_OWNERS: dict[str, str] = {
    # The Amount Paid rule itself and its judge.
    "nirmaan_stack/services/amount_paid.py": "amount_paid_of: THE rule (Paid payments, plus a WO's TDS withheld from the vendor, less Received refunds)",
    "nirmaan_stack/services/amount_paid_drift.py": "the mismatch service: recomputes the rule to judge the stored figure",
    # Project outflow is cash, a payment sum by definition (ADR-0034 point 5, #1456).
    "nirmaan_stack/services/project_money.py": "project outflow / Current Liabilities / cashflow gap: the one server figure",
    # Amount Paid carries no date; a vendor's paid figure for a period applies the same rule to dated rows (#1461).
    "nirmaan_stack/services/vendor_paid.py": "Vendor report's dated paid figures: payments plus WO TDS withheld, less Received refunds, each on its own date",
    # Payment caps: ignore refunds on purpose (ADR-0032).
    "nirmaan_stack/services/finance.py": "server caps: get_total_paid / _pending / _reconciliation_pending",
    "nirmaan_stack/services/payment_summary.py": "the request / approve 'left to request' cap",
    "nirmaan_stack/services/order_payments.py": "the Work Order payment limit",
    "nirmaan_stack/nirmaan_stack/doctype/project_payments/project_payments.py":
        "the payment's insert cap (payment total <= order total)",
    # Bank cash-out lists: list payments, never a paid figure of an order.
    "nirmaan_stack/api/payments/get_project_payment_summary.py": "payments dashboard, incl. the 30-day outflow card",
    "frontend/src/pages/reports/hooks/useOutflowReportData.ts": "the Outflow report",
    "frontend/src/pages/reports/components/WOPaymentVoucherReport.tsx": "the WO Payment Voucher report",
    # Not an owner: the generic helper. Each `getTotalAmountPaid(` CALL is counted instead of its body.
    "frontend/src/utils/getAmounts.ts": "getTotalAmountPaid's body (its call sites are counted)",
}


def payment_sum_copies() -> list[str]:
    """Every `path:line` outside PAYMENT_SUM_OWNERS that adds up Project Payments amounts. Test files and
    patches (append-only history) are not scanned. A cap inside a screen file carries CAP_MARKER."""
    found = []
    scans = (
        (iter_files("nirmaan_stack", (".py",)), payment_sum_lines_py),
        (iter_files("frontend/src", (".ts", ".tsx")), payment_sum_lines_ts),
        (iter_files("frontend/src", (".html",)), payment_sum_lines_jinja),
    )
    for files, lines_of in scans:
        for p in files:
            rel = p.relative_to(REPO_ROOT).as_posix()
            if rel in PAYMENT_SUM_OWNERS or p.name.startswith("test_") or ".test." in p.name or "/patches/" in rel:
                continue
            try:
                hits = lines_of(read(p))
            except SyntaxError:
                hits = []
            found.extend((rel, n) for n in hits)
    return [f"{rel}:{n}" for rel, n in sorted(found)]


# --- Rules S1, R1: what the code review kept finding by hand (retro of spec #1442) --------------
# (A1, the `any` count, moved to the lint's no-explicit-any: ADR-0049; oxlint since #1699.)
# Hand-written source only: tests, patches (append-only) and shadcn's generated components are left out.

def _hand_written(p: Path) -> bool:
    rel = p.relative_to(REPO_ROOT).as_posix()
    return not (p.name.startswith("test_") or ".test." in p.name or "/patches/" in rel
                or rel.startswith("frontend/src/components/ui/"))


def _source_files() -> list[Path]:
    return [p for p in iter_files("nirmaan_stack", (".py",)) + iter_files("frontend/src", (".ts", ".tsx"))
            if _hand_written(p)]


MAX_FILE_LINES = 500  # CODING_STANDARDS.md § Where code goes, "File size"


def oversized_files() -> list[str]:
    """Every hand-written source file over MAX_FILE_LINES, as `path (N lines)`."""
    found = []
    for p in _source_files():
        n = read(p).count("\n")
        if n > MAX_FILE_LINES:
            found.append(f"{p.relative_to(REPO_ROOT).as_posix()} ({n} lines)")
    return sorted(found)


# A function that turns a number into "₹1,234" text. The homes stay; every other one is a copy.
RUPEE_FORMATTER_HOMES = {
    "nirmaan_stack/services/outflow_import/amounts.py",  # amounts.rupees(amount, paise=...)
    "frontend/src/utils/FormatPrice.ts",                 # formatToIndianRupee and its rounded forms
}
_PY_RUPEE_DEF = re.compile(r"^\s*def\s+\w*rupee\w*\s*\(", re.IGNORECASE)
_TS_RUPEE_DEF = re.compile(
    r"^\s*(?:export\s+)?(?:function\s+\w*rupee\w*\s*[(<]|const\s+\w*rupee\w*\s*=\s*(?:\(|async\b|function\b|\w+\s*=>))",
    re.IGNORECASE,
)


def rupee_formatter_lines(src: str, suffix: str) -> list[int]:
    """1-based lines that define a rupee formatter, in a .py or a .ts/.tsx source."""
    pattern = _PY_RUPEE_DEF if suffix == ".py" else _TS_RUPEE_DEF
    return [i + 1 for i, line in enumerate(src.splitlines()) if pattern.search(line)]


def rupee_formatters() -> list[str]:
    found = []
    for p in _source_files():
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel not in RUPEE_FORMATTER_HOMES:
            found.extend(f"{rel}:{n}" for n in rupee_formatter_lines(read(p), p.suffix))
    return found


# P1's second shape (#1509): a Work Order's tax added onto its Amount Paid. Since ADR-0034 Amendment A the
# stored `amount_paid` already holds the TDS withheld from the vendor, so `amount_paid + total_tds` (or a
# deduction's `tds_amount`) counts it twice. Either order, one line, any language (TS, Python, SQL, Jinja).
_TAX = r"\b(?:total_tds|tds_amount)\b"
_TDS_ONTO_AMOUNT_PAID = (
    re.compile(r"\bamount_paid\b[^;\n]*?\+[^;\n]*?" + _TAX),
    re.compile(_TAX + r"[^;\n]*?\+[^;\n]*?\bamount_paid\b"),
)


def tds_added_to_amount_paid_lines(src: str) -> list[int]:
    """1-based lines of a source (TS, Python, SQL, Jinja) that add a Work Order's tax onto its Amount Paid.
    Comment lines (`//`, `*`, `#`) are prose, not code."""
    return [
        i + 1 for i, line in enumerate(src.splitlines())
        if not (_is_comment_line(line) or line.strip().startswith("#"))
        and any(p.search(line) for p in _TDS_ONTO_AMOUNT_PAID)
    ]


def tds_added_to_amount_paid() -> list[str]:
    """Every `path:line` outside PAYMENT_SUM_OWNERS that adds `total_tds` / `tds_amount` onto
    `amount_paid`. Test files and patches are not scanned."""
    found = []
    for p in iter_files("nirmaan_stack", (".py",)) + iter_files("frontend/src", (".ts", ".tsx", ".html")):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel in PAYMENT_SUM_OWNERS or p.name.startswith("test_") or ".test." in p.name or "/patches/" in rel:
            continue
        found.extend(f"{rel}:{n}" for n in tds_added_to_amount_paid_lines(read(p)))
    return sorted(found)


# --- Rule J1: the `.json()` ban of ADR-0049 ----------------------------------------
# `response.json()` returns `any`; parseJson(await response.text()) returns `unknown`. ESLint banned it with
# no-restricted-syntax, which oxlint does not have (#1699), so it lives here. Its old calls are frozen per file in
# JSON_CALL_SUPPRESSIONS, in oxlint's suppressions shape, so a new call fails even where another file loses one.

JSON_CALL_SUPPRESSIONS = "frontend/json-call-suppressions.json"
JSON_CALL_RULE = "no-json-call"
# The ban's own home, and the generated shadcn/ui primitives the lint does not read either.
JSON_CALL_EXEMPT = ("frontend/src/lib/parseJson.ts", "frontend/src/components/ui/")
# J1's parser: TypeScript's own (frontend/scripts/json_calls.mjs), run by node with frontend/node_modules.
JSON_CALL_PARSER = "frontend/scripts/json_calls.mjs"


def json_call_counts(sources: dict[str, str]) -> dict[str, int]:
    """The `.json()` calls in each TS/TSX source, keyed as given (a key ending in .tsx is parsed as TSX)."""
    return run_ts_parser(JSON_CALL_PARSER, sources)


def json_call_count(src: str) -> int:
    """The `.json()` calls in one TS source's code (not its comments or strings)."""
    return json_call_counts({"source.ts": src})["source.ts"]


def json_call_drift(found: dict[str, int], frozen: dict[str, dict]) -> list[str]:
    """Each file whose `.json()` calls differ from its frozen count, one line each; empty when all hold.

    ``found`` and ``frozen`` are keyed by paths relative to frontend/; ``frozen`` is in oxlint's suppressions shape
    ({path: {rule: {"count": n}}}), and only its JSON_CALL_RULE entries count. A lower count fails too
    (frozen_counts.frozen_drift)."""
    calls = {path: {JSON_CALL_RULE: {"count": n}} for path, n in found.items()}
    allowed = {path: {JSON_CALL_RULE: rules[JSON_CALL_RULE]}
               for path, rules in frozen.items() if JSON_CALL_RULE in rules}
    over, under = frozen_drift(calls, allowed,
                               lambda path, _, now, was: f"frontend/{path}: {now} .json() calls, {was} frozen")
    return sorted([f"{line} (a new call: use parseJson)" for line in over]
                  + [f"{line} (fewer: lower its count in {JSON_CALL_SUPPRESSIONS})" for line in under])


def reasoned_drift(found: dict[str, int], frozen: dict[str, dict], rule: str, *, what: str, new_hint: str,
                   frozen_file: str, prefix: str = "") -> list[str]:
    """Q1's and L2's drift: each file whose count of ``what`` differs from its frozen count (frozen_counts.frozen_drift,
    over and under), and each frozen entry with no one-line ``reason`` why it stays; empty when all hold.

    ``frozen`` is in oxlint's suppressions shape and only its ``rule`` entries count; ``prefix`` turns a key of
    ``found`` into a repo path."""
    counts = {path: {rule: {"count": n}} for path, n in found.items()}
    entries = {path: {rule: rules[rule]} for path, rules in frozen.items() if rule in rules}
    over, under = frozen_drift(counts, entries, lambda path, _, now, was: f"{prefix}{path}: {now} {what}, {was} frozen")
    no_reason = [f"{prefix}{path}: frozen with no reason (say in one line why it is not a background operation)"
                 for path, rules in entries.items()
                 if found.get(path, 0) == rules[rule].get("count", 0) and not str(rules[rule].get("reason", "")).strip()]
    return sorted([f"{line} ({new_hint})" for line in over]
                  + [f"{line} (fewer: lower its count in {frozen_file})" for line in under]
                  + no_reason)


def json_calls_unfrozen() -> list[str]:
    """J1 over the tree: the files whose `.json()` calls differ from JSON_CALL_SUPPRESSIONS.

    When the parser cannot run, that is J1's one finding (frozen_counts.node_cannot_run)."""
    sources = {}
    for p in iter_files("frontend/src", (".ts", ".tsx")):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if not rel.startswith(JSON_CALL_EXEMPT):
            sources[rel.removeprefix("frontend/")] = read(p)
    try:
        found = {path: n for path, n in json_call_counts(sources).items() if n}
    except TsParserError as e:
        return node_cannot_run("J1", ".json() calls", e)
    return json_call_drift(found, read_frozen(JSON_CALL_SUPPRESSIONS))


# --- Rule L1: the SDK's listener hooks (#1670) --------------------------------------
# frappe-react-sdk's useFrappeEventListener, useFrappeDocumentEventListener and useFrappeDocTypeEventListener remove
# every listener of their event, and leave their document or doctype room for the whole tab, when one component
# unmounts. src/lib/frappe.ts exports safe listeners in their place and does not re-export these, so oxlint's
# SDK-import ban covers new files. It does not cover a file oxlint-suppressions.json already freezes for an SDK import:
# a raw name added to that import keeps the file's count. Retire L1 once that file holds no no-restricted-imports entry.

RAW_LISTENER_HOME = "frontend/src/lib/frappe.ts"
_RAW_LISTENER = re.compile(r"\buseFrappe(?:Event|DocumentEvent|DocTypeEvent)Listener\b")


def raw_listener_lines(src: str) -> list[int]:
    """The 1-based lines of one TS source that name a raw SDK listener hook, comments included."""
    return [i + 1 for i, line in enumerate(src.splitlines()) if _RAW_LISTENER.search(line)]


def raw_listener_uses() -> list[str]:
    """Every `path:line` under frontend/src, outside RAW_LISTENER_HOME, that names a raw SDK listener hook."""
    found = []
    for p in iter_files("frontend/src", (".ts", ".tsx")):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel != RAW_LISTENER_HOME:
            found.extend(f"{rel}:{n}" for n in raw_listener_lines(read(p)))
    return sorted(found)


# --- Rule L2: a raw socket listener outside its homes (ADR-0047, #1671) ----------------------------------------------
# A screen follows a background operation with useBackgroundOperation (src/hooks/useBackgroundOperation.ts), which
# reads the operation's status record and takes the socket's message only as "read now". A raw `socket.on` of its own
# is where a screen took another operation's result. A live event that is not an operation (a doc change, a cheque)
# is listened to with useSocketEventListener (L1's safe hook, counted only when its event is an operation's) or
# registered globally in src/services/socketListeners.ts. The raw listeners that stay (locks) are frozen per file,
# each with its reason, in SOCKET_LISTENER_SUPPRESSIONS; scripts/frontend_ratchet_check.py refuses a count that rises
# in a pull request.

SOCKET_LISTENER_SUPPRESSIONS = "frontend/socket-listener-suppressions.json"
SOCKET_LISTENER_RULE = "no-socket-listener"
# The shared hook, the safe listeners' home (src/lib/frappe.ts: useSocketEventListener's own `socket.on`), and the
# tab's global notification listeners (frontend/CODING_STANDARDS.md § Realtime events).
SOCKET_LISTENER_HOMES = ("frontend/src/hooks/useBackgroundOperation.ts", "frontend/src/lib/frappe.ts",
                         "frontend/src/services/socketListeners.ts")
SOCKET_LISTENER_PARSER = "frontend/scripts/socket_listeners.mjs"


def socket_listener_counts(sources: dict[str, str]) -> dict[str, int]:
    """The raw socket listeners in each TS/TSX source, keyed as given."""
    return run_ts_parser(SOCKET_LISTENER_PARSER, sources)


def socket_listener_count(src: str, path: str = "source.ts") -> int:
    """The raw socket listeners in one TS source's code (not its comments or strings)."""
    return socket_listener_counts({path: src})[path]


def socket_listeners_found() -> dict[str, int]:
    """{path relative to frontend/: socket listeners} over frontend/src, outside SOCKET_LISTENER_HOMES and test files.

    Raises TsParserError when the parser cannot run."""
    sources = {}
    for p in iter_files("frontend/src", (".ts", ".tsx")):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel not in SOCKET_LISTENER_HOMES and ".test." not in p.name:
            sources[rel.removeprefix("frontend/")] = read(p)
    return {path: n for path, n in socket_listener_counts(sources).items() if n}


def socket_listener_drift(found: dict[str, int], frozen: dict[str, dict]) -> list[str]:
    """L2's drift, keyed by paths relative to frontend/."""
    return reasoned_drift(found, frozen, SOCKET_LISTENER_RULE, what="socket listeners",
                          new_hint="a new one: follow a background operation with useBackgroundOperation",
                          frozen_file=SOCKET_LISTENER_SUPPRESSIONS, prefix="frontend/")


def socket_listeners_unfrozen() -> list[str]:
    """L2 over the tree: the files whose socket listeners differ from SOCKET_LISTENER_SUPPRESSIONS. When the parser
    cannot run, that is L2's one finding."""
    try:
        found = socket_listeners_found()
    except TsParserError as e:
        return node_cannot_run("L2", "socket listeners", e)
    return socket_listener_drift(found, read_frozen(SOCKET_LISTENER_SUPPRESSIONS))


# --- Shared by N1 and Q1: what a name in Python source refers to ----------------------------------------------------
# Both rules ask "does this code reach a function of module M?", which a bare-name match misses as soon as the code
# imports it under another name or through a module alias. A reference is resolved to the dotted paths it can name,
# through the imports of its own scope and the scopes around it (`from m import f as g`, `import m.n as x`,
# `getattr(x, "f")`); the rules then name the paths that are safe and count every other reference into the guarded
# module. Strings are read too: a dotted path or a built-up string ("a" + "b", an f-string of constants).

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.Module)
_DYNAMIC_ACCESS = {"frappe.get_attr", "importlib.import_module", "__import__", "frappe.call",
                   "operator.methodcaller", "operator.attrgetter"}
_CODE_RUNNERS = {"exec", "eval", "compile", "frappe.utils.safe_exec.safe_exec"}
_BUILTINS = {"getattr", "vars", "setattr", "__import__", *_CODE_RUNNERS}


def _reaches(path: str, roots) -> bool:
    """Is `path` one of `roots`, inside one, or a module one of them sits in (`frappe` holds `frappe.enqueue`)?"""
    return any(path == r or path.startswith(r + ".") or r.startswith(path + ".") for r in roots)


def _folded_all(nodes) -> list[str] | None:
    parts = [_folded(n) for n in nodes]
    return parts if all(p is not None for p in parts) else None


def _folded(node: ast.AST) -> str | None:
    """The string a constant expression builds: a literal, `"a" + "b"`, `"a%s" % "b"`, `"{}".format("b")`,
    `"".join(["a", "b"])`, or an f-string of literals; else None."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        left = _folded(node.left)
        right = _folded_all(node.right.elts) if isinstance(node.right, ast.Tuple) else _folded_all([node.right])
        if left is None or right is None:
            return None
        try:
            return left + right[0] if isinstance(node.op, ast.Add) else left % (tuple(right) if isinstance(
                node.right, ast.Tuple) else right[0])
        except (TypeError, ValueError, IndexError):
            return None
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        text = _folded(node.value)
        def number(b):
            if isinstance(b, ast.UnaryOp) and isinstance(b.op, ast.USub) and isinstance(b.operand, ast.Constant):
                return -b.operand.value if isinstance(b.operand.value, int) else False
            return b.value if isinstance(b, ast.Constant) else (None if b is None else False)

        bounds = [number(b) for b in (node.slice.lower, node.slice.upper, node.slice.step)]
        if text is not None and all(b is None or isinstance(b, int) and not isinstance(b, bool) for b in bounds):
            return text[slice(*bounds)]
        return None
    if isinstance(node, ast.JoinedStr):
        parts = _folded_all(v.value if isinstance(v, ast.FormattedValue) else v for v in node.values)
        return "".join(parts) if parts is not None else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and not node.keywords:
        head = _folded(node.func.value)
        if head is not None and node.func.attr == "format":
            args = _folded_all(node.args)
            try:
                return head.format(*args) if args is not None else None
            except (IndexError, KeyError, ValueError):
                return None
        if head is not None and node.func.attr == "join" and len(node.args) == 1 and isinstance(
                node.args[0], (ast.List, ast.Tuple)):
            parts = _folded_all(node.args[0].elts)
            return head.join(parts) if parts is not None else None
    return None


class _Refs:
    """What each name in one Python source refers to: the dotted paths each imported name stands for in each scope,
    the parent of every node, and the source's outermost references (a Name, an Attribute chain, or a
    `getattr(x, "const")` chain that no larger chain contains), each resolvable to the dotted paths it can name."""

    def __init__(self, src: str):
        self.tree = ast.parse(src)
        self.parent: dict[ast.AST, ast.AST] = {}
        self.imports: dict[ast.AST, dict[str, set[str]]] = {}   # scope -> name -> the paths imports bind it to
        self.star_imports: list[tuple[int, str]] = []          # (line, module) of each `from module import *`
        self.class_imports: list[tuple[int, str]] = []         # (line, path) of each import in a class body
        for n in ast.walk(self.tree):
            for child in ast.iter_child_nodes(n):
                self.parent[child] = n
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Import):
                bound = [(a.asname or a.name.split(".")[0], a.name if a.asname else a.name.split(".")[0])
                         for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                self.star_imports.extend((n.lineno, n.module) for a in n.names if a.name == "*")
                bound = [(a.asname or a.name, f"{n.module}.{a.name}") for a in n.names if a.name != "*"]
            else:
                continue
            for name, path in bound:
                self.imports.setdefault(self.scope(n), {}).setdefault(name, set()).add(path)
                if isinstance(self.parent.get(n), ast.ClassDef):
                    self.class_imports.append((n.lineno, path))
        for _ in range(3):                               # `fr = frappe`, then `bj = fr.utils.background_jobs`
            for n in ast.walk(self.tree):
                if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                        and isinstance(n.value, (ast.Name, ast.Attribute))):
                    paths = self.dotted_all(n.value)
                    if paths:
                        self.imports.setdefault(self.scope(n), {}).setdefault(n.targets[0].id, set()).update(paths)
        self.docstrings = {id(n.value) for n in ast.walk(self.tree)
                           if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}

    @staticmethod
    def const_getattr(node: ast.AST) -> bool:
        return (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "getattr" and len(node.args) >= 2
                and _folded(node.args[1]) is not None)

    def is_chain_link(self, node: ast.AST) -> bool:
        """Is `node` the inner part of a larger chain (`node.x` or `getattr(node, "x")`)?"""
        up = self.parent.get(node)
        return (isinstance(up, ast.Attribute) and up.value is node) or (self.const_getattr(up) and up.args[0] is node)

    def outermost(self):
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                continue
            if isinstance(n, (ast.Name, ast.Attribute)) or self.const_getattr(n):
                if not self.is_chain_link(n):
                    yield n

    def chain(self, node: ast.AST) -> tuple[ast.AST, list[str]]:
        """(the chain's base, its attribute names in order)."""
        attrs = []
        while True:
            if isinstance(node, ast.Attribute):
                attrs.append(node.attr)
                node = node.value
            elif self.const_getattr(node):
                attrs.append(_folded(node.args[1]))
                node = node.args[0]
            else:
                return node, attrs[::-1]

    def last_name(self, node: ast.AST) -> str | None:
        """The name a reference ends in: `f` for `f`, `a.b.f` and `getattr(a, "f")`."""
        base, attrs = self.chain(node)
        return attrs[-1] if attrs else getattr(base, "id", None)

    def bound_paths(self, name: ast.Name) -> set[str]:
        """The paths the imports of the nearest scope that imports this name bind it to (a builtin's own name,
        `frappe` itself when nothing imports it)."""
        for scope in self.enclosing_scopes(name):
            if name.id in self.imports.get(scope, {}):
                return self.imports[scope][name.id]
        if name.id == "frappe" or name.id in _BUILTINS:
            return {name.id}
        return set()

    def dotted_all(self, node: ast.AST, anchor: str | None = None) -> list[str]:
        """Every dotted path a reference can name, through the imports; [] when its base is no imported name. With
        an `anchor` module, a chain through an unresolved base that passes the module's last segment
        (`x.background_jobs.f`) names that module."""
        base, attrs = self.chain(node)
        if isinstance(base, ast.Name):
            found = sorted(".".join([p, *attrs]) for p in self.bound_paths(base))
            if found:
                return found
        last = anchor.rsplit(".", 1)[-1] if anchor else None
        if last in attrs:
            return [".".join([anchor, *attrs[attrs.index(last) + 1:]])]
        return []

    def dotted(self, node: ast.AST, anchor: str | None = None) -> str | None:
        found = self.dotted_all(node, anchor)
        return found[0] if found else None

    def names(self, node: ast.AST, path: str | None) -> set[str]:
        """The name a reference ends in as written, and as imported."""
        return {self.last_name(node), *([path.rsplit(".", 1)[-1]] if path else [])}

    def calls(self, node: ast.AST) -> ast.Call | None:
        """The call `node` is the function of (`node(...)`), else None."""
        up = self.parent.get(node)
        return up if isinstance(up, ast.Call) and up.func is node else None

    def plain_binding(self, value: ast.AST) -> str | None:
        """The name `value` is assigned to when it is the whole right side of `name = value`, else None."""
        up = self.parent.get(value)
        if isinstance(up, ast.Assign) and up.value is value and len(up.targets) == 1:
            return getattr(up.targets[0], "id", None)
        return None

    def scope(self, node: ast.AST) -> ast.AST:
        while not isinstance(node, _SCOPES):
            node = self.parent[node]
        return node

    def enclosing_scopes(self, node: ast.AST):
        """The scope `node` is in, then each scope around it, out to the module."""
        scope = self.scope(node)
        while True:
            yield scope
            if isinstance(scope, ast.Module):
                return
            scope = self.scope(self.parent[scope])

    @staticmethod
    def declares_shared(scope: ast.AST, name: str) -> bool:
        """Does `scope` declare `name` global or nonlocal (so a binding there outlives the call)?"""
        return any(isinstance(n, (ast.Global, ast.Nonlocal)) and name in n.names for n in ast.walk(scope))

    def strings(self, nodes: bool = False):
        """(line, text) -- or (line, text, node) -- of every string the code builds from constants, docstrings
        aside."""
        for n in ast.walk(self.tree):
            up = self.parent.get(n)
            while isinstance(up, (ast.Tuple, ast.List, ast.FormattedValue, ast.Attribute)):
                up = self.parent.get(up)
            if id(n) in self.docstrings or (up is not None and up is not n and _folded(up) is not None
                                            and isinstance(up, (ast.BinOp, ast.JoinedStr, ast.Call))):
                continue                                # read as part of the larger string it builds
            text = _folded(n)
            if text is not None:
                yield (n.lineno, text, n) if nodes else (n.lineno, text)

    def builtin_calls(self, *names: str):
        """Each call of one of these builtins (or dynamic-access functions), by any alias."""
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Call) and set(self.dotted_all(n.func)) & set(names):
                yield n

    def dynamic_names(self) -> tuple[list[tuple[int, str]], list[int]]:
        """([(line, string)] of each constant string handed to frappe.get_attr / frappe.call / import_module /
        __import__ / operator.methodcaller / attrgetter, [lines] where one of them is handed a string no reading can
        follow) -- a path a static reading cannot follow otherwise."""
        named, opaque = [], []
        for n in self.builtin_calls(*_DYNAMIC_ACCESS):
            for a in n.args[:1]:
                text = _folded(a)
                if text is None:
                    opaque.append(n.lineno)
                else:
                    named.append((n.lineno, text))
        return named, opaque

    def opaque_access(self) -> list[tuple[int, ast.AST]]:
        """(line, object) of each reach into an object by a name no reading can follow: `getattr(x, <not a
        constant>)`, `vars(x)`, `x.__dict__`."""
        found = [(n.lineno, n.args[0]) for n in self.builtin_calls("getattr", "vars")
                 if n.args and ("vars" in self.dotted_all(n.func) or not self.const_getattr(n))]
        found.extend((n.lineno, n.value) for n in ast.walk(self.tree)
                     if isinstance(n, ast.Attribute) and n.attr == "__dict__")
        return found

    def code_run(self, check) -> list[int]:
        """Lines of exec / eval / compile: one of a constant string counts when `check` finds anything in that string
        read as code; one of any other string counts unless it is given its own globals namespace (it then sees
        only that namespace, which this reading does not check)."""
        lines = []
        for n in self.builtin_calls(*_CODE_RUNNERS):
            text = _folded(n.args[0]) if n.args else None
            if text is not None:
                try:
                    if check(text):
                        lines.append(n.lineno)
                except SyntaxError:
                    lines.append(n.lineno)
            elif len(n.args) < 2 and not any(k.arg == "globals" for k in n.keywords):
                lines.append(n.lineno)
        return lines


# --- Rule N1: no counted names on doctypes background operations write (ADR-0048, #1661) ------------------
# A counted name takes the next number from one `tabSeries` row under SELECT ... FOR UPDATE; two overlapping
# transactions that take one fail with SerializationFailure (REPEATABLE READ). These doctypes are written by
# background operations, so they are named `hash`.

DOCTYPE_DIR = REPO_ROOT / "nirmaan_stack/nirmaan_stack/doctype"
BACKGROUND_WRITTEN_DOCTYPES = [
    "BoQ Review Row", "BoQ Row Category",                  # #1656
    "BoQ Rate Suggestion Run", "BoQ Rate Match Run",       # #1657
    "BoQ Cell Pricing", "Project Action Item",             # #1658
    "Outflow Row Match", "Expense Bill", "Nirmaan Attachments",  # #1719
    "BoQ Cell Color", "BoQ Cell Remark", "BoQ Cell Dismissal",  # #1652
    "BoQ Cell Reconciliation Choice",                      # #1652
]
# The listed doctypes not switched yet, each with the ticket that switches it. It only shrinks: a doctype that
# switched fails until it leaves this list, and a new entry is a review question.
COUNTED_NAME_WAITING: dict[str, str] = {}


def autoname_counts(autoname: str) -> bool:
    """Does a doctype's `autoname` take a number from tabSeries? Frappe's `set_name_from_naming_options`:
    `naming_series:` always counts, and `format:` or a plain pattern counts when it holds `#`. Everything else
    takes no number: `hash`, empty (hash), `UUID`, `autoincrement` (a DB sequence, no row lock), `field:`, `Prompt`."""
    lowered = autoname.strip().lower()
    if lowered.startswith("naming_series:"):
        return True
    return "#" in lowered and not lowered.startswith(("field:", "prompt"))


NAMING_MODULE = "frappe.model.naming"
# frappe.model.naming's functions that take (or give back) a number from tabSeries. Their names count from any module
# (another frappe module re-exports them) and of unknown origin.
_COUNTING_CALLS = {"getseries", "make_autoname", "NamingSeries", "set_name_by_naming_series", "parse_naming_series",
                   "set_new_name", "set_name_from_naming_options", "revert_series_if_last"}
# Doctypes whose own methods write tabSeries.
_SERIES_DOCTYPES = {"Series", "Document Naming Settings"}


def _counting_text(text: str) -> bool:
    return ("tabseries" in text.lower() or text in _SERIES_DOCTYPES or _reaches(text, (NAMING_MODULE,)) and text != "frappe"
            or text in _COUNTING_CALLS or text == "autoname")


def counting_call_lines(src: str) -> list[int]:
    """1-based lines of Python code that reach a counting name: an allowed list of none. Every reference into
    frappe.model.naming under any alias, and every `_COUNTING_CALLS` name from any module or of unknown origin, counts;
    the one thing allowed is a call of `make_autoname("hash")`, which takes no number. So do: a star import from
    frappe (it brings those names in unseen); a string that names the tabSeries table, a doctype that writes it, the
    naming module, a counting name or `autoname` (a doctype's naming rule changed in code: `meta.set("autoname",
    ...)`); a doctype's `autoname` set as an attribute; a reach into the naming module by a name no
    reading can follow; a string no reading can follow handed to get_attr / import_module; and exec / eval of code
    that does any of this. Comments and docstrings are not code."""
    refs = _Refs(src)
    lines = {line for line, module in refs.star_imports if _reaches(module, ("frappe",))}
    for n in refs.outermost():
        paths = refs.dotted_all(n)
        names = set().union(*(refs.names(n, p) for p in paths)) if paths else refs.names(n, None)
        if not (any(_reaches(p, (NAMING_MODULE,)) and p != "frappe" for p in paths) or names & _COUNTING_CALLS):
            continue
        call = refs.calls(n)
        if ("make_autoname" in names and call is not None and call.args
                and isinstance(call.args[0], ast.Constant) and call.args[0].value == "hash"):
            continue
        lines.add(n.lineno)
    lines.update(line for line, text in refs.strings() if _counting_text(text))
    lines.update(n.lineno for n in ast.walk(refs.tree)
                 if isinstance(n, ast.Attribute) and n.attr == "autoname" and isinstance(n.ctx, ast.Store))
    lines.update(n.lineno for n in refs.builtin_calls("setattr") if len(n.args) > 1 and _folded(n.args[1]) == "autoname")
    lines.update(n.value.lineno for n in ast.walk(refs.tree) if isinstance(n, ast.keyword) and n.arg == "autoname")
    lines.update(refs.dynamic_names()[1])
    lines.update(line for line, obj in refs.opaque_access()
                 if any(_reaches(p, (NAMING_MODULE,)) for p in refs.dotted_all(obj)))
    lines.update(refs.code_run(lambda code: bool(counting_call_lines(code))))
    return sorted(lines)


def _module_name(f: Path, app_root: Path) -> str:
    rel = f.relative_to(app_root).with_suffix("")
    return ".".join(rel.parts[:-1] if rel.name == "__init__" else rel.parts)


def _resolved(name: str, package: str) -> set[str]:
    try:
        return {importlib.util.resolve_name(name, package)}
    except (ImportError, ValueError):
        return set()


def _app_modules_reached(src: str, app_root: Path, here: Path | None = None) -> set[Path]:
    """The files of the app modules (`nirmaan_stack.*`) a source imports (relative imports too, read from `here`)
    or names in a string."""
    names = set()
    package = _module_name(here, app_root).split(".") if here is not None and here.is_relative_to(app_root) else []
    if here is not None and here.name != "__init__.py":
        package = package[:-1]
    package_name = ".".join(package)
    for n in ast.walk(ast.parse(src)):
        text = _folded(n)
        if text is not None and text.startswith(".") and package_name:
            names.update(_resolved(text, package_name))  # import_module(".x", __package__)
        if isinstance(n, ast.Call) and len(n.args) >= 2:
            first, second = _folded(n.args[0]), _folded(n.args[1])
            if first is not None and first.startswith(".") and second:
                names.update(_resolved(first, second))  # import_module(".x", "pkg")
            level = n.args[4] if len(n.args) >= 5 else next((k.value for k in n.keywords if k.arg == "level"), None)
            if first is not None and isinstance(level, ast.Constant) and isinstance(level.value, int) and level.value > 0:
                fromlist = n.args[3] if len(n.args) >= 4 else None    # __import__("x", g, l, [...], 1)
                rel = "." * level.value + first
                names.update(_resolved(rel, package_name))
                for item in getattr(fromlist, "elts", []):
                    if _folded(item):
                        names.update(_resolved(f"{rel}.{_folded(item)}", package_name))
        if isinstance(n, ast.ImportFrom):
            base = n.module or ""
            if n.level:
                up = package[:len(package) - (n.level - 1)] if n.level - 1 <= len(package) else []
                base = ".".join([*up, *([n.module] if n.module else [])])
            names.add(base)
            names.update(f"{base}.{a.name}" for a in n.names)
        elif isinstance(n, ast.Import):
            names.update(a.name for a in n.names)
        else:
            text = _folded(n)
            if text is not None:
                names.add(text)
    files = set()
    for name in names:
        parts = name.split(".")
        if parts[0] != "nirmaan_stack" or not all(part.isidentifier() for part in parts):
            continue
        while parts:                                    # `pkg.module.func` -> pkg/module.py
            for f in (app_root.joinpath(*parts).with_suffix(".py"), app_root.joinpath(*parts, "__init__.py")):
                if f.is_file():
                    files.add(f)
            parts = parts[:-1]
    return files


def _hook_handlers(doctype: str, app_root: Path) -> str:
    """Every string hooks.py gives for `doctype` or every doctype ("*"), as source text whose app modules
    `_app_modules_reached` follows: under such a key in any dict (doc_events, override_doctype_class, a later
    `.update(...)`, a comprehension over a list holding it), assigned to a target that names it
    (`doc_events["X"]["y"] = ...`, `doc_events.setdefault("X", {})["y"] = ...`), or handed to a call beside it. A
    module-level name is read as what it is bound to, in keys and in values. The app modules hooks.py imports are
    read with it (an imported doc_events dict, a doctype name kept in a constants module)."""
    hooks = app_root / "nirmaan_stack" / "hooks.py"
    if not hooks.is_file():
        return ""
    files, todo = [], [hooks]                           # hooks.py, and the app modules it imports (Frappe reads
    while todo and len(files) < 50:                     # every name hooks.py holds, an imported dict too)
        f = todo.pop()
        if f in files:
            continue
        files.append(f)
        todo.extend(_app_modules_reached("\n".join(
            ast.unparse(n) for n in ast.walk(ast.parse(read(f))) if isinstance(n, (ast.Import, ast.ImportFrom))) or "pass",
            app_root, f))
    trees = [ast.parse(read(f)) for f in files]
    tree = ast.Module(body=[stmt for t in trees for stmt in t.body], type_ignores=[])
    bound = {n.targets[0].id: n.value for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
             and isinstance(n.targets[0], ast.Name)}

    def strings_in(node, depth=0) -> set[str]:
        """The strings a part of hooks.py holds, a module-level name read as what it is bound to."""
        found = set()
        for n in ast.walk(node):
            text = _folded(n)
            if text is not None:
                found.add(text)
            elif isinstance(n, ast.Name) and n.id in bound and depth < 3:
                found |= strings_in(bound[n.id], depth + 1)
        return found

    def names_it(node) -> bool:
        return node is not None and bool(strings_in(node) & {doctype, "*"})

    values = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            values.extend(v for k, v in zip(n.keys, n.values) if names_it(k))
        elif isinstance(n, ast.DictComp) and (names_it(n.key) or any(names_it(g.iter) for g in n.generators)):
            values.append(n.value)
        elif isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and n.value is not None and any(
                names_it(t) for t in (n.targets if isinstance(n, ast.Assign) else [n.target])):
            values.append(n.value)                      # doc_events["X"] = ..., doc_events["X"]["y"] = ...
        elif isinstance(n, ast.Call) and any(names_it(a) for a in n.args):
            values.extend(a for a in n.args if not names_it(a))
    for n in ast.walk(tree):                            # naming_series_variables serves a {PLACEHOLDER} in any
        if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Call)):   # doctype's format: autoname
            touched = n.targets if isinstance(n, ast.Assign) else [n.func if isinstance(n, ast.Call) else n.target]
            if any(isinstance(m, ast.Name) and m.id == "naming_series_variables" for t in touched for m in ast.walk(t)):
                values.extend([*n.args] if isinstance(n, ast.Call) else [n.value] if n.value is not None else [])
    return "\n".join(repr(t) for v in values for t in strings_in(v))


def counting_lines_reached(controller: Path, doctype: str, app_root: Path) -> list[tuple[Path, int]]:
    """(file, line) of every counting call in the controller and in every app module it reaches, transitively: its
    imports and dotted strings, and what hooks.py names for the doctype."""
    found, seen = [], set()
    todo = [controller] if controller.exists() else []
    todo.extend(_app_modules_reached(_hook_handlers(doctype, app_root) or "pass", app_root))
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        src = read(f)
        try:
            found.extend((f, n) for n in counting_call_lines(src))
            todo.extend(_app_modules_reached(src, app_root, f) - seen)
        except SyntaxError:
            found.append((f, 0))
    return sorted(found, key=lambda x: (x[0] != controller, str(x[0]), x[1]))


def counted_names_on_background_doctypes(doctype_dir: Path, doctypes: list[str],
                                         waiting: dict[str, str], app_root: Path = REPO_ROOT) -> list[str]:
    """Each listed doctype that takes a counted name (its JSON `autoname`, its controller `<scrub>.py`, or an app
    module either reaches), one line each, skipping the ones in ``waiting``; and each ``waiting`` doctype that no
    longer counts (it must leave the waiting list). A listed doctype with no folder is a finding too (renamed:
    update the list)."""
    found = []
    for doctype in doctypes:
        scrub = doctype.lower().replace(" ", "_")
        spec, controller = doctype_dir / scrub / f"{scrub}.json", doctype_dir / scrub / f"{scrub}.py"
        if not spec.exists():
            found.append(f"{doctype}: no {scrub}/{scrub}.json (renamed? update BACKGROUND_WRITTEN_DOCTYPES)")
            continue
        where = []
        autoname = json.loads(read(spec)).get("autoname") or ""
        if autoname_counts(autoname):
            where.append(f"{doctype}: autoname {autoname!r} in {scrub}/{scrub}.json")
        for f, n in counting_lines_reached(controller, doctype, app_root):
            if f == controller:
                where.append(f"{doctype}: counted name at {scrub}/{scrub}.py:{n}")
            else:
                where.append(f"{doctype}: counted name at {f.relative_to(app_root).as_posix()}:{n} "
                             f"(reached from {scrub}/{scrub}.py)")
        if doctype in waiting:
            if not where:
                found.append(f"{doctype}: no longer counted, remove it from COUNTED_NAME_WAITING ({waiting[doctype]})")
            continue
        found.extend(where)
    return found


def counted_names() -> list[str]:
    """N1's findings for this repo: BACKGROUND_WRITTEN_DOCTYPES read from the doctype folders, less
    COUNTED_NAME_WAITING. It reads the JSON, the controller, every app module the controller reaches, and what
    hooks.py names for the doctype; not the DB (a Property Setter on `autoname` is out of its reach)."""
    return counted_names_on_background_doctypes(DOCTYPE_DIR, BACKGROUND_WRITTEN_DOCTYPES, COUNTED_NAME_WAITING)


# --- Rule Q1: a raw RQ job enqueue outside the background-operation module (ADR-0047, #1671) -------------------------
# services/background_ops.start queues an RQ job only after writing the status record its owner's screen follows. A raw
# enqueue has no record, so its screen falls back to hand-written socket code. The old enqueues are frozen per file,
# each with its reason, in RAW_ENQUEUE_SUPPRESSIONS (oxlint's suppressions shape), so a new one fails even where
# another file loses one; scripts/frontend_ratchet_check.py refuses a count that rises in a pull request.
#
# What it guards: a job that runs a method THE CALLER NAMES (frappe.enqueue / enqueue_doc, safe_enqueue,
# queue_action, rq and its queues). Frappe operations that queue their own housekeeping jobs (delete_doc's link
# clean-up, sendmail, notifications, a Prepared Report, a Data Import, bulk workflow, and the form save /
# apply_workflow path that queues a submit when a doctype sets queue_in_background) are out of its reach.

RAW_ENQUEUE_HOME = "nirmaan_stack/services/background_ops.py"
RAW_ENQUEUE_SUPPRESSIONS = "scripts/raw-enqueue-suppressions.json"
RAW_ENQUEUE_RULE = "no-raw-enqueue"
BACKGROUND_JOBS = "frappe.utils.background_jobs"
# The allowed list. Every reference into rq or frappe.utils.background_jobs (under any alias, or re-exported by
# another frappe module), and every frappe.enqueue / enqueue_doc, is a raw enqueue unless it names one of these
# read-only paths (or a constant of one, `JobStatus.X`).
RQ_READS = {
    "rq.job.Job.fetch", "rq.job.Job.fetch_many", "rq.job.JobStatus", "rq.utils.utcnow",
    "rq.timeouts.JobTimeoutException", "rq.exceptions.NoSuchJobError", "rq.get_current_job",
    f"{BACKGROUND_JOBS}.get_job", f"{BACKGROUND_JOBS}.get_job_status", f"{BACKGROUND_JOBS}.create_job_id",
    f"{BACKGROUND_JOBS}.is_job_enqueued",
}
RQ_CONSTANTS = {"rq.job.JobStatus"}                         # a class whose attributes are constants to compare with
# A queue handle comes from one of these; a handle may only be read (QUEUE_READS, a registry's job ids, or its
# connection handed to Job.fetch / fetch_many or pinged). Any other use of it -- an enqueue, an attribute not listed,
# passing it on, keeping it anywhere but a name of the function that made it -- counts.
QUEUE_MAKERS = {f"{BACKGROUND_JOBS}.get_queue", "rq.Queue", "rq.queue.Queue"}
QUEUE_READS = {"job_ids", "count", "name", "is_empty", "get_job_ids"}
QUEUE_REGISTRIES = {"started_job_registry", "deferred_job_registry", "failed_job_registry",
                    "finished_job_registry", "scheduled_job_registry", "canceled_job_registry"}
REGISTRY_READS = {"get_job_ids", "count"}
# Names that queue a job whatever object they are reached on (a queue, a job, a Scheduled Job Type, a module got at
# run time), and the keyword that makes a job's cancel queue its dependents.
RQ_QUEUEING_METHODS = {"enqueue", "enqueue_doc", "enqueue_call", "enqueue_job", "_enqueue_job", "enqueue_at",
                       "enqueue_in", "enqueue_many", "enqueue_dependents", "schedule_job", "push_job_id", "requeue",
                       "queue_action", "safe_enqueue", "queue_submission"}
QUEUEING_KEYWORDS = {"enqueue_dependents"}
# Frappe's names for the guarded objects: another frappe module that imports one (frappe.twofactor's enqueue, the RQ
# Job doctype's Job and get_queues) hands out the same object, so its path is read as the guarded one.
_REEXPORTED = {"enqueue": "frappe.enqueue", "enqueue_doc": "frappe.enqueue_doc", "safe_enqueue": "frappe.enqueue",
               "queue_submission": "frappe.enqueue", "Job": "rq.job.Job", "Queue": "rq.Queue",
               "get_queue": f"{BACKGROUND_JOBS}.get_queue", "get_queues": f"{BACKGROUND_JOBS}.get_queues",
               "get_redis_conn": f"{BACKGROUND_JOBS}.get_redis_conn"}
_ENQUEUE_PATHS = ("frappe.enqueue", "frappe.enqueue_doc", "frappe.task")   # @frappe.task gives f.enqueue
# Doctypes whose records have the scheduler queue a method they name (matched in any string, so a table name too),
# and the attributes that re-point a job already queued.
_QUEUEING_DOCTYPES = {"scheduled job type", "server script", "submission queue"}
_JOB_FIELDS = {"func_name"}
# Frappe modules whose functions write the records the scheduler queues (a Scheduled Job Type, a Server Script's
# Scheduler Event).
_SCHEDULER_MODULES = ("frappe.core.doctype.scheduled_job_type", "frappe.core.doctype.server_script")
_GUARDED_ROOTS = ("rq", BACKGROUND_JOBS, *_ENQUEUE_PATHS, *_SCHEDULER_MODULES)


def _canonical(path: str) -> str:
    """A frappe path through one of frappe's names for a guarded object, read as that object's own path."""
    parts = path.split(".")
    if parts[0] != "frappe" or path == BACKGROUND_JOBS or path.startswith(BACKGROUND_JOBS + "."):
        return path
    for i, part in enumerate(parts[1:], start=1):
        if part in _REEXPORTED:
            return ".".join([_REEXPORTED[part], *parts[i + 1:]])
    return path


def _guarded(path: str) -> bool:
    """Does `path` reach rq, frappe.utils.background_jobs or frappe.enqueue / enqueue_doc (by any frappe name)?"""
    path = _canonical(path)
    return any(path == root or path.startswith(root + ".") for root in _GUARDED_ROOTS)


def _allowed_read(path: str) -> bool:
    path = _canonical(path)
    return path in RQ_READS or any(path.startswith(c + ".") for c in RQ_CONSTANTS)


def _queue_maker(refs: _Refs, node: ast.AST) -> bool:
    """`get_queue` / `rq.Queue` under any alias or frappe name, or a bare `get_queue`."""
    paths = refs.dotted_all(node, BACKGROUND_JOBS)
    if not paths:
        return refs.last_name(node) == "get_queue"
    return any(_canonical(p) in QUEUE_MAKERS for p in paths)


def _handle_read(refs: _Refs, handle: ast.AST) -> bool:
    """Is this use of a queue handle one of the allowed reads?"""
    up = refs.parent.get(handle)
    if not (isinstance(up, ast.Attribute) and up.value is handle):
        return False
    if up.attr in QUEUE_READS:
        return True
    if up.attr in QUEUE_REGISTRIES:
        registry_use = refs.parent.get(up)
        return isinstance(registry_use, ast.Attribute) and registry_use.attr in REGISTRY_READS
    if up.attr == "connection":
        return _connection_read(refs, up)
    return False


def _kept_in_a_local_name(refs: _Refs, call: ast.Call) -> tuple[ast.AST, str] | None:
    """(function, name) when a queue handle is kept in a name of the function that made it, the one place it may be
    kept: a name at module level, or one the function declares global / nonlocal, outlives the call."""
    name = refs.plain_binding(call)
    scope = refs.scope(call)
    if name is None or isinstance(scope, ast.Module) or refs.declares_shared(scope, name):
        return None
    return scope, name


def _queueing_text(text: str) -> bool:
    return _guarded(text) or text in RQ_QUEUEING_METHODS or text in ("get_queue", "Queue")


def _part_of_a_queueing_name(text: str | None) -> bool:
    """Is `text` (4 characters or more) the start or end of a queueing name, as a name built at run time uses it?"""
    return text is not None and len(text) >= 4 and any(m.startswith(text) or m.endswith(text) for m in RQ_QUEUEING_METHODS)


def _connection_read(refs: _Refs, connection: ast.Attribute) -> bool:
    """Is this `.connection` (of a queue or a job) pinged, or handed to Job.fetch / fetch_many?"""
    use = refs.parent.get(connection)
    if isinstance(use, ast.Attribute) and use.attr == "ping":
        return True
    call = refs.parent.get(use)
    return (isinstance(use, ast.keyword) and use.arg == "connection" and isinstance(call, ast.Call)
            and {_canonical(p) for p in refs.dotted_all(call.func)} & {"rq.job.Job.fetch", "rq.job.Job.fetch_many"} != set())


def raw_enqueue_lines(src: str) -> list[int]:
    """1-based lines of a Python source that may queue an RQ job. An allowed list, decided per outermost reference:

      a name holding a queue handle (made in this function or one around it)   counts unless an allowed read
      a queue maker (QUEUE_MAKERS, under any alias or frappe name) called      allowed only when read at once, or kept
                                                                               in a name of the function that made it
      a queue maker not called (handed on, an attribute of it)                 counts
      any other path into rq, frappe.utils.background_jobs, frappe.enqueue*   counts unless an RQ_READS path
      an RQ_QUEUEING_METHODS name, on any object; a QUEUEING_KEYWORDS keyword  counts

    plus: a star import from frappe or rq, or an import of a guarded name in a class body (it is then reached as an
    attribute); a string naming a guarded path, a queueing name, an rq Redis key (`rq:...`) or a doctype whose records
    queue a method (Scheduled Job Type, Server Script, or their tables), unless it is a mock.patch target; a queue's or job's `.connection` used for
    anything but a ping or Job.fetch; a job's `func_name` set; a string a dynamic-access function (get_attr, import_module,
    methodcaller, ...) is handed that names a guarded path, a module holding one, or a queueing name, or one no
    reading can follow; a reach into such a module (or a queue) by a name no reading can follow (`getattr(frappe,
    name)`, `vars(frappe)`, `frappe.__dict__`); and exec / eval of code that does any of this. An allowed read:
    QUEUE_READS, a registry's job ids, the connection pinged or handed to Job.fetch / fetch_many."""
    refs = _Refs(src)
    handles = set()
    for n in ast.walk(refs.tree):
        if isinstance(n, ast.Call) and _queue_maker(refs, n.func):
            kept = _kept_in_a_local_name(refs, n)
            if kept is not None:
                handles.add(kept)
    lines = set()
    for n in refs.outermost():
        base, attrs = refs.chain(n)
        if isinstance(base, ast.Name) and any((s, base.id) in handles for s in refs.enclosing_scopes(base)):
            if not _handle_read(refs, base):
                lines.add(n.lineno)
            continue
        if _queue_maker(refs, n):
            call = refs.calls(n)
            if call is None or not (_handle_read(refs, call) or _kept_in_a_local_name(refs, call)):
                lines.add(n.lineno)
            continue
        paths = refs.dotted_all(n, BACKGROUND_JOBS)
        if any(_guarded(p) and not _allowed_read(p) for p in paths) or refs.last_name(n) in RQ_QUEUEING_METHODS:
            lines.add(n.lineno)
    lines.update(n.value.lineno for n in ast.walk(refs.tree) if isinstance(n, ast.keyword) and n.arg in QUEUEING_KEYWORDS)
    lines.update(line for line, module in refs.star_imports if _reaches(module, ("frappe", "rq")))
    lines.update(line for line, path in refs.class_imports if _guarded(path) and not _allowed_read(path))
    mock_targets = {id(n.args[0]) for n in ast.walk(refs.tree) if isinstance(n, ast.Call) and n.args and (
        set(refs.dotted_all(n.func)) & {"unittest.mock.patch", "mock.patch"} or refs.dotted(n.func) is None
        and refs.last_name(n.func) == "patch")}              # the one allowed mention: a mock.patch target
    mock_targets |= {id(n.args[1]) for n in ast.walk(refs.tree) if isinstance(n, ast.Call) and len(n.args) > 1
                     and refs.last_name(n.func) == "object" and refs.last_name(n.func.value if isinstance(
                         n.func, ast.Attribute) else n.func) in ("patch", "object")}  # patch.object(x, "enqueue")
    lines.update(line for line, text, node in refs.strings(nodes=True) if id(node) not in mock_targets and (
        "." in text and _guarded(text) or text in RQ_QUEUEING_METHODS or text.startswith("rq:")
        or any(d in text.lower().replace("_", " ") for d in _QUEUEING_DOCTYPES)))
    lines.update(n.lineno for n in ast.walk(refs.tree) if isinstance(n, ast.Call) and len(n.args) >= 2
                 and refs.last_name(n.func) == "cancel")    # rq's Job.cancel(pipeline, enqueue_dependents)
    lines.update(n.lineno for n in ast.walk(refs.tree) if isinstance(n, ast.Subscript)
                 and "sys.modules" in refs.dotted_all(n.value) and _folded(n.slice) is not None
                 and _reaches(_folded(n.slice), _GUARDED_ROOTS))
    lines.update(n.lineno for n in ast.walk(refs.tree) if isinstance(n, ast.Attribute) and (
        n.attr == "connection" and isinstance(n.ctx, ast.Load) and not _connection_read(refs, n)
        or n.attr in _JOB_FIELDS and isinstance(n.ctx, ast.Store)))
    named, opaque = refs.dynamic_names()
    lines.update(opaque)
    lines.update(line for line, text in named if _queueing_text(text) or _reaches(text, _GUARDED_ROOTS))
    for line, obj in refs.opaque_access():
        if any(_reaches(p, _GUARDED_ROOTS) for p in refs.dotted_all(obj, BACKGROUND_JOBS)) or (
                isinstance(obj, ast.Name) and any((s, obj.id) in handles for s in refs.enclosing_scopes(obj))):
            lines.add(line)
    for n in refs.builtin_calls("getattr"):                 # getattr(doc, "_".join(("queue", kind)))
        if len(n.args) > 1 and not refs.const_getattr(n) and any(
                _part_of_a_queueing_name(_folded(c)) for c in ast.walk(n.args[1])):
            lines.add(n.lineno)
    lines.update(refs.code_run(lambda code: bool(raw_enqueue_lines(code))))
    return sorted(lines)


def raw_enqueues_found() -> dict[str, int]:
    """{repo path: raw enqueues} over nirmaan_stack/, outside RAW_ENQUEUE_HOME and test files (`test_*.py`)."""
    found = {}
    for p in iter_files("nirmaan_stack", (".py",)):
        rel = p.relative_to(REPO_ROOT).as_posix()
        if rel == RAW_ENQUEUE_HOME or p.name.startswith("test_"):
            continue
        try:
            n = len(raw_enqueue_lines(read(p)))
        except SyntaxError:
            n = 0
        if n:
            found[rel] = n
    return found


def raw_enqueue_drift(found: dict[str, int], frozen: dict[str, dict]) -> list[str]:
    """Q1's drift, keyed by repo paths."""
    return reasoned_drift(found, frozen, RAW_ENQUEUE_RULE, what="raw enqueues",
                          new_hint="a new one: start a background operation with services/background_ops.start",
                          frozen_file=RAW_ENQUEUE_SUPPRESSIONS)


def raw_enqueues_unfrozen() -> list[str]:
    """Q1 over the tree: the files whose raw enqueues differ from RAW_ENQUEUE_SUPPRESSIONS."""
    return raw_enqueue_drift(raw_enqueues_found(), read_frozen(RAW_ENQUEUE_SUPPRESSIONS))


# --- Rule C1: a typed catalogue word outside the declared places (CAT-1) --------------------------------------------
# Owner 2026-11-26 00:14, verbatim: "also we need to put guards that future builds cant bypass these again" / "and the build
# follows this principle everytime". A catalogue item or value is named by reference (item_uid, a gate-checked value), by a label,
# or by a placeholder in wording -- never TYPED into product code or a prompt. C1 counts, per file, the string literals (code) and
# whole-word mentions (prompts) EQUAL to a catalogue value of the newest asset files, and holds each file to its frozen count in
# CATALOGUE_ALLOWLIST ({file: {literal: {count, reason, ruling}}}), the J1 / Q1 shape: over fails (a new typed word), under fails
# (lower the count -- it only goes down). Scope (owner 2026-11-26 01:47, QR-TEAM (a)): the BoQ / rate-master folders and the
# rate-master prompt files only, so no other team's file is scanned. The same check runs in the Python suite
# (services/boq_rate_master/test_catalogue_guards.py).
CATALOGUE_ALLOWLIST = "scripts/catalogue_allowlist.json"
CATALOGUE_DATA = "nirmaan_stack/services/boq_rate_master/data"
CATALOGUE_CODE_DIRS = ("nirmaan_stack/api/boq", "nirmaan_stack/services/boq_rate_master", "nirmaan_stack/services/boq_rate_match",
                       "frontend/src/pages/boq-wizard", "frontend/src/pages/pricing")
CATALOGUE_PROMPTS = ("nirmaan_stack/services/boq_category/prompts/boq_rate_attr_extraction_prompt.md",
                     "nirmaan_stack/services/boq_category/prompts/boq_rate_item_identity_prompt.md",
                     "nirmaan_stack/services/boq_category/prompts/boq_rate_item_list_prompt.md",
                     "nirmaan_stack/services/boq_category/prompts/boq_rate_item_list_review_prompt.md",
                     "nirmaan_stack/services/boq_category/prompts/boq_composite_decomposition_prompt.md",
                     "nirmaan_stack/services/boq_rate_match/card_prompt.txt",
                     "nirmaan_stack/services/boq_rate_match/judge_prompt.txt")
# words too generic to be a catalogue reference (CAT-D1 E9's list): a code literal equal to one is not counted
CATALOGUE_GENERIC = frozenset({
    "yes", "no", "none", "na", "n/a", "with", "without", "nos", "no.", "set", "lot", "each", "supply", "install", "installation",
    "item", "other", "others", "standard", "type", "all", "any", "one", "two", "single", "double", "true", "false", "on", "off",
    "per", "rmt", "sqm", "mtr", "kg", "cum", "count", "length", "area", "size", "family", "brand", "unit", "rate", "rates", "name",
    "kind", "value", "values", "material", "colour", "color", "pole", "rating", "core", "runs", "item_name", "supply_rate",
    "install_rate", "default", "label", "auto", "manual", "left", "right", "top", "side", "front", "back", "white", "black",
    "grey", "red", "blue", "green"})
_CATALOGUE_PROSE_ATTRS = {"name", "remarks", "shared_by", "used_by", "note", "notes"}
_CATALOGUE_NUMERIC = re.compile(r"[\d\s.x×*/\-+()]+(mm|m|A|W|HP|TR|sqmm|kW)?")
_CATALOGUE_LIT = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`((?:[^`\\\n$]|\\.)*)`')
_CATALOGUE_COMMENT = re.compile(r"^\s*(#|//|\*|/\*)")
_CATALOGUE_SKIP = re.compile(r"(^|/)(test_[^/]*\.py|tests/|__tests__/|__fixtures__/|data/|__pycache__/)|\.test\.|\.harness\.|\.dom\.test")


def catalogue_vocabulary(data_dir: Path | None = None) -> set[str]:
    """Every catalogue value of the NEWEST asset file of each discipline (brands and string attribute values, Pricing Inputs and
    prose attributes left out), minus generic words, one-letter and numeric-only values."""
    d = data_dir or (REPO_ROOT / CATALOGUE_DATA)
    newest: dict[str, tuple[int, Path]] = {}
    for p in d.glob("rate_master_*_all_v*.json"):
        m = re.fullmatch(r"rate_master_(\w+?)_all_v(\d+)\.json", p.name)
        if m and int(m.group(2)) > newest.get(m.group(1), (-1, p))[0]:
            newest[m.group(1)] = (int(m.group(2)), p)
    vocab: set[str] = set()
    for _v, p in newest.values():
        for it in json.loads(read(p)).get("items", []):
            if str(it.get("kind", "")).endswith("pricing_input"):
                continue
            vals = [it.get("brand")] + [v for k, v in (it.get("attributes") or {}).items() if k not in _CATALOGUE_PROSE_ATTRS]
            vocab.update(v for v in vals if isinstance(v, str) and v.strip() and len(v) <= 80)
    return {v for v in vocab if v.strip().lower() not in CATALOGUE_GENERIC and re.search(r"[A-Za-z]", v)
            and len(v.strip()) >= 2 and not _CATALOGUE_NUMERIC.fullmatch(v.strip())}


def catalogue_code_literals(src: str, vocab: set[str]) -> dict[str, int]:
    """{literal: count} -- the string literals of a code file that EQUAL a catalogue value (comment lines skipped)."""
    out: dict[str, int] = {}
    for line in src.splitlines():
        if _CATALOGUE_COMMENT.match(line):
            continue
        for m in _CATALOGUE_LIT.finditer(line):
            s = next(g for g in m.groups() if g is not None)
            if s in vocab:
                out[s] = out.get(s, 0) + 1
    return out


def catalogue_prompt_words(src: str, vocab: set[str]) -> dict[str, int]:
    """{word as written: count} -- whole-word mentions of a catalogue value (4+ characters) in a prompt; a longer value wins."""
    out: dict[str, int] = {}
    low = src.lower()
    # longest first (a longer value wins its span); only the values the file contains at all are compiled
    pats = [re.compile(r"(?<![A-Za-z0-9_])" + re.escape(v.strip()) + r"(?![A-Za-z0-9_])", re.I if " " in v.strip() else 0)
            for v in sorted((x for x in vocab if len(x.strip()) >= 4), key=lambda x: (-len(x), x)) if v.strip().lower() in low]
    for line in src.splitlines():
        used: list[tuple[int, int]] = []
        for rx in pats:
            for m in rx.finditer(line):
                if any(m.start() >= a and m.end() <= b for a, b in used):
                    continue
                used.append((m.start(), m.end()))
                out[m.group(0)] = out.get(m.group(0), 0) + 1   # keyed as WRITTEN in the prompt (two spellings may match it)
    return out


def catalogue_words_found(extra: list[Path] | None = None, vocab: set[str] | None = None) -> dict[str, dict[str, int]]:
    """{repo path: {literal: count}} over CATALOGUE_CODE_DIRS (tests, fixtures, harnesses and data left out) and the prompts."""
    vocab = catalogue_vocabulary() if vocab is None else vocab
    found: dict[str, dict[str, int]] = {}
    files = [p for sub in CATALOGUE_CODE_DIRS for p in iter_files(sub, (".py", ".ts", ".tsx"))]
    for p in files + list(extra or []):
        rel = p.relative_to(REPO_ROOT).as_posix() if p.is_absolute() and REPO_ROOT in p.parents else p.as_posix()
        if _CATALOGUE_SKIP.search(rel):
            continue
        hits = catalogue_code_literals(read(p), vocab)
        if hits:
            found[rel] = hits
    for rel in CATALOGUE_PROMPTS:
        p = REPO_ROOT / rel
        if p.exists():
            hits = catalogue_prompt_words(read(p), vocab)
            if hits:
                found[rel] = hits
    return found


def catalogue_word_drift(found: dict[str, dict[str, int]], frozen: dict[str, dict]) -> list[str]:
    """C1's drift: each (file, literal) counted above / below its frozen count, and each frozen entry with no reason or ruling."""
    counts = {path: {lit: {"count": n} for lit, n in lits.items()} for path, lits in found.items()}
    over, under = frozen_drift(counts, frozen, lambda path, lit, now, was: f"{path}: '{lit}' typed {now} time(s), {was} frozen")
    no_reason = [f"{path}: '{lit}' frozen with no reason or ruling" for path, lits in frozen.items() for lit, e in lits.items()
                 if not str(e.get("reason", "")).strip() or not str(e.get("ruling", "")).strip()]
    return sorted([f"{x} (a new typed catalogue word: name it by reference, a label or a placeholder; or declare it in "
                   f"{CATALOGUE_ALLOWLIST} with its reason and ruling)" for x in over]
                  + [f"{x} (fewer: lower its count in {CATALOGUE_ALLOWLIST}; remove it at 0)" for x in under] + no_reason)


# IN `CHECKS` since CAT-1b (owner 2026-11-26 10:37, verbatim: "2 ok. allowed" -- the one baseline line c1_catalogue_words_unfrozen, count
# 0, rule C1): the commit hook runs it, pass mark 0, over the scope above only (QR-TEAM (a)). The Python suite guard
# (services/boq_rate_master/test_catalogue_guards.TestC1CommitGuard) runs the same functions.
def catalogue_words_unfrozen() -> list[str]:
    """C1 over its scope: the files whose typed catalogue words differ from CATALOGUE_ALLOWLIST."""
    return catalogue_word_drift(catalogue_words_found(), read_frozen(CATALOGUE_ALLOWLIST))


# --- check registry ----------------------------------------------------------

@dataclass
class Check:
    id: str
    rule: str            # ADR-0010 rule id (B1, B3, F2, ...)
    description: str
    route_hint: str      # printed on FAILURE — tells the violator where the concept lives
    measure: Callable[[], int]
    # Optional: each counted violation as `path:line`. Printed on failure, and for every check by --list.
    locate: Callable[[], list[str]] | None = None
    # Set: the count must be at most this, whatever the baseline file says (a PR edits that file too).
    pass_mark: int | None = None


_GET_VALUE_ANY_ROW = re.compile(r"""get_value\(\s*["'][^"']+["']\s*,\s*\{\s*\}""")


def tests_picking_any_row() -> list[str]:
    found = []
    for p in iter_files("nirmaan_stack", (".py",)):
        if p.name.startswith("test_"):
            rel = p.relative_to(REPO_ROOT).as_posix()
            found.extend(f"{rel}:{i + 1}" for i, line in enumerate(read(p).splitlines())
                         if _GET_VALUE_ANY_ROW.search(line))
    return sorted(found)



# freeze_time needs freezegun, which the dev bench does not install: a test using it errors at import (#1607).
_FREEZE_TIME = re.compile(r"\bfreeze_time\(")


def tests_freezing_time() -> list[str]:
    found = []
    for p in iter_files("nirmaan_stack", (".py",)):
        if p.name.startswith("test_"):
            rel = p.relative_to(REPO_ROOT).as_posix()
            found.extend(f"{rel}:{i + 1}" for i, line in enumerate(read(p).splitlines())
                         if _FREEZE_TIME.search(line) and not line.lstrip().startswith("#"))
    return sorted(found)

CHECKS: list[Check] = [
    Check(
        id="b3_workflow_state_writers",
        rule="B3",
        description="Lines that assign workflow_state in api/ + integrations/ (state should be derived, not written ad-hoc).",
        route_hint="workflow_state has no assigned deriver yet (ADR-0010 Candidate 6) — do NOT add a new writer; "
                   "see the Residence manifest in .claude/context/domain/procurement.md",
        measure=lambda: count_lines(
            iter_files("nirmaan_stack/api", (".py",)) + iter_files("nirmaan_stack/integrations", (".py",)),
            re.compile(r"workflow_state\s*=(?!=)"),
        ),
    ),
    Check(
        id="b1_pure_module_purity",
        rule="B1",
        description="Database reads through frappe (db, qb, get_all, get_doc, get_cached_value, ...) inside declared PURE_MODULES (a pure module must have none).",
        route_hint="a PURE_MODULES entry reached into frappe.db — move the data access to a thin orchestrator "
                   "and keep the module pure, or remove it from PURE_MODULES (see ADR-0010 rule B1).",
        measure=lambda: len(pure_module_impurities()),
        locate=pure_module_impurities,
    ),
    # Not an ADR-0010 residence rule: a test-data rule that rides this ratchet because it is the
    # repo's one counting check. `get_value(doctype, {})` returns the most recently MODIFIED row,
    # so any unrelated write (a recount touching every Vendor) changes which record a test gets.
    Check(
        id="t1_tests_pick_any_row",
        rule="T1",
        description="Lines in test_*.py fetching a row with empty filters (get_value(doctype, {}...)): "
                    "the record depends on whatever was modified last.",
        route_hint="put the property the test needs in the filters (e.g. {\"vendor_nickname\": [\"is\", \"set\"]}) "
                   "or create the record in the test's setUp.",
        measure=lambda: len(tests_picking_any_row()),
        locate=tests_picking_any_row,
    ),
    # Baseline 0 from the day it was added (#1607): the bench has no freezegun, so `freeze_time` never runs.
    Check(
        id="t2_tests_freeze_time",
        rule="T2",
        description="Lines in test_*.py calling freeze_time( (FrappeTestCase.freeze_time needs freezegun, "
                    "which the dev bench does not install).",
        route_hint="stop Frappe's clock by patching now_datetime, as api/payees/test_paid_to.py `_site_clock_at` "
                   "does (CODING_STANDARDS.md § Writing tests, Repeatable).",
        measure=lambda: len(tests_freezing_time()),
        locate=tests_freezing_time,
    ),
    # Not an ADR-0010 rule either: ADR-0034 (stored Amount Paid is the one paid figure). Each screen ticket
    # of spec #1451 lowers it; at zero, a new copy fails here. `--list` prints every copy.
    Check(
        id="p1_payment_sum_copies",
        rule="P1",
        description="Lines that add up Project Payments amounts (frontend, backend, print formats) outside the "
                    "allowed owners in PAYMENT_SUM_OWNERS: the Amount Paid rule, the payment caps, the bank "
                    "cash-out lists.",
        route_hint="read the order's stored amount_paid / amount_due (ADR-0034), or the server's project outflow "
                   "for a project total; never add up payments again. A payment cap in a screen file says "
                   f"'{CAP_MARKER}' on the line or the comment line above it.",
        measure=lambda: len(payment_sum_copies()),
        locate=payment_sum_copies,
    ),
    # The two below are not ADR-0010 rules: they are review findings a script can make, so a change
    # meets them at commit time instead of in review (.githooks/pre-commit runs this file).
    Check(
        id="s1_oversized_files",
        rule="S1",
        description=f"Hand-written source files (not tests, patches or components/ui) over {MAX_FILE_LINES} lines.",
        route_hint=f"split the file into focused submodules before it passes {MAX_FILE_LINES} lines "
                   "(CODING_STANDARDS.md § Where code goes, File size).",
        measure=lambda: len(oversized_files()),
        locate=oversized_files,
    ),
    Check(
        id="r1_rupee_formatters",
        rule="R1",
        description="Functions that format rupees outside RUPEE_FORMATTER_HOMES.",
        route_hint="format with services/outflow_import/amounts.rupees (backend) or utils/FormatPrice.ts "
                   "(frontend); never write another rupee formatter.",
        measure=lambda: len(rupee_formatters()),
        locate=rupee_formatters,
    ),
    # P1's second shape (#1509, ADR-0034 Amendment A): baseline 0 from the day it was added.
    Check(
        id="p1_tds_added_to_amount_paid",
        rule="P1",
        description="Lines adding a Work Order's total_tds (or a deduction's tds_amount) onto amount_paid outside "
                    "PAYMENT_SUM_OWNERS: amount_paid already holds the TDS withheld from the vendor, so the "
                    "sum counts it twice.",
        route_hint="read amount_paid as it is (it includes the vendor's TDS); for its parts ask the server "
                   "(api/payments/work_order_tds.get_work_order_tds: withheld, company).",
        measure=lambda: len(tds_added_to_amount_paid()),
        locate=tds_added_to_amount_paid,
    ),
    # ADR-0049's `.json()` ban (#1699), here because oxlint has no no-restricted-syntax. Baseline 0 for good: the
    # old calls are frozen per file in JSON_CALL_SUPPRESSIONS (the ratchet check guards it), and any file off its
    # frozen count fails. Its pass mark is 0, not the baseline file's entry, which a PR could raise.
    Check(
        id="j1_json_calls_unfrozen",
        rule="J1",
        description=f"Frontend files whose .json() calls differ from their frozen count in {JSON_CALL_SUPPRESSIONS}.",
        route_hint="a new call: use parseJson(await response.text()) from '@/lib/parseJson' (ADR-0049); "
                   f"fewer calls: lower that file's count in {JSON_CALL_SUPPRESSIONS} (remove it at 0).",
        measure=lambda: len(json_calls_unfrozen()),
        locate=json_calls_unfrozen,
        pass_mark=0,
    ),
    # #1670: baseline 0 from the day it was added, and its pass mark is 0 whatever the baseline file says.
    Check(
        id="l1_raw_listener_hooks",
        rule="L1",
        description="Frontend lines naming the SDK's useFrappeEventListener, useFrappeDocumentEventListener or "
                    "useFrappeDocTypeEventListener outside src/lib/frappe.ts.",
        route_hint="use useSocketEventListener, useDocumentEventListener or useDocTypeEventListener from "
                   "'@/lib/frappe': they take the same arguments and remove only their own listener and room.",
        measure=lambda: len(raw_listener_uses()),
        locate=raw_listener_uses,
        pass_mark=0,
    ),
    # ADR-0048 (#1661): the doctypes not yet switched wait in COUNTED_NAME_WAITING, by name, so the pass mark is 0
    # and a doctype switched back to a counted name fails even where another one switches.
    Check(
        id="n1_counted_names_on_background_doctypes",
        rule="N1",
        description="Doctypes in BACKGROUND_WRITTEN_DOCTYPES that take a counted name (a tabSeries number from the "
                    "doctype's autoname or its controller's getseries / make_autoname) and are not in "
                    "COUNTED_NAME_WAITING. It reads the doctype JSON and controller only, so it cannot see a "
                    "Document Naming Rule record in the DB, set_name_by_naming_series, or a name set from hooks.",
        route_hint="name it `hash` (Naming Rule Random) through the DocType form, never by hand (ADR-0048); a user-seen "
                   "number keeps its counter behind a session lock per series instead (BoQ numbers, #1659).",
        measure=lambda: len(counted_names()),
        locate=counted_names,
        pass_mark=0,
    ),
    # ADR-0047 (#1671): the listeners that stay are frozen per file, each with its reason, so the pass mark is 0.
    Check(
        id="l2_socket_listeners_unfrozen",
        rule="L2",
        description=f"Frontend files whose raw socket listeners (socket.on / socket.off for an event other than the "
                    f"connection's own) outside {', '.join(SOCKET_LISTENER_HOMES)} differ from their frozen count in "
                    f"{SOCKET_LISTENER_SUPPRESSIONS}.",
        route_hint="follow a background operation with useBackgroundOperation (src/hooks/useBackgroundOperation.ts), "
                   "which reads its status record; never listen for its result. Any other live event: "
                   "useSocketEventListener from '@/lib/frappe'. Fewer listeners: lower that file's count in "
                   f"{SOCKET_LISTENER_SUPPRESSIONS} (remove it at 0).",
        measure=lambda: len(socket_listeners_unfrozen()),
        locate=socket_listeners_unfrozen,
        pass_mark=0,
    ),
    # ADR-0047 (#1671): the old enqueues are frozen per file, each with its reason, in RAW_ENQUEUE_SUPPRESSIONS, so the
    # pass mark is 0 and a new enqueue fails even where another file loses one.
    Check(
        id="q1_raw_enqueues_unfrozen",
        rule="Q1",
        description=f"Backend files whose raw RQ job enqueues (frappe.enqueue / enqueue_doc, RQ's enqueue_call) "
                    f"outside {RAW_ENQUEUE_HOME} differ from their frozen count in {RAW_ENQUEUE_SUPPRESSIONS}.",
        route_hint="queue the work as a background operation: services/background_ops.start (its screen follows it "
                   "with useBackgroundOperation; CODING_STANDARDS.md § Queuing a background operation). Fewer "
                   f"enqueues: lower that file's count in {RAW_ENQUEUE_SUPPRESSIONS} (remove it at 0).",
        measure=lambda: len(raw_enqueues_unfrozen()),
        locate=raw_enqueues_unfrozen,
        pass_mark=0,
    ),
    # ADR-0049's ratchet through a disable comment (#1705): oxlint honours `eslint-disable` and `oxlint-disable`
    # comments, so one above a new `any` passed `yarn lint`. Frozen per file and rule in DISABLE_SUPPRESSIONS (the
    # ratchet check guards it); pass mark 0, as J1's.
    Check(
        id="d1_disable_comments_unfrozen",
        rule="D1",
        description=f"Frontend files and rules with more lint disable comments for an ADR-0049 rule (or naming no "
                    f"rule) than frozen in {DISABLE_SUPPRESSIONS}.",
        route_hint="a new comment: fix the violation instead of disabling the rule (ADR-0049); a comment removed: "
                   f"lower its count with python3 scripts/residence_check.py {PRUNE_FLAG}",
        measure=lambda: len(disable_comments_unfrozen()),
        locate=disable_comments_unfrozen,
        pass_mark=0,
    ),
    # CAT-1 / CAT-1b (owner 2026-11-26 00:14 "guards that future builds cant bypass these again"; 01:47 QR-TEAM (a) the BoQ /
    # rate-master folders and prompt files only; 10:37 "2 ok. allowed" the baseline line): a catalogue item or value is named by
    # reference, a label or a placeholder -- never typed. Frozen per file in CATALOGUE_ALLOWLIST with a reason and ruling each;
    # pass mark 0, as J1's.
    Check(
        id="c1_catalogue_words_unfrozen",
        rule="C1",
        description=f"BoQ / rate-master code files and rate-master prompts whose typed catalogue words (string literals or "
                    f"prompt words equal to a value of the newest rate files) differ from their frozen count in "
                    f"{CATALOGUE_ALLOWLIST}.",
        route_hint="name the item or value by reference (item_uid, a gate-checked config value), a label, or a "
                   "{{cat:<attr>=<value>}} / {{item:<item_uid>}} placeholder in config wording (boq-rate-master.md, the "
                   f"catalogue link); a deliberate exception goes in {CATALOGUE_ALLOWLIST} with its reason and ruling. "
                   "Fewer: lower that file's count (remove it at 0).",
        measure=lambda: len(catalogue_words_unfrozen()),
        locate=catalogue_words_unfrozen,
        pass_mark=0,
    ),
    # Not an ADR-0010 rule: a merged PR's walk must become rerunnable feature walks (pr-walk SKILL.md step 9). A
    # ratchet, not pass mark 0: PRs 1731 and 1732 merged before the rule, and their graduation lowers it.
    Check(
        id="w1_walks_not_graduated",
        rule="W1",
        description=f"Gaps in the graduation of merged PR walks (.claude/skills/pr-walk/bin/walk_pr_<n>.py): a "
                    f"claimed change with no walk or skip reason in {GRADUATION_LEDGER}, or a named walk that is "
                    "missing, unlisted in the features README, bound to a PR env, or without a passing "
                    "Last walked stamp in its feature file.",
        route_hint="graduate the PR's walk: pr-walk SKILL.md step 9",
        measure=lambda: len(graduation_gaps(REPO_ROOT)),
        locate=lambda: graduation_gaps(REPO_ROOT),
    ),
]


# --- the ratchet policy -------------------------------------------------------

class Verdict(NamedTuple):
    ok: bool
    message: str
    new_baseline: int | None  # non-None => rewrite this check's baseline to this value


def compare(check_id: str, current: int, baseline: int) -> Verdict:
    """The auto-tightening ratchet: counts may only move down.

    Above baseline fails the run; below baseline passes AND lowers the committed
    baseline, so retired debt can never silently creep back. Pure — no I/O; the
    main loop applies ``new_baseline`` and rewrites the JSON.
    """
    if current > baseline:
        delta = current - baseline
        return Verdict(
            ok=False,
            message=f"{delta} NEW violation(s) introduced ({baseline} -> {current}) — remove them or route through the owner",
            new_baseline=None,
        )
    if current < baseline:
        return Verdict(
            ok=True,
            message=f"debt retired ({baseline} -> {current}) — baseline tightened, nice",
            new_baseline=current,
        )
    return Verdict(ok=True, message=f"holding at {current}", new_baseline=None)


def changed_paths() -> set[str] | None:
    """Repo-relative paths changed since HEAD (staged, unstaged, untracked); None outside git."""
    paths: set[str] = set()
    for cmd in (["diff", "--name-only", "HEAD"], ["ls-files", "--others", "--exclude-standard"]):
        try:
            out = subprocess.run(["git", "-C", str(REPO_ROOT), *cmd], capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            return None
        paths.update(filter(None, out.stdout.splitlines()))
    return paths


LOCATIONS_SHOWN = 20


def locations_to_show(where: list[str], changed: set[str] | None = None) -> list[str]:
    """On a failure, the violations in files this change touches; with none of those, the first few."""
    changed = changed_paths() if changed is None else changed
    mine = [loc for loc in where if re.split(r"[: ]", loc, maxsplit=1)[0] in (changed or set())]
    if mine:
        return mine
    if len(where) <= LOCATIONS_SHOWN:
        return where
    return where[:LOCATIONS_SHOWN] + [f"... {len(where) - LOCATIONS_SHOWN} more (--list prints them all)"]


# --- baseline I/O + entry points ---------------------------------------------

def measure_all() -> dict[str, dict]:
    return {
        c.id: {"count": c.measure(), "rule": c.rule, "description": c.description}
        for c in CHECKS
    }


def write_baseline(data: dict[str, dict], path: Path = BASELINE_PATH) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def do_init() -> int:
    data = measure_all()
    write_baseline(data)
    print(f"Wrote baseline -> {BASELINE_PATH.relative_to(REPO_ROOT)}")
    for cid, entry in sorted(data.items()):
        print(f"  {cid}: {entry['count']}")
    return 0


# The checks CI runs on every pull request: the ones that are not ADR-0010 rules (ADR-0049). ADR-0010's two
# counters (B1, B3) run in the local hook only (ADR-0010 amendment, 2026-11-18).
CI_SUBSET = ["S1", "R1", "p1_payment_sum_copies", "p1_tds_added_to_amount_paid", "T1", "T2", "J1", "D1", "L1", "N1",
             "Q1", "L2", "W1"]


def select_checks(checks: list[Check], names: list[str]) -> list[Check]:
    """The checks a name list picks: each name is a check id or a rule id (a rule picks all its checks).
    Raises ValueError naming the names that match no check."""
    unknown = [n for n in names if not any(n in (c.id, c.rule) for c in checks)]
    if unknown:
        raise ValueError(", ".join(unknown))
    return [c for c in checks if c.id in names or c.rule in names]


def do_check(checks: list[Check], baseline_path: Path, list_all: bool = False, tighten: bool = True) -> int:
    if not baseline_path.exists():
        print(f"No baseline at {baseline_path} — run with --init first.", file=sys.stderr)
        return 2
    baseline = json.loads(read(baseline_path))

    failed = False
    rewrites: dict[str, int] = {}
    for c in checks:
        where = c.locate() if c.locate else None
        current = len(where) if where is not None else c.measure()
        base_count = c.pass_mark if c.pass_mark is not None else baseline.get(c.id, {}).get("count", 0)
        verdict = compare(c.id, current, base_count)
        mark = "✓" if verdict.ok else "✗"
        message = verdict.message
        if verdict.new_baseline is not None and not tighten:
            message = f"debt retired ({base_count} -> {current}) — check-only, the baseline file is left as it is"
        print(f"{mark} {c.id} (rule {c.rule}): current={current} baseline={base_count} — {message}")
        if not verdict.ok:
            failed = True
            print(f"    -> {c.route_hint}")
        if where and (list_all or not verdict.ok):
            for loc in where if list_all else locations_to_show(where):
                print(f"       {loc}")
        if verdict.new_baseline is not None:
            rewrites[c.id] = verdict.new_baseline

    if rewrites and tighten:
        for cid, new_count in rewrites.items():
            baseline[cid]["count"] = new_count
        write_baseline(baseline, baseline_path)
        print(f"Tightened baseline for: {', '.join(sorted(rewrites))}")

    return 1 if failed else 0


def main(argv: list[str] | None = None, checks: list[Check] | None = None,
         baseline_path: Path = BASELINE_PATH) -> int:
    parser = argparse.ArgumentParser(description="ADR-0010 module-residence ratchet.")
    parser.add_argument("--init", action="store_true",
                        help="Measure all checks and (over)write the baseline file, then exit.")
    parser.add_argument("--list", action="store_true",
                        help="Also print each counted violation (path:line) of the checks that can locate them.")
    parser.add_argument("--only", metavar="NAMES",
                        help="Comma-separated check ids or rule ids (S1, P1, ...) to run instead of all checks; "
                             f"'ci' names the checks CI runs ({','.join(CI_SUBSET)}).")
    parser.add_argument("--check", action="store_true",
                        help="Check only: a count that fell passes but the baseline file is not rewritten (CI).")
    parser.add_argument("--hook", action="store_true",
                        help="Run from a commit hook: J1, D1 and L2 warn and pass when node or TypeScript cannot run.")
    parser.add_argument(PRUNE_FLAG, action="store_true", dest="prune_disables",
                        help=f"Lower {DISABLE_SUPPRESSIONS} to today's counts after removing disable comments (D1).")
    args = parser.parse_args(argv)
    frozen_counts.NODE_MAY_SKIP = args.hook
    if args.init and args.only:
        print("--only cannot be combined with --init: --init measures every check and rewrites the whole baseline.",
              file=sys.stderr)
        return 2
    if args.init:
        return do_init()
    if args.prune_disables:
        if args.check or args.only or args.init:
            print(f"{PRUNE_FLAG} runs alone: it rewrites {DISABLE_SUPPRESSIONS}, which --check promises not to do.",
                  file=sys.stderr)
            return 2
        return prune_disable_comments()
    checks = CHECKS if checks is None else checks
    if args.only:
        try:
            names = [n.strip() for n in args.only.split(",") if n.strip()]
            names = [x for n in names for x in (CI_SUBSET if n == "ci" else [n])]
            checks = select_checks(checks, names)
        except ValueError as e:
            print(f"--only names no check: {e}", file=sys.stderr)
            return 2
    return do_check(checks, baseline_path, list_all=args.list, tighten=not args.check)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
