import React, { useRef, useState, useEffect, useMemo } from 'react';
import { X, RefreshCw } from 'lucide-react';
import CreatableSelect from "react-select/creatable";
import { components, type MenuListProps } from "react-select";
import { CustomAttachment } from '../../../../components/helpers/CustomAttachment';
import { Label } from "@/components/ui/label";
import { getSelectStyles } from "@/config/selectTheme";
import {
    canAddAsNew,
    companyMenuMessage,
    isAddOption,
    stakeholderOptionGroups,
    type StakeholderOption,
    type StakeholderType,
    type TdsStakeholder,
} from "@/utils/tdsStakeholders";
import { Switch } from "@/components/ui/switch";
import { StakeholderTypeTag } from "@/pages/tds/stakeholders/StakeholderTypeTag";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

interface RoleCardProps {
    label: StakeholderType;
    placeholder: string;
    icon: React.ReactNode;
    /** The box's company: its name, and the picked stakeholder (null for a name the project had saved). */
    value: string;
    stakeholder: string | null;
    /** Every TDS Stakeholder: the box lists them all, its own Type first. */
    stakeholders: readonly TdsStakeholder[];
    /** Loading the list failed: the menu says so, and "+ Add" is not offered (it would fail too). */
    listFailed?: boolean;
    onPick: (stakeholder: TdsStakeholder) => void;
    /** "+ Add '<typed>' as a new stakeholder": a missing company, added to the list with this box's Type. */
    onAddNew: (typedName: string) => void;
    logo: File | string | null;
    onLogoUpload: (file: File) => void;
    onLogoRemove: () => void;
    error?: string;
    enabled: boolean;
    onEnableChange: (enabled: boolean) => void;
    helperText?: React.ReactNode;
}

/**
 * The company menu's list, scrolled by the mouse wheel. The menu is portalled to <body> above the TDS setup dialog,
 * and a modal Radix dialog blocks wheel scrolling outside itself, so the list scrolls itself here and lets the wheel
 * through only at its top or bottom (as `FuzzySearchSelect` does). Module-level, so react-select keeps one
 * component identity and the open menu is never remounted.
 */
const WheelScrollMenuList = (props: MenuListProps<StakeholderOption, false>) => {
    const handleWheel = (e: React.WheelEvent<HTMLDivElement>) => {
        const list = e.currentTarget;
        const atTop = list.scrollTop <= 0;
        const atBottom = list.scrollTop + list.clientHeight >= list.scrollHeight - 1;
        if ((e.deltaY < 0 && atTop) || (e.deltaY > 0 && atBottom)) return;
        e.stopPropagation();
        list.scrollTop += e.deltaY;
    };
    return <components.MenuList {...props} innerProps={{ ...(props.innerProps || {}), onWheel: handleWheel }} />;
};

