import React, { useState } from "react";
import {
    AlertDialog,
    AlertDialogCancel,
    AlertDialogContent,
    AlertDialogDescription,
    AlertDialogFooter,
    AlertDialogHeader,
    AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { toast } from "@/components/ui/use-toast";
import { getFrappeError } from "@/utils/frappeErrors";
import type { TdsStakeholder } from "@/utils/tdsStakeholders";
import { useDeleteTdsStakeholder } from "@/pages/projects/data/tds/useTdsStakeholders";

interface DeleteTdsStakeholderDialogProps {
    /** The company to delete; null closes the dialog. */
    stakeholder: TdsStakeholder | null;
    onClose: () => void;
}

/**
 * Delete one TDS Stakeholder, after a confirm. Admin and the Software Developer only. Allowed at any time: every
 * project that picked the company keeps its own name and logo copy (ADR-0056, D4).
 */
export const DeleteTdsStakeholderDialog: React.FC<DeleteTdsStakeholderDialogProps> = ({ stakeholder, onClose }) => {
    const { remove } = useDeleteTdsStakeholder();
    const [isDeleting, setIsDeleting] = useState(false);

    if (!stakeholder) return null;

    const handleDelete = async () => {
        setIsDeleting(true);
        try {
            await remove(stakeholder.name);
            toast({ title: "Stakeholder deleted", description: `${stakeholder.stakeholder_name} is out of the list.` });
            onClose();
        } catch (error) {
            toast({ title: "Could not delete", description: getFrappeError(error), variant: "destructive" });
        } finally {
            setIsDeleting(false);
        }
    };

    return (
        <AlertDialog open onOpenChange={(open) => { if (!open && !isDeleting) onClose(); }}>
            <AlertDialogContent data-testid="tds-delete-stakeholder-dialog">
                <AlertDialogHeader>
                    <AlertDialogTitle>Delete {stakeholder.stakeholder_name}?</AlertDialogTitle>
                    <AlertDialogDescription>
                        Projects already set up keep its name and logo. New TDS setups can't pick it any more; anyone
                        can add it again with "+ Add".
                    </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                    <AlertDialogCancel disabled={isDeleting}>Cancel</AlertDialogCancel>
                    <Button onClick={handleDelete} disabled={isDeleting} className="bg-red-600 hover:bg-red-700 text-white">
                        {isDeleting ? "Deleting..." : "Delete"}
                    </Button>
                </AlertDialogFooter>
            </AlertDialogContent>
        </AlertDialog>
    );
};
