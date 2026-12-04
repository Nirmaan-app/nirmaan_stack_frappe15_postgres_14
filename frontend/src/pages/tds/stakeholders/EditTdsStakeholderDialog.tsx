import React, { useEffect, useMemo, useState } from "react";
import ReactSelect from "react-select";
import { Loader2 } from "lucide-react";
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CustomAttachment } from "@/components/helpers/CustomAttachment";
import { toast } from "@/components/ui/use-toast";
import { getSelectStyles } from "@/config/selectTheme";
import { getFrappeError } from "@/utils/frappeErrors";
import {
    STAKEHOLDER_TYPES,
    stakeholderChanges,
    stakeholderNameTaken,
    stakeholderTypes,
    type StakeholderType,
    type TdsStakeholder,
} from "@/utils/tdsStakeholders";
import { useUploadTdsFile } from "@/pages/projects/data/tds/useTdsMutations";
import {
    useStakeholderCustomerOptions,
    useUpdateTdsStakeholder,
} from "@/pages/projects/data/tds/useTdsStakeholders";

interface EditTdsStakeholderDialogProps {
    /** The company being edited; null closes the dialog. */
    stakeholder: TdsStakeholder | null;
    /** Every company in the list, to warn about a name already taken before saving. */
    stakeholders: readonly TdsStakeholder[];
    onClose: () => void;
}

const TYPE_OPTIONS = STAKEHOLDER_TYPES.map(t => ({ value: t, label: t }));

/**
 * Edit one TDS Stakeholder: its Name, Type, Customer (reference only) and Logo. Admin and the Software Developer
 * only. Projects already set up keep the name and logo they copied (ADR-0056); later picks get the new ones.
 */
export const EditTdsStakeholderDialog: React.FC<EditTdsStakeholderDialogProps> = ({
    stakeholder,
    stakeholders,
    onClose,
}) => {
    const [name, setName] = useState("");
    const [types, setTypes] = useState<StakeholderType[]>([]);
    const [customer, setCustomer] = useState<string | null>(null);
    const [newLogo, setNewLogo] = useState<File | null>(null);
    const [removeLogo, setRemoveLogo] = useState(false);
    const [isSaving, setIsSaving] = useState(false);

    const { upload } = useUploadTdsFile();
    const { update } = useUpdateTdsStakeholder();
    const { data: customers } = useStakeholderCustomerOptions(!!stakeholder);
    const customerOptions = useMemo(
        () => (customers ?? []).map(c => ({ value: c.name, label: c.company_name || c.name })),
        [customers]
    );

    // A fresh form each time a company is opened.
    useEffect(() => {
        if (!stakeholder) return;
        setName(stakeholder.stakeholder_name);
        setTypes(stakeholderTypes(stakeholder));
        setCustomer(stakeholder.customer ?? null);
        setNewLogo(null);
        setRemoveLogo(false);
    }, [stakeholder]);

    if (!stakeholder) return null;

    const taken = stakeholderNameTaken(name, stakeholders, stakeholder.name);
    const changes = stakeholderChanges(stakeholder, { stakeholder_name: name, types, customer });
    const logoChanged = !!newLogo || (removeLogo && !!stakeholder.logo);
    const canSave =
        !isSaving && !!name.trim() && types.length > 0 && !taken && (Object.keys(changes).length > 0 || logoChanged);

    const handleSave = async () => {
        setIsSaving(true);
        try {
            let logo: string | null | undefined;
            if (newLogo) {
                const uploaded = await upload(newLogo, {
                    doctype: "TDS Stakeholders",
                    docname: stakeholder.name,
                    fieldname: "logo",
                    isPrivate: true,
                });
                logo = uploaded.file_url;
            } else if (removeLogo) {
                logo = null;
            }
            await update(stakeholder.name, logo === undefined ? changes : { ...changes, logo });
            toast({ title: "Stakeholder saved", description: `${name.trim()} is updated. Projects already set up keep their copy.` });
            onClose();
        } catch (error) {
            toast({ title: "Could not save", description: getFrappeError(error), variant: "destructive" });
        } finally {
            setIsSaving(false);
        }
    };

    const showCurrentLogo = !!stakeholder.logo && !removeLogo && !newLogo;

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !isSaving) onClose(); }}>
            <DialogContent className="max-w-md" data-testid="tds-edit-stakeholder-dialog">
                <DialogHeader>
                    <DialogTitle>Edit TDS Stakeholder</DialogTitle>
                    <DialogDescription>
                        Projects already set up keep the name and logo they copied. Only later picks get the change.
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-4">
                    <div className="space-y-1">
                        <Label>Name <span className="text-red-500">*</span></Label>
                        <Input value={name} onChange={(e) => setName(e.target.value)} aria-label="Stakeholder name" />
                        {taken && <p className="text-xs text-red-500">{taken} is already in the list.</p>}
                    </div>
                    <div className="space-y-1">
                        <Label>Types <span className="text-red-500">*</span></Label>
                        <ReactSelect<{ value: StakeholderType; label: string }, true>
                            isMulti
                            options={TYPE_OPTIONS}
                            value={TYPE_OPTIONS.filter(o => types.includes(o.value))}
                            onChange={(opts) => setTypes(opts.map(o => o.value))}
                            placeholder="Pick one or more Types"
                            aria-label="Stakeholder types"
                            styles={getSelectStyles()}
                            menuPortalTarget={document.body}
                            menuPosition="fixed"
                        />
                    </div>
                    <div className="space-y-1">
                        <Label>Customer <span className="text-xs text-gray-500">(reference only)</span></Label>
                        <ReactSelect<{ value: string; label: string }>
                            options={customerOptions}
                            value={customerOptions.find(o => o.value === customer) ?? null}
                            onChange={(opt) => setCustomer(opt?.value ?? null)}
                            isClearable
                            placeholder="None"
                            aria-label="Customer"
                            styles={getSelectStyles()}
                            menuPortalTarget={document.body}
                            menuPosition="fixed"
                        />
                    </div>
                    <div className="space-y-1">
                        <Label>Logo</Label>
                        {showCurrentLogo ? (
                            <div className="flex items-center gap-3">
                                <img
                                    src={stakeholder.logo ?? undefined}
                                    alt={`${stakeholder.stakeholder_name} logo`}
                                    className="h-12 w-12 rounded border border-gray-200 object-contain bg-white"
                                />
                                <Button variant="outline" size="sm" onClick={() => setRemoveLogo(true)}>
                                    Remove or replace
                                </Button>
                            </div>
                        ) : (
                            <CustomAttachment
                                selectedFile={newLogo}
                                onFileSelect={(file) => setNewLogo(file ?? null)}
                                acceptedTypes="image/*"
                                label="Upload Logo"
                            />
                        )}
                    </div>
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={onClose} disabled={isSaving}>Cancel</Button>
                    <Button onClick={handleSave} disabled={!canSave} className="bg-red-600 hover:bg-red-700 text-white">
                        {isSaving && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}
                        Save
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
};
