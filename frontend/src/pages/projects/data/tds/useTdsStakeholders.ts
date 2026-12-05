// The SDK's own useSWRConfig: the SDK bundles its own SWR, so the `swr` package's mutate would miss this list's cache.
import {
    useFrappeDeleteDoc,
    useFrappeGetCall,
    useFrappeGetDocList,
    useFrappePostCall,
    useFrappeUpdateDoc,
    useSWRConfig,
} from "@/lib/frappe";
import { useApiErrorLogger } from "@/utils/sentry/useApiErrorLogger";
import { inDialogOrder, type StakeholderDraft, type StakeholderType, type TdsStakeholder } from "@/utils/tdsStakeholders";

const STAKEHOLDERS_KEY = ["tds", "stakeholders"] as const;

/**
 * Every TDS Stakeholder, A to Z, each with its Types: what the six setup boxes pick from. Read through
 * `api/tds/stakeholders.get_stakeholders`, because Types are child rows a plain list load can't read for most users.
 */
export const useTdsStakeholders = (enabled: boolean) => {
    const call = useFrappeGetCall<{ message: TdsStakeholder[] }>(
        "nirmaan_stack.api.tds.stakeholders.get_stakeholders",
        undefined,
        enabled ? STAKEHOLDERS_KEY : null
    );
    const response = { ...call, data: call.data?.message };
    useApiErrorLogger(response.error, {
        hook: "useTdsStakeholders",
        api: "TDS Stakeholders",
        feature: "tds",
        doctype: "TDS Stakeholders",
    });
    return response;
};

/**
 * Add a company to the list (`api/tds/stakeholders.add_stakeholder`), with the caller's own unattached logo
 * upload when given, and refresh the list. Returns the new record.
 */
export const useAddTdsStakeholder = () => {
    const { call, loading } = useFrappePostCall<{ message: { name: string; stakeholder_name: string } }>(
        "nirmaan_stack.api.tds.stakeholders.add_stakeholder"
    );
    const { mutate } = useSWRConfig();
    const add = async (types: StakeholderType[], stakeholderName: string, logo: string | null): Promise<TdsStakeholder> => {
        const ordered = inDialogOrder(types);
        const result = await call({ stakeholder_types: ordered, stakeholder_name: stakeholderName, logo });
        await mutate(STAKEHOLDERS_KEY);
        return {
            name: result.message.name,
            stakeholder_name: result.message.stakeholder_name,
            stakeholder_type: ordered[0],
            types: ordered,
            logo,
        };
    };
    return { add, loading };
};

/**
 * Copy a picked stakeholder's logo into a new File of the project's setting field
 * (`api/tds/stakeholders.copy_stakeholder_logo`). Returns the copy's URL, or null when it has no logo.
 */
export const useCopyStakeholderLogo = () => {
    const { call } = useFrappePostCall<{ message: { file_url: string | null } }>(
        "nirmaan_stack.api.tds.stakeholders.copy_stakeholder_logo"
    );
    return async (stakeholder: string, setting: string, fieldname: string): Promise<string | null> =>
        (await call({ stakeholder, setting, fieldname })).message.file_url;
};

/**
 * Edit one stakeholder (the TDS Stakeholders manager): its name, Type, Customer and logo URL, and refresh the list.
 * Admin and the Software Developer only: the server refuses anyone else
 * (`integrations/controllers/tds_stakeholders.has_permission`), and a name already in the list
 * (`TDSStakeholders.validate`). Projects already set up keep their copies (ADR-0056).
 */
export const useUpdateTdsStakeholder = () => {
    const { updateDoc, loading } = useFrappeUpdateDoc<TdsStakeholder>();
    const { mutate } = useSWRConfig();
    const update = async (name: string, changes: Partial<StakeholderDraft> & { logo?: string | null }) => {
        const { types, ...rest } = changes;
        // Types are child rows; the old single Type (kept until that field is removed) is the first.
        const fields = types
            ? { ...rest, stakeholder_type: types[0], types: types.map(t => ({ stakeholder_type: t })) }
            : rest;
        await updateDoc("TDS Stakeholders", name, fields as Partial<TdsStakeholder>);
        await mutate(STAKEHOLDERS_KEY);
    };
    return { update, loading };
};

/**
 * Delete one stakeholder (Admin and the Software Developer only, as edit), and refresh the list. Only its own records
 * go; every project that picked it keeps its name and logo copy (ADR-0056).
 */
export const useDeleteTdsStakeholder = () => {
    const { deleteDoc, loading } = useFrappeDeleteDoc();
    const { mutate } = useSWRConfig();
    const remove = async (name: string) => {
        await deleteDoc("TDS Stakeholders", name);
        await mutate(STAKEHOLDERS_KEY);
    };
    return { remove, loading };
};

/** Our Customers, for a stakeholder's reference-only Customer field. */
export const useStakeholderCustomerOptions = (enabled: boolean) => {
    const response = useFrappeGetDocList<{ name: string; company_name?: string | null }>(
        "Customers",
        { fields: ["name", "company_name"], limit: 0, orderBy: { field: "company_name", order: "asc" } },
        enabled ? ["tds", "stakeholderCustomers"] : null
    );
    useApiErrorLogger(response.error, {
        hook: "useStakeholderCustomerOptions",
        api: "Customers",
        feature: "tds",
        doctype: "Customers",
    });
    return response;
};
