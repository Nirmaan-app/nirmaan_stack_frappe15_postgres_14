// @vitest-environment jsdom
//
// TB-1 B1 -- THE FLOATING WINDOW (owner 29 Nov 13:38 "resizeable and movable on the screen"; R6, R8). jsdom + react-dom/client
// only (frontend/CLAUDE.md). jsdom does no layout (a 1024 x 768 window, every box 0 x 0), so the window's position and size are
// read from its inline style; the live drag / resize is the browser cert's (C2).
//   (+) a no-overlay dialog in its own portal, titled; X and the resize corner carry names
//   (+) drag by the top bar moves it; (-) it is kept on screen; (-) a press on a bar button does not drag
//   (+) the corner resizes it; (-) never below the minimum; (-) never past the screen
//   (+) Esc inside closes it, default-prevented, and never reaches the page's window listener (Full screen stays);
//   (-) an Esc a Radix list already used does not close it; (-) an Esc outside the window does not close it; (+) X closes it
//   (+) focus moves in on open and back to the opener on close
//   (+) RENDER-COUNT PROBE: opening, dragging and resizing render the window's content ONCE (the drag writes only the style;
//       the pointer-up keeps the same content element) and never re-render a memo'd sibling
//   (+) a press inside a window brings it to the front (its portal node moves to the end of <body>)
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { memo, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FloatingWindow } from "./FloatingWindow";
import { MIN_WINDOW } from "./tenderingTools";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLDivElement | null = null;
afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
  document.body.innerHTML = "";
});
function mount(el: JSX.Element) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(el));
}
const q = (sel: string) => document.body.querySelector(sel) as HTMLElement | null;
const win = () => q('[data-testid="w"]')!;
const where = () => [parseFloat(win().style.left), parseFloat(win().style.top), parseFloat(win().style.width), parseFloat(win().style.height)];
const ptr = async (el: EventTarget, type: string, x: number, y: number) => {
  await act(async () => { el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y })); });
};
const drag = async (el: HTMLElement, dx: number, dy: number) => {
  await ptr(el, "pointerdown", 500, 300);
  await ptr(el, "pointermove", 500 + dx, 300 + dy);
  await ptr(el, "pointerup", 500 + dx, 300 + dy);
};
const key = async (el: EventTarget, k: string) => {
  const e = new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true });
  await act(async () => { el.dispatchEvent(e); });
  return e;
};

// jsdom's window: 1024 x 768. A 600 x 400 window opens at ((1024-600)/2, (768-400)/2) = (212, 184).
const W = (p: { onClose?: () => void; children?: JSX.Element; bar?: JSX.Element } = {}) => (
  <FloatingWindow title="Test window" testId="w" size={{ width: 600, height: 400 }} onClose={p.onClose ?? (() => {})} bar={p.bar}>
    {p.children ?? <p>body</p>}
  </FloatingWindow>
);

