import * as z from "zod";
import { NAME_REGEX } from "@/constants/vendorFormRegex";
import { Vendors } from "@/types/NirmaanStack/Vendors";
import { isExpenseVendor } from "@/utils/vendorTypes";
import { refineMsmePair, vendorMsmeSchemas } from "./msme";
import { refineTdsRateAgainstPan, vendorTaxIdSchemas } from "./vendorTaxIds";

interface VendorFormSchemaArgs {
    /** The vendor's saved type, or "Material & Service" when the form switches it to that. */
    vendorType: string | null | undefined;
    existingVendors: Vendors[] | undefined;
    pincodeData: unknown;
}

/**
 * Edit Vendor's form rules. An Expense Vendor (made from a bill's GSTIN, spec #1812) has no address,
 * contact person or phone, so the form asks it for none of them: a misread name can be fixed on its own.
 * It keeps its GSTIN (it was made from it) and its PAN.
 *
 * The vendor's bank account is its Payee (spec #1420, ADR-0033): it changes from the vendor page's
 * Account Details card (Edit bank details, Use a different payee), never from this form.
 */
export const getVendorFormSchema = ({ vendorType, existingVendors, pincodeData: pincode_data }: VendorFormSchemaArgs) => {
    const service = vendorType === "Service";
    const expense = isExpenseVendor(vendorType);
    const optionalForExpense = <T extends z.ZodTypeAny>(schema: T) => (expense ? schema.optional().or(z.literal("")) : schema);
    return z.object({
        vendor_contact_person_name: optionalForExpense(z
            .string({
              required_error: "Must provide Contact Person Name"
          }).min(3, {
              message: "Must be at least 3 characters.",
          }).regex(NAME_REGEX, {
              message: "Contact Person Name must not contain numbers.",
          })),
        vendor_name: z
            .string({
                required_error: "Must provide Vendor Name"
            })
            .min(3, {
                message: "Must be at least 3 characters.",
            }),
        vendor_nickname: z
            .string()
            .max(30, {
                message: "Must not exceed 30 characters.",
            })
            .optional(),
        address_line_1: optionalForExpense(z
            .string({
                required_error: "Address Line 1 Required"
            }).min(1, {
                message: "Address Line 1 Required"
            })),
        address_line_2: z.string().optional(),
        // vendor_city: z
        //     .string({
        //         required_error: "Must Provide City"
        //     })
        //     .min(1, {
        //         message: "Must Provide City"
        //     }),
        // vendor_state: z
        //     .string({
        //         required_error: "Must Provide State"
        //     })
        //     .min(1, {
        //         message: "Must Provide State"
        //     }),
        pin: optionalForExpense(z
            .string({
                required_error: "Must provide pincode"
            })
            .max(6, { message: "Pincode must be of 6 digits" })
            .min(6, { message: "Pincode must be of 6 digits" }).refine((pin) => {
              if (!pin || pin.length !== 6) {
                return true;
              }
              if (pincode_data) {
                return true;
              }
              return false;
            }, {
              message: "Invalid Pincode",
            })),
        vendor_email: z
            .string()
            .email()
            .optional(),
        vendor_mobile: optionalForExpense(z
            .string({
                required_error: "Must provide contact"
            })
            .max(10, { message: "Mobile number must be of 10 digits" })
            .min(10, { message: "Mobile number must be of 10 digits" })),
        // Optional alternate number. The empty-string branch matters: Frappe
        // stores an unset Data field as "" rather than NULL, so without it a
        // vendor with no alternate number would fail validation on an
        // otherwise-untouched form.
        vendor_alt_mobile: z
            .string()
            .max(10, { message: "Alternate mobile number must be of 10 digits" })
            .min(10, { message: "Alternate mobile number must be of 10 digits" })
            .optional()
            .or(z.literal("")),
        // vendor_gst: z
        //     .string({
        //         required_error: "Vendor GST Required"
        //     })
        //     .min(1, {
        //         message: "Vendor GST Required"
        //     })
        //     .regex(/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}[Z]{1}[0-9A-Z]{1}$/, {
        //         message: "Invalid GST format. Example: 22AAAAA0000A1Z5"
        //     }),
        // GST required unless Service; PAN required for every vendor.
        ...vendorTaxIdSchemas(existingVendors, service),
        // MSME (Udyam) details: optional, but ID and certificate come together (refineMsmePair).
        ...vendorMsmeSchemas,
        // `coerce` because an <Input type="number"> hands back a string. Without it
        // every submit fails a zod number check on a field the user never touched.
        // ⚠️ Blank must not reach `z.coerce.number()` -- `Number("")` is 0, so an
        // empty box would silently save as "0% TDS". See new-vendor.tsx.
        tds_deduction_percentage: z.preprocess(
            (v) => (typeof v === "string" && v.trim() === "" ? NaN : v),
            z.coerce
                .number({ invalid_type_error: "Enter a TDS percentage." })
                .min(0, { message: "TDS % cannot be negative." })
                .max(100, { message: "TDS % cannot exceed 100." })
        ),
    // An Individual / HUF PAN must be at 1%; the server applies the same rule on save. See new-vendor.tsx.
    }).superRefine(refineTdsRateAgainstPan).superRefine(refineMsmePair)
};
