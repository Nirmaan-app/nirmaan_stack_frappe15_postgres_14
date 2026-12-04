from . import __version__ as app_version

app_name = "nirmaan_stack"
app_title = "Nirmaan Stack"
app_publisher = "Nirmaan (Stratos Infra Technologies Pvt. Ltd.)"
app_description = "A fully fledged commercial construction project management stack."
app_email = "techadmin@nirmaan.app"
app_license = "mit"
# required_apps = []

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/nirmaan_stack/css/nirmaan_stack.css"
# app_include_js = "/assets/nirmaan_stack/js/nirmaan_stack.js"

# include js, css files in header of web template
# web_include_css = "/assets/nirmaan_stack/css/nirmaan_stack.css"
# web_include_js = "/assets/nirmaan_stack/js/nirmaan_stack.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "nirmaan_stack/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "nirmaan_stack/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# Handover Documents print formats ("HOD Document", "HOD Checklist") call these to get their data,
# so the Jinja stays layout-only.
jinja = {
	"methods": [
		"nirmaan_stack.api.hod.print_context.hod_print_context",
		"nirmaan_stack.api.hod.print_context.hod_checklist_context",
		# "Project Snag" embeds each snag's private photo (wkhtmltopdf has no session).
		"nirmaan_stack.api.snags.print_photos.snag_print_photos",
	],
}

# PDF generators: `get_print` tries these when a request carries `pdf_generator` other than
# "wkhtmltopdf". `keep_links_pdf` (shared) keeps a PDF's in-document jump links, which Frappe's own
# `get_pdf` drops; it answers only to `nirmaan_keep_links` (first user: the Snag List), so every
# other print gets None back and is unchanged. How to use it: `api/pdf_helper/keep_links.py`.
pdf_generator = ["nirmaan_stack.api.pdf_helper.keep_links.keep_links_pdf"]

# Installation
# ------------

#before_install = "nirmaan_stack.install.before_install"
#after_install = "nirmaan_stack.install.after_install"
# A new site starts with the seed Expense Types; runs once, after install's fixture sync (Role Profiles).
after_sync = ["nirmaan_stack.services.expense_type_seed.seed_expense_types"]

# Migration
# ------------
# The match pool build gate is closed while a migrate runs; after_migrate's last entry opens it again (#1741).
before_migrate = ["nirmaan_stack.services.boq_rate_match.pool_autobuild.before_migrate"]

# CU-A: after every migrate, create any missing index of the index manifest under its own
# table-unique name. Frappe's model sync can drop a bare-name index of ANOTHER table; this puts the
# named one back in the same migrate. It never drops anything.
after_migrate = [
    "nirmaan_stack.services.index_manifest.ensure_indexes",
    # Records without review drops a profile that raises no type, judged on the types the migrate
    # ends with (a patch may merge or remove types).
    "nirmaan_stack.integrations.controllers.expense_type.after_migrate",
    # Last: once the migrate commits, mark this database as migrated (the pool build gate) and queue the first match
    # pool build after a deploy (#1741).
    "nirmaan_stack.services.boq_rate_match.pool_autobuild.after_migrate",
]

# Uninstallation
# ------------

# before_uninstall = "nirmaan_stack.uninstall.before_uninstall"
# after_uninstall = "nirmaan_stack.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "nirmaan_stack.utils.before_app_install"
# after_app_install = "nirmaan_stack.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "nirmaan_stack.utils.before_app_uninstall"
# after_app_uninstall = "nirmaan_stack.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "nirmaan_stack.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Non Project Inflows (#1265): the access table is per PROFILE and role rows cannot express it --
# System Manager, the only deleting role, also rides on PMO / Project Lead / Estimates / HR / Design
# Lead. These two narrow it (a has_permission hook can only deny, never grant).
has_permission = {
    "Non Project Inflows": "nirmaan_stack.integrations.controllers.non_project_inflows.has_permission",
    # Billing (2026-10-03): Admin, PMO and billing profiles only, read included.
    "Project Billing Tracker": "nirmaan_stack.integrations.controllers.project_billing.has_permission",
    "Project Billing": "nirmaan_stack.integrations.controllers.project_billing.has_permission",
    # A Work Order's remarks need read on that Work Order (spec #1528 story 4); other remarks as before.
    "Nirmaan Comments": "nirmaan_stack.integrations.controllers.nirmaan_comments.has_permission",
    # A Work Order's amendment snapshots need read on that Work Order (review round 4, X4).
    "Nirmaan Versions": "nirmaan_stack.integrations.controllers.nirmaan_versions.has_permission",
    # Reimbursements (2026-10-22): your own claims, or every claim for Admin / HR / Accounts; writes only
    # through api/reimbursements.
    "Reimbursement": "nirmaan_stack.integrations.controllers.reimbursement.has_permission",
    # BCS-3 (owner 2026-11-24 "2a"): BCS cost records -- Administrator + the pricing-access set (Admin, Estimates) only.
    "BoQ Row BCS Rate": "nirmaan_stack.api.boq.wizard.bcs.has_bcs_rate_permission",
    # SRS-1 (2026-11-27): the AI Suggest run store -- Administrator, the Admin profile or the Software Developer profile
    # (ADR-0055) only (System Manager rides on Estimates / PMO / HR too); the Suggest worker writes it by raw SQL.
    "BoQ AI Suggest Question": "nirmaan_stack.services.boq_suggest_store.permissions.has_permission",
    "BoQ AI Suggest Run Record": "nirmaan_stack.services.boq_suggest_store.permissions.has_permission",
    "BoQ AI Suggest Row Record": "nirmaan_stack.services.boq_suggest_store.permissions.has_permission",
    # TDS Stakeholders (owner 2026-12-03): every TDS setup role reads and adds; edit and delete are the Admin
    # profile's only (System Manager rides on PMO / Project Lead / Developer too).
    "TDS Stakeholders": "nirmaan_stack.integrations.controllers.tds_stakeholders.has_permission",
}

