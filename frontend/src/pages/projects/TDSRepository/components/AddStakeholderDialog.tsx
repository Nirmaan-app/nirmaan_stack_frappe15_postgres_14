import React, { useState } from "react";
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
import { STAKEHOLDER_TYPES, type StakeholderType, type TdsStakeholder } from "@/utils/tdsStakeholders";
import { useUploadTdsFile } from "../../data/tds/useTdsMutations";
import { useAddTdsStakeholder } from "../../data/tds/useTdsStakeholders";

interface AddStakeholderDialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** The Type to start with (a box's role; more can be added), or null to ask (the dialog's top-right button). */
    initialType: StakeholderType | null;
    initialName: string;
    onAdded: (stakeholder: TdsStakeholder) => void;
}

const TYPE_OPTIONS = STAKEHOLDER_TYPES.map(t => ({ value: t, label: t }));

/** "+ Add TDS Stakeholder": a new company in the shared list, with its Types (one or more), name and logo. */
export const AddStakeholderDialog: React.FC<AddStakeholderDialogProps> = ({
    open,
    onOpenChange,
    initialType,
    initialName,
    onAdded,
}) => {
    const [types, setTypes] = useState<StakeholderType[]>(initialType ? [initialType] : []);
    const [name, setName] = useState(initialName);
    const [logo, setLogo] = useState<File | null>(null);
    const [isSaving, setIsSaving] = useState(false);
    const { upload } = useUploadTdsFile();
    const { add } = useAddTdsStakeholder();

    const handleSave = async () => {
        if (!types.length || !name.trim()) return;
        setIsSaving(true);
        try {
            // Unattached and the adder's own: `add_stakeholder` attaches it to the new record.
            const uploaded = logo ? await upload(logo, { isPrivate: true }) : null;
            const stakeholder = await add(types, name.trim(), uploaded?.file_url ?? null);
            toast({ title: "Stakeholder added", description: `${stakeholder.stakeholder_name} is in the list.` });
            onAdded(stakeholder);
            onOpenChange(false);
        } catch (error) {
            toast({ title: "Could not add", description: getFrappeError(error), variant: "destructive" });
        } finally {
            setIsSaving(false);
        }
    };

    return (
        <Dialog open={open} onOpenChange={(next) => { if (!isSaving) onOpenChange(next); }}>
            <DialogContent className="max-w-md max-h-[90vh] overflow-y-auto" data-testid="tds-add-stakeholder-dialog">
                <DialogHeader>
                    <DialogTitle>Add TDS Stakeholder</DialogTitle>
                    <DialogDescription>
                        A company every project's TDS setup can pick. Its Types only help find it: each Type's box
                        lists it first.
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-4">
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
                        <Label>Name <span className="text-red-500">*</span></Label>
                        <Input
                            value={name}
                            onChange={(e) => setName(e.target.value)}
                            placeholder="Company name"
                            aria-label="Stakeholder name"
                        />
                    </div>
                    <div className="space-y-1">
                        <Label>Logo</Label>
                        <CustomAttachment
                            selectedFile={logo}
                            onFileSelect={(file) => setLogo(file ?? null)}
                            acceptedTypes="image/*"
                            label="Upload Logo"
                        />
                    </div>
                </div>
                <DialogFooter>
                    <Button variant="outline" onClick={() => onOpenChange(false)} disabled={isSaving}>
                        Cancel
                    </Button>
                    <Button
                        onClick={handleSave}
                        disabled={isSaving || !types.length || !name.trim()}
                        className="bg-red-600 hover:bg-red-700 text-white"
                    >
                        {isSaving && <Loader2 className="h-4 w-4 mr-2 animate-spin" />}
                        Add
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
};
