// One handover document of one package, opened from its checklist row: the typed forms, the
// library-backed templates (part picks + blanks), or the read-only records of a from-app document.
// "Mark as Done" (owner 2026-10-06, was Save) writes the row's `form_data` and makes it Done in the same
// write (update_row).
//
// ZONES (hodZones.ts): the five ZONE_DOCUMENTS can be filled once per zone of the site. The dialog edits
// a list of zones; the form shows the active one. A document that never adds a zone is one zone, edited
// and saved exactly as before.

import { CheckCircle2, Loader2, Plus } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { toast } from "@/components/ui/use-toast";
import { getFrappeError } from "@/utils/frappeErrors";
import { AddZoneDialog } from "@/pages/CommissionReport/report-wizard/AddZoneDialog";
import { ZoneTabBar } from "@/pages/CommissionReport/report-wizard/ZoneTabBar";

import {
  AtticForm,
  EscalationForm,
  InventoryForm,
  KeyListForm,
} from "./forms/TableForms";
import {
  CompletionForm,
  LibraryForm,
  ToolsForm,
  WarrantyForm,
} from "./forms/TemplateForms";
import { MaintenanceForm } from "./forms/MaintenanceForm";
import { SourcesView } from "./forms/SourcesView";
import { ZoneLocationField } from "./forms/ZoneLocationField";
import { useSystemLibrary } from "./hodApi";
import {
  asObjectList,
  asString,
  asStringList,
  compactMaintenanceChecks,
  compactRows,
  compactTextMap,
} from "./hodRules";
import {
  LOCATED_DOCUMENTS,
  matchingZone,
  readZones,
  shownLocation,
  withNewZones,
  withTidyLocation,
  withZoneForm,
  withZoneMoved,
  writeZones,
  zoneHasEntries,
  ZONE_DOCUMENTS,
  type HodZone,
} from "./hodZones";
import type { HodDocumentMeta, HodRow } from "./types";

/** Documents whose header block prints a DATE the user may set (empty prints blank -- owner 2026-10-06; it
 *  used to print the download day). The Maintenance Checklist
 *  asks for the date of the check inside its own form (empty stays blank on paper); the Warranty prints its
 *  commissioning date instead. */
const DATED = new Set([
  "escalation_chart",
  "inventory_list",
  "attic_stock_list",
  "key_list",
]);
const LIST_LABELS: Record<string, [string, string]> = {
  dos_donts: ["Do's", "Don't"],
};

/** Tidy the draft before it is stored: drop empty grid rows, keep defaults the screen displayed. */
function finalize(
  key: string,
  draft: Record<string, unknown>,
  ctx: { warrantyDate: string; included?: string[]; projectLocation: string },
): Record<string, unknown> {
  const out = LOCATED_DOCUMENTS.has(key)
    ? withTidyLocation(draft, ctx.projectLocation)
    : { ...draft };
  // A library document shows its parts already ticked, from the library's own default -- so someone who
  // agrees with it changes NOTHING and the draft never gains an `included` key, and the save stored an
  // empty form. Writing the EFFECTIVE list records the decision that was on screen. The binder is
  // unaffected -- `included_library` already falls back to the same default.
  if (ctx.included && !Array.isArray(out.included)) out.included = ctx.included;
  // The Attic Stock List is NOT compacted (owner 2026-09-25): its printed sheet must carry exactly the
  // rows the dialog showed, blanks included, because the blanks are what people write in by hand.
  // Dropping them here made the sheet print only the filled rows.
  if (key === "key_list") out.rows = compactRows(asObjectList(out.rows));
  if (key === "attic_stock_list") out.rows = asObjectList(out.rows);
  if (key === "inventory_list") {
    out.locations = asObjectList<{ name?: string; qty?: unknown[] }>(
      out.locations,
    ).filter(
      (l) =>
        asString(l.name).trim() ||
        (l.qty || []).some((q) => asString(q).trim()),
    );
  }
  if (key === "equipment_warranty" && Array.isArray(out.equipment)) {
    out.equipment = (out.equipment as unknown[])
      .map(asString)
      .map((s) => s.trim())
      .filter(Boolean);
  }
  // The tools take no remarks any more (owner 2026-10-06): Mark as Done clears any saved earlier.
  if (key === "recommended_tools") delete out.tool_remarks;
  if (key === "maintenance_checklist") {
    if (out.checks !== undefined) out.checks = compactMaintenanceChecks(out.checks);
    if (out.dates !== undefined) {
      const dates = compactTextMap(out.dates);
      // The two per-period dates SUPERSEDE the single date this document used before the split, so the
      // old key goes -- otherwise it would keep coming back as the fallback for a date just cleared.
      delete out.date;
      if (Object.keys(dates).length) out.dates = dates;
      else delete out.dates;
    }
  }
  if (
    key === "completion_certificate" &&
    !asString(out.commissioning_date) &&
    ctx.warrantyDate
  ) {
    out.commissioning_date = ctx.warrantyDate;
  }
  return out;
}