permission_query_conditions = {
    "Non Project Inflows": "nirmaan_stack.integrations.controllers.non_project_inflows.get_permission_query_conditions",
    "Project Billing Tracker": "nirmaan_stack.integrations.controllers.project_billing.get_permission_query_conditions",
    "Project Billing": "nirmaan_stack.integrations.controllers.project_billing.get_permission_query_conditions",
    "Nirmaan Comments": "nirmaan_stack.integrations.controllers.nirmaan_comments.get_permission_query_conditions",
    # A Work Order's item rows need read on that Work Order (story 4, walk W1).
    "Work Order Items": "nirmaan_stack.integrations.controllers.work_order_items.get_permission_query_conditions",
    "Nirmaan Versions": "nirmaan_stack.integrations.controllers.nirmaan_versions.get_permission_query_conditions",
    "Reimbursement": "nirmaan_stack.integrations.controllers.reimbursement.get_permission_query_conditions",
    "BoQ Row BCS Rate": "nirmaan_stack.api.boq.wizard.bcs.bcs_rate_query_conditions",
    # SRS-1 (2026-11-27): the AI Suggest run store -- Admin only (see has_permission above).
    "BoQ AI Suggest Question": "nirmaan_stack.services.boq_suggest_store.permissions.get_permission_query_conditions",
    "BoQ AI Suggest Run Record": "nirmaan_stack.services.boq_suggest_store.permissions.get_permission_query_conditions",
    "BoQ AI Suggest Row Record": "nirmaan_stack.services.boq_suggest_store.permissions.get_permission_query_conditions",
}

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
    # A PDF that can't be read is refused with a readable message, not a raw 500 (spec #1528 walk 3).
    "File": "nirmaan_stack.integrations.controllers.file.NirmaanFile",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"User": {
        # Only User admins create users or give role profiles (services/role_profiles.USER_ADMIN_PROFILES).
        "validate": "nirmaan_stack.integrations.controllers.user.validate",
        "after_insert": "nirmaan_stack.nirmaan_stack.doctype.nirmaan_users.nirmaan_users.create_user_profile",
		"on_update": "nirmaan_stack.nirmaan_stack.doctype.nirmaan_users.nirmaan_users.on_user_update",
		# "on_trash": "nirmaan_stack.nirmaan_stack.doctype.nirmaan_users.nirmaan_users.delete_user_profile"
	},
    "Nirmaan Users": {
        # The person's own bank account (Nirmaan Users.payee, Reimbursements) changes only through
        # services/payees/own_accounts.add_own_account.
        "validate": "nirmaan_stack.integrations.controllers.nirmaan_users.validate",
        # A department set for the first time fills the department of the assets the person holds.
        "on_update": "nirmaan_stack.integrations.controllers.nirmaan_users.on_update",
        "on_trash": [
            "nirmaan_stack.integrations.controllers.nirmaan_users.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        ],
        # The person's own bank account (Payee) goes with them, unless a Vendor is also paid into it.
        "after_delete": "nirmaan_stack.integrations.controllers.nirmaan_users.after_delete",
        # Drops the cached set of Nirmaan users the login gate reads (services/nirmaan_users.py).
        "after_insert": "nirmaan_stack.integrations.controllers.nirmaan_users.after_insert",
        "after_rename": "nirmaan_stack.integrations.controllers.nirmaan_users.after_rename",
    },
    "User Permission": {
        "after_insert": [
            "nirmaan_stack.integrations.controllers.user_permission.after_insert",
            "nirmaan_stack.integrations.controllers.user_permission.add_nirmaan_user_permissions"
        ],
        "on_trash": "nirmaan_stack.integrations.controllers.user_permission.on_trash"
    },
    "Project HOD Document": {
        # One row per project x system x document; a switched-off row can't be changed until it is
        # switched back on. In a hook so Desk / bulk edit / Data Import follow the same rules.
        "validate": "nirmaan_stack.integrations.controllers.project_hod_document.validate",
    },
    "Project Snag": {
        # Attribution for a status move, and "Completed needs a photo". In a hook, NOT in the
        # API, so a Desk / bulk-edit / Data Import write is covered too -- see the controller's
        # module docstring.
        "before_save": "nirmaan_stack.integrations.controllers.project_snag.before_save",
    },
    "Reminder Schedule": {
        # Re-date the current future Pending log when a schedule's due date changes, so an
        # edit doesn't leave a stale occurrence + a duplicate new one. UPDATE only, never deletes.
        "on_update": "nirmaan_stack.integrations.controllers.reminder_schedule.on_update",
    },
    "Reminder Schedule Log": {
        # Done / reopen moves the schedule's stored Next Due Date to the next open cycle.
        "on_update": "nirmaan_stack.integrations.controllers.reminder_schedule_log.on_update",
    },
    "Asset Management": {
        "after_insert": "nirmaan_stack.integrations.controllers.asset_management.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.asset_management.on_update",
        "on_trash": "nirmaan_stack.integrations.controllers.asset_management.on_trash"
    },
    "Nirmaan Department": {
        # Only Admin and HR rename or delete a department (validate covers add/edit).
        "before_rename": "nirmaan_stack.integrations.controllers.nirmaan_department.before_rename",
        "on_trash": "nirmaan_stack.integrations.controllers.nirmaan_department.on_trash",
    },
    "Asset Master": {
        # Asset History rows: the asset added, and its department set/fixed in Edit.
        "after_insert": "nirmaan_stack.integrations.controllers.asset_master.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.asset_master.on_update",
    },
    "Expense Type": {
        # A profile a change takes off its last type leaves Records without review (story 28).
        "on_update": "nirmaan_stack.integrations.controllers.expense_type.on_update",
        "after_delete": "nirmaan_stack.integrations.controllers.expense_type.after_delete",
    },
    "Asset Category": {
        # Monthly asset audit: ticking "Monthly audit required" opens the cycle month's audits of its assets.
        "on_update": "nirmaan_stack.integrations.controllers.asset_category.on_update",
    },
    "Projects": {
        "after_insert": [
            "nirmaan_stack.nirmaan_stack.doctype.project_work_milestones.project_work_milestones.generate_pwm",
            "nirmaan_stack.api.milestone.project_schedule.sync_project_schedule",
        ],
        # "on_update": "nirmaan_stack.nirmaan_stack.doctype.project_work_milestones.project_work_milestones.edit_pwm",  # Commented out - PWM doctype no longer in use
        # `sync_project_schedule` is invoked conditionally from inside
        # `projects.on_update` (only when the project window changes), so we
        # don't list it as a separate doc_event here.
        "on_update": "nirmaan_stack.nirmaan_stack.doctype.projects.projects.on_update"
    },
    "Non Project Inflows": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        # Claim the loose receipt File the add dialog uploaded before the record existed. Frappe's
        # own `attach_files_to_document` skips the GCP attachment app's `/api/method/...` URLs.
        "on_update": "nirmaan_stack.integrations.controllers.non_project_inflows.adopt_receipt_file",
        # Refuse the delete while a bank line still settles it (ADR-0022 Amendment G).
        "on_trash": "nirmaan_stack.integrations.controllers.settled_targets.on_trash",
    },
    "Project Progress Reports": {
        # Adopt capture-time DPR photo Files (uploaded before the report existed,
        # so orphaned) into this report — sets File.attached_to_doctype/name.
        # on_update fires on both create and edit; the handler is idempotent.
        "on_update": "nirmaan_stack.integrations.controllers.project_progress_reports.relink_attachment_files"
    },
    "Vendors": {
        # Only the vendor screens' roles set a vendor's Payee (#1423, spec #1420); the same
        # controller fills a request's / Project Expense's pay-to account from its vendor (#1436).
        "validate": "nirmaan_stack.integrations.controllers.payee_links.validate",
        "after_insert": "nirmaan_stack.nirmaan_stack.doctype.vendor_category.vendor_category.generate_vendor_category",
        # IMPLEMENT ON_UPDATE
		"on_update": [
            "nirmaan_stack.nirmaan_stack.doctype.vendor_category.vendor_category.update_vendor_category",
            # A Vendor that comes to hold a GSTIN links the Expense bills waiting with it (#1820).
            "nirmaan_stack.integrations.controllers.vendors.on_update",
        ],
        "on_trash": "nirmaan_stack.nirmaan_stack.doctype.vendor_category.vendor_category.delete_vendor_category"
    },
    # `on_update` / `after_delete` maintain the `members` DISPLAY MIRROR on
    # `TDS Items` (owner decision 2026-08-04). `Items.linked_tds_item` stays the
    # source of truth and is what every read derives from; the child table is
    # rebuilt from it only so the Desk `Members` grid is not empty. The rationale,
    # and why the ADR-0026 retirement of this same hook is being reversed, is in
    # `integrations/controllers/items.py`.
    "Items": {
        "after_insert": "nirmaan_stack.integrations.controllers.items.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.items.on_update",
        "after_delete": "nirmaan_stack.integrations.controllers.items.after_delete"
    },
    "Project TDS Item List": {
        "before_save": "nirmaan_stack.integrations.controllers.project_tds_item_list.before_save",
        # A row the client has answered can't be deleted by anyone until an Admin clears its
        # Client Status (ADR-0025 Amendment B). Doc-layer deletes only, which includes REST.
        "on_trash": "nirmaan_stack.integrations.controllers.project_tds_item_list.on_trash",
    },
    # TAX DEDUCTED AT SOURCE (not the Technical Data Sheet family above). Doc-layer saves and
    # deletes only; the payment cascade deletes with raw SQL and handles its own recount and challan
    # rules in `project_payments.on_trash`.
    "Payment TDS Deduction": {
        # A row names exactly one of a Project Payment and a Non-Project Expense (#1523); it is
        # locked, and its delete refused, once its tax is in a challan; a correction before that
        # recounts the order (#1535).
        "validate": "nirmaan_stack.integrations.controllers.payment_tds_deduction.validate",
        "on_update": "nirmaan_stack.integrations.controllers.payment_tds_deduction.on_update",
        "on_trash": "nirmaan_stack.integrations.controllers.payment_tds_deduction.on_trash",
        # after_delete, never on_trash: the Work Order recount must read the deduction gone.
        "after_delete": "nirmaan_stack.integrations.controllers.payment_tds_deduction.after_delete",
    },
    "Critical PO Items": {
        "after_insert": "nirmaan_stack.nirmaan_stack.doctype.critical_po_items.critical_po_items.after_insert",
        "on_update": "nirmaan_stack.nirmaan_stack.doctype.critical_po_items.critical_po_items.on_update",
        "on_trash": "nirmaan_stack.nirmaan_stack.doctype.critical_po_items.critical_po_items.on_trash"
    },
    "Critical PO Tasks": {
        "on_update": "nirmaan_stack.integrations.controllers.critical_po_tasks.on_update",
        "on_trash": "nirmaan_stack.integrations.controllers.critical_po_tasks.on_trash"
    },
    "Procurement Requests": {
        # "before_insert": "nirmaan_stack.integrations.controllers.procurement_requests.before_insert",
        "validate": "nirmaan_stack.integrations.controllers.procurement_requests.validate",
        "after_insert": "nirmaan_stack.integrations.controllers.procurement_requests.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.procurement_requests.on_update",
        "on_trash": [
            "nirmaan_stack.integrations.controllers.procurement_requests.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions"
        ],
        "after_delete": "nirmaan_stack.integrations.controllers.procurement_requests.after_delete"
    },
    "Procurement Orders": {
        "validate": "nirmaan_stack.integrations.controllers.procurement_orders.validate",
        "after_insert": "nirmaan_stack.integrations.controllers.procurement_orders.after_insert",
        "on_update": [
            "nirmaan_stack.integrations.controllers.procurement_orders.on_update",
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_procurement_order",
            "nirmaan_stack.services.action_items.doc_hooks.on_po_update",
            "nirmaan_stack.integrations.controllers.critical_po_tasks.refresh_counts_on_po_update",
        ],
        "after_delete": "nirmaan_stack.integrations.controllers.critical_po_tasks.refresh_counts_on_po_delete",
        "on_trash": [
            "nirmaan_stack.integrations.controllers.procurement_orders.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_procurement_order",
        ]
    },
    "Sent Back Category": {
        "after_insert": "nirmaan_stack.integrations.controllers.sent_back_category.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.sent_back_category.on_update",
        "on_trash": [
            "nirmaan_stack.integrations.controllers.sent_back_category.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        ]
    },
    "Version": {
        "after_insert": [
            "nirmaan_stack.integrations.controllers.nirmaan_versions.generate_sr_amend_version"
            ]
    },
    # A Work Order's item row is saved only with its Work Order: the REST child-row PUT would slip past its
    # locks (spec #1528 review 3, V6).
    "Work Order Items": {
        "validate": "nirmaan_stack.integrations.controllers.work_order_items.refuse_saving_an_item_row_alone",
        "on_trash": "nirmaan_stack.integrations.controllers.work_order_items.refuse_deleting_an_item_row_alone",
    },
    # A generated invoice is made only by Generate and deleted only in the app (#1546).
    "WO Generated Invoice": {
        "before_insert": "nirmaan_stack.integrations.controllers.wo_generated_invoice.refuse_insert_outside_generate",
        "on_trash": "nirmaan_stack.integrations.controllers.wo_generated_invoice.refuse_delete",
    },
    # A Work Order's amendment snapshot is kept, unchanged, as its audit record (spec #1528 story 25).
    "Nirmaan Versions": {
        "validate": "nirmaan_stack.integrations.controllers.nirmaan_versions.keep_amendment_snapshot",
        "on_trash": "nirmaan_stack.integrations.controllers.nirmaan_versions.keep_amendment_snapshot",
    },
    "Service Requests": {
        "validate": [
            # What an approving or amendment-deciding save sets (GST from the vendor, Nirmaan GST, the
            # approval stamp, the amendment's outcome); first, so the guards below see it.
            "nirmaan_stack.integrations.controllers.service_requests.apply_approval",
            # Who may move a Work Order (#1529); the one home of the WO status-move rules.
            "nirmaan_stack.integrations.controllers.service_requests.guard_lifecycle",
            "nirmaan_stack.integrations.controllers.service_requests.validate",
        ],
        "on_trash": [
            # A Finalized Work Order is not deleted (#1539); first, so nothing is cleared before it refuses.
            "nirmaan_stack.integrations.controllers.service_requests.guard_delete",
            "nirmaan_stack.integrations.controllers.service_requests.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions"
        ],
        "on_update": [
            "nirmaan_stack.integrations.controllers.service_requests.mark_amendment_snapshots",
            "nirmaan_stack.integrations.controllers.service_requests.on_update",
        ]
    },
    # `invoice_amount` on the parent PO / SR is maintained HERE, on the doctype,
    # not by hand-placed calls in the invoice endpoints — three of the nine ways an
    # invoice changes run no application code (the backfill patch, the legacy
    # migration, a desk edit). `after_delete`, never `on_trash`: on_trash fires
    # before the row is gone, so the sum would still count the deleted invoice.
    "Vendor Invoices": {
        # No `after_insert`: Document.insert() runs after_insert AND then
        # run_post_save_methods() -> on_update, so binding both fired the recompute
        # TWICE per saved invoice. on_update alone covers insert.
        # Who may approve, reject or edit a Work Order invoice (#1531, ADR-0014 Amendment A),
        # and who may approve or reject a Purchase Order invoice (#1638).
        "validate": [
            "nirmaan_stack.integrations.controllers.vendor_invoices.guard_work_order_invoice",
            "nirmaan_stack.integrations.controllers.vendor_invoices.guard_purchase_order_decision",
        ],
        # A generated invoice's Vendor Invoice moves its record (#1547), and its delete deletes the record too.
        "on_update": [
            "nirmaan_stack.integrations.controllers.vendor_invoices.recompute_parent_total",
            "nirmaan_stack.integrations.controllers.vendor_invoices.follow_generated_invoice",
        ],
        "on_trash": "nirmaan_stack.integrations.controllers.vendor_invoices.delete_generated_invoice_with_it",
        "after_delete": "nirmaan_stack.integrations.controllers.vendor_invoices.recompute_parent_total",
    },
    # A refund lowers its PO's / WO's `amount_paid` (Paid payments LESS refunds). `on_update` covers
    # insert; `after_delete`, never `on_trash`, so the sum no longer counts the deleted refund. On a
    # PO that recompute is the refund sync step (#1399), which also links the refund into the PO
    # Adjustment. `on_trash` only drops those links, before Frappe's link check refuses the delete.
    "Vendor Refunds": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        "validate": "nirmaan_stack.integrations.controllers.vendor_refunds.guard_money_edit",
        "on_update": "nirmaan_stack.integrations.controllers.vendor_refunds.recompute_document_amount_paid",
        # Refuse a bank-settled refund first, so a refused delete unlinks nothing.
        "on_trash": [
            "nirmaan_stack.integrations.controllers.settled_targets.on_trash",
            "nirmaan_stack.integrations.controllers.vendor_refunds.unlink_from_adjustments",
        ],
        "after_delete": "nirmaan_stack.integrations.controllers.vendor_refunds.recompute_document_amount_paid",
    },
    "Project Payments": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        "validate": "nirmaan_stack.integrations.controllers.project_payments.validate",
        "after_insert": [
            # A decider's own GST payment gets its request, already decided; first, before the notifications
            # below commit (`services/gst_payment_requests`).
            "nirmaan_stack.integrations.controllers.gst_payment_request.record_decider_request",
            "nirmaan_stack.integrations.controllers.project_payments.after_insert",
        ],
        "on_update": [
            "nirmaan_stack.integrations.controllers.project_payments.on_update",
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_payment",
            # A GST payment's request follows it, Approved <-> Paid (`services/gst_payment_requests`).
            "nirmaan_stack.integrations.controllers.gst_payment_request.sync_from_payment",
        ],
        # `settled_targets` FIRST: a refused delete runs no clean-up (ADR-0022 Amendment G).
        "on_trash": [
            "nirmaan_stack.integrations.controllers.settled_targets.on_trash",
            "nirmaan_stack.integrations.controllers.project_payments.on_trash",
            # A GST payment takes its request along, before Frappe's link check would refuse the delete.
            "nirmaan_stack.integrations.controllers.gst_payment_request.delete_with_payment",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        ],
        # after_delete, never on_trash: the cashflow check must read the payment gone (#1453).
        "after_delete": "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_payment",
    },
     "Project Invoices": {
        "validate": "nirmaan_stack.integrations.controllers.project_invoices.validate",
        "on_trash": "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
    },
    # `expense_bank_links` is the SAME controller on both expense doctypes (ADR-0027, #1302): the
    # four rules that protect an expense settled by many bank lines. Inert until the expense has
    # live `Outflow Row Match` slips. Its `on_trash` comes FIRST so a refused delete never mints a
    # version row for a document that is still there.
    "Non Project Expenses": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        # Office Rent's locks (#1526, spec #1522 review): a withheld amount, and the type to or from
        # Office Rent once approved. `before_validate`, so they refuse BEFORE the doctype's own
        # `validate` (the edit rules, `expense_decision.guard_hand_save`) says something vaguer;
        # a `validate` hook here would run after it.
        "before_validate": "nirmaan_stack.integrations.controllers.expense_tds.before_validate",
        "validate": [
            "nirmaan_stack.integrations.controllers.expense_bank_links.validate",
            # An approval that would withhold Office Rent's tax is refused without the landlord,
            # before the row is written. After the doctype's `validate`, which sets a new row's status.
            "nirmaan_stack.integrations.controllers.expense_tds.validate",
            # A reimbursement's Rejected expense is final (ADR-0040): no other status after it.
            "nirmaan_stack.integrations.controllers.reimbursement_expense.validate",
        ],
        # Office Rent withholds 10% TDS when approved (#1525): a row born Approved here, an
        # approval from an earlier step in `on_update`.
        "after_insert": "nirmaan_stack.integrations.controllers.expense_tds.after_insert",
        # The request hooks exit immediately unless the row is transitioning INTO Paid, so the ~700
        # ordinary saves cost one field comparison each. STATE FIRST, then the telling:
        # the request must already read Paid by the time the requester is notified.
        "on_update": [
            "nirmaan_stack.integrations.controllers.expense_tds.on_update",
            "nirmaan_stack.integrations.controllers.expense_request_status.on_expense_status_changed",
            "nirmaan_stack.integrations.controllers.expense_request_notify.on_expense_update",
            # A card spend's type edited: remembered for its merchant (#1569). Exits unless both hold.
            "nirmaan_stack.integrations.controllers.card_merchant_memory.on_expense_update",
            # A reimbursement's expense (ADR-0040): Paid / Rejected / an undone match moves its claim.
            "nirmaan_stack.integrations.controllers.reimbursement_expense.on_update",
        ],
        "on_trash": [
            # A claimant can't delete their own reimbursement's expense unless Rejected -- FIRST (ADR-0040).
            "nirmaan_stack.integrations.controllers.reimbursement_expense.on_trash",
            "nirmaan_stack.integrations.controllers.expense_bank_links.on_trash",
            # Its Office Rent tax record goes with it, or the delete is refused while that tax is on a
            # challan (#1526). Before Frappe's link check, which would refuse it outright.
            "nirmaan_stack.integrations.controllers.expense_tds.on_trash",
            # Drops the expense off its Cheque (#1413) before Frappe's link check refuses the delete.
            "nirmaan_stack.integrations.controllers.cheques.on_expense_trash",
            # Its Expense bills stay as history, no longer latest (spec #1637 review).
            "nirmaan_stack.integrations.controllers.expense_bills.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        ],
        # Deleting the expense deletes the request it came from. after_delete, not on_trash --
        # the row must be GONE before the request it links to can be deleted.
        "after_delete": [
            "nirmaan_stack.integrations.controllers.expense_request_status.on_expense_deleted",
            # ...and a reimbursement's expense deletes its claim and receipts (ADR-0040).
            "nirmaan_stack.integrations.controllers.reimbursement_expense.after_delete",
            # Its Files through the shared-bytes-safe delete, before Frappe's own `remove_all` (#1442).
            "nirmaan_stack.integrations.controllers.expense_files.delete_attached_files",
        ],
    },
    "Project Expenses": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        "validate": [
            "nirmaan_stack.integrations.controllers.expense_bank_links.validate",
            "nirmaan_stack.integrations.controllers.payee_links.validate",
        ],
        "after_insert": "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_expense",
        "on_update": [
            # Made paid with no vendor: takes its latest bill's Vendor (spec #1812 story 54, owner 2026-12-04).
            "nirmaan_stack.integrations.controllers.expense_bills.on_project_expense_update",
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_expense",
            # Carries Paid back onto the originating request, then tells the requester.
            # STATE FIRST -- the request must already read Paid when the message goes out.
            "nirmaan_stack.integrations.controllers.expense_request_status.on_expense_status_changed",
            "nirmaan_stack.integrations.controllers.expense_request_notify.on_expense_update",
        ],
        # generate_versions needs the pre-delete data, so it stays on on_trash.
        "on_trash": [
            "nirmaan_stack.integrations.controllers.expense_bank_links.on_trash",
            # Drops the expense off its Cheque (#1413) before Frappe's link check refuses the delete.
            "nirmaan_stack.integrations.controllers.cheques.on_expense_trash",
            # Its Expense bills stay as history, no longer latest (spec #1637 review).
            "nirmaan_stack.integrations.controllers.expense_bills.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        ],
        # Cashflow recompute moved to after_delete so the gap query runs AFTER the
        # row is gone (on_trash fires before the DB delete) — deleting a Paid
        # expense now correctly lowers the gap / releases a CEO Hold.
        "after_delete": [
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_expense",
            # Deleting the expense deletes the request it came from.
            "nirmaan_stack.integrations.controllers.expense_request_status.on_expense_deleted",
            # Its Files through the shared-bytes-safe delete, before Frappe's own `remove_all` (#1442).
            "nirmaan_stack.integrations.controllers.expense_files.delete_attached_files",
        ],
    },
    # ONE "File" key: a second one in this dict silently replaces this one (#1548).
    "File": {
        "before_insert": [
            # No expense ever owns a File for a Porter invoice PDF: that one File is its Porter Invoice's (#1442).
            "nirmaan_stack.integrations.controllers.expense_files.refuse_invoice_pdf_copy",
            # CU-A: the dev-only cloud-upload off-switch (site config `disable_cloud_upload`; never on prod).
            "nirmaan_stack.integrations.controllers.file.before_insert",
        ],
    },
    "Project Inflows": {
        # Carry the match records to the new name (ADR-0022 Amendment G).
        "after_rename": "nirmaan_stack.integrations.controllers.settled_targets.after_rename",
        "validate": "nirmaan_stack.integrations.controllers.project_inflows.validate",
        "after_insert": "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_inflow",
        "on_update": "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_inflow",
        # `settled_targets` FIRST: a refused delete runs no clean-up (ADR-0022 Amendment G).
        "on_trash": [
            "nirmaan_stack.integrations.controllers.settled_targets.on_trash",
            "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
            "nirmaan_stack.integrations.controllers.project_cashflow_hold_update.on_project_inflow",
        ],
    },
    "Project Billing Tracker": {
        "validate": "nirmaan_stack.integrations.controllers.project_billing.tracker_validate",
        "on_trash": "nirmaan_stack.integrations.controllers.project_billing.tracker_on_trash",
    },
    "Project Billing": {
        "validate": "nirmaan_stack.integrations.controllers.project_billing.billing_validate",
        "on_trash": "nirmaan_stack.integrations.controllers.project_billing.billing_on_trash",
    },
    "Project Billing Packages": {
        "validate": "nirmaan_stack.integrations.controllers.project_billing.package_validate",
        "before_rename": "nirmaan_stack.integrations.controllers.project_billing.package_before_rename",
        "on_trash": "nirmaan_stack.integrations.controllers.project_billing.package_on_trash",
    },
    # Header rules + bank / cheque number uniqueness on every write path (spec #1407). The
    # cheques service (`services/cheques/writer.py`) is the only code that writes a Cheque.
    "Cheques": {
        "validate": "nirmaan_stack.integrations.controllers.cheques.validate",
    },
    # Payee details + (normalized account, IFSC) uniqueness on every write path (spec #1420,
    # ADR-0033). The Payee module (`services/payees/`) is the only code that creates a Payee.
    "Payee": {
        "validate": "nirmaan_stack.integrations.controllers.payee.validate",
    },
    "Expense Request": {
        "validate": "nirmaan_stack.integrations.controllers.payee_links.validate",
    },
    # Only its endpoints write it (`services/gst_payment_requests`).
    "GST Payment Request": {
        "validate": "nirmaan_stack.integrations.controllers.gst_payment_request.validate",
        "on_trash": "nirmaan_stack.integrations.controllers.gst_payment_request.on_trash",
    },
    "Material Test Certificate": {
        "validate": "nirmaan_stack.integrations.controllers.material_test_certificate.validate",
        "on_trash": "nirmaan_stack.integrations.controllers.material_test_certificate.on_trash",
    },
    "PO Delivery Documents": {
        "validate": "nirmaan_stack.integrations.controllers.po_delivery_documents.validate",
        "after_insert": "nirmaan_stack.services.action_items.doc_hooks.on_pdd_insert",
        "on_trash": "nirmaan_stack.services.action_items.doc_hooks.on_pdd_delete",
    },
    "Delivery Notes": {
        "on_update": [
            "nirmaan_stack.integrations.controllers.delivery_notes.on_update",
            "nirmaan_stack.services.action_items.doc_hooks.on_dn_update",
        ],
        "after_delete": [
            "nirmaan_stack.integrations.controllers.delivery_notes.after_delete",
            "nirmaan_stack.services.action_items.doc_hooks.on_dn_delete",
        ],
    },
    "Internal Transfer Memo": {
        "validate": "nirmaan_stack.integrations.controllers.internal_transfer_memo.validate",
        "after_insert": "nirmaan_stack.integrations.controllers.internal_transfer_memo.after_insert",
        "before_delete": "nirmaan_stack.integrations.controllers.internal_transfer_memo.before_delete",
        "on_update": "nirmaan_stack.integrations.controllers.internal_transfer_memo.on_update",
    },
    "Category": {
        "after_rename": "nirmaan_stack.integrations.controllers.category.handle_category_rename"
    },
    "PMO Task Category": {
        "after_rename": "nirmaan_stack.api.pmo_sync.handle_category_rename"
    },
    "PMO Task Master": {
        "on_update": "nirmaan_stack.api.pmo_sync.sync_task_master_update"
    },
    "BOQs": {
        "before_insert": "nirmaan_stack.integrations.controllers.boqs.before_insert",
        "validate": "nirmaan_stack.integrations.controllers.boqs.validate",
        "on_update": "nirmaan_stack.integrations.controllers.boqs.on_update",
        "on_trash": "nirmaan_stack.integrations.controllers.delete_doc_versions.generate_versions",
        # CU-A: the delete cascade. after_delete, never on_trash -- on_trash runs before the link
        # check, so a refused delete would already have removed the sheet / grid rows.
        "after_delete": "nirmaan_stack.integrations.controllers.boqs.after_delete",
    },
    "BOQ Nodes": {
        "validate": "nirmaan_stack.integrations.controllers.boq_nodes.validate",
        "before_save": "nirmaan_stack.integrations.controllers.boq_nodes.before_save",
        "after_insert": "nirmaan_stack.integrations.controllers.boq_nodes.after_insert",
        "on_update": "nirmaan_stack.integrations.controllers.boq_nodes.on_update",
        "on_trash": "nirmaan_stack.integrations.controllers.boq_nodes.on_trash",
    },
}

