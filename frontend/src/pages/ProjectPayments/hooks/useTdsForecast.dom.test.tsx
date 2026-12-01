// @vitest-environment jsdom
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useTdsForecast } from "./useTdsForecast";

const call = vi.hoisted(() => ({ data: undefined as unknown, error: undefined as unknown, mutate: vi.fn() }));
vi.mock("frappe-react-sdk", () => ({ useFrappeGetCall: () => call }));

Reflect.set(globalThis, "IS_REACT_ACT_ENVIRONMENT", true);

let container: HTMLDivElement;
let root: Root;
let seen: ReturnType<typeof useTdsForecast> | undefined;

const Probe = () => {
  seen = useTdsForecast("SR-TEST-0001", 30000, false, 29400);
  return null;
};

beforeEach(() => {
  container = document.createElement("div");
  root = createRoot(container);
  call.data = undefined;
  call.error = undefined;
  call.mutate.mockReset();
});

afterEach(() => act(() => root.unmount()));

describe("useTdsForecast when the server's forecast call fails (G5)", () => {
  it("reports the failure instead of loading for good, and Retry asks again", () => {
    call.error = new Error("500");
    act(() => root.render(<Probe />));
    expect(seen?.failed).toBe(true);
    expect(seen?.isLoading).toBe(false);
    expect(seen?.forecast).toBeNull();
    act(() => seen?.retry());
    expect(call.mutate).toHaveBeenCalledTimes(1);
  });

  it("is still loading, not failed, while the call has not answered", () => {
    act(() => root.render(<Probe />));
    expect(seen?.failed).toBe(false);
    expect(seen?.isLoading).toBe(true);
  });
});
