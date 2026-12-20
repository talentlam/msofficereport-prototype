import { test } from "node:test";
import assert from "node:assert/strict";
import { defaultChoice, fieldLabel, gapsAcross, needsFromJourney, noRows, parseBrief, type RecItem, slidesOf, sourcesOf, tablesOf } from "../src/guidedModel.ts";

test("field labels read as words", () => {
  assert.equal(fieldLabel("summary.qtd_return"), "Summary QTD return");
  assert.equal(fieldLabel("benchmark · name"), "Benchmark name");
  assert.equal(fieldLabel("x", "Client's legal name"), "Client's legal name");
});

test("tables a query reads, without CTE names or aliases", () => {
  const known = new Set(["funds", "holdings", "portfolios"]);
  assert.deepEqual(tablesOf("WITH f AS (SELECT * FROM funds) SELECT * FROM f JOIN holdings h ON 1=1", known), ["funds", "holdings"]);
});

test("an empty table or one with only a total row has no rows", () => {
  assert.equal(noRows({ rows: 0, sample: [] }), true);
  assert.equal(noRows({ rows: 1, sample: [{ row_type: "total", value: 0 }] }), true);
  assert.equal(noRows({ rows: 2, sample: [{ row_type: "detail", a: 1 }, { row_type: "total" }] }), false);
  assert.equal(noRows("text"), false);
});

const analysis = { slides: [
  { index: 0, shapes: [{ name: "title", paragraphs: [{ text: "QUARTERLY REPORT" }] }, { name: "client", paragraphs: [{ text: "{{client.name}}" }] }] },
  { index: 1, shapes: [{ name: "title", paragraphs: [{ text: "Returns" }] }, { name: "slot:returns", slot_id: "returns", paragraphs: [] }, { name: "b", paragraphs: [{ text: "vs {{benchmark.name|upper}}" }] }] },
] };

test("slides list their title and the fields they show", () => {
  const s = slidesOf(analysis);
  assert.deepEqual(s.map((x) => x.title), ["Quarterly report", "Returns"]);
  assert.deepEqual(s[1].fields.sort(), ["benchmark.name", "returns"]);
});

test("the report path: every field, its slides, its source, and the root cause of a gap", () => {
  const nodes = [
    { id: "f:client.name", name: "client.name", kind: "scalar", status: "ok", rule: { kind: "sql", query: "SELECT client AS name FROM portfolios" } },
    { id: "f:benchmark.name", name: "benchmark.name", kind: "scalar", status: "error", error: "no benchmark for this portfolio", rule: { kind: "param", param: "benchmark_name" } },
    { id: "f:returns", name: "returns", kind: "table", status: "error", error: "benchmark_id is missing", rule: { kind: "sql", query: "SELECT * FROM returns r JOIN benchmarks b" } },
    { id: "q:x", name: "x", status: "ok" },
  ];
  const needs = needsFromJourney(nodes, slidesOf(analysis), ["portfolios", "returns", "benchmarks"], () => undefined);
  assert.equal(needs.length, 3);
  const ret = needs.find((n) => n.field === "returns")!;
  assert.deepEqual(ret.sources, ["benchmarks", "returns"]);
  assert.deepEqual(ret.fix, ["client settings"]); // blocked by the missing benchmark, fixed in the settings
  assert.deepEqual(ret.slides, [1]);
  assert.deepEqual(needs.find((n) => n.field === "benchmark.name")!.sources, ["client settings"]);
  const src = sourcesOf(needs);
  assert.equal(src[0].id, "client settings"); // the most missing first
  assert.equal(src[0].missing, 2);
  assert.equal(src.find((s) => s.id === "returns")!.missing, 0);
});

const item = (slug: string, verdict: RecItem["verdict"], pct: number, peers: string[], needs: RecItem["readiness"]["needs"]): RecItem => ({
  slug, name: slug, purpose: "", cadence: "Quarterly", verdict, current: false, reasons: [], peers_same: peers, peers_other: [], score: 0,
  readiness: { ready: 0, total: needs.length, percent: pct, gaps: [], needs } });

test("the client path: one line per source to fix, with the reports it completes", () => {
  const a = item("snapshot", "gaps", 83, [], [{ field: "holdings", label: "holdings", sources: ["holdings"], ok: false }, { field: "client.name", label: "", sources: ["portfolios"], ok: true }]);
  const b = item("full", "gaps", 67, ["Peer"], [{ field: "holdings", label: "holdings", sources: ["holdings"], ok: false }, { field: "funds", label: "funds", sources: ["funds"], ok: false }]);
  const g = gapsAcross([a, b]);
  assert.deepEqual(g.map((x) => [x.source, x.owner, x.reports.length]), [["holdings", "Data team", 2], ["funds", "Data team", 1]]);
  assert.deepEqual(g[0].unblocks, ["snapshot"]); // fixing holdings alone completes the snapshot, not the full pack
  assert.deepEqual(g[1].unblocks, []);
});

test("reports ticked to start: ready ones, and ones similar clients get that are mostly there", () => {
  const items = [item("r", "ready", 100, [], []), item("peer77", "gaps", 77, ["P"], []), item("peer67", "gaps", 67, ["P"], []), item("none83", "gaps", 83, [], [])];
  assert.deepEqual(defaultChoice(items), ["r", "peer77"]);
});

test("the brief: client, cadence and intent", () => {
  const clients = [{ id: "FCT", client: "Fabrikam Charitable Trust", name: "" }, { id: "CPF", client: "Contoso Pension Fund", name: "" }];
  assert.deepEqual(parseBrief("Set up quarterly reporting for Fabrikam Charitable Trust", clients), { clientId: "FCT", cadence: "Quarterly", intent: "setup" });
  assert.deepEqual(parseBrief("Why isn't Contoso's performance review ready?", clients), { clientId: "CPF", cadence: null, intent: "explain" });
  assert.equal(parseBrief("What does this report need?", clients).clientId, null);
});
