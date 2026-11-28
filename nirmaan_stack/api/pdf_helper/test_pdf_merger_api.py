# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt
"""pdf_merger_api.merge_pdfs_interleaved takes a callable (`on_progress`) and only server code calls it
(api/tds/tds_report), so it is no HTTP endpoint (#1795)."""

import frappe
from frappe.tests.utils import FrappeTestCase

from nirmaan_stack.api.pdf_helper import pdf_merger_api


class TestMergeIsNoEndpoint(FrappeTestCase):
    def test_merge_pdfs_interleaved_is_not_whitelisted(self):
        self.assertFalse(pdf_merger_api.merge_pdfs_interleaved in frappe.whitelisted, "still an HTTP endpoint")
