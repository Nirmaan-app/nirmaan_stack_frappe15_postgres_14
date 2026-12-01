/**
 * TB-1 (owner 29 Nov 13:38: "it needs to be resizeable and movable on the screen"; R6) -- ONE small floating window for the
 * tendering page's two tools (the BoQ summary and the Calculator). No package (TBR0-6 (a)); built from the app's own pieces:
 *
 *   - moved by its top bar, kept on screen by the "Previously priced" pop-up's `clampDrag` (the bar never leaves the screen);
 *   - resized from its bottom-right corner with a pointer handle (the grid's column-resize style), never below `MIN_WINDOW`,
 *     never past the screen (`clampResize`);
 *   - closed by its X or by Esc pressed inside it (the Esc is default-prevented, so it never also exits the page's Full screen,
 *     and an Esc a Radix list inside it already used - it prevents its own - does not close the window);
 *   - NO dark overlay and no focus trap: the sheet underneath stays usable; focus moves into the window when it opens and goes
 *     back where it was when it closes;
 *   - two windows can be open at once: a press inside one brings it to the front (its portal node moves to the end of <body>,
 *     every window and the Radix lists inside them share z-50, so the lists still open above; Quick Calc's z-60 pill stays
 *     reachable).
 *
 * SPEED (owner R2 "3a", R8): the position and size live HERE, not in the page (TB-R0 Q6 Risk 1). While a drag or a resize runs,
 * the window's box is moved by its inline style only (no React render at all); the end position / size is kept in state once
 * the pointer lifts. The window's content is its `children` element, so the window's own re-render never re-renders it. Solid
 * background (no blur, TB-R0 Q6 Risk 4).
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { clampDrag, type DragPos } from "./rate-helper/PreviouslyPricedMatches";
import { clampResize, initialPos, initialSize, placeBelowAnchor, type WinSize } from "./tenderingTools";

export interface FloatingWindowProps {
  /** The window's title, shown in its top bar; also its accessible name. */
  title: string;
  /** Called by the X and by Esc pressed inside the window. */
  onClose: () => void;
  /** The wanted opening size (cut to the screen). */
  size: WinSize;
  /** px nudge of the opening position, so two windows opened together do not sit exactly on each other. */
  offset?: number;
  /** TB-1 (owner 23:14): a CSS selector for the element the window must never cover when it OPENS (the page's action row). It is
   *  measured at open; the window opens below its bottom edge (`placeBelowAnchor`). Not found / not displayed = centred. */
  anchorSelector?: string;
  /** With an anchor: against the screen's right edge ("right") or at the anchor's left edge ("left"). */
  side?: "right" | "left";
  /** Controls placed in the top bar before the X (a Refresh button, a package switch). */
  bar?: ReactNode;
  /** A stable test / cert hook for the window's root. */
  testId?: string;
  children: ReactNode;
}

const view = (): WinSize => ({ width: window.innerWidth, height: window.innerHeight });

/** The anchor's bottom / left edge in viewport px, or null when it is missing or not displayed (a zero-size box). */
function measureAnchor(selector: string | undefined): { bottom: number; left: number } | null {
  if (!selector) return null;
  const r = document.querySelector(selector)?.getBoundingClientRect();
  return r && (r.width > 0 || r.height > 0) ? { bottom: r.bottom, left: r.left } : null;
}

