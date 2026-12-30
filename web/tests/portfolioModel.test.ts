import { test } from "node:test";
import assert from "node:assert/strict";
import { alike, columnsOf, decided, decksOf, firstPortfolio, forPortfolio, gapsOf, sameTicks, setAll, splitSettings, toggled, usualTicks, whyMissing, type Cell, type Grid, type Missing } from "../src/portfolioModel.ts";
import type { Client } from "../src/sharedModel.ts";

const cell = (d: Partial<Cell> = {}): Cell => ({ usual: true, ready: true, missing: [], waiting: [], off: [], disclosures: ["a", "b"], unknown: [], ...d });
const miss = (d: Partial<Missing> = {}): Missing => ({ page: 9, title: "Performance", parts: ["returns", "performance chart"], all: true, fix: ["returns"], choice: null, ...d });
const p = (id: string, kind: string) => ({ id, name: id, kind, holds: [], benchmark: null });
const g: Grid = { portfolios: [p("P1", "Bonds"), p("P2", "Bonds"), p("P3", "Cash"), p("P4", "Bonds")], reports: [],
  all: [{ slug: "fi", name: "Fixed income", cadence: "", for: ["Bonds"] }, { slug: "cash", name: "Cash", cadence: "", for: ["Cash"] }, { slug: "reg", name: "Regulatory", cadence: "", for: ["Cash", "Derivatives"] }],
  cells: { P1: { fi: cell() }, P2: { fi: cell() }, P3: { cash: cell(), reg: cell() }, P4: { fi: cell({ ready: false, missing: [miss()] }) } } };
const c: Client = { id: "C", name: "Client", region: "US", type: null, holds: ["Equities"], reports: ["fi"], like: "P1", new: false, settings: { "fi:frequency": "monthly" }, off: { fi: [1] }, inserts: { fi: [{ id: "i", title: "T", from: "", after: 1, ready: true, deck: "", manifest: {} }] },
  portfolios: [{ id: "P1", name: "One", holds: ["Bonds"] }, { id: "P2", name: "Two", holds: ["Funds"] }], each: { P2: { reports: ["cash"], settings: { benchmark_id: "B" }, off: { fi: [2] }, without: { fi: ["i"] } } } };

test("a client is seen for one portfolio: its reports, settings, disclosures and pages", () => {
  const two = forPortfolio(c, "P2");
  assert.deepEqual([two.like, two.portfolio, two.holds, two.reports, two.settings, two.off, two.inserts], ["P2", { id: "P2", name: "Two" }, ["Funds"], ["cash"], { "fi:frequency": "monthly", benchmark_id: "B" }, { fi: [1, 2] }, { fi: [] }]);
  assert.deepEqual([forPortfolio(c, "P1").reports, forPortfolio(c, "P1").off], [["fi"], { fi: [1] }]); // nothing said: the client's
  assert.equal(two.portfolios, undefined);
  assert.equal(forPortfolio({ ...c, portfolios: undefined }, "P2").like, "P1"); // one portfolio: just the client
  assert.deepEqual([firstPortfolio(c, "cash"), firstPortfolio(c, "fi"), firstPortfolio(c, "none")], ["P2", "P1", "P1"]);
});
test("each kind of portfolio starts with its usual reports", () => {
  const t = usualTicks(g);
  assert.deepEqual(t, { P1: ["fi"], P2: ["fi"], P3: ["cash", "reg"], P4: ["fi"] });
  assert.deepEqual(columnsOf(t), ["fi", "cash", "reg"]);
  assert.equal(decksOf(g, t).length, 5);
  assert.ok(sameTicks(toggled(toggled(t, "P1", "reg"), "P1", "reg"), t) && !sameTicks(toggled(t, "P1", "fi"), t));
  assert.deepEqual(setAll(t, ["P1", "P3"], "reg", true).P1, ["fi", "reg"]);
  assert.deepEqual(setAll(t, ["P3"], "reg", false).P3, ["cash"]);
});
test("one deck is checked for all that look the same; a held one stands for nobody", () => {
  const t = usualTicks(g);
  assert.deepEqual(alike(decksOf(g, t)).map((a) => [a.slug, a.decks.map((d) => d.portfolio.id)]), [["fi", ["P1", "P2"]], ["cash", ["P3"]], ["reg", ["P3"]]]);
  const other = { ...g, cells: { ...g.cells, P2: { fi: cell({ disclosures: ["a", "b", "Derivatives"] }), } } };
  assert.deepEqual(alike(decksOf(other, t))[0].decks.map((d) => d.more), [[], ["Derivatives"]]);
  const shorter = { ...g, cells: { ...g.cells, P2: { fi: cell({ off: ["Performance"] }) } } };
  assert.deepEqual(alike(decksOf(shorter, t)).map((a) => a.without), [[], ["Performance"], [], []]);
});
test("the same gap is one line, and a choice about it is kept with the portfolio", () => {
  const both = { ...g, cells: { ...g.cells, P2: { fi: cell({ ready: false, missing: [miss()] }) } } };
  const gaps = gapsOf(decksOf(both, usualTicks(g)));
  assert.deepEqual(gaps.map((x) => x.who.map((w) => w.id)), [["P2", "P4"]]);
  const out = decided({ off: { fi: [3] } }, "fi", miss(), "out");
  assert.deepEqual([out.off, out.fine], [{ fi: [3, 9] }, { fi: [] }]);
  assert.deepEqual(decided(out, "fi", miss(), null).off, { fi: [3] });
  assert.deepEqual(decided({}, "fi", miss({ page: null, insert: "x" }), "out"), { without: { fi: ["x"] } });
  assert.deepEqual([whyMissing(miss()), whyMissing(miss({ all: false })), whyMissing(miss({ fix: ["benchmark", "returns"] }))], ["no data", "no data for returns and performance chart", "no benchmark is set up"]);
});
test("how often a report comes is the client's; a benchmark is the portfolio's", () =>
  assert.deepEqual(splitSettings({ "fi:frequency": "monthly", benchmark_id: "B" }), { client: { "fi:frequency": "monthly" }, own: { benchmark_id: "B" } }));
