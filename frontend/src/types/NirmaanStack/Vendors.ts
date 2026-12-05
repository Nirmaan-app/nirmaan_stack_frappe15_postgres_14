type VendorCategory = {
	categories : string[]
}

export interface Vendors{
	name: string
	creation: string
	modified: string
	owner: string
	modified_by: string
	docstatus?: 0 | 1 | 2
	parent?: string
	parentfield?: string
	parenttype?: string
	idx?: number
	/**	Vendor Name : Data	*/
	vendor_name: string
	/**	Vendor Nickname : Data	*/
	vendor_nickname?: string
	/**	Vendor Type : Select	*/
	vendor_type: "Material" | "Service" | "Material & Service" | "Expense Vendor"
	/**	Vendor Category : JSON	*/
	vendor_category?: VendorCategory
	/**	Vendor Address : Link - Address	*/
	vendor_address?: string
	/**	Vendor City : Data	*/
	vendor_city?: string
	/**	Vendor State : Data	*/
	vendor_state?: string
	/**	Vendor Contact Person Name : Data	*/
	vendor_contact_person_name?: string
	/**	Vendor Mobile : Data	*/
	vendor_mobile?: string
	/**	Vendor Alternate Mobile : Data	*/
	vendor_alt_mobile?: string
	/**	Vendor Email : Data	*/
	vendor_email?: string
	/**	Vendor GST : Data	*/
	vendor_gst?: string
	/**	Vendor PAN : Data — for a GST vendor, always characters 3-12 of vendor_gst	*/
	vendor_pan?: string
	/**	Vendor Code : Data, read-only — set from vendor_gst on every save (services/vendor_code.py); blank with no GSTIN, not unique	*/
	vendor_code?: string | null
	/** Udyam Registration Number (pages/vendors/utils/msme.ts). */
	msme_id?: string
	msme_attachment?: string
	/** What Document AI read off the MSME certificate; read it with `readMsmeJson`. */
	autofill_all_entities_json?: unknown
	/**	TDS Deduction Percentage : Percent — Tax Deducted at Source rate for this
	 *  vendor's payments, default 2. NOT related to the "TDS Items" /
	 *  "TDS Repository" doctypes, where TDS means Technical Data Sheet.	*/
	tds_deduction_percentage?: number
	/**	Payee : Link - Payee — the vendor's bank account (ADR-0033); one Payee may serve several vendors	*/
	payee?: string
	/**	Vendor Status : Select	*/
	vendor_status?: "Active" | "On-Hold"
	/**	GST Hold : Check — set by the daily job when GST-off WOs this FY total > ₹15L; only an Admin removes it. NOT vendor_status On-Hold.	*/
	gst_hold?: 0 | 1
	/**	Credit Limit : Currency	*/
	credit_limit?: number
	/**	Credit Used : Currency	*/
	credit_used?: number
	/**	Available Credit : Currency	*/
	available_credit?: number
	/**	Credit Ledger : Table	*/
	credit_ledger?: VendorCreditLedger[]
	/** Invoice Balance : Currency */
	invoice_balance?: number
	/** Payment Balance : Currency */
	payment_balance?: number
	/** PO Amount Balance : Currency */
	po_amount_balance?: number
	/** SR Amount Balance : Currency */
	sr_amount_balance?: number
}

export interface VendorCreditLedger {
	name: string
	entry_type: string
	po_id?: string
	project?: string
	delta_amount?: number
	credit_used_after?: number
	available_credit_after?: number
	timestamp?: string
	description?: string
	triggered_by?: string
}