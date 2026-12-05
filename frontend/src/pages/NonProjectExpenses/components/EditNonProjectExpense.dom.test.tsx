// @vitest-environment jsdom
//
// Edit Non-Project Expense: when the server refuses to join the picked files (too large, unreadable, missing), the
// person sees its reason and nothing is saved, as with the dialog's other refusals.
//
// The server is stubbed at `frappe-react-sdk`, the one boundary every hook here calls through.
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useDialogStore } from "@/zustand/useDialogStore";
import type { NonProjectExpenses } from "@/types/NirmaanStack/NonProjectExpenses";
import { EditNonProjectExpense } from "./EditNonProjectExpense";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const TOO_LARGE = "The joined PDF is 25.1 MB. It must be 25 MB or less. Remove a few files and save again.";
const STATUS = "Pending";

const { toast, saveCall, joinCall } = vi.hoisted(() => ({
    toast: vi.fn(),
    saveCall: vi.fn(async () => ({})),
    joinCall: vi.fn(async () => {
        throw { _server_messages: JSON.stringify([JSON.stringify({ message: TOO_LARGE })]) };
    }),
}));

vi.mock("@/components/ui/use-toast", () => ({ useToast: () => ({ toast }), toast }));

vi.mock("frappe-react-sdk", async (importOriginal) => ({
    // `@/lib/frappe` reads every SDK hook when it loads; vitest loads the SDK's CommonJS build, exports under `default`.
    ...(await importOriginal<{ default: object }>()).default,
    useFrappeGetCall: (method: string) => ({
        data: method.endsWith("get_expense_edit_access")
            ? { message: {
                editable_statuses: [STATUS],
                field_limits: { [STATUS]: ["type", "description", "comment", "amount", "invoice_date", "invoice_ref", "invoice_attachment"] },
            } }
            : undefined,
        isLoading: false,
        error: undefined,
        mutate: vi.fn(),
    }),
    useFrappePostCall: (method: string) => ({
        call: method.endsWith("join_invoice_files") ? joinCall : saveCall,
        loading: false,
    }),
    useFrappeFileUpload: () => ({
        upload: vi.fn(async (file: File) => ({ file_url: `/private/files/${file.name}` })),
        loading: false,
    }),
    useFrappeGetDoc: () => ({ data: undefined, isLoading: false, error: undefined }),
    useFrappeGetDocList: () => ({
        data: [{ name: "Office Supplies", expense_name: "Office Supplies", payee_rule: "Not asked" }],
        isLoading: false,
        error: undefined,
        mutate: vi.fn(),
    }),
}));

const EXPENSE = {
    name: "NPE-TEST-1", type: "Office Supplies", description: "Printer paper", amount: 1200, status: STATUS,
    invoice_date: "2026-12-01", invoice_ref: "INV-77", invoice_attachment: "/private/files/old.pdf",
} as unknown as NonProjectExpenses;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
    toast.mockClear();
    saveCall.mockClear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    useDialogStore.setState({ editNonProjectExpenseDialog: true });
});

afterEach(() => {
    act(() => root.unmount());
    container.remove();
    document.body.innerHTML = "";
});

const settle = async () => {
    for (let i = 0; i < 20; i++) await act(() => new Promise((r) => setTimeout(r, 10)));
};

const pick = (files: File[]) => {
    const input = document.querySelector<HTMLInputElement>('input[type="file"]');
    expect(input).toBeTruthy();
    Object.defineProperty(input!, "files", { value: files, configurable: true });
    act(() => {
        input!.dispatchEvent(new Event("change", { bubbles: true }));
    });
};

const button = (text: string) => {
    const found = Array.from(document.querySelectorAll("button")).find((b) => b.textContent?.trim() === text);
    expect(found).toBeTruthy();
    return found!;
};

describe("Edit Non-Project Expense: the server refuses to join the picked files", () => {
    it("shows the refusal and saves nothing", async () => {
        act(() => {
            root.render(<EditNonProjectExpense expenseToEdit={EXPENSE} />);
        });
        pick([new File(["a"], "bill-page-1.jpg", { type: "image/jpeg" }), new File(["b"], "bill-page-2.jpg", { type: "image/jpeg" })]);

        act(() => {
            button("Save Changes").click();
        });
        await settle();

        expect(joinCall).toHaveBeenCalled();
        expect(saveCall).not.toHaveBeenCalled();
        expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: TOO_LARGE, variant: "destructive" }));
    });
});
