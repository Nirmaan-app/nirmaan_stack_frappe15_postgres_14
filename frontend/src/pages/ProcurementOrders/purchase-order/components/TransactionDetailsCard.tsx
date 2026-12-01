import { CustomAttachment } from "@/components/helpers/CustomAttachment";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTrigger
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { ReconciliationPendingBadge } from "@/pages/ProjectPayments/components/ReconciliationPendingBadge";
import { RejectionReasonNote } from "@/pages/ProjectPayments/components/RejectionReasonNote";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { toast } from "@/components/ui/use-toast";
import { ValidationMessages } from "@/components/validations/ValidationMessages";
import { usePOValidation } from "@/hooks/usePOValidation";
import { useUserData } from "@/hooks/useUserData";
import {
  PMO_EXECUTIVE_PROFILE,
  PROCUREMENT_PROFILES,
  PROJECT_LEAD_PROFILE,
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  isAdminProfile,
  isDeveloperProfile,
} from "@/constants/roles";

/** Roles that may delete a payment that has not been approved yet. */
const PAYMENT_DELETE_PROFILES: readonly string[] = [
  ADMIN_PROFILE,
  DEVELOPER_PROFILE,
  PMO_EXECUTIVE_PROFILE,
  PROJECT_LEAD_PROFILE,
  ...PROCUREMENT_PROFILES,
];

/** Accountants delete only Approved payments -- the same as on "Payment need to paid". */
const ACCOUNTANT_PROFILES: readonly string[] = [
  "Nirmaan Accountant Profile",
  "Nirmaan Accountant Lead Profile",
];

/**
 * Who may delete a PO payment (owner, 2026-09-29). Paid: nobody. Admin: every other status.
 * Accountants: Approved only. Admin, PMO, Project Lead and procurement: Requested,
 * Reconciliation Pending and Rejected. Design, HR, Sales, Estimates and Billing: never.
 * Reconciliation Pending only for a cheque payment, whose money waits on its cheque: an Online one's has
 * left the bank, and the server refuses its delete (`project_payments.refuse_deleting_settled_money`).
 */
