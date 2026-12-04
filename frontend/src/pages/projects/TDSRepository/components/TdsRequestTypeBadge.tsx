import React from "react";
import type { RequestType } from "@/utils/tdsRequestRules";

// What a requested row asks for. A Repository pick ("From Repository") shows none.
const BADGE_STYLES: Partial<Record<RequestType, string>> = {
    "New Make": "bg-sky-100 text-sky-700",
    "Project Custom": "bg-amber-100 text-amber-800",
};

/**
 * The small "New Make" (blue) / "Project Custom" (yellow) tag on a TDS request row: in the Create New Request cart and
 * on the Import TDS from Other Project dialog's rows, so a row looks the same before and after it is added.
 */
export const TdsRequestTypeBadge: React.FC<{ type: RequestType | null }> = ({ type }) => {
    const style = type ? BADGE_STYLES[type] : undefined;
    if (!type || !style) return null;
    return (
        <span
            className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold uppercase tracking-tight ml-2 whitespace-nowrap ${style}`}
            data-testid="tds-request-type-badge"
        >
            {type}
        </span>
    );
};
