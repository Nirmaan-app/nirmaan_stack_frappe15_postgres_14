// @vitest-environment jsdom
//
// Spec #1773: the visible "Merged into row N" pill, shared by the review screen (#1774) and the
// pricing editor (#1775), so the reason a row is merged shows without a hover (touch screens have none).
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { MergedRowPill } from "./MergedRowPill";

(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("MergedRowPill", () => {
  let container: HTMLDivElement;
  let root: Root;
  const render = (mergedIntoRow?: number | null) =>
    act(() => root.render(<MergedRowPill mergedIntoRow={mergedIntoRow} />));

  beforeEach(() => {
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("shows 'Merged into row N' on a merged row, with the hover text too", () => {
    render(9);
    expect(container.textContent).toBe("Merged into row 9");
    expect(container.querySelector("[title]")?.getAttribute("title")).toContain("merged with row 9");
  });

  it("shows nothing on any other row", () => {
    render(0);
    expect(container.innerHTML).toBe("");
    render(undefined);
    expect(container.innerHTML).toBe("");
  });
});