const canDeletePayment = (status: string | undefined, role: string, mode?: string): boolean => {
  if (status === "Paid") return false;
  if (status === "Reconciliation Pending" && mode !== "Cheque") return false;
  if (isAdminProfile(role) || isDeveloperProfile(role)) return true;
  if (ACCOUNTANT_PROFILES.includes(role)) return status === "Approved";
  if (status === "Approved" || status === "CEO Pending") return false;
  return PAYMENT_DELETE_PROFILES.includes(role);
};
import { PaymentVoucherActions } from "@/components/paymentsVoucher/PaymentVoucherActions";
import { DeletePaymentDialog } from "@/pages/ProjectPayments/update-payment/DeletePaymentDialog";
import { ProcurementOrder } from "@/types/NirmaanStack/ProcurementOrders";
import { ProjectPayments } from "@/types/NirmaanStack/ProjectPayments";
import { formatDate } from "@/utils/FormatDate";
import formatToIndianRupee, { formatToRoundedIndianRupee } from "@/utils/FormatPrice";
import { parseNumber } from "@/utils/parseNumber";
import { useDialogStore } from "@/zustand/useDialogStore";
import { useFrappeCreateDoc, useFrappeFileUpload, useFrappePostCall } from "frappe-react-sdk";
import { debounce } from "lodash";
import { SquarePlus, Trash2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { TailSpin } from "react-loader-spinner";
import { poRefundsTarget, useVendorRefunds } from "@/components/vendor-refunds/useVendorRefunds";
import { mergePaymentsAndRefunds, VendorRefundTableRow } from "@/components/vendor-refunds/VendorRefundTableRow";
import { WaitingRefundActions } from "@/components/vendor-refunds/WaitingRefundActions";
import { PaymentUtrOrCheque } from "@/components/cheques/PaymentUtrOrCheque";
import { useChequeChips } from "@/components/cheques/useChequeChips";
import { listedInTransactionDetails, pendingChequePayments } from "@/utils/cheques/transactionDetails";
import { PendingChequesBadge } from "@/components/cheques/PendingChequesBadge";
import { chequesCardCopy } from "@/utils/cheques/poCheques";
// import RequestPaymentDialog from "../ProjectPayments/request-payment-dialog";

interface TransactionDetailsCardProps {
  estimatesViewing: boolean
  PO: ProcurementOrder | null
  poPayments?: ProjectPayments[]
  poPaymentsMutate: any
  amountPaid: number
  getTotal: {
    total: number
    totalGst: number
    totalWithTax: number
  }
  AllPoPaymentsListMutate: any
  /** After a waiting refund is cancelled or marked received (#1403), or a payment's cheque changes
      (#1416): refetch the PO (its paid amount, its payment terms' statuses) and its payments. */
  onPOChanged: () => void
}

export const TransactionDetailsCard: React.FC<TransactionDetailsCardProps> = ({
  estimatesViewing, PO, getTotal, amountPaid, poPayments, poPaymentsMutate, AllPoPaymentsListMutate, onPOChanged
}) => {

  const { role } = useUserData();

  const { errors, isValid } = usePOValidation(PO);
  const { upload: upload, loading: uploadLoading } = useFrappeFileUpload();
  const { call, loading: callLoading } = useFrappePostCall("frappe.client.set_value");
  const { createDoc, loading: createLoading } = useFrappeCreateDoc();

  const { toggleRequestPaymentDialog } = useDialogStore()
  const [newPayment, setNewPayment] = useState({
    amount: "",
    payment_date: "",
    utr: "",
  });

  const [deleteFlagged, setDeleteFlagged] = useState<ProjectPayments | null>(null);
  const [warning, setWarning] = useState("");
  const [paymentScreenshot, setPaymentScreenshot] = useState<File | null>(null);

  // Refunds against this PO sit in the payments table as their own rows (badge "Vendor Refund").
  const { refunds } = useVendorRefunds(poRefundsTarget(PO?.name ?? ""));
  // A cheque payment is listed only once it is Paid (#1519); the PO's cheque card shows it before that.
  const listedPayments = useMemo(() => (poPayments || []).filter(listedInTransactionDetails), [poPayments]);
  const transactionRows = useMemo(() => mergePaymentsAndRefunds(listedPayments, refunds), [listedPayments, refunds]);
  // The cheque chip's number and status for every payment on a Cheque: one call for the card (#1416).
  const chequeChips = useChequeChips(listedPayments.map((p) => p.cheque));
  // The cheque payments left out above, for the header's badge: each at its stored amount, the figure its
  // row's Amount column will show once listed.
  const pendingCheques = useMemo(() => pendingChequePayments(poPayments, (p) => parseNumber(p.amount)), [poPayments]);

  const [newPaymentDialog, setNewPaymentDialog] = useState(false);
  const toggleNewPaymentDialog = useCallback(() => {
    setNewPaymentDialog((prevState) => !prevState);
  }, []);

  // const amountPending = useMemo(() => getTotalAmountPaid((poPayments || []).filter(i => ["Requested", "Approved"].includes(i?.status))), [poPayments]);

  const validateAmount = useCallback(
    debounce((amount: number) => {
      const { totalWithTax } = getTotal;

      const compareAmount = totalWithTax - amountPaid;

      if (amount > compareAmount) {
        setWarning(
          `Entered amount exceeds the total ${amountPaid ? "remaining" : ""
          } amount including GST: ${formatToRoundedIndianRupee(compareAmount)}`
        );
      } else {
        setWarning(""); // Clear warning if within the limit
      }
    }, 300), []);

  // Handle input change
  const handleAmountChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const amount = e.target.value;
    setNewPayment({ ...newPayment, amount });
    validateAmount(parseNumber(amount));
  }, []);

  const AddPayment = async () => {
    try {
      const res = await createDoc("Project Payments", {
        document_type: "Procurement Orders",
        document_name: PO?.name,
        project: PO?.project,
        vendor: PO?.vendor,
        utr: newPayment?.utr,
        amount: newPayment?.amount,
        payment_date: newPayment?.payment_date,
        status: "Paid"
      });

      if (paymentScreenshot) {
        const fileArgs = {
          doctype: "Project Payments",
          docname: res?.name,
          fieldname: "payment_attachment",
          isPrivate: true,
        };

        const uploadedFile = await upload(paymentScreenshot, fileArgs);

        await call({
          doctype: "Project Payments",
          name: res?.name,
          fieldname: "payment_attachment",
          value: uploadedFile.file_url,
        });
      }

      await AllPoPaymentsListMutate();

      await poPaymentsMutate();

      toggleNewPaymentDialog();

      toast({
        title: "Success!",
        description: "Payment added successfully!",
        variant: "success",
      });

      setNewPayment({
        amount: "",
        payment_date: "",
        utr: "",
      });

      setPaymentScreenshot(null);
    } catch (error) {
      console.log("error", error);
      toast({
        title: "Failed!",
        description: "Failed to add Payment!",
        variant: "destructive",
      });
    }
  };

  return (
    <Card className="rounded-sm shadow-m col-span-3 max-[1279px]:col-span-full overflow-x-auto">
      <CardHeader>
        <CardTitle className="flex items-center justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-xl max-sm:text-lg text-red-600">
              Transaction Details
            </p>
            <PendingChequesBadge
              rows={pendingCheques.rows}
              total={pendingCheques.total}
              cardTitle={chequesCardCopy("Procurement Orders").title}
            />
          </div>
          {/* {!accountsPage && !estimatesViewing && !summaryPage && (
            <>
              <Tooltip>
                <TooltipTrigger>
                  <Button
                    disabled={!isValid}
                    variant="outline"
                    className="text-primary border-primary text-xs px-2"
                    onClick={isValid ? toggleRequestPaymentDialog : undefined}
                  >
                    Request Payment
                  </Button>
                </TooltipTrigger>
                {!isValid && (
                  <TooltipContent
                    side="bottom"
                    className="bg-background border border-border text-foreground w-80"
                  >
                    <ValidationMessages title="Required Before Requesting Payment" errors={errors} />
                  </TooltipContent>
                )}
              </Tooltip>
            </>
          )} */}

          {/* {accountsPage && (
            <AlertDialog open={newPaymentDialog} onOpenChange={toggleNewPaymentDialog}>
              <AlertDialogTrigger
                onClick={() => setNewPayment({ ...newPayment, payment_date: new Date().toISOString().split("T")[0] })}
              >
                <SquarePlus className="w-5 h-5 text-red-500 cursor-pointer" />
              </AlertDialogTrigger>
              <AlertDialogContent className="py-8 max-sm:px-12 px-16 text-start overflow-auto">
                <AlertDialogHeader className="text-start">
                  <div className="flex items-center justify-between">
                    <Label className=" text-red-700">Project:</Label>
                    <span className="">{PO?.project_name}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <Label className=" text-red-700">Vendor:</Label>
                    <span className="">{PO?.vendor_name}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <Label className=" text-red-700">PO Amt excl. Tax:</Label>
                    <span className="">{formatToRoundedIndianRupee(getTotal?.total)}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <Label className=" text-red-700">PO Amt incl. Tax:</Label>
                    <span className="">{formatToRoundedIndianRupee(getTotal?.totalWithTax || 0)}</span>
                  </div>
                  <div className="flex items-center justify-between">
                    <Label className=" text-red-700">Amt Paid Till Now:</Label>
                    <span className="">{amountPaid ? formatToRoundedIndianRupee(amountPaid) : "--"}</span>
                  </div>

                  <div className="flex flex-col gap-4 pt-4">
                    <div className="flex gap-4 w-full">
                      <Label className="w-[40%]">Amount<sup className=" text-sm text-red-600">*</sup></Label>
                      <div className="w-full">
                        <Input
                          type="number"
                          placeholder="Enter Amount"
                          value={newPayment.amount}
                          onChange={(e) => handleAmountChange(e)}
                        />
                        {warning && <p className="text-red-600 mt-1 text-xs">{warning}</p>}
                      </div>
                    </div>
                    <div className="flex gap-4 w-full">
                      <Label className="w-[40%]">UTR<sup className=" text-sm text-red-600">*</sup></Label>
                      <Input
                        type="number"
                        placeholder="Enter UTR"
                        value={newPayment.utr}
                        onChange={(e) => setNewPayment({ ...newPayment, utr: e.target.value })}
                      />
                    </div>

                    <div className="flex gap-4 w-full" >
                      <Label className="w-[40%]">Payment Date<sup className=" text-sm text-red-600">*</sup></Label>
                      <Input
                        type="date"
                        value={newPayment.payment_date}
                        placeholder="DD/MM/YYYY"
                        onChange={(e) => setNewPayment({ ...newPayment, payment_date: e.target.value })}
                        max={new Date().toISOString().split("T")[0]}
                        onKeyDown={(e) => e.preventDefault()}
                      />
                    </div>

                  </div>

                  <CustomAttachment
                    maxFileSize={20 * 1024 * 1024} // 20MB
                    selectedFile={paymentScreenshot}
                    onFileSelect={setPaymentScreenshot}
                    className="pt-2"
                    label="Attach Screenshot"
                  />

                  <div className="flex gap-2 items-center pt-4 justify-center">
                    {callLoading || createLoading || uploadLoading ? <TailSpin color="red" width={40} height={40} /> : (
                      <>
                        <AlertDialogCancel className="flex-1" asChild>
                          <Button variant={"outline"} className="border-primary text-primary">Cancel</Button>
                        </AlertDialogCancel>
                        <Button
                          onClick={AddPayment}
                          disabled={!newPayment.amount || !newPayment.utr || !newPayment.payment_date || !!warning}
                          className="flex-1">Add Payment
                        </Button>
                      </>
                    )}
                  </div>

                </AlertDialogHeader>
              </AlertDialogContent>
            </AlertDialog>
          )} */}
        </CardTitle>
      </CardHeader>
      <CardContent className="overflow-auto">
        <Table>
          <TableHeader className="bg-red-100">
            <TableRow>
              <TableHead className="text-black font-bold">Amount</TableHead>
              <TableHead className="text-black font-bold">UTR / Cheque</TableHead>
              <TableHead className="text-black font-bold">Payment Date</TableHead>
              <TableHead className="text-black font-bold w-[5%]">Status</TableHead>
              <TableHead className="text-black font-bold text-center">Voucher</TableHead>
              <TableHead ></TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {transactionRows.length > 0 ? (
              transactionRows.map((row) => {
                if (row.kind === "refund") {
                  return (
                    <VendorRefundTableRow
                      key={row.name}
                      refund={row.refund}
                      actions={
                        PO?.name && !estimatesViewing ? (
                          <WaitingRefundActions refund={row.refund} poId={PO.name} onChanged={onPOChanged} />
                        ) : null
                      }
                    />
                  );
                }
                const payment = row.payment;
                return (
                  <TableRow key={payment?.name}>
                    <TableCell>
                      {formatToRoundedIndianRupee(payment?.amount)}
                    </TableCell>
                    <TableCell className="overflow-hidden max-w-36">
                      <PaymentUtrOrCheque
                        payment={payment}
                        chip={payment.cheque ? chequeChips[payment.cheque] : undefined}
                        className="max-w-28"
                      />
                    </TableCell>
                    <TableCell>
                      {payment?.payment_date ? formatDate(payment.payment_date) : "--"}
                    </TableCell>
                    <TableCell className="whitespace-nowrap">
                      {payment?.status === "Requested" ? (
                        <Badge variant="outline" className="border-orange-500 text-orange-600">
                          Requested on {formatDate(payment?.creation)}
                        </Badge>
                      ) : payment?.status === "CEO Pending" ? (
                        <Badge variant="outline" className="border-blue-500 text-blue-600">
                          CEO Pending
                        </Badge>
                      ) : payment?.status === "Approved" ? (
                        <Badge variant="outline" className="border-amber-500 text-amber-600">
                          Approved
                        </Badge>
                      ) : payment?.status === "Reconciliation Pending" ? (
                        <ReconciliationPendingBadge />
                      ) : payment?.status === "Paid" ? (
                        <Badge variant="green">Paid</Badge>
                      ) : payment?.status === "Rejected" ? (
                        <span className="inline-flex items-center">
                          <Badge variant="outline" className="border-red-500 text-red-600">
                            Rejected
                          </Badge>
                          <RejectionReasonNote payment={payment} />
                        </span>
                      ) : (
                        <Badge variant="outline">{payment?.status}</Badge>
                      )}
                    </TableCell>
                    {/* Voucher: download-only on POs — generated from the payment, never uploaded. */}
                    <TableCell className="text-center w-[10%]">
                      {payment?.status === "Paid" && PO?.name ? (
                        <PaymentVoucherActions
                          payment={payment}
                          orderName={PO.name}
                          onVoucherUpdate={poPaymentsMutate}
                          hideActions={estimatesViewing}
                          downloadOnly
                        />
                      ) : ("--")}
                    </TableCell>
                    <TableCell className="text-red-500 text-end w-[5%]">
                      {/* The row's status and the reader's role decide (`canDeletePayment`), the same on
                          every route that opens the PO. */}
                      {canDeletePayment(payment?.status, role, payment?.mode_of_payment) &&
                        <Button
                          variant="ghost"
                          size="icon"
                          className="h-6 w-6 p-0 text-destructive hover:bg-destructive/5 hover:text-destructive/90"
                          onClick={() => setDeleteFlagged(payment)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      }
                      <DeletePaymentDialog isOpen={!!deleteFlagged} onOpenChange={() => setDeleteFlagged(null)} paymentToDelete={deleteFlagged} onDeleteSuccess={() => poPaymentsMutate()} />
                    </TableCell>
                  </TableRow>
                );
              })
            ) : (
              <TableRow>
                <TableCell colSpan={6} className="text-center py-2">
                  No Payments Found
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

export default TransactionDetailsCard;