export const RoleCard: React.FC<RoleCardProps> = ({
    label,
    placeholder,
    icon,
    value,
    stakeholder,
    stakeholders,
    listFailed = false,
    onPick,
    onAddNew,
    logo,
    onLogoUpload,
    onLogoRemove,
    error,
    enabled,
    onEnableChange,
    helperText
}) => {
    const [previewUrl, setPreviewUrl] = useState<string | null>(null);
    const fileInputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        if (logo instanceof File) {
            const url = URL.createObjectURL(logo);
            setPreviewUrl(url);
            return () => URL.revokeObjectURL(url);
        } else if (typeof logo === 'string') {
            setPreviewUrl(logo);
        } else {
            setPreviewUrl(null);
        }
    }, [logo]);

    const groups = useMemo(() => stakeholderOptionGroups(stakeholders, label), [stakeholders, label]);
    // What the menu shows for the typed text: the app's fuzzy search, inside each group (react-select's own
    // filter is off, so it can't drop what the search found).
    const [query, setQuery] = useState("");
    const menuGroups = useMemo(
        () => stakeholderOptionGroups(stakeholders, label, query),
        [stakeholders, label, query]
    );
    // A name the project saved before the list existed shows as it is until a company is picked.
    const selected = useMemo<StakeholderOption | null>(() => {
        if (stakeholder) return groups.flatMap(g => g.options).find(o => o.value === stakeholder) ?? null;
        if (!value) return null;
        return { value: `saved:${value}`, label: value, types: ["Saved on this project"], stakeholder: null };
    }, [groups, stakeholder, value]);

    const handleReplaceClick = () => {
        if (!enabled) return;
        fileInputRef.current?.click();
    };

    const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        if (file) {
            onLogoUpload(file);
        }
        // Reset the input value so the same file can be selected again
        if (e.target) {
            e.target.value = '';
        }
    };

    return (
        <div className={cn(
            "bg-[#f8f9fB] rounded-xl border border-gray-200 shadow-sm p-5 flex flex-col gap-4 h-full transition-all relative overflow-hidden",
            !enabled && "opacity-60 bg-gray-50 pointer-events-none"
        )}>
            {/* Header */}
            <div className="flex items-center justify-between gap-2 text-gray-700 pointer-events-auto">
                <div className="flex items-center gap-2">
                    {icon}
                    <Label className="text-sm font-semibold flex items-center gap-1">
                        {label} <span className="text-red-500">*</span>
                    </Label>
                </div>
                <Switch 
                    checked={enabled} 
                    onCheckedChange={onEnableChange}
                    className="data-[state=checked]:bg-green-500"
                />
            </div>

            {/* Company picker: a typed name is only a search; Confirm takes a picked company. */}
            <div className="space-y-1" data-testid={`tds-setup-box-${label}`}>
                <CreatableSelect<StakeholderOption>
                    options={menuGroups}
                    filterOption={null}
                    onInputChange={(text) => setQuery(text)}
                    value={selected}
                    onChange={(opt) => { if (opt?.stakeholder) onPick(opt.stakeholder); }}
                    onCreateOption={(typed) => onAddNew(typed.trim())}
                    formatCreateLabel={(typed) => `+ Add '${typed.trim()}' as a new stakeholder`}
                    isValidNewOption={(typed) => !listFailed && canAddAsNew(typed, stakeholders)}
                    // In the menu: the full name on its own line (it wraps, never cut off), its Type tags below it. In
                    // the box itself: the name only.
                    formatOptionLabel={(opt, meta) =>
                        // The "+ Add '…'" row: blue, and drawn without Types (it has none).
                        isAddOption(opt) ? (
                            <span className="font-semibold text-blue-600">{opt.label}</span>
                        ) : meta.context === "menu" ? (
                            <span className="flex flex-col gap-1">
                                <span className="whitespace-normal break-words leading-snug">{opt.label}</span>
                                {(opt.types?.length ?? 0) > 0 && (
                                    <span className="flex flex-wrap gap-1">
                                        {opt.types.map(t => <StakeholderTypeTag key={t} type={t} />)}
                                    </span>
                                )}
                            </span>
                        ) : (
                            <span className="truncate">{opt.label}</span>
                        )
                    }
                    components={{ MenuList: WheelScrollMenuList }}
                    placeholder={placeholder}
                    isDisabled={!enabled}
                    aria-label={`${label} company`}
                    styles={getSelectStyles()}
                    menuPortalTarget={document.body}
                    menuPosition="fixed"
                    noOptionsMessage={() => companyMenuMessage(listFailed)}
                />
                {error && <span className="text-xs text-red-500 font-medium">{error}</span>}
            </div>

            {/* Logo Upload */}
            <div className="mt-auto pt-2 pointer-events-auto">
                <input
                    type="file"
                    ref={fileInputRef}
                    onChange={handleFileChange}
                    accept="image/*"
                    className="hidden"
                />
                {previewUrl ? (
                    <div className="flex flex-col gap-2">
                        <div className="flex items-center justify-between p-2 bg-accent/10 rounded-md">
                            <div className="flex items-center gap-2 flex-1 min-w-0">
                                <a
                                    href={previewUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-sm truncate max-w-[150px] hover:underline text-primary"
                                >
                                    {typeof logo === 'string' ? logo.split('/').pop() : (logo instanceof File ? logo.name : 'Selected file')}
                                </a>
                            </div>
                            
                            <button
                                type="button"
                                disabled={!enabled}
                                onClick={onLogoRemove}
                                className="p-1 rounded-full hover:bg-accent/20 transition-colors"
                                aria-label="Remove file"
                            >
                                <X className="h-4 w-4 text-destructive" aria-hidden="true" />
                            </button>
                        </div>
                        <Button 
                            variant="outline" 
                            size="sm" 
                            className="w-full text-xs h-8 gap-2 border-dashed border-primary/50 text-primary hover:bg-primary/5"
                            onClick={handleReplaceClick}
                            disabled={!enabled}
                        >
                            <RefreshCw className="h-3 w-3" />
                            Replace Logo
                        </Button>
                    </div>
                ) : helperText ? (
                    <div className="flex flex-col gap-2">
                        <div className="text-center">
                            {helperText}
                        </div>
                        <Button 
                            variant="outline" 
                            size="sm" 
                            className="w-full text-xs h-8 gap-2 border-dashed border-primary/50 text-primary hover:bg-primary/5"
                            onClick={handleReplaceClick}
                            disabled={!enabled}
                        >
                            <RefreshCw className="h-3 w-3" />
                            Replace Logo
                        </Button>
                    </div>
                ) : (
                    <CustomAttachment
                        selectedFile={logo as File | null}
                        onFileSelect={(file) => {
                            if (file) {
                                onLogoUpload(file);
                            } else {
                                onLogoRemove();
                            }
                        }}
                        disabled={!enabled}
                        acceptedTypes="image/*"
                        label="Upload Logo"
                    />
                )}
            </div>
            
        </div>
    );
};
