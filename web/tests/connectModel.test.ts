import { test } from "node:test";
import assert from "node:assert/strict";
import { accepted, type Match, startWith, tally, unfilled, valueLines } from "../src/connectModel.ts";
import type { Part } from "../src/pagesModel.ts";

const part = (id: string): Part => ({ id, kind: "table", name: "Table", columns: [{ name: "a", label: "A", typed: "1" }], total: null, slot: {}, use: null, link: null });
const val = (path: string, typed: string, slide: number) => ({ slide, slide_id: slide, shape_id: 1, frame: 0, para: 0, start: 0, end: typed.length, typed, token: `{{${path}}}`, path, label: path });
const m: Match = { client: { id: "GBP", name: "N" }, found: true, contents: { slide: 1, slide_id: 1, shape_id: 2, slot: "table_s2" }, sections: { 3: "Holdings" },
  parts: [{ slot: "x", slide: 2, title: "Holdings", kind: "table", name: "Table", how: "figures", source: "Holdings", link: { source: "field:holdings", columns: { a: "b" } }, part: part("x") },
    { slot: "y", slide: 3, title: "Risk", kind: "table", name: "Table", how: "headings", source: "Fees", link: { source: "field:fees", columns: { a: "c" }, guess: true }, part: part("y") },
    { slot: "z", slide: 4, title: "Funding", kind: "table", name: "Table", how: null, source: null, link: null, part: part("z") }],
  values: [val("client.name", "Northwind", 0), val("client.name", "Northwind", 5), val("period.end", "30 June 2026", 0), val("period.end", "June 2026", 2), val("slide.number", "2", 1), val("slide.number", "3", 2)],
  texts: [{ slide: 5, slide_id: 5, shape_id: 9, title: "Commentary", slot: "outlook", name: "Outlook", typed: "We expect" }] };

test("parts recognised by their figures are used; a guess waits, and what has nothing stays open", () => {
  const parts = startWith(m);
  assert.deepEqual(accepted(m, parts, new Set()).parts.map((p) => p.slot), ["x"]);
  assert.deepEqual(accepted(m, { ...parts, y: { ...parts.y, link: { ...parts.y.link!, guess: undefined } }, z: { ...parts.z, use: "stays" } }, new Set()).parts.map((p) => [p.slot, !!p.link]), [["x", true], ["y", true], ["z", false]]);
  assert.deepEqual(tally(m), { all: 3, sure: 1, guess: 1, none: 1 });
});
test("typed values are one line for each thing they say, and can be turned down", () => {
  assert.deepEqual(valueLines(m.values).map((l) => [l.key, l.typed, l.places.length]), [["client.name", "Northwind", 2], ["period.end", "30 June 2026, June 2026", 2], ["slide.number", "1, 2, 3…", 2]]);
  const a = accepted(m, startWith(m), new Set(["period.end", "text:outlook", "contents"]));
  assert.deepEqual([a.values.length, a.texts.length, a.contents], [4, 0, null]);
});
test("a part is unfilled until something supplies it; the contents and the shared disclosures need nothing", () => {
  const manifest = { slots: [{ id: "toc", type: "toc" }, { id: "x", type: "table" }, { id: "y", type: "chart" }, { id: "legal", type: "rich_text" }], shared: { disclosures: { slot: "legal" } } };
  assert.deepEqual(unfilled(manifest, { x: { query: "SELECT 1" } }), ["y"]);
  assert.deepEqual(unfilled(manifest, null), []); // not known yet: say nothing
});
