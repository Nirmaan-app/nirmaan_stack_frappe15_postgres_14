"""PR #1803's AI Suggest store x spec #1773: the store's rates job never prices a merged row.

A Suggest run reads only rows that may take a rate, so it stores no merged row. But develop's merged-row marking runs in
the background after the upgrade, so a run on an older BoQ can store a row that is marked merged afterwards; the store's
rates job (and the Admin's reprice) then re-reads the sheet. Spec #1773 story 16: "merged rows left out of rate
suggestions and rate matching". So such a row reads "not priced: <it is a merged row, naming its top row>" with no
figure, and its neighbours price as before. "not priced", not "rates not computed": the step ran and priced nothing for
the row (the status contract in rates.py, owner QR-C3), so the Suggest Records chip shows no failure.

The sheet is develop's committed merged-items fixture (`_CommittedFixture`): merged rows 8 (top 7), 10 and 11 (top 9),
16 (top 15). The pricing step is a fake bundle that prices every row it is handed.
"""

import hashlib
import json
import os
import shutil
import tempfile
from unittest import mock

import frappe

from nirmaan_stack.api.boq.wizard.test_merged_rows import _CommittedFixture
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx
from nirmaan_stack.services.boq_rate_match import pricing_step
from nirmaan_stack.services.boq_suggest_store import rates, store
from nirmaan_stack.services.boq_suggest_store.store_test_support import raw_row, raw_run

ASSET = ({"configs": {}, "itemsByDiscipline": {}}, "BRMS-TEST:00000000000000bb")
FAKE = """
const c = []; process.stdin.on("data", (d) => c.push(d)); process.stdin.on("end", () => {
  const input = JSON.parse(Buffer.concat(c).toString("utf8"));
  const rows = input.rows.map((r) => ({ key: `${r.boq}|${r.sheet_name}|${r.excel_row}`, ac7: {},
    rec: { kind: "suggestion", mode: "attr", priced: true, scope: ["supply_rate", "install_rate", "combined_rate"],
           values: { supply_rate: 100, install_rate: 10, combined_rate: 110 }, lines: [], blanks: [] } }));
  process.stdout.write(JSON.stringify({ ok: true, rows }));
});
"""
CAT = "wiring_cabling"


class TestStoreRatesSkipMergedRows(_CommittedFixture):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="srs2_merged_rates_")
        path = os.path.join(self.dir, pricing_step.BUNDLE)
        with open(path, "w", encoding="utf-8") as f:
            f.write(FAKE)
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(self.dir, pricing_step.STAMP), "w", encoding="utf-8") as f:
            json.dump({"code_hash": "code-M", "bundle_sha256": digest}, f)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        # CODING_STANDARDS: roll back first, then each scope in its own try, committed on its own, failures reported
        frappe.db.rollback()
        problems = []
        for doctype in ("BoQ AI Suggest Row Record", "BoQ AI Suggest Run Record"):
            try:
                frappe.db.delete(doctype, {"boq": self.boq_name})
                frappe.db.commit()
            except Exception as e:  # noqa: BLE001
                frappe.db.rollback()
                problems.append(f"{doctype}: {e}")
        if problems:
            raise AssertionError("clean-up failed: " + "; ".join(problems))

    def _pass(self, excel_rows):
        rr = raw_run(self.boq_name, run_id="rid-m")
        for er in excel_rows:
            raw_row(self.boq_name, er, committed_version=self.cv, sheet_name=fx.SHEET_NAME, run_record=rr, run_id="rid-m",
                    boq_node=self.node_by_row[er], category_id=CAT, discipline="Electrical",
                    final_attributes=json.dumps({"excel_row": er, "description": f"row {er}", "category_id": CAT,
                                                 "attributes": {}}),
                    supply_rate=0, install_rate=0, combined_rate=0, bcs_supply_rate=0, rates_status=store.RATES_PENDING)
        frappe.db.commit()
        return rr

    def _rows(self):
        return {r.excel_row: r for r in frappe.db.sql(
            'select * from "tabBoQ AI Suggest Row Record" where boq = %s', (self.boq_name,), as_dict=True)}

    def test_a_row_marked_merged_after_its_run_reads_not_priced_and_names_its_top_row(self):
        rr = self._pass([7, 8, 9, 10])
        with mock.patch.object(pricing_step, "load_asset", return_value=ASSET):
            out = rates.price_run_record(rr, build_dir=self.dir)
        rows = self._rows()
        for er, top in ((8, 7), (10, 9)):
            with self.subTest(row=er):
                self.assertTrue(rows[er].rates_status.startswith(rates.NOT_PRICED), rows[er].rates_status)
                self.assertIn(f"row {top}", rows[er].rates_status)
                self.assertEqual((rows[er].supply_rate, rows[er].install_rate, rows[er].combined_rate,
                                  rows[er].bcs_supply_rate), (0, 0, 0, 0))
        for er in (7, 9):
            with self.subTest(row=er):
                self.assertEqual(rows[er].rates_status, rates.PRICED)
                self.assertEqual((rows[er].supply_rate, rows[er].install_rate, rows[er].combined_rate), (100, 10, 110))
        self.assertEqual(out["counts"], {rates.PRICED: 2, "not priced": 2})
