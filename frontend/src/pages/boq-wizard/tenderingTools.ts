/**
 * TB-1 (owner 24 Nov 17:23 / 17:24; 29 Nov 13:38 - 20:02) -- the pure rules behind the tendering page's two floating tools:
 * the Calculator window's package switch and its opening package, and the floating windows' size and keep-on-screen rule.
 * The page and the windows only render what these return (ADR-0010 F4).
 */
import type { DragPos } from "./rate-helper/PreviouslyPricedMatches";

/**
 * The Calculator window's package switch, built FROM DATA (owner 29 Nov 19:29 "5a, the switch would later need to also add other
 * packages when we build them"): the packages of `CALCULATOR_WORKBOOKS` (path -> package), in its order, each once. A new package
 * joins by its one line there, with no change to the window.
 */
export function calculatorPackages(workbooks: Readonly<Record<string, string>>): string[] {
  const out: string[] = [];
  for (const p of Object.values(workbooks)) {
    const name = typeof p === "string" ? p.trim() : "";
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}

/**
 * The package the Calculator window opens on: the sheet's FIRST work package that is a package's name or starts with it and a
 * space, case aside ("Electrical" -> Electrical; "HVAC Ducting", "HVAC VRF/DX" -> HVAC); else the first package (Electrical
 * today). Null only when there is no package at all.
 */
export function defaultCalculatorPackage(workPackages: readonly string[], packages: readonly string[]): string | null {
  for (const wp of workPackages) {
    const w = wp.trim().toLowerCase();
    if (!w) continue;
    const hit = packages.find((p) => {
      const n = p.toLowerCase();
      return w === n || w.startsWith(`${n} `);
    });
    if (hit) return hit;
  }
  return packages[0] ?? null;
}

/** A floating window's size in px. */
export interface WinSize {
  width: number;
  height: number;
}

/** The smallest a floating window may be resized to (its title bar and a little body stay usable). */
export const MIN_WINDOW: WinSize = { width: 360, height: 220 };

/**
 * PURE. A floating window's size after a corner drag: never below `min`, never larger than the screen (`view`), and never
 * past the screen's right / bottom edge from where its top-left corner sits.
 */
export function clampResize(want: WinSize, at: DragPos, view: WinSize, min: WinSize = MIN_WINDOW): WinSize {
  const maxW = Math.max(min.width, view.width - Math.max(0, at.left));
  const maxH = Math.max(min.height, view.height - Math.max(0, at.top));
  return {
    width: Math.round(Math.min(maxW, Math.max(min.width, want.width))),
    height: Math.round(Math.min(maxH, Math.max(min.height, want.height))),
  };
}

/** PURE. A window's opening size: the wanted size, cut to the screen less a margin, never below `min`. */
export function initialSize(want: WinSize, view: WinSize, min: WinSize = MIN_WINDOW, margin = 32): WinSize {
  return {
    width: Math.round(Math.max(min.width, Math.min(want.width, view.width - margin))),
    height: Math.round(Math.max(min.height, Math.min(want.height, view.height - margin))),
  };
}

/** The selector of the tendering page's action row (SheetPricingPage marks the row with this attribute): the windows open below it. */
export const TENDERING_ACTION_ROW = '[data-floating-anchor="tendering-action-row"]';

/** The gap, in px, between the action row's bottom edge and a window opened below it. */
export const BELOW_ROW_GAP = 8;

/**
 * PURE (TB-1, owner 23:14 "point1 needs fixing"). Where a window OPENS so it never covers the page's action row: its top at
 * least `BELOW_ROW_GAP` below `anchorBottom` (the row's measured bottom edge, in viewport px; null = no row on screen, e.g.
 * toolbars collapsed); a wanted position above that line is moved down. `side` puts it against the right edge ("right"), at the
 * row's left edge ("left", `anchorLeft`) or keeps the wanted left; then it is clamped to the screen. Its height is cut to the
 * room left below the row (never below `min`); only on a screen too short for even `min` below the row does it rise as little
 * as needed. `drop` = extra px below the row (the second window's title bar clear of the first's).
 */
export function placeBelowAnchor(want: { pos: DragPos; size: WinSize }, view: WinSize, anchor: { bottom: number; left: number } | null,
  side: "right" | "left" | "keep" = "keep", drop = 0, min: WinSize = MIN_WINDOW, margin = 16): { pos: DragPos; size: WinSize } {
  const width = Math.max(min.width, Math.min(want.size.width, view.width - 2 * margin));
  const floor = anchor ? Math.max(0, Math.round(anchor.bottom)) + BELOW_ROW_GAP + Math.max(0, drop) : 0;
  let top = Math.max(floor, want.pos.top);
  let height = Math.max(min.height, Math.min(want.size.height, view.height - top - margin));
  if (top + height > view.height) top = Math.max(0, view.height - height); // only when even `min` does not fit below the row
  const leftWanted = side === "right" ? view.width - width - margin : side === "left" && anchor ? anchor.left : want.pos.left;
  const left = Math.round(Math.min(Math.max(0, leftWanted), Math.max(0, view.width - width)));
  height = Math.round(height);
  return { pos: { left, top: Math.round(top) }, size: { width: Math.round(width), height } };
}

/** PURE. Where a newly opened window stands: centred, nudged by `offset` px so two windows opened together do not cover each
 *  other exactly; never above or left of the screen. */
export function initialPos(size: WinSize, view: WinSize, offset = 0): DragPos {
  return {
    left: Math.max(0, Math.round((view.width - size.width) / 2 + offset)),
    top: Math.max(0, Math.round((view.height - size.height) / 2 + offset)),
  };
}
