import { describe, expect, it } from "vitest";

import { getVendorFormSchema } from "./editVendorSchema";

// A made-up shop: GSTIN with a correct check digit, its PAN inside it.
const EXPENSE_VENDOR_VALUES = {
    vendor_name: "Corner Hardware Shop",
    vendor_gst: "29AAACZ9876K1ZA",
    vendor_pan: "AAACZ9876K",
    tds_deduction_percentage: 2,
};

const errorFields = (result: { success: boolean; error?: { issues: { path: (string | number)[] }[] } }) =>
    result.success ? [] : result.error!.issues.map((i) => String(i.path[0]));

describe("Edit Vendor", () => {
    it("saves an Expense Vendor's name with no address, contact person or phone", () => {
        const schema = getVendorFormSchema({ vendorType: "Expense Vendor", existingVendors: [], pincodeData: undefined });

        expect(errorFields(schema.safeParse(EXPENSE_VENDOR_VALUES))).toEqual([]);
    });

    it("still asks an Expense Vendor for its GSTIN", () => {
        const schema = getVendorFormSchema({ vendorType: "Expense Vendor", existingVendors: [], pincodeData: undefined });

        expect(errorFields(schema.safeParse({ ...EXPENSE_VENDOR_VALUES, vendor_gst: undefined }))).toEqual(["vendor_gst"]);
    });

    it("still asks an ordinary vendor for its address, contact person and phone", () => {
        const schema = getVendorFormSchema({ vendorType: "Material", existingVendors: [], pincodeData: undefined });

        expect(errorFields(schema.safeParse(EXPENSE_VENDOR_VALUES)).sort()).toEqual(
            ["address_line_1", "pin", "vendor_contact_person_name", "vendor_mobile"].sort()
        );
    });
});
