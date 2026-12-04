import React, { useState } from 'react';
import { NoTDSRepositoryView } from './NoTDSRepositoryView';
import { TDSRepositoryView } from './TDSRepositoryView';
import { TDSRepositoryData, type RoleData } from './components';
import { useTdsSettings } from '../data/tds/useTdsQueries';
import { toTdsRepositoryData } from '../data/tds/tdsSettings';
import { useCreateTdsSetting, useUpdateTdsSetting, useUploadTdsFile } from '../data/tds/useTdsMutations';
import { toast } from "@/components/ui/use-toast";
import { getFrappeError } from "@/utils/frappeErrors";
import { logoActionOf, logoWhenSaveFails } from "@/utils/tdsStakeholders";
import { useCopyStakeholderLogo } from '../data/tds/useTdsStakeholders';
import { TailSpin } from "react-loader-spinner";

interface TDSRepositoryTabProps {
    projectId?: string;
}

export const TDSRepositoryTab: React.FC<TDSRepositoryTabProps> = ({ projectId }) => {
    const { data: tdsSettings, isLoading, mutate } = useTdsSettings(projectId);

    const { createDoc } = useCreateTdsSetting();
    const { updateDoc } = useUpdateTdsSetting();
    const { upload } = useUploadTdsFile();
    const copyStakeholderLogo = useCopyStakeholderLogo();

    const [isSubmitting, setIsSubmitting] = useState(false);

    const activeSetting = tdsSettings?.[0];

    const handleConfirmSetup = async (rawData: TDSRepositoryData) => {
        if (!projectId) return;
        setIsSubmitting(true);

        try {
            // 1. Prepare Text Data
            const textData: any = {
                tds_project_id: projectId,
                client_name: rawData.client.name,
                enable_client: rawData.client.enabled,
                manager_name: rawData.projectManager.name,
                enable_manager: rawData.projectManager.enabled,
                architect_name: rawData.architect.name,
                enable_architect: rawData.architect.enabled,
                data_tjxu: rawData.consultant.name,
                enable_consultant: rawData.consultant.enabled,
                gc_contractor_name: rawData.gcContractor.name,
                enable_gc_contractor: rawData.gcContractor.enabled,
                mep_contractor_name: rawData.mepContractor.name,
                enable_mep_contractor: rawData.mepContractor.enabled,
            };

            let docName = activeSetting?.name;
            const finalUpdates: any = {};

            // 2. Create Doc if needed (to get ID for uploads)
            if (!docName) {
                const newDoc = await createDoc(textData);
                docName = newDoc.name;
                console.log("Created Doc:", docName);
                // Text data is already saved, so we only need to update files later
            } else {
                // For existing doc, we will update text data along with files in the final step
                Object.assign(finalUpdates, textData);
            }

            if (!docName) throw new Error("Failed to get Document Name");

            // 3. Logos, box by box (`logoActionOf`): a picked stakeholder's logo is COPIED into a new File of
            // this setting's field, so the project owns it; a logo replaced for this project is uploaded; a
            // removed one is cleared; a saved one is left alone.
            const boxes: Array<[RoleData, string]> = [
                [rawData.client, 'client_logo'],
                [rawData.projectManager, 'mananger_logo'],
                [rawData.architect, 'architect_logo'],
                [rawData.consultant, 'consultant_logo'],
                [rawData.gcContractor, 'gc_contractor_logo'],
                [rawData.mepContractor, 'mep_contractorlogo'],
            ];
            const settingName = docName;
            await Promise.all(boxes.map(async ([box, field]) => {
                const action = logoActionOf({
                    name: box.name,
                    logo: box.logo,
                    enabled: box.enabled,
                    stakeholder: box.stakeholder ?? null,
                    logoFrom: box.logoFrom ?? (box.logo instanceof File ? 'upload' : box.logo ? 'saved' : 'none'),
                });
                try {
                    if (action.kind === 'copy') {
                        finalUpdates[field] = await copyStakeholderLogo(action.stakeholder, settingName, field);
                    } else if (action.kind === 'upload') {
                        const res = await upload(action.file, {
                            doctype: "Project TDS Setting",
                            docname: settingName,
                            fieldname: field,
                            isPrivate: true
                        });
                        if (res?.file_url) finalUpdates[field] = res.file_url;
                    } else if (action.kind === 'clear') {
                        finalUpdates[field] = null;
                    }
                } catch (e) {
                    console.error(`Failed to save the logo for ${field}`, e);
                    const { set } = logoWhenSaveFails(action);
                    if (set !== undefined) finalUpdates[field] = set;
                    toast({ title: "Logo not saved", description: `${box.name}: ${getFrappeError(e)}`, variant: "destructive" });
                }
            }));

            // 4. Final Update (Text + Files for existing; Files only for new)
            if (Object.keys(finalUpdates).length > 0) {
                 console.log("Updating doc with combined data:", finalUpdates);
                await updateDoc(docName, finalUpdates, projectId);
            }

            toast({ title: "Success", description: "Repository configuration saved", variant: "success" });
            mutate(); // Refresh data

        } catch (error: any) {
            console.error("Error saving TDS Setting:", error);
            toast({ 
                title: "Error", 
                description: error.message || "Failed to save repository settings", 
                variant: "destructive" 
            });
        } finally {
            setIsSubmitting(false);
        }
    };

    if (isLoading) {
         return <div className="h-64 flex items-center justify-center"><TailSpin color="red" width={50} height={50} /></div>;
    }

    if (!activeSetting) {
        return <NoTDSRepositoryView onConfirm={handleConfirmSetup} isLoading={isSubmitting} />;
    }

    // Convert backend data to frontend format for the View/Edit (the same mapping the Handover
    // Documents tab uses to open the export dialog -- kept in one place, `data/tds/tdsSettings`).
    const repositoryData: TDSRepositoryData = toTdsRepositoryData(activeSetting);

    return (
        <TDSRepositoryView 
            data={repositoryData} 
            projectId={projectId || ''} 
            onUpdate={handleConfirmSetup} 
        />
    );
};
