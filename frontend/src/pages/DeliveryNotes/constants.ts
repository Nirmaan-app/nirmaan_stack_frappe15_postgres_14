// src/constants.ts (or a relevant config/constants folder)

import { PurchaseOrderItem } from "@/types/NirmaanStack/ProcurementOrders";

export const ROUTE_PATHS = {
  PROCUREMENT_REQUEST_DETAILS: (prId: string) => `/prs&milestones/procurement-requests/${prId}`,
  PROCUREMENT_ORDER_DETAILS: (prId: string, poIdEncoded: string) => `/prs&milestones/procurement-requests/${prId}/${poIdEncoded}`,
  // Add other relevant paths if needed
};

export const DOCUMENT_PREFIX = {
  DELIVERY_NOTE: "DN",
  PURCHASE_ORDER: "PO",
};

// Badge variants mapping - makes the template cleaner
export const STATUS_BADGE_VARIANT: { [key: string]: 'default' | 'secondary' | 'destructive' | 'outline' | 'green' | 'orange' } = {
  'Partially Dispatched': 'orange',
  'Dispatched': 'orange',
  'Partially Delivered': 'orange',
  'Delivered': 'green',
  'Received': 'green',
  'Pending': 'secondary',
  'default': 'outline',
};

// Re-export from shared utility for backwards compatibility
export { safeJsonParse } from '@/utils/safeJsonParse';

// Helper for ID manipulation (more descriptive)
export const decodeFrappeId = (encodedId: string): string => encodedId.replaceAll("&=", "/");
export const encodeFrappeId = (decodedId: string): string => decodedId.replaceAll("/", "&=");

export const derivePoIdFromDnId = (dnId: string): string => dnId.replace(DOCUMENT_PREFIX.DELIVERY_NOTE, DOCUMENT_PREFIX.PURCHASE_ORDER);
export const deriveDnIdFromPoId = (poId: string): string => poId.replace(DOCUMENT_PREFIX.PURCHASE_ORDER, DOCUMENT_PREFIX.DELIVERY_NOTE);
export const formatDisplayId = (id: string | undefined, prefix: string): string => {
    if (!id) return `Invalid ID`;
    // Assumes format like PREFIX/NUMBER
    const parts = id.split('/');
    return parts.length > 1 ? `${prefix}-${parts[1]}` : id;
}