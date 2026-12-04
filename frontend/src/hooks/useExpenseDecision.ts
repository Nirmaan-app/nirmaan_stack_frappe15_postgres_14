import { useFrappeGetCall, useFrappePostCall } from "frappe-react-sdk";
import { useCallback, useMemo } from "react";

import {
  DECIDE_EXPENSES_API,
  NO_EDIT_ACCESS,
  splitMarkPaid,
  type ExpenseAction,
  type ExpenseDecisionResult,
  type ExpenseEditAccess,
  type ExpenseInvoice,
  type ExpensePayment,
} from "@/utils/expenses/expenseDecision";

interface DecideOptions {
  /** Required by `reject`. */
  reason?: string;
  /** Mark as Paid's payment details. */
  payment?: ExpensePayment;
  /** Mark as Paid's invoice details, saved in the same call. */
  invoice?: ExpenseInvoice;
}

/**
 * Every status change on a Project or Non-Project Expense, through the server's one decision call
 * (`expense_actions.decide_expenses`, #1497).
 *
 * `decide` takes many rows and returns the per-row result: partial failure is normal there, so the
 * caller reads `failed`. `decideOne` takes one row and throws with the server's reason when it is
 * refused, returning the status the expense now holds.
 */
export function useExpenseDecision() {
  const { call, loading } = useFrappePostCall<{ message?: { data?: ExpenseDecisionResult } }>(
    DECIDE_EXPENSES_API,
  );

  const decide = useCallback(
    async (names: string[], action: ExpenseAction, options: DecideOptions = {}): Promise<ExpenseDecisionResult> => {
      const response = await call({
        expense_ids: names,
        action,
        reason: options.reason ?? null,
        payment: options.payment ?? null,
        invoice: options.invoice ?? null,
      });
      const data = response?.message?.data;
      if (!data) throw new Error("The expense decision returned no result.");
      return data;
    },
    [call],
  );

  const decideOne = useCallback(
    async (name: string, action: ExpenseAction, options: DecideOptions = {}): Promise<string> => {
      const data = await decide([name], action, options);
      const refusal = data.failed.find((f) => f.name === name);
      if (refusal) throw new Error(refusal.reason);
      return data.statuses[name];
    },
    [decide],
  );

  return { decide, decideOne, loading };
}

/**
 * What the caller may edit on an Expense by hand (story 50), as the server answers it
 * (`expense_actions.get_expense_edit_access`): the statuses, and per status the fields. The edit
 * dialogs read a field with `mayEditExpenseField`; nothing here restates the rule.
 */
export function useExpenseFieldAccess(): ExpenseEditAccess {
  const { data } = useFrappeGetCall<{ message?: Partial<ExpenseEditAccess> }>(
    "nirmaan_stack.api.approvals.expense_actions.get_expense_edit_access",
    undefined,
    "expense_edit_access",
  );
  const answer = data?.message;
  return useMemo(
    () => (answer ? { ...NO_EDIT_ACCESS, ...answer } : NO_EDIT_ACCESS),
    [answer],
  );
}

/**
 * In which statuses the caller may edit an Expense at all (`useExpenseFieldAccess`): the ledger pages
 * and the Payments queue show Edit / Upload Invoice on a row only when its status is listed.
 */
export function useExpenseEditAccess(): readonly string[] {
  return useExpenseFieldAccess().editable_statuses;
}

type ExpenseDoctype = "Project Expenses" | "Non Project Expenses";

/** The edit dialogs' save (`api/expenses/expense_edit.save_expense_edit`, #1818). */
export const SAVE_EXPENSE_EDIT_API = "nirmaan_stack.api.expenses.expense_edit.save_expense_edit";

/**
 * The save of an Expense's edit dialogs (Edit Project / Non-Project Expense, Update Invoice Details, the pay dialog's
 * plain update), in place of the REST resource API (#1818): the server saves the fields with the caller's
 * permissions, and a new invoice file becomes the Expense's Expense bill. `values` take null to clear a field.
 * `billCount` is how many picked files were joined into that new file: two or more make its bill Not checked, as a
 * merged Cashbook bill is (`expense_bills.receive.receive_bill`).
 */
export function useSaveExpenseEdit(doctype: ExpenseDoctype) {
  const { call, loading } = useFrappePostCall(SAVE_EXPENSE_EDIT_API);

  const save = useCallback(
    async (name: string, values: Record<string, unknown>, billCount = 1): Promise<void> => {
      await call({ doctype, name, values, bill_count: Math.max(1, billCount) });
    },
    [call, doctype],
  );

  return { save, loading };
}

/**
 * The save of both ledgers' pay dialog (`UpdatePaymentDetailsDialog`): Mark as Paid sends the payment
 * and the invoice details to the decision call as ONE write, so a refused Mark as Paid saves nothing;
 * a plain update of the payment details is the edit dialogs' save (`useSaveExpenseEdit`).
 */
export function useSavePaymentDetails(doctype: ExpenseDoctype) {
  const { save: saveEdit, loading: updating } = useSaveExpenseEdit(doctype);
  const { decideOne, loading: deciding } = useExpenseDecision();

  const save = useCallback(
    async (name: string, form: Record<string, unknown>, markAsPaid: boolean): Promise<void> => {
      if (markAsPaid) {
        await decideOne(name, "mark_paid", splitMarkPaid(form));
      } else {
        await saveEdit(name, form);
      }
    },
    [decideOne, saveEdit],
  );

  return { save, loading: updating || deciding };
}
