import { useFrappeGetCall, useFrappeGetDocList, useFrappePostCall } from "@/lib/frappe";
import { useApiErrorLogger } from "@/utils/sentry/useApiErrorLogger";
import type { ImportSourceRow, ImportSourceSetting } from "@/utils/tdsRequestRules";

/**
 * Every project with a TDS setup (`Project TDS Setting`, named by its project id) the user can read, newest setup
 * first: the Import dialog's source list. A project with no TDS setup has nothing to import (owner, 2026-12-04).
 * The current project is taken out by `importSourceProjectOptions`.
 */
export const useImportSourceProjects = (projectId: string, enabled: boolean) => {
    const response = useFrappeGetDocList<ImportSourceSetting>(
        "Project TDS Setting",
        {
            fields: ["name", "tds_project_name"],
            limit: 0,
            orderBy: { field: "creation", order: "desc" },
        },
        enabled ? ["tds", "importSourceProjects", projectId] : null
    );
    useApiErrorLogger(response.error, {
        hook: "useImportSourceProjects",
        api: "Project TDS Setting (import sources)",
        feature: "tds",
        doctype: "Project TDS Setting",
        entity_id: projectId,
    });
    return response;
};

/** One source project's TDS rows with the facts the import rules read (`api/tds/import_rows.get_import_rows`). */
export const useImportSourceRows = (sourceProject: string | null) => {
    const response = useFrappeGetCall<{ message: ImportSourceRow[] }>(
        "nirmaan_stack.api.tds.import_rows.get_import_rows",
        sourceProject ? { source_project: sourceProject } : undefined,
        sourceProject ? `tds_import_rows_${sourceProject}` : null
    );
    useApiErrorLogger(response.error, {
        hook: "useImportSourceRows",
        api: "get_import_rows",
        feature: "tds",
        doctype: "Project TDS Item List",
        entity_id: sourceProject ?? undefined,
    });
    return response;
};

/**
 * Copy a source row's own datasheet into a new unattached File for the importer, which the send then claims
 * (`api/tds/import_rows.copy_row_datasheet`). Returns the copy's URL.
 */
export const useCopyRowDatasheet = () => {
    const { call } = useFrappePostCall<{ message: { file_url: string; file_name: string } }>(
        "nirmaan_stack.api.tds.import_rows.copy_row_datasheet"
    );
    return async (row: string): Promise<string> => (await call({ row })).message.file_url;
};
