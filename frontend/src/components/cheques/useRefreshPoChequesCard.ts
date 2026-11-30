import { useCallback } from "react";
import { useSWRConfig } from "@/lib/frappe";

import { poChequesCardKey } from "@/utils/cheques/poCheques";

/**
 * Refresh the PO / Work Order page's cheques card (`PoChequesCard`) for `record`, after a Request Payment that
 * made a cheque. The card also refreshes on the `cheques:changed` socket event, but a socket that connected
 * before login never gets it, so the request's own success refreshes it too. `useSWRConfig` is the SDK's (through
 * `@/lib/frappe`), whose SWR cache holds the card's key; the app's own `swr` is a different cache.
 */
export const useRefreshPoChequesCard = () => {
    const { mutate } = useSWRConfig();
    return useCallback((record?: string | null) => (record ? mutate(poChequesCardKey(record)) : undefined), [mutate]);
};
