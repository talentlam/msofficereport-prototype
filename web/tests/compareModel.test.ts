import { test } from "node:test";
import assert from "node:assert/strict";
import { acceptSure, nextOpen, outcome, outcomeText, toDecide, whyText, type Compared, type SamplePage, type Suggestion } from "../src/compareModel.ts";

const page = (slide: number, title: string, match: SamplePage["match"], shared: SamplePage["shared"] = null): SamplePage => ({ slide, title, match, shared, picture: false, closest: [{ key: `r/${slide}`, score: 0.9 }] });
const c = (choices: Compared["choices"] = {}, also: number[] = []): Compared => ({ file: null as unknown as File, name: "Sample", choices, also,
  res: { slide_size: [16, 9], pages: [page(0, "Cover", "none", "cover"), page(1, "Sectors", "sure"), page(2, "", "none"), page(3, "Gifts", "check")],
    ours: [1, 2, 3].map((n) => ({ key: `r/${n}`, title: `Ours ${n}`, reports: ["r"], report: "r", slide: n })) } });

test("pages that need a look come first; the cover isn't listed unless asked for", () => {
  assert.deepEqual([toDecide(c()).look.map((p) => p.slide), toDecide(c()).sure.map((p) => p.slide), toDecide(c()).shared.length], [[2, 3], [1], 1]);
  assert.deepEqual(toDecide(c({}, [0])).look.map((p) => p.slide), [0, 2, 3]);
});
test("accepting the clear matches keeps decisions already made and never touches the others", () => {
  assert.deepEqual(acceptSure(c()), { 1: { use: "ours", key: "r/1" } });
  assert.deepEqual(acceptSure(c({ 1: { use: "out" } })), { 1: { use: "out" } });
});
test("after a decision the next open page follows, going round", () => {
  assert.equal(nextOpen(c(), {}, null), 2);
  assert.equal(nextOpen(c(), { 1: { use: "out" }, 3: { use: "out" } }, 1), 2);
  assert.equal(nextOpen(c(), { 1: { use: "out" }, 2: { use: "out" }, 3: { use: "out" } }, 3), null);
});
test("the reasons name the columns", () => {
  assert.deepEqual(whyText({ key: "k", score: 1, both: ["Rating", "Weight"], theirs_only: ["Issues"] }), { both: "Both show Rating and Weight.", missing: "Not found on ours: Issues." });
});
test("the outcome says what to add, build and take out, and what the standard report would lack", () => {
  const s: Suggestion = { start: "ours", report: { slug: "r", name: "Equity pack", covers: [1], extra: ["r/3"] }, wanted: 2, lend: [], build: [2], missing_data: [{ key: "r/1", fields: ["Sectors"], fix: ["holdings"] }] };
  const o = outcome(s, c({ 1: { use: "ours", key: "r/1" }, 2: { use: "theirs" }, 3: { use: "out" } }), () => "R", (t) => t);
  assert.match(o.why, /1 of the 2 pages/);
  assert.deepEqual(o.todo.map((t) => t.label), ["Build new, like theirs", "Take out, they didn't ask for it", "Data this client doesn't have yet"]);
  assert.deepEqual(o.without, ["Page 3 (no title)"]);
  assert.match(outcomeText(o, "Contoso"), /^Contoso: Make them their own report/);
});