# Scheduled Tasks
# ---------------

scheduler_events = {
	# "all": [
	# 	"nirmaan_stack.tasks.all",
	# ],
	"daily": [
		"nirmaan_stack.populate_target_rates.populate_target_rates_by_unit",
        "nirmaan_stack.tasks.item_status_update.update_item_status",
        "nirmaan_stack.tasks.cleanup_orphan_commission_attachments.cleanup_orphan_commission_attachments",
        "nirmaan_stack.tasks.cashflow_gap_limit_default.set_default_cashflow_gap_limit",
        "nirmaan_stack.tasks.cleanup_orphan_private_files.cleanup_orphan_private_files",
        "nirmaan_stack.tasks.ceo_hold_recheck.run_due_ceo_hold_rechecks",
	],
	"cron": {
		# Vendor categories: POs + WOs touched since yesterday ADD their categories to the vendor.
		# Kept ahead of 04:00 / 04:30 -- it writes without moving `modified`, so the credit job's
		# full vendor save would silently put a mid-run write back.
		"30 3 * * *": [
			"nirmaan_stack.tasks.vendor_category_sync.sync_daily"
		],
		# GST Hold (ADR-0028): every morning, ON for a Service / Material & Service vendor with no
		# GST number whose GST-off WOs this FY total over Rs 15L. Never released here -- Admin only.
		# Kept ahead of the 04:30 credit job, whose full vendor save would otherwise race this write.
		"0 4 * * *": [
			"nirmaan_stack.tasks.vendor_gst_hold.update_gst_holds"
		],
		"30 4 * * *": [
			"nirmaan_stack.tasks.vendor_credit_update.update_all_vendor_credits",
			# "nirmaan_stack.tasks.project_cashflow_hold_update.update_projects_cashflow_hold"
		],
		# Invoice re-check: approve Pending PO invoices whose PO-value checks now pass
		# (delivery recorded / PO revised since upload). Same sweep as the Re-check button.
		"0 5 * * *": [
			"nirmaan_stack.tasks.invoice_recheck.run_daily_recheck"
		],
		"0 1 * * *": [
			"nirmaan_stack.tasks.pmo_task_renewal.renew_due_recurring_tasks"
		],
		# 8 AM — compliance reminders: for each enabled Reminder Schedule, ensure the current
		# cycle's Pending Reminder Schedule Log row exists (always-visible, idempotent). Writes
		# LOG rows only — no email / push / Nirmaan Notification. Surfaced in the Action Center.
		"0 8 * * *": [
			"nirmaan_stack.tasks.reminders.send_due_reminders"
		],
		# Every 6 h -- sweeps the leftover .bin files of the old bulk-download token folder. Nothing writes
		# there since #1664; removing this sweep and the folder is the owner's call.
		"0 */6 * * *": [
			"nirmaan_stack.tasks.cleanup_temp_downloads.cleanup_temp_downloads"
		],
		# Every 5 min -- BoQ Claude review health check: a run with no heartbeat (or whose job is
		# gone) is marked Failed and its "AI pass running" flag cleared. Light: no AI, no library.
		"*/5 * * * *": [
			"nirmaan_stack.api.boq.wizard.ai_run_log.heal_stale_runs_task",
			# CU-A: a rate-suggestion run left `running` by a killed worker -> failed, "stale - worker gone".
			"nirmaan_stack.tasks.suggest_run_healer.heal_stale_suggestion_runs",
			# DEV2-B4: a match run left queued / running past its clocks -> halted, "stale - worker gone".
			"nirmaan_stack.tasks.match_run_healer.heal_stale_match_runs",
		],
		# DEV2-B4 (owner 2026-11-02 21:41): the historical-match pool rebuilt every day at 06:00 in the SYSTEM time
		# zone (Frappe's cron reads System Settings time_zone; production must hold Asia/Kolkata). It enqueues
		# pool.rebuild_pool on `long` (a Cron job runs on `default` at 300 s; a build takes ~5 min).
		"0 6 * * *": [
			"nirmaan_stack.api.boq.rate_match.daily_pool_rebuild"
		],
		"0 2 * * *": [
			"nirmaan_stack.tasks.action_item_reconcile.run_nightly_reconcile",
			# The 30-day rule: an Online payment still Requested / CEO Pending more than 30 days after its
			# request is rejected, with its reason in `rejection_reason` (services/stale_payment_reject.py).
			"nirmaan_stack.services.stale_payment_reject.run_nightly",
		],
		# Monthly asset audit (tasks/asset_audit.py): the 28th opens next month's audit for everyone up to
		# date; the 7th records last month's unsent audits as Missed and opens this month's for late senders.
		"0 6 28 * *": [
			"nirmaan_stack.tasks.asset_audit.open_next_month_audits"
		],
		"0 6 7 * *": [
			"nirmaan_stack.tasks.asset_audit.close_last_month_audits"
		],
		# SRS-1 (owner R-BCS-138; daily, 27 Nov walk-through): the AI Suggest run store's one-year purge - records read more
		# than 365 days ago, 1,000 at a time, at most 200 batches a night; then empty run records and unused questions.
		"30 1 * * *": [
			"nirmaan_stack.services.boq_suggest_store.purge.run_daily"
		]
	}
}

