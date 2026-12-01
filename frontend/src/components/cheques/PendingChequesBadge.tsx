import { badgeVariants } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { formatToRoundedIndianRupee } from "@/utils/FormatPrice";
import type { PendingChequePayment } from "@/utils/cheques/transactionDetails";
import { CHEQUES_CARD_ID } from "./PoChequesCard";

interface PendingChequesBadgeProps {
    rows: PendingChequePayment[];
    total: number;
    /** Where those payments show meanwhile, e.g. "Cheques issued for this WO". */
    cardTitle: string;
}

/** Scrolls to the Cheques card; does nothing on a page that does not show it. */
const scrollToChequesCard = () => {
    const card = document.getElementById(CHEQUES_CARD_ID);
    if (!card) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    card.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
};

/**
 * Transaction Details lists a cheque payment only once it is Paid or Rejected; this small badge in the card's
 * header says the others exist ("Cheque Pending" with their count in a pill), in Reconciliation Pending's
 * yellow: money waiting on a cheque. On hover: their count and cheque amounts' total, then each one's cheque
 * number, amount and status. On click (or Enter / Space): scrolls to the Cheques card, where they show
 * meanwhile; a page without that card (a WO not Approved or in Amendment) just keeps the hover list.
 * Renders nothing when there are none.
 */
export const PendingChequesBadge = ({ rows, total, cardTitle }: PendingChequesBadgeProps) => {
    if (rows.length === 0) return null;
    // Short in the header; the full line and each cheque show on hover.
    const heading = `${rows.length} cheque payment${rows.length === 1 ? "" : "s"} pending · ${formatToRoundedIndianRupee(total)}`;
    return (
        <TooltipProvider delayDuration={100}>
            <Tooltip>
                <TooltipTrigger asChild>
                    {/* A real <button>, not <Badge>: the tooltip places itself from its trigger's DOM node, which it
                        reaches through a ref, and Badge (a plain function component) passes no ref on; with it the
                        hover opened at its starting spot above the page. A button also takes Enter / Space itself. */}
                    <button
                        type="button"
                        aria-label={`${heading}. Go to ${cardTitle}`}
                        onClick={scrollToChequesCard}
                        className={cn(
                            badgeVariants({ variant: "outline" }),
                            "cursor-pointer gap-1 whitespace-nowrap border-yellow-300 bg-yellow-50 px-2 py-0.5 text-xs font-normal text-yellow-800 hover:bg-yellow-100 focus:ring-0 focus:ring-offset-0 focus-visible:ring-1 focus-visible:ring-yellow-500"
                        )}
                    >
                        Cheque Pending
                        <span className="min-w-[1.25rem] rounded-full bg-yellow-200 px-1.5 text-center text-[11px] font-semibold leading-4 tabular-nums">
                            {rows.length}
                        </span>
                    </button>
                </TooltipTrigger>
                <TooltipContent className="max-w-sm text-xs">
                    <p className="mb-1 font-semibold">{heading}</p>
                    <ul className="space-y-0.5">
                        {rows.map((r) => (
                            <li key={r.name}>
                                {r.cheque_no ? `Cheque ${r.cheque_no}` : "Cheque"} · {formatToRoundedIndianRupee(r.amount)} · {r.status}
                            </li>
                        ))}
                    </ul>
                    <p className="mt-1 text-muted-foreground">Shown in "{cardTitle}" until the bank pays them. Click to go there.</p>
                </TooltipContent>
            </Tooltip>
        </TooltipProvider>
    );
};
