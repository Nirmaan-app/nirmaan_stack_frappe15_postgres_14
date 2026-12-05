// The Location box of a zone document (hodZones.LOCATED_DOCUMENTS): the address the sheet prints in its
// LOCATION row. It shows the project's address until someone types; the dialog stores the text only when it
// differs from the project's (hodZones.withTidyLocation), so an untouched zone keeps following the project.

import * as React from "react";

import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

export interface ZoneLocationFieldProps {
  /** What the box shows (hodZones.shownLocation). */
  value: string;
  /** The zone's name when the document has two or more zones; undefined for a document without zones. */
  zoneLabel?: string;
  readOnly: boolean;
  onChange: (location: string) => void;
}

export const ZoneLocationField: React.FC<ZoneLocationFieldProps> = ({
  value,
  zoneLabel,
  readOnly,
  onChange,
}) => (
  <div className="min-w-[16rem] flex-1 space-y-1">
    <Label className="text-xs text-gray-600">
      Location{zoneLabel ? ` of ${zoneLabel}` : ""}
    </Label>
    <Textarea
      rows={3}
      className="min-h-0 text-sm"
      value={value}
      disabled={readOnly}
      onChange={(e) => onChange(e.target.value)}
    />
    <p className="text-[11px] text-gray-500">
      Change it when this {zoneLabel ? "zone" : "document"} is at another
      address. Left empty, the project address prints.
    </p>
  </div>
);
