/**
 * TB-1 -- the BoQ summary's LIVE sheet (the tendering page's floating window): the page's current sheet, whose figures the
 * page works out from the rows it already holds, so the block never reads that sheet itself. Split out of `BoqSummaryBlock`
 * (file size, rule S1). Pure.
 */
import type { SheetFigures } from "./BoqSummaryBlock";

/** The current sheet and its live figures (null while its reads are landing: that line shows blank, never a half-read figure). */
export interface LiveSheet {
  sheet: string;
  figures: SheetFigures | null;
}

/** PURE. The block's figures: the read map with the live sheet's figures in place of its (never made) read; without `live`
 *  the read map itself (the hub, unchanged). */
export function mergeLiveFigures(read: Map<string, SheetFigures>, live: LiveSheet | undefined): Map<string, SheetFigures> {
  if (!live) return read;
  const m = new Map(read);
  if (live.figures) m.set(live.sheet, live.figures);
  return m;
}

/** PURE. The sheets the block reads itself (every listed sheet but the live one) and their identity key (name + version), whose
 *  change re-reads them; without `skip` (the hub) every sheet, keyed exactly as before. */
export function sheetsToRead<T extends { sheet_name: string; committed_version: number }>(sheets: T[], skip: string | undefined): { toRead: T[]; key: string } {
  const toRead = skip === undefined ? sheets : sheets.filter((s) => s.sheet_name !== skip);
  return { toRead, key: JSON.stringify(toRead.map((s) => [s.sheet_name, s.committed_version])) };
}