# Testing
# -------

# before_tests = "nirmaan_stack.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "nirmaan_stack.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "nirmaan_stack.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# An Expense bill is history (GLOSSARY *Expense bills*, ADR-0045): a deleted Expense's bills stay, retired by
# `integrations/controllers/expense_bills.on_trash`, never deleted, and never hold the Expense in place. Without
# this, Frappe's dynamic-link check refused every ordinary delete of an Expense with a bill (only Unreconcile's
# `force=True` got through), so `on_trash` was unreachable. The bill's other link, `statement_line`, is ignored
# with it: the bill keeps the line's amount of its own. Every other doctype's links still guard a delete.
ignore_links_on_delete = ["Expense Bill"]

# Request Events
# ----------------
# before_request = ["nirmaan_stack.utils.before_request"]
# after_request = ["nirmaan_stack.utils.after_request"]

# Job Events
# ----------
# before_job = ["nirmaan_stack.utils.before_job"]
# after_job = ["nirmaan_stack.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# Only Nirmaan users (a Nirmaan Users record) log in or make a request; Administrator and Guest always pass.
on_session_creation = ["nirmaan_stack.integrations.login_gate.refuse_login"]
auth_hooks = ["nirmaan_stack.integrations.login_gate.refuse_request"]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Fixtures

fixtures = [
	# All Data
    {"dt": "Role", "filters": [["role_name", "like", "Nirmaan %"]]},
    {"dt": "Role Profile", "filters": [["role_profile", "like", "Nirmaan %"]]},
    "Workflow",
    "Workflow State",
    "Workflow Action Master",
    "Portal Menu Item",
    "Print Format",
    "Nirmaan Item Units",
    "Commission Report Category",
    "Commission Report Tasks",
    "Auto Approval Rule",
    # "Pincodes"
]


website_route_rules = [{'from_route': '/frontend/<path:app_path>', 'to_route': 'frontend'}]