/**
 * Unified approval queue — the column registry.
 *
 * ONE definition per column id. `buildApprovalColumns` maps a tab's id array over
 * this registry, so the array IS the order and a change to a column reaches every
 * tab at once.
 *
 * This deliberately replaces the payments-screen idiom of one inline `useMemo`
 * with `...(tab === "X" ? [...] : [])` spreads running through it: that is already
 * two near-duplicate 300-line blocks for TWO tabs, and does not survive six tabs
 * across three ledgers.
 */

import { ColumnDef } from "@tanstack/react-table";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { DataTableColumnHeader } from "@/components/data-table/data-table-column-header";
import { formatDate } from "@/utils/FormatDate";
import { formatToApproxLakhs, formatToRoundedIndianRupee } from "@/utils/FormatPrice";
import { CircleCheck, CirclePause, CirclePlay, CircleX, IndianRupee, Paperclip, Pencil, RotateCcw, Trash2, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import SITEURL from "@/constants/siteURL";
import { TruncatedText } from "@/components/common/TruncatedText";
import { ChequeChip } from "@/components/cheques/ChequeChip";
import { showsChequeChip, utrOrChequeText } from "@/utils/cheques/chequeChip";
import {
  DocumentDetailPopover,
  ProjectDetailPopover,
  VendorDetailPopover,
} from "../components/DetailPopovers";
import { ExpenseBankLinesPopover } from "../components/ExpenseBankLinesPopover";
import { GstPaymentTag } from "../components/GstPaymentTag";
import { ReimbursementTag } from "../components/ReimbursementTag";
import { partReconciled } from "../components/expenseBankLinesView";
import { ExpenseTdsBreakdown } from "@/components/common/ExpenseTdsBreakdown";
import { shownExpenseTds } from "@/utils/expenses/expenseTds";
import { cn } from "@/lib/utils";
import { paidToCell, paidToExportText, rowEligibility } from "@/utils/payees/paidTo";
import { ExpenseBillCheckCell } from "@/components/common/expenseBillCheckColumns";
import { expenseListBillCheckText } from "@/pages/tasks/invoices/utils/expenseBillApprovalView";

import {
  APPROVAL_STATUS,
  ApprovalColumnId,
  ApprovalQueueRow,
  ApprovalTab,
  descriptionFirstLine,
  PAYMENT_SOURCE_NONE,
  TIER_LABEL,
  TYPE_BADGE,
  TYPE_LABEL,
} from "./approvalsTable.config";
import { PP_TABS } from "./ppTabs.constants";
import { isHeldQueueRow } from "./queueRowActions";
import { Link } from "react-router-dom";
import { orderPageHref } from "../components/poRoute";
import { rejectionReasonText } from "../components/rejectionReason";

/** The tabs whose Against cell carries the cheque chip under the PO / WO id (spec #1407). The later tabs
 *  show it in UTR / Ref instead. */
const CHEQUE_CHIP_UNDER_AGAINST: ReadonlySet<ApprovalTab> = new Set([PP_TABS.APPROVE_PAYMENTS, PP_TABS.CEO_PENDING]);

export interface ApprovalColumnCtx {
  tab: ApprovalTab;
  /**
   * id -> display name. The endpoint returns IDS (so facet filters and deep links
   * keep working on ids); the label is resolved here at render time, which is the
   * pattern the payments screen already used.
   */
  projectLabels: Map<string, string>;
  vendorLabels: Map<string, string>;
  /** owner email -> full name. The old "Requested By" column resolved these. */
  userLabels?: Map<string, string>;
  /** PO/SR figures behind the Amount hover — payments only, absent on expenses. */
  getDocumentTotal?: (docName: string, docType: string) => number;
  /** The order's stored Amount Paid (ADR-0034), never a sum of its payments. */
  getAmountPaid?: (docName: string, docType: string) => number;
  getPoAmountDelivered?: (docName: string, docType: string) => number;
  /** CEO-tab figures, looked up per project. */
  getProjectValue?: (projectId?: string) => number;
  getProjectCashflowGap?: (projectId?: string) => number;
  /**
   * The old Req. On column carried a pulsing dot for a payment the user has not
   * seen yet. Kept — dropping it would be a silent feature regression on a screen
   * people already rely on.
   */
  isUnseen?: (row: ApprovalQueueRow) => boolean;
  onSeen?: (row: ApprovalQueueRow) => void;
  onApprove?: (row: ApprovalQueueRow) => void;
  onReject?: (row: ApprovalQueueRow) => void;
  onRecordPayment?: (row: ApprovalQueueRow) => void;
  onMarkReconciled?: (row: ApprovalQueueRow) => void;
  /**
   * The expense Edit pencil (owner, 2026-09-21). It renders on a row only when `canEdit` says so
   * — ONE rule for every tab, `queueRowActions.canEditQueueRow`. A PO / WO payment never gets it.
   */
  onEdit?: (row: ApprovalQueueRow) => void;
  canEdit?: (row: ApprovalQueueRow) => boolean;
  /** "Revert to Approved" on a Reconciliation Pending payment — `queueRowActions.canRevertQueueRow`. */
  onRevert?: (row: ApprovalQueueRow) => void;
  canRevert?: (row: ApprovalQueueRow) => boolean;
  /**
   * Hold / release a PO / WO payment on "Payment need to paid" (owner, 2026-09-22) —
   * `queueRowActions.canHoldQueueRow`. A held row shows "On Hold" where Mark as Paid sits.
   */
  onToggleHold?: (row: ApprovalQueueRow) => void;
  canHold?: (row: ApprovalQueueRow) => boolean;
  /**
   * The Trash icon. On "Payment By Me" it shows on REJECTED rows only ("--" otherwise); on
   * "Payment need to paid" it sits beside Mark as Paid on every row. Both delete any of the three
   * ledgers IN PLACE (owner, 2026-09-21 — "Payment By Me" used to send a PO / SR payment to its
   * PO / SR page instead).
   */
  onDelete?: (row: ApprovalQueueRow) => void;
  /**
   * Upload / replace an expense's invoice on "Payment Done / Reconciliation Done" — the row's own
   * button, beside the pencil, only where `canUploadInvoice` (`queueRowActions.canUploadInvoiceRow`)
   * admits it. A small "Upload Inv" until one is attached, then a green "Edit Inv" (paperclip).
   */
  onUploadInvoice?: (row: ApprovalQueueRow) => void;
  canUploadInvoice?: (row: ApprovalQueueRow) => boolean;
  /**
   * "Payment Raised By Me → Rejected" (2026-11-12): the Against cell of a PO / WO payment adds an
   * "Open PO" / "Open WO" link to the order's page, where the rejected payment shows its reason and
   * can be deleted to free its term.
   */
  linkOrderPage?: boolean;
}

const daysSince = (iso?: string | null): number | null => {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return null;
  return Math.floor((Date.now() - then) / 86_400_000);
};

/** A reimbursement's expense IS a Non-Project Expense (ADR-0040): it wears that pill, and the
 *  ReimbursementTag beside it says which kind, the way a GST payment carries its "GST" tag. */
const TypeChip = ({ type }: { type: ApprovalQueueRow["source_type"] }) => {
  const shown = type === "Reimbursement" ? "Non-Project" : type;
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${TYPE_BADGE[shown] ?? ""}`}>
      {TYPE_LABEL[shown] ?? shown}
    </span>
  );
};

const TIER_CLASSES: Record<ApprovalQueueRow["tier"], string> = {
  auto: "bg-green-100 text-green-800",
  l1: "bg-amber-100 text-amber-800",
  l1_l2: "bg-red-100 text-red-800",
  // An Expense an import created (#1710): no approval level, so no colour of one.
  system: "bg-gray-100 text-gray-700",
};

const TierChip = ({ tier }: { tier: ApprovalQueueRow["tier"] }) => (
  <span className={`inline-block rounded px-1.5 py-0.5 font-mono text-[9px] font-medium tracking-wide ${TIER_CLASSES[tier]}`}>
    {TIER_LABEL[tier]}
  </span>
);

/** A blank is the TRUE value for a non-project expense — never "N/A", never 0. */
/** A PO / WO payment shows no single bill and no Bill check: one payment can cover many invoices (#1648). */
const hasNoSingleBill = (r: ApprovalQueueRow): boolean => r.source === "Vendor Payment";

const Blank = () => <span className="text-muted-foreground">—</span>;

const dateCol = (
  id: ApprovalColumnId,
  accessor: keyof ApprovalQueueRow,
  title: string,
): ColumnDef<ApprovalQueueRow> => ({
  id,
  accessorKey: accessor,
  header: ({ column }) => <DataTableColumnHeader column={column} title={title} />,
  cell: ({ row }) => {
    const value = row.original[accessor] as string | null;
    return value ? <span className="whitespace-nowrap">{formatDate(value)}</span> : <Blank />;
  },
  size: 120,
  meta: { exportHeaderName: title, exportValue: (r: ApprovalQueueRow) => (r[accessor] as string) || "" },
});

const REGISTRY: Record<
  ApprovalColumnId,
  (ctx: ApprovalColumnCtx) => ColumnDef<ApprovalQueueRow>
> = {
  // Position 2 on every tab that has it. The approver's hand never travels to the
  // right edge, and the button stays put as the other columns change between tabs.
  //
  // WIDTH IS PER TAB: two icon buttons need ~72px, but "Mark as Paid" + delete needs
  // ~150. A single size would either clip the label or waste 58px on every approval
  // row — measured in the browser, where Actions was over-allocated by exactly that.
  actions: (ctx) => ({
    id: "actions",
    header: "Actions",
    enableSorting: false,
    size:
      // 148: measured — the button itself is 136px and the cell needs 144. 180 with the
      // trash icon beside it (removed 15 Sep, restored 18 Sep). Each icon added on a row
      // (the expense pencil, the payment revert) takes 32 more.
      (ctx.tab === PP_TABS.NEW_PAYMENTS ? (ctx.onDelete ? 180 : 148) + (ctx.onToggleHold ? 32 : 0)
        // Measured in Chrome with Inter (2026-12-04): the compact Mark Reconciled is 114px, 178 with
        // Revert and the pencil; plus the cell's 16px padding and ~8px to spare.
        : ctx.tab === PP_TABS.RECONCILIATION_PENDING ? (ctx.onRevert ? 176 : 144)
        // 148 with the invoice button: "Upload Inv" + the pencil measure 118px, plus the cell's padding.
        : ctx.tab === PP_TABS.PAYMENTS_DONE ? (ctx.onUploadInvoice ? 148 : 80)
        // 64 for the pencil + delete; the invoice button adds its ~88px, as on the Paid tab.
        : ctx.tab === PP_TABS.PAYMENT_BY_ME ? (ctx.onUploadInvoice ? 152 : 64)
        : 72) + (ctx.onEdit && ctx.tab !== PP_TABS.PAYMENTS_DONE ? 32 : 0),
    cell: ({ row }) => {
      const r = row.original;
      // The expense pencil, on any tab, for exactly the rows `canEdit` admits.
      const edit = ctx.onEdit && ctx.canEdit?.(r) ? (
        <Button variant="ghost" size="icon" aria-label="Edit" title="Edit"
          className="h-7 w-7 text-muted-foreground hover:text-foreground"
          onClick={() => ctx.onEdit?.(r)}>
          <Pencil className="h-4 w-4" />
        </Button>
      ) : null;
      const none = <span className="text-muted-foreground">--</span>;
      // A Paid expense's invoice, added or replaced beside the pencil: Payment Done and Payment Raised
      // By Me (owner, 2026-10-31), wherever `onUploadInvoice` is wired and `canUploadInvoice` admits the row.
      const invoice = ctx.onUploadInvoice && ctx.canUploadInvoice?.(r) ? (
        r.has_invoice ? (
          <Button size="sm" variant="outline" title="Edit invoice"
            className="h-6 px-1.5 text-[11px] border-green-600 text-green-700 hover:text-green-800 dark:text-green-400"
            onClick={() => ctx.onUploadInvoice?.(r)}>
            <Paperclip className="mr-1 h-3 w-3" />
            Edit Inv
          </Button>
        ) : (
          <Button size="sm" variant="outline" title="Upload invoice"
            className="h-6 px-1.5 text-[11px] border-primary text-primary"
            onClick={() => ctx.onUploadInvoice?.(r)}>
            <Upload className="mr-1 h-3 w-3" />
            Upload Inv
          </Button>
        )
      ) : null;

      // Paid tab: the invoice button and the pencil.
      // ⚠️ MUST stay above the Approve / Reject fall-through below, like the branch after it.
      if (ctx.tab === PP_TABS.PAYMENTS_DONE) {
        if (!invoice) return edit ?? none;
        return (
          <div className="flex items-center gap-1">
            {invoice}
            {edit}
          </div>
        );
      }

      // Mixed-status tabs: nothing to approve or settle here, so the pencil is the
      // whole cell. ⚠️ These MUST stay above the Approve / Reject fall-through below.
      if (
        ctx.tab === PP_TABS.PAYMENTS_PENDING
        || ctx.tab === PP_TABS.ALL_PAYMENTS
      ) {
        return edit ?? none;
      }

      if (ctx.tab === PP_TABS.NEW_PAYMENTS) {
        // "Mark as Paid" (owner, 16 Sep — reverses the 15 Sep "Mark as Done" label).
        // ⚠️ THE LABEL IS NOT THE STATUS: it does NOT write `Paid`. It states that the
        // money went out, moving the row to Reconciliation Pending; the UTR / date /
        // proof are captured later on that tab, which is what actually settles it.
        //
        // A HELD payment shows "On Hold" in that slot instead: the server refuses to move it
        // out of Approved, so a live button there would only ever fail.
        //
        // An INELIGIBLE row (nowhere to send its money, #1464) shows Mark as Paid disabled, with the
        // reason on hover; the Paid to cell says it too.
        const held = isHeldQueueRow(r);
        const eligibility = rowEligibility(r.paid_to, r.expense_type);
        return (
          <div className="flex items-center gap-2">
            {held ? (
              <span title="On hold. Release the hold to mark it as paid."
                className="inline-flex h-7 w-[136px] items-center justify-center gap-1 rounded-md border border-orange-300 bg-orange-100 text-xs font-medium text-orange-800 dark:border-orange-800 dark:bg-orange-950/50 dark:text-orange-300">
                <CirclePause className="h-3.5 w-3.5" />
                On Hold
              </span>
            ) : eligibility.kind === "ineligible" ? (
              // A disabled button fires no pointer events, so the span carries the hover reason.
              <span title={eligibility.text} className="inline-flex cursor-not-allowed">
                <Button size="sm" className="h-7 bg-green-600 hover:bg-green-700" disabled
                  aria-label={`Mark as Paid: ${eligibility.text}`}>
                  <IndianRupee className="mr-1 h-3.5 w-3.5" />
                  Mark as Paid
                </Button>
              </span>
            ) : (
              <Button size="sm" className="h-7 bg-green-600 hover:bg-green-700"
                onClick={() => ctx.onRecordPayment?.(r)}>
                <IndianRupee className="mr-1 h-3.5 w-3.5" />
                Mark as Paid
              </Button>
            )}
            {ctx.onToggleHold && ctx.canHold?.(r) && (
              <TooltipProvider delayDuration={100}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Button variant="ghost" size="icon"
                      aria-label={held ? "Release hold" : "Hold payment"}
                      className={held
                        ? "h-7 w-7 text-green-700 hover:text-green-800"
                        : "h-7 w-7 text-orange-600 hover:text-orange-700"}
                      onClick={() => ctx.onToggleHold?.(r)}>
                      {held ? <CirclePlay className="h-4 w-4" /> : <CirclePause className="h-4 w-4" />}
                    </Button>
                  </TooltipTrigger>
                  <TooltipContent side="top">{held ? "Release hold" : "Hold payment"}</TooltipContent>
                </Tooltip>
              </TooltipProvider>
            )}
            {edit}
            {ctx.onDelete && (
              <Button variant="ghost" size="icon" aria-label="Delete"
                className="h-7 w-7 text-destructive hover:text-destructive/80"
                onClick={() => ctx.onDelete?.(r)}>
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
        );
      }

      // ⚠️ MUST stay above the Approve / Reject fall-through below, or this view-only tab
      // would render approval buttons on every row.
      if (ctx.tab === PP_TABS.PAYMENT_BY_ME) {
        const canDelete = !!ctx.onDelete && r.status === APPROVAL_STATUS.REJECTED;
        if (!invoice && !edit && !canDelete) return none;
        return (
          <div className="flex items-center gap-1">
            {invoice}
            {edit}
            {canDelete && (
              <Button variant="ghost" size="icon" aria-label="Delete"
                className="h-7 w-7 text-destructive hover:text-destructive/80"
                onClick={() => ctx.onDelete?.(r)}>
                <Trash2 className="h-4 w-4" />
              </Button>
            )}
          </div>
        );
      }

      if (ctx.tab === PP_TABS.RECONCILIATION_PENDING) {
        return (
          <div className="flex items-center gap-1">
            {/* Compact, like Upload Inv: at the default `sm` padding it was wider than the column and
                painted over Type. */}
            <Button size="sm" variant="outline"
              className="h-7 px-2 text-xs border-primary text-primary"
              onClick={() => ctx.onMarkReconciled?.(r)}>
              Mark Reconciled
            </Button>
            {ctx.onRevert && ctx.canRevert?.(r) && (
              <Button variant="ghost" size="icon" aria-label="Revert to Approved"
                title="Revert to Approved"
                className="h-7 w-7 text-amber-600 hover:text-amber-700"
                onClick={() => ctx.onRevert?.(r)}>
                <RotateCcw className="h-4 w-4" />
              </Button>
            )}
            {edit}
          </div>
        );
      }

      // Approve / Reject — the circled icons the screen has always used. A read-only viewer
      // (no `onApprove`) gets only the pencil, not two buttons that do nothing.
      return (
        <div className="flex items-center gap-1">
          {ctx.onApprove && (
            <Button variant="ghost" size="icon" aria-label="Approve"
              className="h-7 w-7 text-green-600 hover:text-green-700"
              onClick={() => ctx.onApprove?.(r)}>
              <CircleCheck className="h-5 w-5" />
            </Button>
          )}
          {ctx.onReject && (
            <Button variant="ghost" size="icon" aria-label="Reject"
              className="h-7 w-7 text-destructive hover:text-destructive/80"
              onClick={() => ctx.onReject?.(r)}>
              <CircleX className="h-5 w-5" />
            </Button>
          )}
          {edit}
          {!ctx.onApprove && !ctx.onReject && !edit && none}
        </div>
      );
    },
  }),

  // The only column unification adds. Faceted, so the queue narrows to one ledger — or,
  // for payments, to PO or SR. The registry key stays `source`; the column id is the
  // server field it filters and sorts on (see the id note on `against` below).
  source: () => ({
    id: "source_type",
    accessorKey: "source_type",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Type" />,
    // An expense's type sits under its pill (owner, 2026-10-31), beside the filter that picks it; it used to
    // be the Against cell's second line.
    cell: ({ row }) => (
      <span className="block min-w-0">
        <span className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-1">
          <TypeChip type={row.original.source_type} />
          <GstPaymentTag payment={row.original} />
          <ReimbursementTag row={row.original} />
        </span>
        {row.original.expense_type && (
          <span className="mt-0.5 block truncate text-[10px] font-medium text-muted-foreground" title={row.original.expense_type}>
            {row.original.expense_type}
          </span>
        )}
      </span>
    ),
    // Sized for the longest label, "Non Project Expense", rendered as a pill; a tag (GST, Reimbursement)
    // wraps onto the next line beside it.
    size: 158,
    meta: { exportHeaderName: "Type", exportValue: (r: ApprovalQueueRow) => TYPE_LABEL[r.source_type] ?? r.source_type },
  }),

  against: (ctx) => ({
    // ⚠️ THE ColumnDef `id` MUST BE THE SERVER FIELD NAME, not the registry key.
    // The table builds `order_by` from the column id, keys faceted filters by it,
    // and `dateFilterColumns` matches on it. An id of "against" made the Against
    // header's sort send `order_by=against`, which the endpoint does not recognise
    // — so it silently fell back to the default sort and the header did nothing.
    id: "against_primary",
    accessorKey: "against_primary",
    // The identity column on every row — the widest content in the table, and the
    // one thing that tells an approver WHAT they are approving. Gets the most.
    // 285 left a visible gap on payment rows — a PO number is ~150px. Trimmed;
    // long descriptions still truncate, with the full text one hover away.
    header: ({ column }) => <DataTableColumnHeader column={column} title="Against" />,
    size: 232,
    cell: ({ row }) => {
      const r = row.original;
      const isPayment = r.source === "Vendor Payment";
      // ⚠️ SPANS, NOT DIVS. On a payment row this whole block becomes the child of
      // the popover's <button> trigger, and a <div> inside a <button> is invalid
      // markup — React warns on every one of the 50 rows a page renders.
      // An expense's description wraps over up to two lines (owner, 2026-10-31); the type moved to the Type
      // cell. Still its FIRST line only: what follows a line break is bank details, kept for the hover.
      const body = (
        <span className="block min-w-0">
          <span className={isPayment ? "block max-w-[215px] truncate font-mono text-xs" : "max-w-[215px] line-clamp-2 break-words font-medium"} title={isPayment ? r.against_primary : undefined}>
            {isPayment ? r.against_primary : descriptionFirstLine(r.against_primary)}
          </span>
        </span>
      );
      // A payment row IS a PO/WO number, so the whole cell opens that document's
      // card. An expense row has no parent document — it keeps the hover that
      // shows the untrimmed description, which is the only "more" it has.
      if (isPayment) {
        const documentCard = r.document_name ? (
          <DocumentDetailPopover
            docName={r.document_name}
            docType={r.document_type}
            vendorLabel={r.vendor ? ctx.vendorLabels.get(r.vendor) : undefined}
            projectId={r.project || undefined}
            projectLabel={r.project ? ctx.projectLabels.get(r.project) : undefined}
          >
            {body}
          </DocumentDetailPopover>
        ) : body;
        // The cheque chip on the two approval tabs (spec #1407), so an approver knows a payment is a
        // cheque before approving it. ⚠️ ITS OWN LINE, OUTSIDE THE DOCUMENT CARD'S TRIGGER: the chip
        // is a button, and a button inside the trigger's button is invalid markup.
        const chip = CHEQUE_CHIP_UNDER_AGAINST.has(ctx.tab) && showsChequeChip(r) ? (
          <span className="mt-0.5 block">
            <ChequeChip cheque={r.cheque} chequeNo={r.cheque_no} status={r.cheque_status} credit={!!r.credit_payment_cheque} />
          </span>
        ) : null;
        // Its own line too, outside the document card's trigger: a link inside the trigger's button is invalid.
        const orderHref = ctx.linkOrderPage ? orderPageHref(r.document_name, r.document_type) : null;
        const orderLink = orderHref ? (
          <Link to={orderHref} className="mt-0.5 block text-[11px] text-primary underline underline-offset-2">
            {r.document_type === "Service Requests" ? "Open WO" : "Open PO"}
          </Link>
        ) : null;
        if (r.bank_line_count <= 0 && !chip && !orderLink) return documentCard;
        // A payment bank lines settle gets the same Bank lines card as an expense — on its OWN
        // trigger line, because the PO / WO number already opens the document's card. For a
        // payment a part payment split, the count and the card are the whole request's.
        return (
          <span className="block min-w-0">
            {documentCard}
            {r.bank_line_count > 0 && (
              <ExpenseBankLinesPopover
                doctype={r.doctype}
                name={r.name}
                subtitle={r.document_name || undefined}
                status={r.status}
                lineCount={r.bank_line_count}
              >
                <span className="text-[10px] text-muted-foreground">
                  {r.bank_line_count} bank {r.bank_line_count === 1 ? "line" : "lines"}
                </span>
              </ExpenseBankLinesPopover>
            )}
            {chip}
            {orderLink}
          </span>
        );
      }
      // An expense several bank lines settled opens its Bank lines card instead (#1303,
      // ADR-0027 R5) — the same click-to-open shape a payment row already has, answering the
      // question this row actually raises: why is it still Reconciliation Pending?
      //
      // ⚠️ THE HOVER IS NOT LOST, IT MOVES INSIDE — and it moves WHOLE. The card carries the same
      // two things this hover shows, `against_full` with its line breaks and `comment_text`, so
      // the bank details a third of expense descriptions carry are still one click away.
      //
      // ⚠️ GATED ON `bank_line_count`, NEVER ON THE STATUS. An expense no line has reached shows
      // no trigger at all, so nobody opens a card to be told it is empty.
      if (r.bank_line_count > 0) {
        return (
          <ExpenseBankLinesPopover
            doctype={r.doctype}
            name={r.name}
            subtitle={r.expense_type}
            description={r.against_full || r.against_primary}
            comment={r.comment_text}
            status={r.status}
            lineCount={r.bank_line_count}
          >
            {body}
          </ExpenseBankLinesPopover>
        );
      }
      // Everything trimmed off is one hover away — nothing is lost.
      if (!r.against_full) return body;
      return (
        <HoverCard>
          <HoverCardTrigger asChild><div className="cursor-help">{body}</div></HoverCardTrigger>
          <HoverCardContent className="w-auto max-w-sm p-2 text-xs">
            <p className="whitespace-pre-wrap">{r.against_full}</p>
            {/* The comment lives here, not in the column: it is free text and is
                often an abbreviation only its author can read. */}
            {r.comment_text && (
              <p className="mt-2 border-t pt-2 text-muted-foreground">{r.comment_text}</p>
            )}
          </HoverCardContent>
        </HoverCard>
      );
    },
    meta: {
      exportHeaderName: "Against",
      exportValue: (r: ApprovalQueueRow) => r.against_full || r.against_primary,
    },
  }),

  // One column, not two: the age sub-line makes a separate Waiting column
  // unnecessary. Anything past 30 days reads red — and since the queues now open
  // NEWEST-first (owner, 2026-09-16), that red age IS how a long-waiting row is
  // found, rather than it sitting at the top by default.
  requested_on: (ctx) => ({
    // Same rule: the id is `creation`, the field the union exposes — that is what
    // makes both the sort AND the date filter on this column reach the server.
    id: "creation",
    accessorKey: "creation",
    // 118 is not slack: "15-Sept-2026" measures 126px with cell padding, and the
    // dd-MMM-yyyy format is a house rule. This is the column at its minimum.
    header: ({ column }) => <DataTableColumnHeader column={column} title="Req. On" />,
    size: 118,
    cell: ({ row }) => {
      const r = row.original;
      const days = daysSince(r.creation);
      const unseen = ctx.isUnseen?.(r) ?? false;
      return (
        <div
          className="relative whitespace-nowrap"
          role={unseen ? "button" : undefined}
          tabIndex={unseen ? 0 : undefined}
          onClick={unseen ? () => ctx.onSeen?.(r) : undefined}
        >
          {unseen && (
            <span className="absolute -left-4 top-1.5 h-2 w-2 animate-pulse rounded-full bg-red-500" />
          )}
          <div>{formatDate(r.creation)}</div>
          {days !== null && (
            <div className={`text-[10px] ${days > 30 ? "text-red-600" : "text-muted-foreground"}`}>
              {days} days
            </div>
          )}
        </div>
      );
    },
    meta: { exportHeaderName: "Requested On", exportValue: (r: ApprovalQueueRow) => formatDate(r.creation) },
  }),

  vendor: (ctx) => ({
    id: "vendor",
    accessorKey: "vendor",
    // Starved at 180: real vendor names measure up to 431px. Still truncates, but
    // far fewer rows lose their name.
    header: ({ column }) => <DataTableColumnHeader column={column} title="Vendor" />,
    size: 205,
    cell: ({ row }) => {
      const v = row.original.vendor;
      // Blank on every non-project expense, and on 99.4% of project expenses.
      if (!v) return <Blank />;
      const label = ctx.vendorLabels.get(v) || v;
      return (
        <VendorDetailPopover vendorId={v} vendorLabel={label}>
          <span className="block max-w-[190px] truncate" title={label}>{label}</span>
        </VendorDetailPopover>
      );
    },
    meta: {
      exportHeaderName: "Vendor",
      exportValue: (r: ApprovalQueueRow) => (r.vendor ? ctx.vendorLabels.get(r.vendor) || r.vendor : ""),
    },
  }),

  // Where the row's money goes (#1431, #1438, approved mockup screen 11): the row's own pay-to
  // account, copied when it was raised, or why there is none. An unpaid PO / WO payment whose vendor's
  // account changed since, or that has none, says it will be paid into the vendor's current account,
  // naming the old one (#1463): a paid row shows its own account read-only, the one its money went into.
  paid_to: () => ({
    id: "paid_to",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Paid to" />,
    size: 230,
    enableSorting: false,
    cell: ({ row }) => {
      const cell = paidToCell(row.original.paid_to, row.original.expense_type, row.original.status);
      return (
        <div className="max-w-[220px]">
          <span className="flex items-center gap-1.5">
            <span
              className={cn(
                // The switch notice wraps so it reads whole; a holder name stays on one line.
                cell.tone === "vendor_account" ? "font-medium leading-snug text-blue-700" : "truncate",
                cell.tone === "no_account" && "text-amber-700",
                cell.tone === "payment_no_account" && "text-red-700",
              )}
              title={cell.title}
            >
              {cell.title}
            </span>
          </span>
          <span className="block text-xs font-normal tabular-nums text-muted-foreground" title={cell.detail}>
            {cell.detail}
          </span>
        </div>
      );
    },
    meta: {
      exportHeaderName: "Paid To",
      exportValue: (r: ApprovalQueueRow) => paidToExportText(r.paid_to, r.expense_type, r.status),
    },
  }),

  project: (ctx) => ({
    id: "project",
    accessorKey: "project",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Project" />,
    size: 175,
    cell: ({ row }) => {
      const p = row.original.project;
      // Non-project expenses are company-wide by definition — the blank IS the value.
      if (!p) return <Blank />;
      const label = ctx.projectLabels.get(p) || p;
      return (
        <ProjectDetailPopover projectId={p} projectLabel={label}>
          <span className="block max-w-[160px] truncate" title={label}>{label}</span>
        </ProjectDetailPopover>
      );
    },
    meta: {
      exportHeaderName: "Project",
      exportValue: (r: ApprovalQueueRow) => (r.project ? ctx.projectLabels.get(r.project) || r.project : ""),
    },
  }),

  amount: (ctx) => ({
    id: "amount",
    // Sorts and filters on the full bill it shows (#1541, story 60), not the stored, TDS-cut amount.
    accessorFn: (r: ApprovalQueueRow) => r.requested_amount ?? r.amount,
    // `ml-auto`: the table wraps every header in a flex row, so only a margin pushes this one to the right
    // edge (`justify-end` alone moved nothing). `mr-1` lines the sort icon up with the figures' `pr-2`.
    header: ({ column }) => <DataTableColumnHeader column={column} title="Req. Amount" className="ml-auto mr-1 justify-end" />,
    // 128, not 112: "Req. Amount" plus the sort control needs the extra 16px, and
    // a clipped header on a money column reads as a different column.
    size: 128,
    cell: ({ row }) => {
      const r = row.original;
      // A row bank lines cover only part of says so right here, not only inside the Bank lines
      // card — on any ledger. `null` (nothing linked, or fully covered) renders the plain figure.
      const part = partReconciled({
        amount: r.amount,
        linked_total: r.linked_amount,
        line_count: r.bank_line_count,
        remaining: r.remaining_amount,
      });
      // The full bill, whatever the status (#1541): an approved payment's stored amount is already cut
      // by its TDS, so what is paid is said under it. An Office Rent expense's Bill / Rent / GST / TDS / Landlord gets (#1527):
      // forecast while it waits, the stored record after; every other row draws nothing for it.
      const requested = r.requested_amount ?? r.amount;
      const tds = shownExpenseTds({ type: r.expense_type, amount: r.amount, status: r.status, withheld: r.withheld_tds });
      const figure = (
        <div className="pr-2 text-right tabular-nums">
          <div className="font-medium">{formatToRoundedIndianRupee(requested)}</div>
          {requested !== r.amount && (
            <div className="text-[10px] leading-tight text-muted-foreground">
              To be paid {formatToRoundedIndianRupee(r.amount)}
            </div>
          )}
          <ExpenseTdsBreakdown shown={tds} />
          {part && (
            <div className="text-[10px] leading-tight">
              <div className="text-green-700">{part.reconciled} reconciled</div>
              <div className="text-orange-600">{part.pending} pending</div>
            </div>
          )}
        </div>
      );
      // WO/PO Value, Total Paid and Payable Against Delivery used to be three
      // separate columns. They are meaningless on an expense row, so rather than
      // three permanently blank columns they live here — context one hover away.
      const isPayment = r.source === "Vendor Payment";
      if (!isPayment || !r.document_name || !ctx.getDocumentTotal) return figure;
      const total = ctx.getDocumentTotal(r.document_name, r.document_type);
      const paid = ctx.getAmountPaid?.(r.document_name, r.document_type) ?? 0;
      const delivered = ctx.getPoAmountDelivered?.(r.document_name, r.document_type) ?? 0;
      const isPO = r.document_type === "Procurement Orders";
      return (
        <HoverCard>
          <HoverCardTrigger asChild><div className="cursor-help">{figure}</div></HoverCardTrigger>
          <HoverCardContent className="w-auto p-2 text-xs">
            <div className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1 tabular-nums">
              <span className="text-muted-foreground">{isPO ? "PO Value" : "WO Value"}</span>
              <span className="text-right">{formatToRoundedIndianRupee(total)}</span>
              <span className="text-muted-foreground">Total Paid</span>
              <span className="text-right">{formatToRoundedIndianRupee(paid)}</span>
              {/* Delivery only means something for a PO — an SR has no delivered value. */}
              <span className="text-muted-foreground">Payable Against Delivery</span>
              <span className="text-right">{isPO ? formatToRoundedIndianRupee(delivered) : "N/A"}</span>
            </div>
          </HoverCardContent>
        </HoverCard>
      );
    },
    meta: { exportHeaderName: "Req. Amount", exportValue: (r: ApprovalQueueRow) => r.requested_amount ?? r.amount },
  }),

  // What your click DOES: finish the approval, or forward it to the CEO. Without
  // it an approver cannot tell a 40,000 row (theirs) from a 60,000 one (the CEO's).
  tier: () => ({
    id: "tier",
    accessorKey: "tier",
    // NOT sortable: tier is derived per row in Python from the cast amount, so
    // there is no column in the union to ORDER BY. Offering the control would
    // give a header that appears to work and silently does nothing — sort by
    // Amount instead, which is the same ordering.
    enableSorting: false,
    header: ({ column }) => <DataTableColumnHeader column={column} title="Tier" />,
    size: 68,
    cell: ({ row }) => <TierChip tier={row.original.tier} />,
    meta: { exportHeaderName: "Tier", exportValue: (r: ApprovalQueueRow) => TIER_LABEL[r.tier] },
  }),

  raised_by: (ctx) => ({
    id: "raised_by",
    accessorKey: "raised_by",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Raised by" />,
    size: 140,
    cell: ({ row }) => {
      const who = row.original.raised_by;
      // Falls back to the email when the user has no Nirmaan Users row — an email
      // is still an answer; a blank would not be.
      return <span className="block max-w-[125px] truncate" title={who}>{ctx.userLabels?.get(who) || who}</span>;
    },
    meta: {
      exportHeaderName: "Raised By",
      exportValue: (r: ApprovalQueueRow) => ctx.userLabels?.get(r.raised_by) || r.raised_by,
    },
  }),

  approved_on: () => dateCol("approved_on", "approved_on", "Approved on"),
  paid_on: () => dateCol("paid_on", "paid_on", "Paid on"),

  // A blank `reconciled_on` is what marks the 10,840 pre-change rows as
  // grandfathered, forever distinguishable from something genuinely reconciled —
  // at no migration cost.
  reconciled_on: () => ({
    id: "reconciled_on",
    accessorKey: "reconciled_on",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Reconciled on" />,
    size: 130,
    enableSorting: false,
    cell: ({ row }) => {
      const r = row.original;
      if (r.reconciled_on) return <span className="whitespace-nowrap">{formatDate(r.reconciled_on)}</span>;
      // An internal transfer never appears on a bank statement, so it could never
      // be reconciled — it is Paid by construction, not grandfathered.
      const internal = r.utr_ref?.startsWith("PO/");
      return (
        <span className="text-[10px] italic text-muted-foreground">
          {internal ? "internal transfer" : "grandfathered"}
        </span>
      );
    },
    meta: { exportHeaderName: "Reconciled On", exportValue: (r: ApprovalQueueRow) => r.reconciled_on || "" },
  }),

  utr_ref: () => ({
    id: "utr_ref",
    accessorKey: "utr_ref",
    header: ({ column }) => <DataTableColumnHeader column={column} title="UTR / Ref" />,
    // Wide enough for a whole cheque chip ("Cheque 004521 · Issued").
    size: 200,
    // A cheque payment shows its cheque chip (spec #1407), which opens the Cheque; once reconciled,
    // its UTR sits under the chip. An Online payment shows its UTR as before.
    cell: ({ row }) => {
      const r = row.original;
      if (!showsChequeChip(r)) {
        return r.utr_ref
          ? <TruncatedText text={r.utr_ref} className="max-w-[9rem] font-mono text-[11px]" />
          : <Blank />;
      }
      return (
        <span className="block min-w-0">
          <ChequeChip cheque={r.cheque} chequeNo={r.cheque_no} status={r.cheque_status} credit={!!r.credit_payment_cheque} />
          {r.utr_ref && (
            <TruncatedText text={r.utr_ref} className="mt-0.5 block max-w-[9rem] font-mono text-[10px] text-muted-foreground" />
          )}
        </span>
      );
    },
    meta: {
      exportHeaderName: "UTR / Ref",
      exportValue: (r: ApprovalQueueRow) => utrOrChequeText(r),
    },
  }),

  // The statement the row was reconciled from (owner, 2026-11-06). Faceted (`useApprovalFacets`), not sorted:
  // the server sorts only on `SORTABLE`. "Unknown" is a real value, for the filter; the cell shows "—".
  payment_source: () => ({
    id: "payment_source",
    accessorKey: "payment_source",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Payment Source" />,
    size: 160,
    enableSorting: false,
    cell: ({ row }) => {
      const source = row.original.payment_source;
      return source && source !== PAYMENT_SOURCE_NONE
        ? <span className="block max-w-[150px] truncate" title={source}>{source}</span>
        : <Blank />;
    },
    meta: { exportHeaderName: "Payment Source", exportValue: (r: ApprovalQueueRow) => r.payment_source || "" },
  }),

  proof: () => ({
    id: "proof",
    accessorKey: "proof",
    header: "Proof",
    size: 70,
    enableSorting: false,
    cell: ({ row }) =>
      row.original.has_proof ? (
        <a href={`${SITEURL}${row.original.proof}`} target="_blank" rel="noreferrer"
          aria-label="Open payment proof" className="text-primary">
          <Paperclip className="h-3.5 w-3.5" />
        </a>
      ) : <Blank />,
    meta: { exportHeaderName: "Proof", exportValue: (r: ApprovalQueueRow) => (r.has_proof ? "yes" : "") },
  }),

  // All Payments only (#1648, spec #1637): an Expense's latest bill (the Expense's `invoice_attachment`, its latest
  // Expense bill's mirror) and that bill's Bill check. A PO / WO payment row leaves both empty, not "—": one
  // payment can cover many invoices, and "—" in Bill check means an Expense with no Expense bill.
  invoice: () => ({
    id: "invoice",
    header: "Invoice",
    size: 70,
    enableSorting: false,
    cell: ({ row }) => {
      const r = row.original;
      if (hasNoSingleBill(r)) return null;
      return r.has_invoice ? (
        <a href={`${SITEURL}${r.invoice}`} target="_blank" rel="noreferrer"
          aria-label="Open invoice" title="Open invoice" className="text-primary">
          <Paperclip className="h-3.5 w-3.5" />
        </a>
      ) : <Blank />;
    },
    meta: { exportHeaderName: "Invoice", exportValue: (r: ApprovalQueueRow) => r.invoice || "" },
  }),

  bill_check: () => ({
    id: "bill_check",
    header: "Bill check",
    size: 130,
    enableSorting: false,
    cell: ({ row }) => (hasNoSingleBill(row.original) ? null : <ExpenseBillCheckCell row={row.original} />),
    meta: {
      exportHeaderName: "Bill check",
      exportValue: (r: ApprovalQueueRow) => (hasNoSingleBill(r) ? "" : expenseListBillCheckText(r)),
    },
  }),

  // Project Expenses only — 99.5% filled, and that ledger's stand-in for Vendor.
  payment_by: () => ({
    id: "payment_by",
    accessorKey: "payment_by",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Payment by" />,
    size: 140,
    cell: ({ row }) => (row.original.payment_by ? <span className="block max-w-[130px] truncate" title={row.original.payment_by}>{row.original.payment_by}</span> : <Blank />),
    meta: { exportHeaderName: "Payment By", exportValue: (r: ApprovalQueueRow) => r.payment_by },
  }),

  // Why a PO / WO payment was rejected (2026-11-12): the 30-day rule's reason or the one the rejecter typed.
  // "—" on every row with none (any other status, an expense, a reject from before the field). Two lines,
  // the whole text one hover away.
  rejection_reason: () => ({
    id: "rejection_reason",
    accessorKey: "rejection_reason",
    header: "Reason",
    size: 220,
    enableSorting: false,
    cell: ({ row }) => {
      // Shown only while the payment is Rejected (`rejectionReasonText`), as on the PO / WO page.
      const reason = rejectionReasonText(row.original);
      if (!reason) return <Blank />;
      return (
        <span className="line-clamp-2 max-w-[210px] break-words text-xs text-muted-foreground" title={reason}>
          {reason}
        </span>
      );
    },
    meta: { exportHeaderName: "Rejection Reason", exportValue: (r: ApprovalQueueRow) => rejectionReasonText(r) ?? "" },
  }),

  // "Payment Raised By Me → Rejected": when the row was rejected. Its id is the union's `modified` (what the
  // sort sends): nothing changes a Rejected payment after the reject but a delete.
  rejected_on: () => ({ ...dateCol("rejected_on", "modified", "Rejected on"), id: "modified" }),

  // All tab only — the only tab where status varies. On a single-status tab it is
  // one word repeated down the page.
  status: () => ({
    id: "status",
    accessorKey: "status",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Status" />,
    size: 170,
    cell: ({ row }) => (
      <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[9px] whitespace-nowrap">
        {row.original.status}
      </span>
    ),
    meta: { exportHeaderName: "Status", exportValue: (r: ApprovalQueueRow) => r.status },
  }),

  // CEO tab only: the two figures that decide a large payment, in the slots `tier`
  // would have wasted. Wired to the row's project once the rollup hook lands.
  // ⚠️ THESE TWO READ IN LAKHS, UNLIKE EVERY OTHER MONEY COLUMN ON THE SCREEN.
  // They are PROJECT-scale figures sitting beside a PAYMENT-scale one: a project value
  // runs to eight digits where the Amount beside it runs to five or six, so in full
  // rupees the eye cannot tell 1,00,92,552 from 10,09,255 at a glance — and on the CEO
  // tab those two columns exist precisely to be compared against Amount.
  //
  // `formatToApproxLakhs` is the EXISTING app convention for exactly this, not a new
  // one: the Projects list already renders its own project value and cashflow gap
  // through it. Matching it means the same project reads the same on both screens.
  //
  // The EXPORT is deliberately NOT changed — `approvalExportColumns.ts` writes these
  // as raw rupees, so one CSV never mixes two money units and the column still sums.
  project_value: (ctx) => ({
    id: "project_value",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Project Value" className="justify-end" />,
    size: 130,
    enableSorting: false,
    cell: ({ row }) => {
      // A non-project expense has no project, so the blank is the true value.
      if (!row.original.project || !ctx.getProjectValue) return <div className="pr-2 text-right"><Blank /></div>;
      return (
        <div className="pr-2 text-right tabular-nums">
          {formatToApproxLakhs(ctx.getProjectValue(row.original.project))}
        </div>
      );
    },
  }),

  cashflow_gap: (ctx) => ({
    id: "cashflow_gap",
    header: ({ column }) => <DataTableColumnHeader column={column} title="Cashflow Gap" className="justify-end" />,
    size: 130,
    enableSorting: false,
    cell: ({ row }) => {
      if (!row.original.project || !ctx.getProjectCashflowGap) return <div className="pr-2 text-right"><Blank /></div>;
      const gap = ctx.getProjectCashflowGap(row.original.project);
      // Same colour rule as the Projects list: a positive gap (outflow beats inflow) is red.
      return (
        <div className={`pr-2 text-right tabular-nums ${gap > 0 ? "text-red-600" : "text-green-600"}`}>
          {formatToApproxLakhs(gap)}
        </div>
      );
    },
  }),
};

/** The tab's id array, mapped over the registry. The array is the order. */
export const buildApprovalColumns = (
  ids: ApprovalColumnId[],
  ctx: ApprovalColumnCtx,
): ColumnDef<ApprovalQueueRow>[] => ids.map((id) => REGISTRY[id](ctx));

export const APPROVAL_COLUMN_IDS = Object.keys(REGISTRY) as ApprovalColumnId[];
