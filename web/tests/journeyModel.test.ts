import { test } from "node:test";
import assert from "node:assert/strict";
import { brief, columnOf, columns, connected, how, traceBack, type JEdge, type JNode } from "../src/journeyModel.ts";

// ticker -> (SQL lookup) benchmark -> performance query (ticker and benchmark) -> report field
const nodes: JNode[] = [
  { id: "p:ticker", type: "param", name: "ticker", kind: "configured", round: 0, status: "ok", value: "ABC", origin: "run" },
  { id: "p:as_of", type: "param", name: "as_of", kind: "configured", round: 0, status: "ok", value: "2026-09-30", origin: "example" },
  { id: "p:benchmark", type: "param", name: "benchmark", kind: "looked_up", lookup: "sql", round: 1, status: "ok", value: "BM1" },
  { id: "q:performance", type: "query", name: "performance", status: "ok", rows: 12 },
  { id: "q:client", type: "query", name: "client", status: "ok", rows: 1 },
  { id: "f:performance", type: "field", name: "performance", kind: "table", status: "ok", output: { rows: 12, columns: [] } },
  { id: "f:client.name", type: "field", name: "client.name", kind: "scalar", status: "ok", output: "Northwind" },
];
const edges: JEdge[] = [
  { from: "p:ticker", to: "p:benchmark" },
  { from: "p:ticker", to: "q:performance" }, { from: "p:benchmark", to: "q:performance" },
  { from: "q:performance", to: "f:performance" },
  { from: "p:ticker", to: "q:client" }, { from: "q:client", to: "f:client.name" },
];

test("a report field traces back through the query and the lookup to the run setting", () => {
  const t = traceBack(nodes, edges, "f:performance", 1);
  assert.deepEqual(t.map((g) => [g.column, g.nodes.map((n) => n.name)]), [
    ["settings", ["ticker"]], ["enrich-1", ["benchmark"]], ["queries", ["performance"]], ["report", ["performance"]],
  ]);
});

test("selecting a run setting lights up everything it feeds, and nothing it doesn't", () => {
  const c = connected(edges, "p:benchmark");
  assert.ok(c.all.has("p:ticker") && c.all.has("q:performance") && c.all.has("f:performance"));
  assert.ok(!c.all.has("q:client") && !c.all.has("f:client.name") && !c.all.has("p:as_of"));
});

test("columns follow the rounds of enrichment", () => {
  assert.deepEqual(columns(2), ["settings", "enrich-1", "enrich-2", "queries", "report", "slides"]);
  assert.equal(columnOf(nodes[2]), "enrich-1");
  assert.equal(columnOf(nodes[0]), "settings");
});

test("values are summarised in a few words", () => {
  assert.equal(brief(nodes[5]), "12 rows");
  assert.equal(brief(nodes[3]), "12 rows");
  assert.equal(brief({ ...nodes[5], kind: "chart", output: { series: ["A", "B"], categories: 12 } }), "2 series × 12");
  assert.equal(brief({ ...nodes[3], status: "error" }), "failed");
  assert.equal(how(nodes[2]), "SQL lookup");
  assert.equal(how(nodes[1]), "example value");
});

test("the trace through a lookup runs from the run setting to the report field", async () => {
  const { traceThrough } = await import("../src/journeyModel.ts");
  const t = traceThrough(nodes, edges, "p:benchmark", 1);
  assert.deepEqual(t.map((g) => [g.column, g.self, g.nodes.map((n) => n.name)]), [
    ["settings", false, ["ticker"]], ["enrich-1", true, ["benchmark"]], ["queries", false, ["performance"]], ["report", false, ["performance"]],
  ]);
});

test("widgets come from the deck: a footer repeated on every slide is one card, slots and placeholders both count", async () => {
  const { widgetsFrom, slideList } = await import("../src/journeyModel.ts");
  const footer = { name: "footer", kind: "text", slot_id: null, paragraphs: [{ text: "{{client.name}} · {{slide.number}}" }] };
  const analysis = { slides: [
    { index: 0, shapes: [footer, { name: "title", kind: "text", slot_id: null, paragraphs: [{ text: "Report as of {{period.end|date}}" }] }] },
    { index: 1, shapes: [footer, { name: "slot:performance", kind: "table", slot_id: "performance", paragraphs: [{ text: "{{.period}}" }] }] },
    { index: 2, shapes: [footer] },
  ] };
  const w = widgetsFrom(analysis, new Set(["client.name", "period.end", "performance"]));
  assert.deepEqual(w.nodes.map((n) => [n.name, n.fields, slideList(n.slides!)]), [
    ["footer", ["client.name"], "slides 1–3"], ["title", ["period.end"], "slide 1"], ["performance", ["performance"], "slide 2"],
  ]);
  assert.deepEqual(w.edges.map((e) => e.from), ["f:client.name", "f:period.end", "f:performance"]);
});
