import React, { useState } from 'react';
import {
    Building2,
    User,
    HardHat,
    PencilRuler,
    Briefcase,
    Settings2,
    Plus,
} from 'lucide-react';
import {
    Dialog,
    DialogContent,
    DialogTitle,
    DialogDescription
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import {
    boxError,
    defaultMepContractor,
    pickedBox,
    type StakeholderBox,
    type StakeholderType,
    type TdsStakeholder,
} from "@/utils/tdsStakeholders";
import { RoleCard } from './RoleCard';
import { AddStakeholderDialog } from './AddStakeholderDialog';
import { useTdsStakeholders } from '../../data/tds/useTdsStakeholders';

interface SetupTDSRepositoryDialogProps {
    isOpen: boolean;
    onClose: () => void;
    onConfirm: (data: TDSRepositoryData) => void;
    initialData?: Partial<TDSRepositoryData>;
    isLoading?: boolean;
}

export interface TDSRepositoryData {
    client: RoleData;
    projectManager: RoleData;
    architect: RoleData;
    consultant: RoleData;
    gcContractor: RoleData;
    mepContractor: RoleData;
}

/**
 * One setup box as saved or exported. The stakeholder fields are set only by the setup dialog: which company was
 * picked, where the logo came from (`logoActionOf` decides what saving does with it) and the name the project
 * had saved when the dialog opened.
 */
export interface RoleData {
    name: string;
    logo: File | string | null;
    enabled: boolean;
    stakeholder?: string | null;
    logoFrom?: StakeholderBox["logoFrom"];
    savedName?: string;
}

type RoleKey = keyof TDSRepositoryData;

const BOXES: { key: RoleKey; type: StakeholderType; icon: React.ReactNode }[] = [
    { key: 'client', type: 'Client', icon: <Building2 className="w-5 h-5" /> },
    { key: 'projectManager', type: 'Project Manager', icon: <User className="w-5 h-5" /> },
    { key: 'architect', type: 'Architect', icon: <PencilRuler className="w-5 h-5" /> },
    { key: 'consultant', type: 'Consultant', icon: <Briefcase className="w-5 h-5" /> },
    { key: 'gcContractor', type: 'GC Contractor', icon: <Building2 className="w-5 h-5" /> },
    { key: 'mepContractor', type: 'MEP Contractor', icon: <HardHat className="w-5 h-5" /> },
];

/** A box as the dialog opens it: a saved project's name and logo stay as they are until edited. */
const openedBox = (saved?: Partial<RoleData>): StakeholderBox => ({
    name: saved?.name || '',
    logo: saved?.logo || null,
    enabled: saved?.enabled ?? true,
    stakeholder: null,
    logoFrom: saved?.logo ? 'saved' : 'none',
    savedName: saved?.name || undefined,
});

/** Who the Add Stakeholder dialog adds for: a box (its Type, and the typed name, picked once added) or the list. */
interface AddRequest {
    box: RoleKey | null;
    type: StakeholderType | null;
    name: string;
    seq: number;
}

export const SetupTDSRepositoryDialog: React.FC<SetupTDSRepositoryDialogProps> = ({
    isOpen,
    onClose,
    onConfirm,
    initialData,
    isLoading = false
}) => {
    const isNewSetup = !initialData;
    const [formData, setFormData] = useState<Record<RoleKey, StakeholderBox>>(() => ({
        client: openedBox(initialData?.client),
        projectManager: openedBox(initialData?.projectManager),
        architect: openedBox(initialData?.architect),
        consultant: openedBox(initialData?.consultant),
        gcContractor: openedBox(initialData?.gcContractor),
        mepContractor: openedBox(initialData?.mepContractor),
    }));
    // A new setup starts MEP Contractor on Nirmaan, until the box is touched. Derived, not copied in an effect:
    // the list arrives after the dialog's state is made.
    const [mepTouched, setMepTouched] = useState(false);
    const [errors, setErrors] = useState<Partial<Record<RoleKey, string>>>({});
    const [addRequest, setAddRequest] = useState<AddRequest | null>(null);

    const { data: stakeholders, error: stakeholdersError } = useTdsStakeholders(isOpen);
    const list = stakeholders ?? [];
    const nirmaan = defaultMepContractor(list);

    const boxOf = (key: RoleKey): StakeholderBox =>
        key === 'mepContractor' && isNewSetup && !mepTouched && nirmaan && !formData.mepContractor.stakeholder
            ? pickedBox(formData.mepContractor, nirmaan)
            : formData[key];

    const update = (key: RoleKey, change: (box: StakeholderBox) => StakeholderBox) => {
        const next = change(boxOf(key));
        if (key === 'mepContractor') setMepTouched(true);
        setFormData(prev => ({ ...prev, [key]: next }));
        if (errors[key]) setErrors(prev => ({ ...prev, [key]: undefined }));
    };

    const handlePick = (key: RoleKey, stakeholder: TdsStakeholder) => update(key, box => pickedBox(box, stakeholder));

    const handleAdded = (stakeholder: TdsStakeholder) => {
        if (addRequest?.box) handlePick(addRequest.box, stakeholder);
    };

    const handleConfirm = () => {
        const boxes = Object.fromEntries(BOXES.map(({ key }) => [key, boxOf(key)])) as Record<RoleKey, StakeholderBox>;
        const newErrors: Partial<Record<RoleKey, string>> = {};
        BOXES.forEach(({ key }) => {
            const error = boxError(boxes[key]);
            if (error) newErrors[key] = error;
        });
        setErrors(newErrors);
        if (Object.keys(newErrors).length === 0) onConfirm(boxes);
    };

    return (
        <Dialog open={isOpen} onOpenChange={(open) => !open && !isLoading && onClose()}>
            <DialogContent className="max-w-[1000px]  p-0 gap-0 overflow-hidden">
                {/* Header */}
                <div className="px-6 py-4 bg-gray-100 border-b border-gray-300">
                    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                        <div className="flex items-start gap-4">
                            <div className="p-2 bg-blue-50 rounded-lg text-blue-600">
                                <Settings2 className="w-6 h-6" />
                            </div>
                            <div className="space-y-1">
                                <DialogTitle className="text-xl font-semibold text-gray-900">
                                    Set up TDS Repository
                                </DialogTitle>
                                <DialogDescription className="text-sm text-gray-500">
                                    Pick each company from the TDS Stakeholders list. These details will appear for all TDS submissions for this project
                                </DialogDescription>
                            </div>
                        </div>
                        <Button
                            variant="outline"
                            size="sm"
                            className="self-start shrink-0 sm:mr-6"
                            onClick={() => setAddRequest({ box: null, type: null, name: '', seq: Date.now() })}
                        >
                            <Plus className="w-4 h-4 mr-1" />
                            Add TDS Stakeholder
                        </Button>
                    </div>
                </div>

                {/* Body */}
                <div className="p-6 overflow-y-auto max-h-[70vh]">
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                        {BOXES.map(({ key, type, icon }) => {
                            const box = boxOf(key);
                            return (
                                <RoleCard
                                    key={key}
                                    label={type}
                                    placeholder={`Search ${type}...`}
                                    icon={icon}
                                    value={box.name}
                                    stakeholder={box.stakeholder}
                                    stakeholders={list}
                                    listFailed={!!stakeholdersError}
                                    onPick={(s) => handlePick(key, s)}
                                    onAddNew={(typed) => setAddRequest({ box: key, type, name: typed, seq: Date.now() })}
                                    logo={box.logo}
                                    onLogoUpload={(file) => update(key, b => ({ ...b, logo: file, logoFrom: 'upload' }))}
                                    onLogoRemove={() => update(key, b => ({ ...b, logo: null, logoFrom: 'none' }))}
                                    error={errors[key]}
                                    enabled={box.enabled}
                                    onEnableChange={(val) => update(key, b => ({ ...b, enabled: val }))}
                                    helperText={key === 'mepContractor' ? (
                                        <span className="text-[10px] mb-2 text-red-500/90 text-center italic leading-tight">
                                            Default is Nirmaan logo. Upload to replace.
                                        </span>
                                    ) : undefined}
                                />
                            );
                        })}
                    </div>
                </div>

                {/* Footer */}
                <div className="px-6 py-4  border-t bg-gray-100 border-gray-300 flex justify-end gap-3">
                    <Button variant="outline" onClick={onClose} disabled={isLoading} className="border-gray-300 text-gray-700 hover:bg-gray-50">
                        Cancel
                    </Button>
                    <Button
                        onClick={handleConfirm}
                        disabled={isLoading}
                        className="bg-red-600 hover:bg-red-700 text-white min-w-[100px]"
                    >
                        {isLoading ? "Saving..." : "Confirm"}
                    </Button>
                </div>
            </DialogContent>

            {addRequest && (
                <AddStakeholderDialog
                    key={addRequest.seq}
                    open
                    onOpenChange={(open) => { if (!open) setAddRequest(null); }}
                    initialType={addRequest.type}
                    initialName={addRequest.name}
                    onAdded={handleAdded}
                />
            )}
        </Dialog>
    );
};
