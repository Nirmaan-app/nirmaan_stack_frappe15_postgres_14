import { useCallback, useMemo } from "react";
import { FrappeDoc, GetDocListArgs, useFrappeGetDocList } from "@/lib/frappe";
import { getCustomerListOptions, getProjectListOptions, queryKeys } from "@/config/queryKeys";
import { useGstOptions } from "@/hooks/useGstOptions";
import { useUsersList } from "@/pages/ProcurementRequests/ApproveNewPR/hooks/useUsersList";
import { Customers } from "@/types/NirmaanStack/Customers";
import { ProjectInvoice } from "@/types/NirmaanStack/ProjectInvoice";
import { Projects } from "@/types/NirmaanStack/Projects";
import { exportToCsv } from "@/utils/exportToCsv";
import { groupInflowsByInvoice, InflowAgainstInvoice } from "@/utils/projectInvoices/groupInflowsByInvoice";
import { getProjectInvoiceExportColumns } from "../config/projectInvoices.config";

const INFLOW_FIELDS: (keyof InflowAgainstInvoice)[] = ["name", "invoice", "utr", "amount", "payment_date", "inflow_attachment"];

/**
 * CSV export for a list of Project Invoices that is already loaded (the project Financials tab).
 * Writes the same 9 columns as the Project Invoices sheet's Export. `isReady` is false until the
 * name lookups and the inflows against these invoices have loaded.
 */
export const useProjectInvoiceExport = (invoices: ProjectInvoice[] | undefined, projectId?: string) => {
  const projectsFetchOptions = getProjectListOptions();
  const { data: projects, isLoading: isProjectsLoading } = useFrappeGetDocList<Projects>(
    "Projects",
    projectsFetchOptions as GetDocListArgs<FrappeDoc<Projects>>,
    queryKeys.projects.list(projectsFetchOptions)
  );

  const customersFetchOptions = getCustomerListOptions();
  const { data: customers, isLoading: isCustomersLoading } = useFrappeGetDocList<Customers>(
    "Customers",
    customersFetchOptions as GetDocListArgs<FrappeDoc<Customers>>,
    queryKeys.customers.list(customersFetchOptions)
  );

  const { data: users, isLoading: isUsersLoading } = useUsersList();
  const { gstOptions, isLoading: isGstLoading } = useGstOptions();

  const invoiceIds = useMemo(() => (invoices ?? []).map((inv) => inv.name), [invoices]);
  const { data: inflows, isLoading: isInflowsLoading } = useFrappeGetDocList<InflowAgainstInvoice>(
    "Project Inflows",
    { filters: [["invoice", "in", invoiceIds]], fields: INFLOW_FIELDS, limit: 0 },
    invoiceIds.length ? `ProjectInvoiceExportInflows_${invoiceIds.join(",")}` : null
  );
  const inflowsByInvoice = useMemo(() => groupInflowsByInvoice(inflows), [inflows]);

  const columns = useMemo(
    () =>
      getProjectInvoiceExportColumns({
        getProjectName: (id) => projects?.find((p) => p.name === id)?.project_name || id || "--",
        getCustomerName: (id) => customers?.find((c) => c.name === id)?.company_name || id || "--",
        getUserName: (id) => users?.find((u) => u.name === id)?.full_name || id || "--",
        getGstName: (id) => gstOptions.find((g) => g.value === id)?.location || id || "--",
        getInflowsForInvoice: (invoiceId) => inflowsByInvoice.get(invoiceId) ?? [],
      }),
    [projects, customers, users, gstOptions, inflowsByInvoice]
  );

  const isReady =
    !!invoices?.length &&
    !isProjectsLoading &&
    !isCustomersLoading &&
    !isUsersLoading &&
    !isGstLoading &&
    !isInflowsLoading;

  const exportInvoices = useCallback(() => {
    if (!invoices?.length) return;
    const projectName = projects?.find((p) => p.name === projectId)?.project_name || projectId;
    const label = projectName ? `${projectName}_Project_Invoices` : "Project_Invoices";
    exportToCsv(label.replace(/[/\\?%*:|"<>]/g, "-"), invoices, columns);
  }, [invoices, projects, projectId, columns]);

  return { exportInvoices, isReady };
};
