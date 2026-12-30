import { test } from "node:test";
import assert from "node:assert/strict";
import { settled, withPart, type Insert, type Part, difference, inOrder, offTitles, pagesOf, pagesWithoutData, readyWithout, standardOf, type ReportPage, undecided } from "../src/pagesModel.ts";
import type { RecItem } from "../src/guidedModel.ts";

const at = (slide_id: number) => ({ slide_id });
const pages: ReportPage[] = pagesOf({ slides: [{ slide_id: 1 }, { slide_id: 2 }, { slide_id: 3, section: "Holdings" }, { slide_id: 4, section: "Funds" }, { slide_id: 5, section: "Important information" }],
  slots: [{ id: "toc", type: "toc", locator: at(2) }, { id: "holdings", type: "table", locator: at(3) }, { id: "funds", type: "table", locator: at(4) }, { id: "date", type: "text", locator: at(3) }, { id: "date", type: "text", locator: at(4) }, { id: "disclosures", type: "text", locator: at(5) }] });
const need = (field: string, ok: boolean) => ({ field, label: field, sources: ["t"], ok });
const item = { slug: "r", verdict: "gaps", readiness: { ready: 2, total: 3, percent: 67, gaps: [{ field: "funds", label: "Funds", why: "", tables: [] }], needs: [need("holdings", true), need("funds", false), need("date", true)] } } as unknown as RecItem;

test("the cover, contents and disclosures are always included", () => {
  assert.deepEqual(pages.map((p) => p.fixed), ["cover", "contents", null, null, "disclosures"]);
  assert.deepEqual(offTitles(pages, [1, 4, 5, 99]), ["Funds"]);
});
test("a page switched off takes its own data with it, not data another page shows", () => {
  const r = readyWithout(item, pages, [4]);
  assert.deepEqual([r.readiness.needs.map((n) => n.field), r.readiness.percent, r.verdict, r.readiness.gaps.length], [["holdings", "date"], 100, "ready", 0]);
  assert.equal(readyWithout(item, pages, []), item);
});
test("pages without data are named", () => assert.deepEqual([...pagesWithoutData(item, pages)], [4]));
test("a client's own version still belongs to the standard report it came from", () => {
  assert.deepEqual([standardOf({ slug: "q" }), standardOf({ slug: null, key: "q:GBP" }), standardOf({ slug: null, key: "new-report" }), standardOf(null)], ["q", "q", undefined, undefined]);
});

const ins = (title: string, after: number | null) => ({ id: title, title, from: "x", after, ready: true, deck: "", manifest: {} });
test("what is different for a client is one line", () => {
  assert.equal(difference(pages, [4], [ins("Tax lots", 3)]), "without Funds, with Tax lots");
  assert.equal(difference(pages, [], []), "");
});
test("an insert comes after its page, and last when that page is gone", () => {
  const order = inOrder(pages, [ins("Lost", 77), ins("A", 3), ins("B", 3)]).map((x) => ("page" in x ? x.page.id : x.insert.title + (x.lost ? "!" : "")));
  assert.deepEqual(order, [1, 2, 3, "A", "B", 4, "Lost!", 5]);
});
test("a disclaimer at the front can't be switched off, and isn't where the report ends", () => {
  const loc = (id: number) => ({ slide_id: id }), box = { id: "disclosures", type: "rich_text", locator: loc(4) };
  const front = pagesOf({ slides: [{ slide_id: 1 }, { slide_id: 2, legal: true }, { slide_id: 3 }], slots: [] });
  assert.deepEqual(front.map((p) => p.fixed), ["cover", "disclosures", null]);
  const last = (ps: ReportPage[]) => inOrder(ps, [ins("Lost", 77)]).map((x) => ("page" in x ? x.page.id : "Lost"));
  assert.deepEqual(last(front), [1, 2, 3, "Lost"]);
  assert.deepEqual(last(pagesOf({ slides: [{ slide_id: 1 }, { slide_id: 2, legal: true }, { slide_id: 3 }, { slide_id: 4 }, { slide_id: 5, legal: true }], slots: [box] })), [1, 2, 3, "Lost", 4, 5]);
});

test("a page from their file is ready once every part on it is decided", () => {
  const part = (id: string, d: Partial<Part> = {}): Part => ({ id, kind: "table", name: "Table", columns: [{ name: "a", label: "A", typed: "1" }, { name: "b", label: "B", typed: "2" }], total: null, slot: {}, use: null, link: null, ...d });
  assert.equal(settled(part("x", { use: "data", link: { source: "table:t", columns: { a: "p" } } })), false); // B isn't decided
  assert.equal(settled(part("x", { use: "data", link: { source: "table:t", columns: { a: "p", b: null } } })), true);
  assert.equal(settled(part("x", { use: "data", link: { source: "table:t", columns: { a: null, b: null } } })), false);
  assert.equal(settled(part("x", { use: "data", link: { source: "table:t", columns: { a: "p", b: null }, guess: true } })), false); // nobody looked at it yet
  const i: Insert = { ...ins("T", 3), ready: false, parts: [part("x"), part("y")] };
  const one = withPart(i, "x", { use: "stays" });
  assert.equal(one.ready, false);
  assert.equal(withPart(one, "y", { use: "off" }).ready, true);
});

test("a custom report can be made with parts still without data, but not with a picture nobody decided about", () => {
  const part = (d: object) => ({ id: "p", shape_id: 1, kind: "table", name: "Table", columns: [], total: null, slot: {}, use: null, link: null, ...d });
  const page = (title: string, ...parts: object[]) => ({ id: title, title, from: "x", ready: false, after: null, deck: "", manifest: {}, parts }) as never;
  assert.deepEqual(undecided([page("A", part({}), part({ use: "stays" })), page("B", part({ slot: null })), page("C", part({ use: "off", slot: null }))]), { must: ["B"], later: ["A"] });
});
