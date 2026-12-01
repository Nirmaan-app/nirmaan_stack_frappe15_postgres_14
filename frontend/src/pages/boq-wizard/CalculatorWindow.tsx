/**
 * TB-1 THE CALCULATOR WINDOW (owner 24 Nov 17:23 / 17:24: "a button on the tendering sheet view opens the Electrical / HVAC /
 * later Calculators, all packages and categories, as a PRICE LOOK-UP ONLY (nothing written to a BoQ row)"; 29 Nov 19:29 "5a";
 * the name "Calculator" 19:54 - 20:02; R1, R7).
 *
 * ONE floating window with a package switch built FROM DATA (`CALCULATOR_WORKBOOKS` via `calculatorPackages`): a future
 * package joins by its one line there, with no change here. It opens on the sheet's work package when that is a package
 * (`defaultCalculatorPackage`), else the first one (Electrical).
 *
 * LOOK-UP ONLY, BY CONSTRUCTION: it mounts the Calculator pages' own `PricingCalculator` UNCHANGED, with nothing but its
 * `discipline`. That component reads no BoQ, row, version or lock, has no "Use this value" (the panel renders it only for a
 * BoQ row with an `onUse`, which it never passes) and saves nothing. This window passes NO callback into it - `onUse`,
 * `savedEdits` and the like must never be passed on the BoQ page (the Calculator's sentinel row numbers are small integers that
 * could match a real row, TB-R0 Q2). The cost side shows only to Admin / Estimates, as on the Calculator pages (the page shows
 * the button only to them anyway). Each package switch remounts the Calculator (`key`), so a switch starts blank, as opening that
 * package's Calculator page does.
 */
import { memo, useMemo, useState } from "react";
import { FloatingWindow } from "./FloatingWindow";
import { CALCULATOR_WORKBOOKS, PricingCalculator } from "@/pages/pricing/PricingCalculator";
import { TENDERING_ACTION_ROW, calculatorPackages, defaultCalculatorPackage } from "./tenderingTools";
import { cn } from "@/lib/utils";

/** The window's title (and the button's words on the page). */
export const CALCULATOR_WINDOW_TITLE = "Calculator";

export interface CalculatorWindowProps {
  /** The sheet's work packages (the page's "WP" badge). */
  workPackages: readonly string[];
  onClose: () => void;
  /** The package data; the Calculator pages' own map unless a test passes another. */
  workbooks?: Readonly<Record<string, string>>;
}

function CalculatorWindowImpl({ workPackages, onClose, workbooks = CALCULATOR_WORKBOOKS }: CalculatorWindowProps) {
  const packages = useMemo(() => calculatorPackages(workbooks), [workbooks]);
  // The opening package is chosen once, when the window opens (the user's switch wins after that).
  const [pkg, setPkg] = useState<string | null>(() => defaultCalculatorPackage(workPackages, packages));
  const bar = (
    <div role="tablist" aria-label="Package" className="inline-flex items-center rounded-md border border-border bg-background p-0.5">
      {packages.map((p) => (
        <button key={p} type="button" role="tab" aria-selected={p === pkg} data-package={p} onClick={() => setPkg(p)}
          className={cn("rounded px-2 py-0.5 text-xs focus:outline-none focus:ring-2 focus:ring-ring",
            p === pkg ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted")}>
          {p}
        </button>
      ))}
    </div>
  );
  return (
    <FloatingWindow title={CALCULATOR_WINDOW_TITLE} onClose={onClose} size={{ width: 880, height: 620 }} offset={24} bar={bar}
      anchorSelector={TENDERING_ACTION_ROW} side="left" testId="calculator-window">
      <div className="flex h-full min-h-0 flex-col">
        {pkg ? <PricingCalculator key={pkg} discipline={pkg} /> : (
          <p className="p-4 text-sm text-muted-foreground">No Calculator package is set up.</p>
        )}
      </div>
    </FloatingWindow>
  );
}

/** PURE. Two props objects are the same window: the page rebuilds its work-package list on every render, so it is compared by
 *  value (the window reads it only when it opens anyway); `onClose` and `workbooks` by identity. */
export function sameCalculatorProps(a: CalculatorWindowProps, b: CalculatorWindowProps): boolean {
  return a.onClose === b.onClose && a.workbooks === b.workbooks
    && a.workPackages.length === b.workPackages.length && a.workPackages.every((w, i) => w === b.workPackages[i]);
}

/** Memo'd with `sameCalculatorProps`, so a page re-render never re-renders the Calculator inside. */
export const CalculatorWindow = memo(CalculatorWindowImpl, sameCalculatorProps);
