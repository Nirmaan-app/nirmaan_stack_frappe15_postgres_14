/**
 * The Vendor types offered for orders: the one list every Purchase Order, Work Order, Custom PR and
 * Delivery Challan vendor picker reads. A Vendor of any other type (an Expense Vendor, spec #1812) is
 * never offered for an order. Name lookups of existing orders' vendors do not read this list.
 */
export const ORDER_VENDOR_TYPES = ["Material", "Service", "Material & Service"] as const;
export type OrderVendorType = (typeof ORDER_VENDOR_TYPES)[number];

export const ORDER_PICKERS = ["Purchase Order", "Work Order", "Custom PR", "Delivery Challan"] as const;
export type OrderPicker = (typeof ORDER_PICKERS)[number];

const TYPES_BY_PICKER: Record<OrderPicker, readonly OrderVendorType[]> = {
    "Purchase Order": ["Material", "Material & Service"],
    "Work Order": ["Service", "Material & Service"],
    "Custom PR": ORDER_VENDOR_TYPES,
    "Delivery Challan": ORDER_VENDOR_TYPES,
};

/** The Vendor types `picker` offers. */
export const orderVendorTypes = (picker: OrderPicker): OrderVendorType[] => [...TYPES_BY_PICKER[picker]];

/** The `Vendors` list filter `picker` sends. */
export const orderVendorFilters = (picker: OrderPicker): [string, "in", string[]][] => [
    ["vendor_type", "in", orderVendorTypes(picker)],
];

export const vendorOfferedForOrder = (vendorType: string | null | undefined, picker: OrderPicker): boolean =>
    (TYPES_BY_PICKER[picker] as readonly string[]).includes(vendorType ?? "");
