/**
 * CAT-3b B2 (owner 2026-11-26 01:16 R1; QR-BUSBAR (a), chat-Claude 2026-11-29 12:40, condition 3): the earthing rules page reads its
 * "Bus bar" target from the config (`code_targets.busbar`, Electrical v76) instead of typing it -- and renders the SAME lines.
 *   - every Electrical config's rules-page lines on v76 (filled, as served) = the lines of v75's config given v76's code targets;
 *   - the two earthing lines read word for word as they did before CAT-3b (the text the owner approved, ELR-4b);
 *   - NEGATIVE: a v76 earthing config without the target shows neither line (never a typed fallback); a target the type list does
 *     not offer drops the earthing-item line.
 */
import path from "path";
import { pathToFileURL } from "url";
import { describe, expect, it } from "vitest";
import { readJsonFixture } from "@/pages/pricing/calculatorPanelParity.harness";
import { attributeRuleOrder, type RuleOrderItem } from "./itemListRuleOrder";

const DATA = path.resolve(__dirname, "../../../../../nirmaan_stack/services/boq_rate_master/data");
type Cfg = { category_id: string; code_targets?: unknown; attribute_definitions?: Array<Record<string, unknown>>; [k: string]: unknown };
type AssetFile = { items: RuleOrderItem[]; category_configs: Cfg[] };
const v75 = readJsonFixture<AssetFile>(pathToFileURL(path.join(DATA, "rate_master_electrical_all_v75.json")));
const v76 = readJsonFixture<AssetFile>(pathToFileURL(path.join(DATA, "rate_master_electrical_all_v76.json")));
const texts = (c: unknown, items: RuleOrderItem[]) => attributeRuleOrder(c, items).map((l) => `${l.title} -- ${l.detail}`);
const earthing = (a: AssetFile): Cfg => structuredClone(a.category_configs.find((c) => c.category_id === "earthing")!);

const BEFORE = [
  "The earthing item -- Matched on Material and Type exactly. A row read as Type 'Bus bar' with Material CU or GI matches no earthing item and does not price (priced by hand for now); a row read as Material 'BUS BAR' matches the Bus bar item itself",
  "With Bus bar -- As stated, else Without. With adds the Bus bar item's own supply rate; Without adds nothing",
];

describe("CAT-3b -- the earthing rules page reads its target from the config and reads the same", () => {
  it("every Electrical config: v76's lines = v75's config with v76's code targets", () => {
    expect(v76.category_configs.map((c) => c.category_id)).toEqual(v75.category_configs.map((c) => c.category_id));
    v76.category_configs.forEach((c, i) => {
      const base = { ...v75.category_configs[i], ...(c.code_targets ? { code_targets: c.code_targets } : {}) };
      expect(texts(c, v76.items), c.category_id).toEqual(texts(base, v75.items));
    });
    expect(earthing(v76).code_targets).toEqual({ busbar: { attr: "type", value: "Bus bar" } });
  });

  it("the two earthing lines read word for word as before", () => {
    // the line's words; `detail` also carries the ruling quote after " -- why: " (unchanged, compared in full by the test above)
    const ls = texts(earthing(v76), v76.items).map((t) => t.split(" -- why: ")[0]);
    expect(ls.slice(0, 2)).toEqual(BEFORE);
    expect(ls.length).toBe(3);
  });

  it("NEGATIVE: no target, no earthing-item / Bus bar line; a target the type list does not offer drops the earthing-item line", () => {
    const none = earthing(v76);
    delete none.code_targets;
    expect(attributeRuleOrder(none, v76.items).map((l) => l.title)).toEqual(["Supply and install"]);
    const other = { ...earthing(v76), code_targets: { busbar: { attr: "type", value: "Bus bars" } } };
    expect(attributeRuleOrder(other, v76.items).map((l) => l.title)).toEqual(["With Bus bars", "Supply and install"]);
  });
});
