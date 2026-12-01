import {
  AlertDialog, AlertDialogContent, AlertDialogHeader,
  AlertDialogTitle, AlertDialogCancel
} from "@/components/ui/alert-dialog";
import { Button }     from "@/components/ui/button";
import { Input }      from "@/components/ui/input";
import { Label }      from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radiogroup";
import { toast }      from "@/components/ui/use-toast";
import { TailSpin }   from "react-loader-spinner";
import { useState, useMemo } from "react";
import { parseNumber } from "@/utils/parseNumber";
import { useDialogStore } from "@/zustand/useDialogStore";
import { useRequestPayment } from "../hooks/useRequestPayment";
import formatToIndianRupee from "@/utils/FormatPrice";
import { useCEOHoldGuard } from "@/hooks/useCEOHoldGuard";
import { RequestPayToAccount } from "@/components/payees/RequestPayToAccount";
import { useVendorPayeeGate } from "@/components/payees/vendorPayeeAccount";
import { useDuplicateChequeOf } from "@/components/cheques/useExistingCheque";
import { useRefreshPoChequesCard } from "@/components/cheques/useRefreshPoChequesCard";
import { PaymentModeFields } from "../components/PaymentModeFields";
import { PaymentSummaryBlock, usePaymentSummary } from "../components/PaymentSummaryBlock";
import {
  invoiceCheckBlock, invoiceCheckLine, NEGATIVE_WORK_ORDER_PAYMENT, PayFor, payForCap,
} from "../components/paymentSummaryView";
import { PayForChoice } from "../components/PayForChoice";
import { raiserLandingNote, raiserLevelOf, TIER_L2_ABOVE } from "@/utils/approvalTiers";
import { CEO_AUTHORIZED_USER } from "@/constants/ceoHold";
import { useUserData } from "@/hooks/useUserData";
import { useTdsForecast } from "../hooks/useTdsForecast";
import { serverRefusalText } from "@/utils/frappeErrorText";
import {
  chequeAmountHint, chequeAmountMustMatch, chequeModeOffered, EMPTY_PAYMENT_MODE, isPaymentModeComplete,
  paymentModeArgs, PAYMENT_MODE_CHEQUE, PaymentModeValue,
} from "../paymentMode";
import { chequeTdsChoiceOffered, requestPreviewLines, toTdsForecast, withCompanyBearingTds } from "../tdsPreview";
import { TDS_BORNE_BY } from "@/types/NirmaanStack/PaymentTDSDeduction";
import { useGstRequestActions } from "../hooks/useGstPaymentRequests";

interface Props {
  totalIncGST : number;
  totalExGST  : number;
  paid        : number;
  pending     : number;
  gst         : boolean;
  docType     : "Procurement Orders" | "Service Requests";
  docName     : string;
  project     : string;
  vendor      : string;
  onSuccess   ?: () => void;
}
/** How the amount is picked: the radio options below. */
const AMOUNT_MODES = ["custom", "percentage", "full", "exGST", "due"] as const;
type AmountMode = typeof AMOUNT_MODES[number];

