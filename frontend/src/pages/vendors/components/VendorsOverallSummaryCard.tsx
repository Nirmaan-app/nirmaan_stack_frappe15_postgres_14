import React from 'react';
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Package } from "lucide-react";
import { TailSpin } from "react-loader-spinner";

/**
 * The count card above a Vendors list tab: that tab's total (owner, 2026-12-05: it follows the open tab, PO/WO
 * Vendors or Expense Vendors, never every vendor). The page loads the counts once, for the tab buttons and this card.
 */
export const VendorsOverallSummaryCard: React.FC<{
    title: string;
    count: number | undefined;
    isLoading: boolean;
    error?: unknown;
}> = ({ title, count, isLoading, error }) => (
    <Card className="hover:animate-shadow-drop-center">
        <CardHeader className="flex flex-row items-center justify-between pb-2">
            <CardTitle className="text-base font-semibold">{title}</CardTitle>
            <Package className="h-5 w-5 text-muted-foreground" />
        </CardHeader>
        <CardContent>
            <div className="text-2xl font-bold">
                {isLoading ? <TailSpin visible={true} height="28" width="28" color="#D03B45" radius="1" />
                    : error ? <span className="text-sm text-destructive">Error</span>
                        : count ?? '0'}
            </div>
        </CardContent>
    </Card>
);
