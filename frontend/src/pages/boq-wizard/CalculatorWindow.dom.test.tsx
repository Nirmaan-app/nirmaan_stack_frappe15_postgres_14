// @vitest-environment jsdom
//
// TB-1 B3 -- THE CALCULATOR WINDOW on the tendering page (owner 24 Nov 17:23 / 17:24 "PRICE LOOK-UP ONLY"; 29 Nov 19:29 "5a"; R1, R7).
// The Calculator itself (`PricingCalculator`) is replaced by a probe that records its props: what matters here is WHAT the
// window hands it. The Calculator's own behaviour is pinned by its own tests (pricingCalculator.test.ts and the rate-helper set).
//   (+) the package switch lists exactly the data's packages, in order; (+) a test-only extra entry appears with no window change
//   (+) it opens on the sheet's package ("HVAC Ducting" -> HVAC); (-) else Electrical ("ELV System", none)
//   (+) a switch remounts the Calculator on the other package (it starts blank)
//   (+) LOOK-UP ONLY: the Calculator gets `discipline` and NOTHING else (no onUse / savedEdits / save callback); the window's
//       source names no write; the Calculator still decides its cost side by canSeeBcsCost and has no post call
//   (+) memo: a page re-render with an equal work-package list does not re-render the Calculator
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const probe = vi.hoisted(() => ({ props: [] as Record<string, unknown>[], mounts: 0 }));
vi.mock("@/pages/pricing/PricingCalculator", async () => {
  const { useEffect } = await import("react");
  return {
    CALCULATOR_WORKBOOKS: { "/electrical-pricing": "Electrical", "/hvac-pricing": "HVAC" },
    PricingCalculator: (p: Record<string, unknown>) => {
      probe.props.push(p);
      useEffect(() => { probe.mounts += 1; }, []);
      return <div data-testid="calc-probe">{String(p.discipline)}</div>;
    },
  };
});
import { CalculatorWindow } from "./CalculatorWindow";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
let root: Root | null = null;
let host: HTMLDivElement | null = null;
beforeEach(() => { probe.props = []; probe.mounts = 0; });
afterEach(() => { act(() => root?.unmount()); host?.remove(); root = null; host = null; document.body.innerHTML = ""; });
function mount(el: JSX.Element) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(el));
}
const tabs = () => [...document.body.querySelectorAll('[role="tab"]')] as HTMLElement[];
const selected = () => tabs().find((t) => t.getAttribute("aria-selected") === "true")?.textContent;
const shown = () => document.body.querySelector('[data-testid="calc-probe"]')?.textContent;
const close = () => {};

describe("TB-1 the Calculator window", () => {
  it("(+) the switch lists exactly the data's packages; (+) a test-only extra entry appears with no window change", () => {
    mount(<CalculatorWindow workPackages={["Electrical"]} onClose={close} />);
    expect(tabs().map((t) => t.textContent)).toEqual(["Electrical", "HVAC"]);
    act(() => root!.render(<CalculatorWindow workPackages={["Electrical"]} onClose={close}
      workbooks={{ "/electrical-pricing": "Electrical", "/hvac-pricing": "HVAC", "/elv-pricing": "ELV" }} />));
    expect(tabs().map((t) => t.textContent)).toEqual(["Electrical", "HVAC", "ELV"]);
    expect(document.body.querySelector('[data-testid="calculator-window"]')?.getAttribute("aria-label")).toBe("Calculator");
  });

  it("(+) opens on the sheet's package; (-) else Electrical", () => {
    mount(<CalculatorWindow workPackages={["HVAC Ducting"]} onClose={close} />);
    expect([selected(), shown()]).toEqual(["HVAC", "HVAC"]);
    act(() => root?.unmount());
    host!.remove(); document.body.innerHTML = "";
    mount(<CalculatorWindow workPackages={["ELV System"]} onClose={close} />);
    expect([selected(), shown()]).toEqual(["Electrical", "Electrical"]);
    act(() => root?.unmount());
    host!.remove(); document.body.innerHTML = "";
    mount(<CalculatorWindow workPackages={[]} onClose={close} />);
    expect(selected()).toBe("Electrical");
  });

  it("(+) a switch remounts the Calculator on the other package", async () => {
    mount(<CalculatorWindow workPackages={["Electrical"]} onClose={close} />);
    expect(probe.mounts).toBe(1);
    await act(async () => { tabs().find((t) => t.textContent === "HVAC")!.click(); });
    expect([selected(), shown()]).toEqual(["HVAC", "HVAC"]);
    expect(probe.mounts).toBe(2); // a fresh Calculator: it starts blank
  });

  it("(+) LOOK-UP ONLY: the Calculator gets `discipline` and nothing else", async () => {
    mount(<CalculatorWindow workPackages={["Electrical"]} onClose={close} />);
    await act(async () => { tabs().find((t) => t.textContent === "HVAC")!.click(); });
    expect(probe.props.length).toBeGreaterThan(0);
    for (const p of probe.props) expect(Object.keys(p)).toEqual(["discipline"]);
  });

  it("(+) the window's source names no write; the Calculator keeps its own cost gate and makes no post call", () => {
    const here = readFileSync(resolve(process.cwd(), "src/pages/boq-wizard/CalculatorWindow.tsx"), "utf8")
      .split("\n").filter((l) => !/^\s*(\*|\/\/|\/\*)/.test(l)).join("\n"); // code lines only
    for (const w of ["onUse", "savedEdits", "onSaveEdit", "onClearEdits", "useFrappePostCall", "call.post", "save_"]) {
      expect(here, w).not.toContain(w);
    }
    expect(here).toContain("<PricingCalculator key={pkg} discipline={pkg} />");
    const calc = readFileSync(resolve(process.cwd(), "src/pages/pricing/PricingCalculator.tsx"), "utf8");
    expect(calc).toContain("const showCost = canSeeBcsCost(role, user_id);");
    expect(calc).not.toContain("useFrappePostCall");
    expect(calc).not.toMatch(/onUse=/);
  });

  it("(+) memo: a page re-render with an equal work-package list does not re-render the Calculator", () => {
    mount(<CalculatorWindow workPackages={["Electrical"]} onClose={close} />);
    const n = probe.props.length;
    act(() => root!.render(<CalculatorWindow workPackages={["Electrical"]} onClose={close} />)); // a new array, same words
    expect(probe.props.length).toBe(n);
    // (-) the comparator is not vacuous: a different list (or a new onClose - the page passes a stable one) does re-render
    act(() => root!.render(<CalculatorWindow workPackages={["Electrical", "HVAC Ducting"]} onClose={close} />));
    expect(probe.props.length).toBe(n + 1);
    expect(selected()).toBe("Electrical"); // the opening package is chosen once, at open
  });
});
