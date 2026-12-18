import { test } from "node:test";
import assert from "node:assert/strict";
import { draftsFor, layout, lineage, namesIn, optionsFor, toGraph } from "../src/dagModel.ts";
import type { JEdge, JNode } from "../src/journeyModel.ts";

// portfolio_id + as_of -> benchmark_id (SQL, a value) -> benchmark_name (SQL) -> benchmark.name; returns reads both
const nodes: JNode[] = [
  { id: "p:portfolio_id", type: "param", name: "portfolio_id", kind: "configured", status: "ok", value: "GBP", depends: [] },
  { id: "p:as_of", type: "param", name: "as_of", kind: "configured", status: "ok", value: "2026-09-30", depends: [] },
  { id: "p:benchmark_id", type: "param", name: "benchmark_id", kind: "looked_up", lookup: "table", status: "ok", value: "BM1", sql: "SELECT ...", depends: ["portfolio_id", "as_of"] },
  { id: "p:benchmark_name", type: "param", name: "benchmark_name", kind: "looked_up", lookup: "sql", status: "ok", value: "Index", depends: ["benchmark_id"] },
  { id: "q:returns", type: "query", name: "returns", status: "ok", rows: 5, columns: ["period", "excess"], reads: ["portfolio_id", "benchmark_id"] },
  { id: "q:client", type: "query", name: "client", status: "ok", rows: 1, columns: ["name"], reads: ["portfolio_id"] },
  { id: "f:benchmark.name", type: "field", name: "benchmark.name", kind: "scalar", status: "ok", mapping: { from: "parameter", param: "benchmark_name", how: "parameter" } },
  { id: "f:returns", type: "field", name: "returns", kind: "table", status: "ok", mapping: { from: "query", query: "returns", how: "shaped" } },
  { id: "f:client.name", type: "field", name: "client.name", kind: "scalar", status: "ok", mapping: { from: "query", query: "client", column: "name", how: "same name" } },
  { id: "f:client.code", type: "field", name: "client.code", kind: "scalar", required: true, status: "missing", mapping: { from: "form", how: "typed in the Form" } },
];
const edges: JEdge[] = [];
const cat = { tables: [{ name: "portfolio_benchmarks", columns: ["portfolio_id", "benchmark_id", "valid_from", "valid_to"] },
  { name: "portfolios", columns: ["portfolio_id", "name", "client", "client_code"] }], functions: [{ name: "EOMONTH", signature: "", doc: "", example: "" }] };

test("lookups and queries are one kind of step, layered by what they read", () => {
  const g = toGraph(nodes, edges);
  const by = Object.fromEntries(g.steps.map((s) => [s.name, s]));
  assert.equal(by.benchmark_id.kind, "query");
  assert.equal(by.returns.kind, "query");
  assert.deepEqual([by.portfolio_id.layer, by.benchmark_id.layer, by.benchmark_name.layer, by.returns.layer, by.client.layer], [0, 1, 2, 2, 1]);
  assert.deepEqual(by.benchmark_id.readBy.sort(), ["benchmark_name", "returns"]);
  assert.deepEqual(by.benchmark_id.fills, []); // it reaches the report only through other steps
  assert.deepEqual(by.benchmark_name.fills, ["benchmark.name"]);
  assert.equal(g.layers, 2);
});

test("lineage runs from a contract field back to the inputs, and from a step on to the fields", () => {
  const g = toGraph(nodes, edges);
  const { up } = lineage(g, "t:benchmark.name");
  assert.deepEqual([...up].sort(), ["p:as_of", "p:benchmark_id", "p:benchmark_name", "p:portfolio_id"]);
  const { down } = lineage(g, "p:benchmark_id");
  assert.ok(down.has("t:benchmark.name") && down.has("t:returns") && !down.has("t:client.name"));
});

test("the names a query or formula reads", () => {
  assert.deepEqual(namesIn("query", "SELECT x FROM t WHERE a = :portfolio_id AND d <= :as_of::date"), ["portfolio_id", "as_of"]);
  assert.deepEqual(namesIn("formula", 'EOMONTH(as_of, -1) + lag_days + IF(x = "as_of", 1, 0)', ["EOMONTH", "IF"]), ["as_of", "lag_days", "x"]);
});

test("a missing step is offered as a lookup in a table that has that column, keyed on the steps the run has", () => {
  const g = toGraph(nodes.filter((n) => n.id !== "p:benchmark_id"), edges);
  const d = draftsFor("benchmark_id", g, cat);
  assert.equal(d[0].kind, "query");
  assert.match(d[0].text, /SELECT benchmark_id FROM portfolio_benchmarks WHERE portfolio_id = :portfolio_id AND :as_of BETWEEN valid_from/);
  assert.ok(d.some((x) => x.kind === "input"));
});

test("an unfilled field is offered sources by its whole name, then its group's name; a generic word alone ranks low", () => {
  const g = toGraph(nodes, edges);
  const o = optionsFor("client.code", g, cat);
  assert.match(o[0].label, /client_code from portfolios/);
  assert.ok(!o.slice(0, 2).some((x) => x.label.includes("benchmark_name")));
  assert.equal(o[o.length - 1].label, "a new input");
});

test("layout puts the contract last, or first when flipped, and value steps before table queries", () => {
  const g = toGraph(nodes, edges);
  const a = layout(g), b = layout(g, true);
  assert.equal(a.col.get("t:returns"), a.cols - 1);
  assert.equal(b.col.get("t:returns"), 0);
  assert.equal(b.col.get("p:portfolio_id"), b.cols - 1);
  assert.ok(a.row.get("p:benchmark_name")! < a.row.get("q:returns")!);
});