export default function RequestPaymentDialog(p:Props){
  const { requestPaymentDialog:open, toggleRequestPaymentDialog:toggle } = useDialogStore();

  /* Where the payment will land when the raiser already holds an approval (owner, 2026-09-21).
     The server decides; this only says so before the request is made. */
  const { role, user_id } = useUserData();

  /* CEO Hold guard */
  const { isCEOHold, showBlockedToast } = useCEOHoldGuard(p.project);

  /* A PO or Work Order payment is paid into the vendor's Payee: no Payee, no request. */
  const { payeeBlocked, showPayeeBlockedToast } = useVendorPayeeGate(open ? p.vendor : undefined);

  /* local state */
  const [mode,setMode] = useState<AmountMode>("custom");
  const [custom,setCustom] = useState("");
  const [perc,setPerc]     = useState("");
  const [warn,setWarn]     = useState("");
  const [payMode,setPayMode] = useState<PaymentModeValue>(EMPTY_PAYMENT_MODE);
  const duplicateOf = useDuplicateChequeOf(payMode);
  const [payFor,setPayFor] = useState<PayFor>("base");

  /* Where this WO's money already stands (owner, 2026-09-21). WO only: the PO page requests
     through its payment terms, and this dialog's PO path has no live trigger. */
  const isWO = p.docType === "Service Requests";
  const { summary, isLoading: summaryLoading, error: summaryError } = usePaymentSummary(
    open && isWO ? p.docType : null,
    open && isWO ? p.docName : null
  );

  /* A GST-on Work Order pays Base or GST, never a mix (ADR-0030). Each part has its own cap,
     read from the summary's `limit.caps` -- the server's Work Order payment limit, never re-derived
     here. Full / % / Due all measure against the chosen part's cap (story 25: after a 40,000 base
     payment, Full (Base) offers 60,000); nothing can be confirmed until the limit has loaded,
     because there is no local figure to fall back on. */
  const gstWO = isWO && p.gst;
  const limit = summary?.limit;
  const cap = useMemo(()=> (gstWO && limit ? payForCap(limit, payFor) : null), [gstWO, limit, payFor]);
  const gstPayment = gstWO && payFor === "gst";
  /* Every GST payment is sent to the Accountant first, as a GST Payment Request approved in GST Requests
     (`services/gst_payment_requests`), an Accountant's or Admin's own too: no payment exists until then. Online only. */
  const toAccountant = gstPayment;
  /* The invoice check (#1488): after a first payment, a new one waits for approved invoices to catch
     up, unless the viewer is an L1 approver or the CEO. The server's verdict, shown as given. */
  const invoiceCheck = isWO ? limit?.invoice_check : undefined;
  const invoiceBlock = invoiceCheck ? invoiceCheckBlock(invoiceCheck) : null;

  const payable = gstWO ? (cap?.max ?? 0) : p.totalIncGST;

  // ⚠️ ONE BALANCE: on a Work Order, "Due", the cap warning and the block's "Left after this
  // payment" all read the server's figures, and nothing can be confirmed until they have loaded.
  // They count each payment gross of the TDS withheld from it (read off each deduction's
  // `borne_by`) and a Rejected payment not yet deleted -- as the server's cap does, so a request the
  // server would refuse is refused here first. There is no local Work Order figure to fall back on:
  // the page cannot add the withheld tax back itself, because `Payment TDS Deduction` is refused to
  // everyone but the accountants (#1451). `p.paid` / `p.pending` (net) only say whether payments
  // exist; the local balance below is the PO path's.
  const localMax = payable - p.paid - p.pending;
  const balanceLoaded = !isWO || !!summary;
  const max = useMemo(
    ()=> (gstWO ? (cap?.max ?? 0) : isWO ? (summary?.left ?? 0) : localMax),
    [gstWO, cap?.max, isWO, summary, localMax]
  );
  const amount = useMemo(()=>{
    switch(mode){
      case "full"   : return payable;
      case "exGST"  : return p.totalExGST;
      case "due"    : return max;
      case "percentage": return (payable*parseNumber(perc))/100;
      default       : return parseNumber(custom);
    }
  },[mode,custom,perc,max,payable,p]);

  useMemo(()=>{
    if(isWO && amount<0)
      setWarn(NEGATIVE_WORK_ORDER_PAYMENT);
    else if(invoiceBlock)
      setWarn(invoiceBlock);
    else if(cap && amount>max+1e-6)
      setWarn(`Request exceeds ${cap.capLabel} ${formatToIndianRupee(max)}`);
    else if(!gstWO && balanceLoaded && amount>max+1e-6)
      setWarn(`Request exceeds balance ${formatToIndianRupee(max)}`);
    else setWarn("");
  },[amount,max,cap,gstWO,balanceLoaded,isWO,invoiceBlock]);

  /* The TDS approval will withhold, as the server works it out (#1541): the line under "Requesting",
     and the figure a cheque is written for (after TDS). Asked only while the dialog is open on a Work
     Order: the dialog is mounted on every PO / WO page, and a PO payment is never taxed. */
  const isCheque = payMode.mode === PAYMENT_MODE_CHEQUE;
  const { forecast: serverForecast, cutNow, isLoading: tdsLoading, failed: tdsFailed, retry: retryTds } = useTdsForecast(
    open && isWO ? p.docName : null, amount, gstPayment, isCheque ? parseNumber(payMode.amount) : undefined
  );
  /* A Work Order cheque is written for "Write the cheque for" or not requested at all (ADR-0035 Amendment D,
     rule 1): approval takes the TDS from the cheque. Held while the rate is still loading, as the figure is. */
  const mustMatch = !toAccountant && isCheque && chequeAmountMustMatch(p.docType);
  /* Who bears a TDS the vendor would: the requester may choose the company, and the cheque is then written for
     the whole amount. Every figure below reads the chosen forecast, so the box, the line and the check agree. */
  const tdsChoice = chequeTdsChoiceOffered(mustMatch, serverForecast);
  const companyChosen = tdsChoice && !!payMode.tds_by_company;
  const shownForecast = withCompanyBearingTds(serverForecast, companyChosen);
  const tds = toTdsForecast(shownForecast);
  const companyBorne = shownForecast?.borne_by === TDS_BORNE_BY.COMPANY;
  const previewLines = requestPreviewLines(shownForecast, cutNow);
  const chequeMismatch = mustMatch && (tdsLoading || tdsFailed || chequeAmountHint(payMode.amount, amount, tds, { wholeExact: true }) !== null);

  const { trigger, isMutating } = useRequestPayment();
  const refreshChequesCard = useRefreshPoChequesCard();
  const { requestGst, busy: sendingGst } = useGstRequestActions();

  const submit = async ()=>{
    if (isCEOHold) {
      showBlockedToast();
      return;
    }
    if (payeeBlocked) {
      showPayeeBlockedToast();
      return;
    }
    try{
      if (toAccountant) {
        await requestGst(p.docName, amount);
      } else {
        await trigger({
          doctype:p.docType, docname:p.docName, amount, ...paymentModeArgs(payMode),
          ...(companyChosen ? { tds_by_company: 1 as const } : {}),
          ...(isWO ? { is_gst_payment: gstPayment ? 1 : 0 } : {}),
        });
      }
      // A cheque request made the page's cheque: show it in the cheques card at once.
      if (!toAccountant && isCheque) refreshChequesCard(p.docName);
      toggle(); setCustom(""); setPerc(""); setPayMode(EMPTY_PAYMENT_MODE); setPayFor("base");
      toast({title:"Success",description:toAccountant ? "GST payment request sent to Accountant" : "Payment request created",variant:"success"});
      p.onSuccess?.();
    }catch(e: unknown){
      // The server's own refusal (`frappe.throw`), read by the one typed accessor (F2).
      const err = serverRefusalText(e);
      if(err) {
        setWarn(err)
      }
      toast({title:"Error",description:err ?? "Failed",variant:"destructive"});
    }
  };

  /* ---------- UI ---------- */
  return (
  <AlertDialog open={open} onOpenChange={toggle}>
    <AlertDialogContent className="max-w-md max-h-[90vh] overflow-y-auto">
      <AlertDialogHeader><AlertDialogTitle className="text-center">
         Request Payment
      </AlertDialogTitle></AlertDialogHeader>

      {isWO && (summary || summaryLoading) &&
        <PaymentSummaryBlock summary={summary} isLoading={summaryLoading} thisAmount={amount} />}

      {gstWO && limit && <PayForChoice limit={limit} value={payFor} onChange={setPayFor}/>}

      {invoiceCheck && <p className="text-xs text-center text-muted-foreground">{invoiceCheckLine(invoiceCheck)}</p>}

      {isWO && !summary && !summaryLoading && summaryError &&
        <p className="text-xs text-red-600 text-center">Couldn't load this Work Order's payment limit. Close and try again.</p>}

      <RadioGroup value={mode} onValueChange={v=>{ const m = AMOUNT_MODES.find((x) => x === v); if (m) setMode(m); }} className="space-y-3">

        <div className="flex items-center gap-2">
          <RadioGroupItem value="custom" id="custom"/>
          <Label htmlFor="custom" className="w-24">Custom</Label>
          <Input type="number" className="w-32 h-8" min={isWO ? 0 : undefined}
                 disabled={mode!=="custom"} value={custom}
                 onChange={e=>setCustom(isWO ? e.target.value.replace("-", "") : e.target.value)} />
        </div>

        {/* On a GST Work Order the shortcuts measure against what is left of the chosen part, so
            they stay meaningful after earlier payments. */}
        {(gstWO || (p.paid===0 && p.pending===0)) && <>
          <div className="flex items-center gap-2">
            <RadioGroupItem value="percentage" id="pct"/>
            <Input type="number" className="w-16 h-8"
                   disabled={mode!=="percentage"} value={perc}
                   onChange={e=>setPerc(e.target.value)} />
            <Label htmlFor="pct">% of Amount</Label>
          </div>

          {p.gst && !isWO &&
            <div className="flex items-center gap-2">
              <RadioGroupItem value="exGST" id="exgst"/>
              <Label htmlFor="exgst">Total (ex-GST)</Label>
            </div>}

          <div className="flex items-center gap-2">
            <RadioGroupItem value="full" id="full"/>
            <Label htmlFor="full">Full Amount{gstWO && (payFor === "gst" ? " (GST)" : " (Base)")}</Label>
          </div>
        </>}

        {/* On a GST Work Order with nothing left of the chosen part, hide "Due" -- there is
            nothing to request. */}
        {p.paid>0 && balanceLoaded && (!gstWO || max>0) &&
          <div className="flex items-center gap-2">
            <RadioGroupItem value="due" id="due"/>
            <Label htmlFor="due">Due {formatToIndianRupee(max)}</Label>
          </div>}
      </RadioGroup>

      {warn && <p className="text-xs text-red-600 mt-1">{warn}</p>}

      <p className="mt-2 text-center font-semibold">
        Requesting: <span className="text-primary">{formatToIndianRupee(amount)}</span>
      </p>
      {previewLines.map((line) => (
        <p key={line} className="text-center text-xs text-muted-foreground">{line}</p>
      ))}
      {toAccountant
        ? <p className="text-center text-xs text-sky-700 dark:text-sky-400">
            Goes to the Accountant first. Once approved, it is ready to pay: no L1 or CEO approval.
          </p>
        : (() => {
            const note = raiserLandingNote(amount, TIER_L2_ABOVE, raiserLevelOf(role, user_id, CEO_AUTHORIZED_USER));
            return note ? <p className="text-center text-xs text-sky-700 dark:text-sky-400">{note}</p> : null;
          })()}

      {open && <RequestPayToAccount vendor={p.vendor} />}

      {/* No cheque figure until the rate has landed: with no rate yet it would show the gross.
          A GST request carries no mode: it is Online. */}
      {!toAccountant &&
        <PaymentModeFields value={payMode} onChange={setPayMode} amount={tdsLoading || tdsFailed ? undefined : amount}
                           tdsFailed={tdsFailed} onRetryTds={retryTds}
                           tds={tds} companyBorne={companyBorne} tdsChoice={tdsChoice} vendor={p.vendor}
                           chequeOffered={chequeModeOffered(p.docType)}
                           amountMustMatch={chequeAmountMustMatch(p.docType)} />}

      <div className="mt-3 flex gap-2 justify-center">
        {isMutating || sendingGst
          ? <TailSpin color="red" height={40} width={40}/>
          : <>
              <AlertDialogCancel className="flex-1">Cancel</AlertDialogCancel>
              <Button className="flex-1"
                      disabled={amount===0 || !!warn || !(toAccountant || isPaymentModeComplete(payMode, duplicateOf)) || chequeMismatch || !balanceLoaded || (gstWO && !cap)}
                      onClick={submit}>{toAccountant ? "Send to Accountant" : "Confirm"}</Button>
            </>}
      </div>
    </AlertDialogContent>
  </AlertDialog>);
}