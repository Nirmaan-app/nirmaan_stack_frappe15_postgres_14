// src/features/vendors/constants/vendors.constants.ts
import { SearchFieldOption } from '@/components/data-table/new-data-table';
import { Vendors as VendorsType } from "@/types/NirmaanStack/Vendors"; // Assuming this type includes vendor_category: {categories: string[]}
import { Category as CategoryType } from "@/types/NirmaanStack/Category";

export const VENDOR_DOCTYPE = 'Vendors';

/**
 * A vendor list row (`api/payees/vendor_accounts.get_vendor_list`): the vendor with its Payee's
 * bank columns, each null for a vendor with no Payee. The vendor's bank account is its Payee.
 */
export type VendorListRow = VendorsType & {
    payee_account_name: string | null;
    payee_account_number: string | null;
    payee_ifsc: string | null;
    payee_bank_name: string | null;
    payee_bank_branch: string | null;
};
export const CATEGORY_DOCTYPE = 'Category';

export const VENDOR_LIST_FIELDS_TO_FETCH: (keyof VendorsType | 'name' | 'vendor_city' | 'vendor_state' | 'vendor_category')[] = [
    'name',
    'vendor_name',
    'vendor_nickname',
    'creation',
    'owner',
    'vendor_type',
    'vendor_email',
    'vendor_city', 
    'vendor_state',
    'vendor_category',// JSON field: { categories: string[] }
    'vendor_gst',
    'vendor_code',
    'vendor_pan',
    'vendor_status',
    'credit_limit',
    'credit_used',
    'available_credit',
    // Optional columns — hidden by default, revealed via the "Toggle columns" menu.
    // Fetched always because both the grid and `exportAllRows` read from this list.
    // The bank columns are not fetched here: every row carries its Payee's (`VendorListRow`).
    'vendor_contact_person_name',
    'vendor_mobile',
    'tds_deduction_percentage',
];

/**
 * Bank / GST / contact columns start unchecked in the "Toggle columns" menu.
 * The user opts in per session (visibility is not persisted), and the CSV export
 * mirrors whatever is visible at the time of export.
 */
export const VENDOR_HIDDEN_COLUMNS: Record<string, boolean> = {
    payee_account_name: false,
    payee_account_number: false,
    payee_ifsc: false,
    payee_bank_name: false,
    payee_bank_branch: false,
    vendor_gst: false,
    vendor_pan: false,
    vendor_contact_person_name: false,
    vendor_mobile: false,
    tds_deduction_percentage: false,
};

export const VENDOR_SEARCHABLE_FIELDS: SearchFieldOption[] = [
    { value: "vendor_name", label: "Vendor Name", placeholder: "Search by name...", default: true },
    { value: "vendor_nickname", label: "Nickname", placeholder: "Search by nickname..." },
    { value: "name", label: "Vendor ID", placeholder: "Search by ID..." },
    { value: "vendor_email", label: "Email", placeholder: "Search by email..." },
    { value: "vendor_gst", label: "GST No.", placeholder: "Search by GST No...." },
    { value: "vendor_code", label: "Vendor Code", placeholder: "Search by Vendor Code..." },
    { value: "vendor_pan", label: "PAN No.", placeholder: "Search by PAN No...." },
    // Note: Searching directly within vendor_category.categories requires backend support.
    // For now, if 'category' is a searchable field, it might refer to a primary category string field if one exists,
    // or a generalized text search might pick it up if the JSON is cast to text.
];

export const VENDOR_DATE_COLUMNS: string[] = ["creation", "modified"];

export const VENDOR_STATUS_OPTIONS = [
    { label: "Active", value: "Active" },
    { label: "On-Hold", value: "On-Hold" },
];

export const VENDOR_TYPE_OPTIONS = [
    { label: "Material", value: "Material" },
    { label: "Service", value: "Service" },
    { label: "Material & Service", value: "Material & Service" },
    { label: "Expense Vendor", value: "Expense Vendor" },
];

export const CATEGORY_LIST_FIELDS_FOR_FACETS: (keyof CategoryType | 'name' | 'work_package')[] = [
    'name',
    'work_package',
];