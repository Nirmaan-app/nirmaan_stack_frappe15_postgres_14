"""The Vendor counts the order vendor pickers should show (#1813), read from the env DB. Read-only.

    devenv.sh script <task> .claude/skills/verify/bin/order_vendor_pickers_db.py

Before #1813 the PO picker offered Material and Material & Service vendors and the Delivery Challan picker every
Vendor; compare these with the rows `walk_order_vendor_pickers.py` reports.
"""

import frappe

by_type = dict(frappe.db.sql('select coalesce(vendor_type, \'\'), count(*) from "tabVendors" group by vendor_type'))
print("vendors per type:", by_type)
print("PO picker, as before (Material + Material & Service):", by_type.get("Material", 0) + by_type.get("Material & Service", 0))
print("DC picker, as before (every Vendor):", sum(by_type.values()))
