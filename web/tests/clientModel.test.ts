import assert from "node:assert/strict";
import { test } from "node:test";
import { type Board, choose, keepTried, reachText, runSettings, sameChoice, usedOn } from "../src/clientModel.ts";

test("a run is given the client's portfolio and what was chosen for them, for this report only", () => {
  const c = { id: "C0100", like: "GGP", settings: { benchmark_id: "BM-1", "activity-statement:frequency": "quarterly", portfolio_id: "nope" } };
  assert.deepEqual(runSettings(c, "activity-statement"), { portfolio_id: "GGP", benchmark_id: "BM-1", frequency: "quarterly" });
  assert.deepEqual(runSettings(c, "fund-review"), { portfolio_id: "GGP", benchmark_id: "BM-1" });
  assert.deepEqual(runSettings(null), {});
});

test("choosing what is on record keeps nothing", () => {
  assert.deepEqual(choose({}, "benchmark_id", "BM-2", "BM-1"), { benchmark_id: "BM-2" });
  assert.deepEqual(choose({ benchmark_id: "BM-2" }, "benchmark_id", "BM-1", "BM-1"), {});
  assert.ok(sameChoice({ a: "1", b: "2" }, { b: "2", a: "1" }) && !sameChoice({}, { a: "1" }));
});

test("what was tried in the data journey is kept only where the client sets it", () => {
  const kinds = { portfolio_id: "client", benchmark_id: "client", frequency: "report", as_of: "run" };
  const tried = { portfolio_id: "GGP", benchmark_id: "BM-2", frequency: "monthly", as_of: "2026-06-30" };
  assert.deepEqual(keepTried({}, tried, kinds, "r"), { benchmark_id: "BM-2", "r:frequency": "monthly" });
  assert.deepEqual(keepTried({}, tried, kinds), { benchmark_id: "BM-2" }); // a report of nobody's yet: nothing to keep it under
});

test("the pages a setting is used on, and what a change reaches", () => {
  const page = (id: number, title: string, uses: string[], n = 0) => ({ id, title, fixed: null, uses, changes: Array(n).fill({ part: "x", how: "1 figure" }), missing: [], stays: [] });
  const b = { settings: [], reports: [{ slug: "a", name: "A", cadence: "", settings: [], pages: [page(1, "P", ["benchmark_id"], 2), page(2, "Q", ["frequency"])] }, { slug: "b", name: "B", cadence: "", settings: [], pages: [page(1, "R", ["frequency"])] }] } as Board;
  assert.deepEqual(usedOn(b, { key: "benchmark_id", name: "benchmark_id" }), [{ report: "A", title: "P" }]);
  assert.deepEqual(usedOn(b, { key: "b:frequency", name: "frequency" }), [{ report: "B", title: "R" }]);
  assert.equal(reachText(b), "1 page in 1 report changes; the other 2 stay the same.");
});
