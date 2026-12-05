# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Zones of a handover document -- the one reader of the zone-wise `form_data` shape.

Six documents can be filled once per ZONE of the site (Ground Floor, First Floor, ...), the way a
Commission Report can: the Inventory List, the Attic Stock List, the Key List, the Maintenance
Checklist, the Equipment Warranty and the Completion Certificate. The zones live INSIDE the row's
existing `form_data`; there is
no field or doctype for them:

    one zone (today's shape, and every document saved before zones existed)
        {"date": ..., "materials": [...], "locations": [...]}
    two or more zones
        {"zoneWise": true, "included": [...],
         "zones": [{"id": "z1", "label": "Ground Floor", "date": ..., "materials": [...], ...}, ...]}

A document with ONE zone is always stored in today's shape, so an old document is never rewritten and
reads exactly as before. `SHARED_KEYS` stay at the top level for every zone: the Maintenance Checklist's
`included` (the library parts it prints) is read there by the binder and the library screen.

Pure: no frappe, no database. Mirrored on the screen by `frontend/.../HandoverDocuments/hodZones.ts`.
"""

import json

# The documents that take zones (`services/hod/index.DOCUMENTS` keys).
ZONE_DOCUMENTS = frozenset(
	{
		"inventory_list",
		"attic_stock_list",
		"key_list",
		"maintenance_checklist",
		"equipment_warranty",
		"completion_certificate",
	}
)

# Keys that describe the whole document, not one zone: kept at the top level, handed to every zone.
SHARED_KEYS = ("included",)

# The zone's own LOCATION (owner 2026-12-05): a zone can sit at another address than the project's, so
# each zone may hold its own `location` text, typed on the screen. It is a zone key like `date` -- at the
# top level of a document without zones. Empty or missing means the project's address, so every document
# saved before this prints exactly as it did.
LOCATION_KEY = "location"


def zone_location(form: dict, project_location: str | None) -> str:
	"""The address a zone prints: its own typed `location`, else the project's address."""
	typed = form.get(LOCATION_KEY) if isinstance(form, dict) else None
	typed = typed.strip() if isinstance(typed, str) else ""
	return typed or project_location or ""

ZONE_WISE_KEY = "zoneWise"
ZONES_KEY = "zones"
_ZONE_OWN_KEYS = ("id", "label")


def _as_dict(value) -> dict:
	if isinstance(value, str):
		try:
			value = json.loads(value) if value.strip() else {}
		except ValueError:
			return {}
	return value if isinstance(value, dict) else {}


def _stored_zones(data: dict) -> list:
	if not data.get(ZONE_WISE_KEY):
		return []
	return [z for z in (data.get(ZONES_KEY) or []) if isinstance(z, dict)]


def is_zone_wise(form_data) -> bool:
	"""True when the stored form is in the zone-wise shape (`zoneWise` set and at least one zone)."""
	return bool(_stored_zones(_as_dict(form_data)))


def zone_forms(form_data) -> list:
	"""The document's zones, in order, as `[{"id", "label", "form"}]`.

	`form` is exactly what the document's form holds for that zone -- the same keys a document without
	zones keeps at its top level -- plus the shared keys. A document in today's shape is ONE zone with an
	empty id and label, its form being the stored data itself, so every reader treats old and new alike.
	"""
	data = _as_dict(form_data)
	stored = _stored_zones(data)
	if not stored:
		form = {k: v for k, v in data.items() if k not in (ZONE_WISE_KEY, ZONES_KEY)}
		return [{"id": "", "label": "", "form": form}]
	shared = {k: data[k] for k in SHARED_KEYS if k in data}
	out = []
	for zone in stored:
		own = {k: v for k, v in zone.items() if k not in _ZONE_OWN_KEYS}
		out.append(
			{
				"id": str(zone.get("id") or ""),
				"label": str(zone.get("label") or "").strip(),
				"form": {**own, **shared},
			}
		)
	return out
