import React, { useEffect, useRef, useState } from "react";
import { ImageOff, Trash2, Undo2, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { logoFieldState } from "@/utils/tdsStakeholders";

interface StakeholderLogoFieldProps {
    /** The company's name, for the image's alt text. */
    companyName: string;
    /** The logo the company has now (its URL), or none. */
    current: string | null | undefined;
    /** A file chosen to replace it, saved when the dialog is saved. */
    chosen: File | null;
    /** The current logo is marked for removal, done when the dialog is saved. */
    removed: boolean;
    onChoose: (file: File) => void;
    onRemove: () => void;
    /** Back to the logo the company has now. */
    onUndo: () => void;
}

/**
 * The Logo field of the TDS Stakeholder edit dialog. The logo prints on the TDS documents of every project that picks
 * the company, so it is shown large enough to judge, with separate Replace and Remove, and Undo until the dialog is
 * saved. Nothing is uploaded or removed here: the dialog does that on Save.
 */
export const StakeholderLogoField: React.FC<StakeholderLogoFieldProps> = ({
    companyName,
    current,
    chosen,
    removed,
    onChoose,
    onRemove,
    onUndo,
}) => {
    const inputRef = useRef<HTMLInputElement>(null);
    const [chosenUrl, setChosenUrl] = useState<string | null>(null);
    const state = logoFieldState(current, chosen, removed);

    useEffect(() => {
        if (!chosen) {
            setChosenUrl(null);
            return;
        }
        const url = URL.createObjectURL(chosen);
        setChosenUrl(url);
        return () => URL.revokeObjectURL(url);
    }, [chosen]);

    const pickFile = () => inputRef.current?.click();
    const shown = state === "new" ? chosenUrl : state === "current" ? current : null;

    return (
        <div className="space-y-1.5" data-testid="tds-stakeholder-logo-field">
            <Label>Logo</Label>
            <input
                ref={inputRef}
                type="file"
                accept="image/*"
                className="hidden"
                aria-label={`Choose a logo for ${companyName}`}
                onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) onChoose(file);
                    e.target.value = "";
                }}
            />
            <div className="flex items-start gap-3">
                <div
                    className={
                        shown
                            ? "flex h-24 w-40 shrink-0 items-center justify-center rounded-md border border-gray-200 bg-white p-2"
                            : "flex h-24 w-40 shrink-0 flex-col items-center justify-center gap-1 rounded-md border border-dashed border-gray-300 bg-gray-50 text-xs text-gray-500"
                    }
                >
                    {shown ? (
                        <img src={shown} alt={`${companyName} logo`} className="max-h-full max-w-full object-contain" />
                    ) : (
                        <>
                            <ImageOff className="h-5 w-5" aria-hidden="true" />
                            {state === "removed" ? "Logo removed" : "No logo yet"}
                        </>
                    )}
                </div>

                <div className="flex min-w-0 flex-col gap-2">
                    {state === "current" && (
                        <>
                            <Button type="button" variant="outline" size="sm" onClick={pickFile}>
                                <Upload className="mr-1.5 h-3.5 w-3.5" /> Replace
                            </Button>
                            <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                className="text-red-600 hover:bg-red-50 hover:text-red-700"
                                onClick={onRemove}
                            >
                                <Trash2 className="mr-1.5 h-3.5 w-3.5" /> Remove
                            </Button>
                        </>
                    )}
                    {state === "new" && (
                        <>
                            <span className="truncate text-xs text-gray-600" title={chosen?.name}>
                                New logo: {chosen?.name}
                            </span>
                            <Button type="button" variant="outline" size="sm" onClick={pickFile}>
                                <Upload className="mr-1.5 h-3.5 w-3.5" /> Choose another
                            </Button>
                            <Button type="button" variant="ghost" size="sm" onClick={onUndo}>
                                <Undo2 className="mr-1.5 h-3.5 w-3.5" /> Undo
                            </Button>
                        </>
                    )}
                    {state === "removed" && (
                        <>
                            <Button type="button" variant="outline" size="sm" onClick={onUndo}>
                                <Undo2 className="mr-1.5 h-3.5 w-3.5" /> Undo
                            </Button>
                            <Button type="button" variant="ghost" size="sm" onClick={pickFile}>
                                <Upload className="mr-1.5 h-3.5 w-3.5" /> Upload a new one
                            </Button>
                        </>
                    )}
                    {state === "none" && (
                        <Button type="button" variant="outline" size="sm" onClick={pickFile}>
                            <Upload className="mr-1.5 h-3.5 w-3.5" /> Upload logo
                        </Button>
                    )}
                </div>
            </div>
            <p className="text-xs text-gray-500">
                {state === "new" || state === "removed"
                    ? "Not saved yet: it changes when you press Save."
                    : "Printed on the TDS documents of projects that pick this company from now on. Projects already set up keep theirs."}
            </p>
        </div>
    );
};