export function FloatingWindow({ title, onClose, size, offset = 0, anchorSelector, side, bar, testId, children }: FloatingWindowProps) {
  // ONE portal node per window, kept for the window's life; it is appended to <body> on mount and moved to its end to come
  // to the front.
  const [host] = useState(() => document.createElement("div"));
  const [box, setBox] = useState(() => {
    const s = initialSize(size, view());
    const centred = { pos: initialPos(s, view(), offset), size: s };
    // TB-1 (owner 23:14): never open over the action row - measured at open; the user may drag it anywhere afterwards.
    const anchor = measureAnchor(anchorSelector);
    return anchor ? placeBelowAnchor(centred, view(), anchor, side ?? "keep", Math.max(0, offset)) : centred;
  });
  const rootRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);
  const live = useRef(box); // the box as it stands mid-gesture (the style is written directly while a pointer moves)
  useLayoutEffect(() => { live.current = box; }, [box]);
  const gesture = useRef<{ kind: "move" | "size"; id: number; sx: number; sy: number; pos: DragPos; size: WinSize } | null>(null);

  useLayoutEffect(() => {
    host.setAttribute("data-floating-window-host", "");
    document.body.appendChild(host);
    return () => { host.remove(); };
  }, [host]);

  // Focus into the window on open, back to where it was on close (no trap: Tab and a click leave freely).
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    rootRef.current?.focus({ preventScroll: true });
    return () => { if (before && before.isConnected && typeof before.focus === "function") before.focus({ preventScroll: true }); };
  }, []);

  // Kept on screen when the browser window itself is resized (both existing movable windows do this).
  useEffect(() => {
    const keepInside = () => {
      const v = view();
      const barHeight = barRef.current?.getBoundingClientRect().height ?? 0;
      setBox((b) => {
        const s = clampResize(b.size, { left: 0, top: 0 }, v);
        const p = clampDrag(b.pos, s, v, barHeight);
        return { pos: p, size: clampResize(s, p, v) };
      });
    };
    window.addEventListener("resize", keepInside);
    return () => window.removeEventListener("resize", keepInside);
  }, []);

  const paint = (pos: DragPos, s: WinSize) => {
    const el = rootRef.current;
    if (!el) return;
    el.style.left = `${pos.left}px`;
    el.style.top = `${pos.top}px`;
    el.style.width = `${s.width}px`;
    el.style.height = `${s.height}px`;
  };
  const begin = (kind: "move" | "size") => (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    if (kind === "move" && (e.target as HTMLElement).closest("button, a, input, select, [role='combobox'], [role='tablist']")) return;
    gesture.current = { kind, id: e.pointerId, sx: e.clientX, sy: e.clientY, pos: live.current.pos, size: live.current.size };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    e.preventDefault();
  };
  const move = (e: ReactPointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    if (!g) return;
    const dx = e.clientX - g.sx;
    const dy = e.clientY - g.sy;
    if (g.kind === "move") {
      const pos = clampDrag({ left: g.pos.left + dx, top: g.pos.top + dy }, g.size, view(), barRef.current?.getBoundingClientRect().height ?? 0);
      live.current = { pos, size: g.size };
    } else {
      const s = clampResize({ width: g.size.width + dx, height: g.size.height + dy }, g.pos, view());
      live.current = { pos: g.pos, size: s };
    }
    paint(live.current.pos, live.current.size);
  };
  const end = (e: ReactPointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    if (!g) return;
    if (e.currentTarget.hasPointerCapture?.(g.id)) e.currentTarget.releasePointerCapture(g.id);
    gesture.current = null;
    setBox(live.current); // ONE render, when the pointer lifts
  };
  const toFront = () => {
    if (host.parentNode === document.body && document.body.lastElementChild !== host) document.body.appendChild(host);
  };
  const onKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Escape" || e.defaultPrevented) return; // a Radix list inside already used this Esc
    e.preventDefault(); // so the page's Full screen does not also exit (shouldExitFullscreenOnEsc reads defaultPrevented)
    e.stopPropagation();
    onClose();
  };

  return createPortal(
    <div
      ref={rootRef}
      role="dialog"
      aria-modal="false"
      aria-label={title}
      tabIndex={-1}
      data-testid={testId}
      data-floating-window=""
      onKeyDown={onKeyDown}
      onPointerDownCapture={toFront}
      style={{ left: `${box.pos.left}px`, top: `${box.pos.top}px`, width: `${box.size.width}px`, height: `${box.size.height}px` }}
      className="fixed z-50 flex flex-col overflow-hidden rounded-lg border border-border bg-background text-foreground shadow-2xl outline-none"
    >
      <div
        ref={barRef}
        data-testid={testId ? `${testId}-bar` : undefined}
        title="Drag to move"
        className="flex shrink-0 cursor-move touch-none select-none items-center gap-2 border-b border-border bg-muted px-3 py-1.5"
        onPointerDown={begin("move")}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      >
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">{title}</h2>
        {bar}
        <button
          type="button"
          aria-label={`Close ${title}`}
          title="Close (Esc)"
          onClick={onClose}
          className="rounded-sm p-1 text-muted-foreground hover:bg-background hover:text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
      <div
        data-testid={testId ? `${testId}-resize` : undefined}
        role="separator"
        aria-label={`Resize ${title}`}
        title="Drag to resize"
        className="absolute bottom-0 right-0 h-4 w-4 cursor-se-resize touch-none"
        style={{ background: "linear-gradient(135deg, transparent 50%, hsl(var(--border)) 50%)" }}
        onPointerDown={begin("size")}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
      />
    </div>,
    host,
  );
}
