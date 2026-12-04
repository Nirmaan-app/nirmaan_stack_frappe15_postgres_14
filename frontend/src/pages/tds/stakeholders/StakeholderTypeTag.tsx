import React from "react";
import { stakeholderTypeColor } from "@/utils/tdsStakeholders";

/** One TDS Stakeholder Type as a coloured tag (each Type its own colour), in the setup boxes and the manager. */
export const StakeholderTypeTag: React.FC<{ type: string; size?: "sm" | "md" }> = ({ type, size = "sm" }) => (
    <span
        className={`rounded-full font-medium ${size === "sm" ? "px-2 py-px text-[10px]" : "px-2 py-0.5 text-xs"} ${stakeholderTypeColor(type)}`}
    >
        {type}
    </span>
);