describe("TB-1 FloatingWindow", () => {
  it("(+) a no-overlay dialog in its own portal under <body>, titled; the X and the corner have names", () => {
    mount(W());
    const w = win();
    expect(w.getAttribute("role")).toBe("dialog");
    expect(w.getAttribute("aria-modal")).toBe("false");
    expect(w.getAttribute("aria-label")).toBe("Test window");
    expect(w.parentElement?.hasAttribute("data-floating-window-host")).toBe(true);
    expect(host!.contains(w)).toBe(false); // portalled, not inside the page's own tree
    expect(document.querySelectorAll(".bg-black\\/80, [data-radix-dialog-overlay]").length).toBe(0); // no dimming overlay
    expect(q('[aria-label="Close Test window"]')).not.toBeNull();
    expect(q('[aria-label="Resize Test window"]')).not.toBeNull();
    expect(where()).toEqual([212, 184, 600, 400]);
  });

  it("(+) dragged by the top bar; (-) kept on screen; (-) a press on a bar button does not drag", async () => {
    mount(W({ bar: <button type="button">Refresh</button> }));
    const bar = q('[data-testid="w-bar"]')!;
    await drag(bar, 100, 50);
    expect(where().slice(0, 2)).toEqual([312, 234]);
    await drag(bar, 5000, 5000); // right edge at 1024; the bar (0 px tall in jsdom) stays on screen
    expect(where().slice(0, 2)).toEqual([424, 768]);
    await drag(bar, -9000, -9000);
    expect(where().slice(0, 2)).toEqual([0, 0]);
    const btn = [...bar.querySelectorAll("button")].find((b) => b.textContent === "Refresh")!;
    await drag(btn, 200, 200);
    expect(where().slice(0, 2)).toEqual([0, 0]);
  });

  it("(+) the corner resizes it; (-) never below the minimum; (-) never past the screen", async () => {
    mount(W());
    const corner = q('[data-testid="w-resize"]')!;
    await drag(corner, 100, 80);
    expect(where()).toEqual([212, 184, 700, 480]);
    await drag(corner, -5000, -5000);
    expect(where().slice(2)).toEqual([MIN_WINDOW.width, MIN_WINDOW.height]);
    await drag(corner, 9000, 9000);
    expect(where().slice(2)).toEqual([1024 - 212, 768 - 184]);
  });

  it("(+) Esc inside closes it and never reaches the page's window listener; (+) X closes it", async () => {
    const onClose = vi.fn();
    const pageEsc = vi.fn();
    window.addEventListener("keydown", pageEsc);
    try {
      mount(W({ onClose }));
      const e = await key(win(), "Escape");
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(e.defaultPrevented).toBe(true);
      expect(pageEsc).not.toHaveBeenCalled(); // the Full screen's Esc listener never sees it
      await key(win(), "a");
      expect(onClose).toHaveBeenCalledTimes(1);
      await act(async () => { q('[aria-label="Close Test window"]')!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
      expect(onClose).toHaveBeenCalledTimes(2);
    } finally {
      window.removeEventListener("keydown", pageEsc);
    }
  });

  it("(-) an Esc a Radix list already used (default-prevented) does not close it; (-) an Esc outside does not either", async () => {
    const onClose = vi.fn();
    mount(<><button type="button" id="outside">page</button>{W({ onClose })}</>);
    const radixLike = (e: KeyboardEvent) => { if (e.key === "Escape") e.preventDefault(); };
    document.addEventListener("keydown", radixLike, { capture: true }); // Radix's DismissableLayer listens like this
    try {
      await key(win(), "Escape");
      expect(onClose).not.toHaveBeenCalled();
    } finally {
      document.removeEventListener("keydown", radixLike, { capture: true });
    }
    await key(q("#outside")!, "Escape");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("(+) focus moves into the window on open and back to the opener on close", async () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return (<>
        <button type="button" id="opener" onClick={() => setOpen(true)}>open</button>
        {open && <FloatingWindow title="Test window" testId="w" size={{ width: 600, height: 400 }} onClose={() => setOpen(false)}><p>x</p></FloatingWindow>}
      </>);
    }
    mount(<Page />);
    const opener = q("#opener")!;
    opener.focus();
    await act(async () => { opener.click(); });
    expect(document.activeElement).toBe(win());
    await key(win(), "Escape");
    expect(q('[data-testid="w"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("(+) RENDER-COUNT PROBE: drag and resize never re-render the content or a memo'd sibling", async () => {
    const renders = { content: 0, sibling: 0 };
    function Content() { renders.content += 1; return <p>content</p>; }
    const Sibling = memo(function Sibling() { renders.sibling += 1; return <p>grid</p>; });
    function Page() {
      return (<><Sibling />{W({ children: <Content /> })}</>);
    }
    mount(<Page />);
    expect(renders).toEqual({ content: 1, sibling: 1 });
    const bar = q('[data-testid="w-bar"]')!;
    await ptr(bar, "pointerdown", 500, 300);
    for (let k = 1; k <= 10; k++) await ptr(bar, "pointermove", 500 + k * 5, 300 + k * 3);
    expect(where().slice(0, 2)).toEqual([262, 214]); // moved by the style alone ...
    expect(renders).toEqual({ content: 1, sibling: 1 }); // ... with no render
    await ptr(bar, "pointerup", 550, 330);
    await drag(q('[data-testid="w-resize"]')!, 40, 40);
    expect(renders).toEqual({ content: 1, sibling: 1 }); // the pointer-up keeps the same content element
  });

  it("(+) a press inside a window brings it to the front", async () => {
    mount(<>
      <FloatingWindow title="One" testId="one" size={{ width: 400, height: 300 }} onClose={() => {}}><p>1</p></FloatingWindow>
      <FloatingWindow title="Two" testId="two" size={{ width: 400, height: 300 }} onClose={() => {}}><p>2</p></FloatingWindow>
    </>);
    const hostOf = (id: string) => q(`[data-testid="${id}"]`)!.parentElement!;
    expect(document.body.lastElementChild).toBe(hostOf("two"));
    await ptr(q('[data-testid="one"] p')!, "pointerdown", 10, 10);
    expect(document.body.lastElementChild).toBe(hostOf("one"));
  });
});

// TB-1 K3 (owner 23:14: "both calculator and Boq summary should have a x icon to close them ... point1 needs fixing").
describe("TB-1 K3 - the X close, and opening below the action row", () => {
  const ROW = '[data-floating-anchor="tendering-action-row"]';
  const setView = (w: number, h: number) => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value: w });
    Object.defineProperty(window, "innerHeight", { configurable: true, value: h });
  };
  /** A stand-in action row with the box the page measured (jsdom does no layout). */
  const addRow = (box: { top: number; left: number; height: number; width: number }) => {
    const row = document.createElement("div");
    row.setAttribute("data-floating-anchor", "tendering-action-row");
    row.getBoundingClientRect = () => ({ top: box.top, left: box.left, bottom: box.top + box.height, right: box.left + box.width,
      width: box.width, height: box.height, x: box.left, y: box.top, toJSON: () => ({}) }) as DOMRect;
    document.body.appendChild(row);
    return row;
  };
  afterEach(() => setView(1024, 768));

  for (const [w, h] of [[1366, 633], [1280, 633]]) {
    it(`(+) ${w} x ${h}: a right-side window and a left-side window both OPEN below the row, inside the screen`, () => {
      setView(w, h);
      addRow({ top: 213, left: 296, height: 36, width: 912 });
      mount(<>
        <FloatingWindow title="BoQ summary" testId="b" size={{ width: 920, height: 640 }} offset={-24} anchorSelector={ROW} side="right" onClose={() => {}}><p>b</p></FloatingWindow>
        <FloatingWindow title="Calculator" testId="c" size={{ width: 880, height: 620 }} offset={24} anchorSelector={ROW} side="left" onClose={() => {}}><p>c</p></FloatingWindow>
      </>);
      const box = (id: string) => { const s = q(`[data-testid="${id}"]`)!.style; return [parseFloat(s.left), parseFloat(s.top), parseFloat(s.width), parseFloat(s.height)]; };
      const [bl, bt, bw, bh] = box("b");
      const [cl, ct, cw, ch] = box("c");
      expect(bt).toBeGreaterThanOrEqual(249);
      expect(ct).toBeGreaterThan(bt); // the second title bar sits below the first
      expect(bl + bw).toBe(w - 16);
      expect(cl).toBe(296);
      expect(bt + bh).toBeLessThanOrEqual(h);
      expect(ct + ch).toBeLessThanOrEqual(h);
      expect(cl + cw).toBeLessThanOrEqual(w);
    });
  }

  it("(-) with no row on the page the window opens centred, exactly as before", () => {
    mount(<FloatingWindow title="T" testId="w" size={{ width: 600, height: 400 }} anchorSelector={ROW} side="right" onClose={() => {}}><p>x</p></FloatingWindow>);
    expect(where()).toEqual([212, 184, 600, 400]);
  });

  it("(-) a row that is not displayed (zero box, toolbars collapsed) does not move the window", () => {
    addRow({ top: 0, left: 0, height: 0, width: 0 });
    mount(<FloatingWindow title="T" testId="w" size={{ width: 600, height: 400 }} anchorSelector={ROW} side="right" onClose={() => {}}><p>x</p></FloatingWindow>);
    expect(where()).toEqual([212, 184, 600, 400]);
  });

  it("(+) the X is in the top bar, named and titled 'Close'; a click closes the window and gives focus back", async () => {
    function Page() {
      const [open, setOpen] = useState(false);
      return (<>
        <button type="button" id="opener" onClick={() => setOpen(true)}>open</button>
        {open && <FloatingWindow title="Calculator" testId="w" size={{ width: 600, height: 400 }} onClose={() => setOpen(false)}><p>x</p></FloatingWindow>}
      </>);
    }
    mount(<Page />);
    const opener = q("#opener")!;
    opener.focus();
    await act(async () => { opener.click(); });
    const x = q('[data-testid="w-bar"] [aria-label="Close Calculator"]') as HTMLButtonElement;
    expect(x).not.toBeNull();
    expect(x.title).toMatch(/^Close/);
    expect(x.querySelector("svg")).not.toBeNull(); // the X icon
    await act(async () => { x.click(); });
    expect(q('[data-testid="w"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});
