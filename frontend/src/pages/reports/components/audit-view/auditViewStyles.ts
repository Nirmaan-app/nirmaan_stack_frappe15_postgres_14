/** Colours shared by the Audit View tab cards and summary strip (each Against matches its table badge). */
import { AuditAgainst, AuditReportType } from "../../utils/auditView";

/** Bar colour of each Against, matching its badge in the table. */
export const AGAINST_BAR: Record<AuditAgainst, string> = {
  PO: "bg-blue-600",
  WO: "bg-violet-600",
  "Project Expense": "bg-amber-500",
  "Non-Project Expense": "bg-slate-500",
};

/** Swatch colour of each Report Type, matching its badge in the table (sky / slate). */
export const REPORT_TYPE_BAR: Record<AuditReportType, string> = {
  "Project data": "bg-sky-500",
  "Non Project data": "bg-slate-400",
};

/** Diagonal stripes for "not yet invoiced" (the part of a bar that is still open). */
export const STRIPES = {
  backgroundImage: "repeating-linear-gradient(-45deg, rgb(203 213 225) 0 4px, transparent 4px 7px)",
} as const;
