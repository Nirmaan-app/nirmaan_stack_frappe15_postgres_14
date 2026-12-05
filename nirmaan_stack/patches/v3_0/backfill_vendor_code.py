"""
Patch: backfill_vendor_code

Fills the new `Vendors.vendor_code` for the Vendors from before it, from each Vendor's GSTIN, by the one
rule every save uses (`services/vendor_code.vendor_code_from_gstin`): `29AARCA4819R2ZN` -> `C-29-4819-2`.
A Vendor with no GSTIN is left blank. Two Vendors may share a code (owner ruling, 2026-12-05).

Writes only a Vendor whose stored code differs from the one its GSTIN gives, so a re-run writes nothing.
`modified` is not moved.

Safe to re-run: Yes.

Usage:
    Dry run (writes nothing):
        bench --site localhost execute nirmaan_stack.patches.v3_0.backfill_vendor_code.execute --kwargs "{'dry_run': True}"
    Apply: runs on `bench migrate` (post_model_sync).
"""

from collections import Counter

import frappe

from nirmaan_stack.services.vendor_code import vendor_code_from_gstin


def execute(dry_run=False):
	vendors = frappe.get_all("Vendors", fields=["name", "vendor_gst", "vendor_code"], order_by="name asc")

	updates = {}
	for v in vendors:
		code = vendor_code_from_gstin(v.vendor_gst) or None
		if (v.vendor_code or None) != code:
			updates[v.name] = code

	with_code = sum(1 for v in vendors if vendor_code_from_gstin(v.vendor_gst))
	shared = {c: n for c, n in Counter(vendor_code_from_gstin(v.vendor_gst) for v in vendors).items() if c and n > 1}

	label = "[DRY RUN] " if dry_run else ""
	print(f"\n{label}Vendors checked: {len(vendors)}")
	print(f"  get a Vendor Code (have a GSTIN) : {with_code}")
	print(f"  stay blank (no GSTIN)            : {len(vendors) - with_code}")
	print(f"  codes held by 2+ Vendors         : {len(shared)} (allowed)")
	print(f"  rows to write                    : {len(updates)}")

	if dry_run:
		print("\n[DRY RUN] Nothing written.")
		return

	# `set_value` skips the Vendors doc_events (the Vendor Category row sync). Skipping is correct: they
	# read `vendor_category`, not the code, and nothing else stores a figure derived from the code.
	for name, code in updates.items():
		frappe.db.set_value("Vendors", name, "vendor_code", code, update_modified=False)
	frappe.db.commit()
	print(f"Wrote the Vendor Code on {len(updates)} vendor(s).")