export interface DocumentDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projectId: string;
  customerName: string;
  /** The project's address as the sheet prints it (`project_info.location`): the Location box's default. */
  projectLocation: string;
  hodSystem: string;
  displayName: string;
  row: HodRow;
  meta: HodDocumentMeta;
  /** The other rows of this package (the completion certificate borrows the warranty's date). */
  siblings: HodRow[];
  readOnly: boolean;
  onSave: (formData: Record<string, unknown>) => Promise<void>;
  /** From Nirmaan documents: keep the ticked reports and download them. */
  onDownloadSelected: (selected: string[]) => Promise<void>;
  onSaveSelected: (selected: string[]) => Promise<void>;
}

export const DocumentDialog: React.FC<DocumentDialogProps> = ({
  open,
  onOpenChange,
  projectId,
  customerName,
  projectLocation,
  hodSystem,
  displayName,
  row,
  meta,
  siblings,
  readOnly,
  onSave,
  onDownloadSelected,
  onSaveSelected,
}) => {
  const [zones, setZones] = React.useState<HodZone[]>(() =>
    readZones(row.form_data),
  );
  const [active, setActive] = React.useState(0);
  const [addZoneOpen, setAddZoneOpen] = React.useState(false);
  const [saving, setSaving] = React.useState(false);

  // Fresh draft every time the dialog opens (never carry an abandoned edit over).
  React.useEffect(() => {
    if (open) {
      setZones(readZones(row.form_data));
      setActive(0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const zoned = ZONE_DOCUMENTS.has(meta.key);
  const activeIndex = Math.min(active, zones.length - 1);
  const zone = zones[activeIndex];
  // What the form edits: the active zone (the whole document when it has one zone).
  const draft = zone.form;
  const setDraft = (next: Record<string, unknown>) =>
    setZones((current) => withZoneForm(current, activeIndex, next));

  const needsLibrary = meta.kind === "template";
  const { library, isLoading: libraryLoading } = useSystemLibrary(
    projectId,
    hodSystem,
    open && needsLibrary,
  );
  // A Completion Certificate zone borrows the commissioning date of the Warranty zone with the same name,
  // else of the Warranty's first zone (a Warranty without zones is one zone).
  const warrantyZones = readZones(
    siblings.find((r) => r.document === "equipment_warranty")?.form_data,
  );
  const warrantyDateFor = (label: string) =>
    asString(matchingZone(warrantyZones, label)?.form.commissioning_date);
  const warrantyDate = warrantyDateFor(zone.label);

  // What the library screen is SHOWING as included: the row's own picks, else the library's default,
  // else the single block this document has. Undefined for anything that is not a library document.
  const libraryKey = meta.library ?? "";
  const libraryBlocks = library?.contents[libraryKey] ?? [];
  const effectiveIncluded = needsLibrary && libraryBlocks.length
    ? (asStringList(draft.included) ??
      (libraryBlocks.length > 1
        ? (library?.default_included[libraryKey] ?? [])
        : [libraryBlocks[0].sub_system || "all"]))
    : undefined;

  const isFromApp = meta.kind === "app";
  const editable = !readOnly && !isFromApp;

  const save = async () => {
    setSaving(true);
    try {
      await onSave(
        writeZones(
          zones.map((z) => ({
            ...z,
            form: finalize(meta.key, z.form, {
              warrantyDate: warrantyDateFor(z.label),
              included: effectiveIncluded,
              projectLocation,
            }),
          })),
        ),
      );
      onOpenChange(false);
    } catch (error: any) {
      toast({
        title: "Could not save",
        description: getFrappeError(error),
        variant: "destructive",
      });
    } finally {
      setSaving(false);
    }
  };

  const formProps = { value: draft, onChange: setDraft, readOnly: !editable };

  const renameZone = (index: number, label: string) =>
    setZones(zones.map((z, i) => (i === index ? { ...z, label } : z)));
  const moveZone = (from: number, to: number) => {
    const next = withZoneMoved(zones, from, to);
    setZones(next);
    setActive(Math.max(0, next.findIndex((z) => z.id === zone.id)));
  };
  const deleteZone = (index: number) => {
    if (zones.length <= 1) return;
    setZones(zones.filter((_, i) => i !== index));
    setActive(index < activeIndex ? activeIndex - 1 : Math.min(activeIndex, zones.length - 2));
  };
  const addZones = ({
    renameCurrentTo,
    newNames,
  }: {
    renameCurrentTo?: string;
    newNames: string[];
  }) => {
    const renamed = renameCurrentTo
      ? zones.map((z, i) => (i === activeIndex ? { ...z, label: renameCurrentTo } : z))
      : zones;
    setZones(withNewZones(renamed, newNames));
    // Open the first new zone, as the commissioning wizard does.
    setActive(zones.length);
    setAddZoneOpen(false);
  };

  // The zone strip: tabs once there are two or more zones, and "Add Zone" for anyone who can edit.
  const zoneStrip =
    zoned && (editable || zones.length > 1) ? (
      <div className="space-y-2">
        {zones.length > 1 && (
          <ZoneTabBar
            zones={zones.map((z) => ({
              id: z.id,
              label: z.label,
              hasData: zoneHasEntries(z),
            }))}
            activeZoneIndex={activeIndex}
            reviewActive={false}
            readonly={!editable}
            hideReviewTab
            deleteLosesText="entries"
            onSelectZone={setActive}
            onSelectReview={() => undefined}
            onRenameZone={renameZone}
            onReorderZone={moveZone}
            onDeleteZone={deleteZone}
          />
        )}
        {editable && (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-gray-500">
              {zones.length > 1
                ? `${zones.length} zones. Each zone prints as its own sheet.`
                : "Fill this document once per zone (floor, block or area) when the site needs it."}
            </p>
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              onClick={() => setAddZoneOpen(true)}
            >
              <Plus className="mr-1 h-3.5 w-3.5" /> Add Zone
            </Button>
          </div>
        )}
      </div>
    ) : null;

  let body: React.ReactNode;
  if (isFromApp) {
    body = (
      <SourcesView
        projectId={projectId}
        hodSystem={hodSystem}
        meta={meta}
        row={row}
        canEdit={!readOnly}
        onDownloadSelected={onDownloadSelected}
        onSaveSelected={onSaveSelected}
      />
    );
  } else if (needsLibrary && (libraryLoading || !library)) {
    body = (
      <div className="flex items-center justify-center py-10 text-sm text-gray-500">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading the{" "}
        {displayName} library…
      </div>
    );
  } else {
    switch (meta.key) {
      case "escalation_chart":
        body = <EscalationForm {...formProps} />;
        break;
      case "attic_stock_list":
        body = <AtticForm {...formProps} />;
        break;
      case "key_list":
        body = <KeyListForm {...formProps} customerName={customerName} />;
        break;
      case "inventory_list":
        body = <InventoryForm {...formProps} />;
        break;
      case "recommended_tools":
        body = <ToolsForm tools={library?.system.tools ?? []} />;
        break;
      case "equipment_warranty":
        body = (
          <WarrantyForm
            {...formProps}
            defaultEquipment={library?.system.warranty_equipment ?? []}
          />
        );
        break;
      case "completion_certificate":
        body = (
          <CompletionForm
            {...formProps}
            customerName={customerName}
            warrantyDate={warrantyDate}
          />
        );
        break;
      case "maintenance_checklist": {
        const lib = meta.library ?? "";
        body = (
          <MaintenanceForm
            {...formProps}
            blocks={library?.contents[lib] ?? []}
            defaultIncluded={library?.default_included[lib] ?? []}
          />
        );
        break;
      }
      default: {
        const lib = meta.library ?? "";
        body = (
          <LibraryForm
            {...formProps}
            blocks={library?.contents[lib] ?? []}
            defaultIncluded={library?.default_included[lib] ?? []}
            withBlanks={meta.key === "om_manual"}
            listLabels={LIST_LABELS[meta.key] ?? ["", ""]}
          />
        );
      }
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !saving && onOpenChange(o)}>
      <DialogContent className="max-h-[90vh] max-w-4xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {meta.no}. {meta.title}
          </DialogTitle>
          <DialogDescription>
            {displayName}
            {row.disabled ? " — disabled, so it is read-only." : ""}
          </DialogDescription>
        </DialogHeader>

        {zoneStrip}

        {(DATED.has(meta.key) || LOCATED_DOCUMENTS.has(meta.key)) && (
          <div className="flex flex-wrap items-start gap-4">
            {DATED.has(meta.key) && (
              <div className="w-full max-w-xs space-y-1">
                <Label className="text-xs text-gray-600">
                  Date on the document
                </Label>
                <Input
                  type="date"
                  className="h-9"
                  value={asString(draft.date)}
                  disabled={!editable}
                  onChange={(e) => setDraft({ ...draft, date: e.target.value })}
                />
                <p className="text-[11px] text-gray-500">
                  Left empty, the date stays blank on the PDF.
                </p>
              </div>
            )}
            {LOCATED_DOCUMENTS.has(meta.key) && (
              <ZoneLocationField
                value={shownLocation(draft, projectLocation)}
                zoneLabel={zones.length > 1 ? zone.label : undefined}
                readOnly={!editable}
                onChange={(location) => setDraft({ ...draft, location })}
              />
            )}
          </div>
        )}

        {/* Keyed by zone: switching zones remounts the form, so no input shows the previous zone's text. */}
        <div key={zone.id}>{body}</div>

        {zoned && (
          <AddZoneDialog
            open={addZoneOpen}
            onOpenChange={setAddZoneOpen}
            currentLabel={zone.label}
            existingLabels={zones.map((z) => z.label)}
            onConfirm={addZones}
            description={`Name the new zone(s). Each new zone opens as an empty ${meta.title} form.`}
            confirmLabel="Add zone"
          />
        )}

        <DialogFooter>
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={saving}
          >
            {editable ? "Cancel" : "Close"}
          </Button>
          {editable && (
            <Button onClick={save} disabled={saving}>
              {saving ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="mr-2 h-4 w-4" />
              )}
              Mark as Done
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
