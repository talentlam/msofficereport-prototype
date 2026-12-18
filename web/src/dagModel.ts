// The data journey as one graph of steps (no React, no imports; unit-tested with node --test).
//
// Every value before the report is a *step*: one the run is given (an input), one a query finds (SQL, whether it
// returns one value that other steps read or the rows of a table), or one a formula works out. A step reads other
// steps by name (`:portfolio_id` in SQL, `as_of` in a formula) and its layer follows from that: inputs are layer 0,
// a step is one layer after the latest step it reads. The data contract is filled from steps; a step doesn't have
// to reach the contract (the benchmark the second lookup reads).

import type { JEdge, JNode } from "./journeyModel";

export type StepKind = "input" | "query" | "formula" | "api";
export type Step = {
  id: string; name: string; kind: StepKind; layer: number;
  /** "value": one value other steps can read by name. "rows": a query that fills the report (rows & columns). */
  gives: "value" | "rows";
  text: string; reads: string[]; readBy: string[]; fills: string[];
  status: string; error?: string | null; value?: unknown; rows?: number | null; columns?: string[];
  description?: string; missing?: boolean; definition?: Record<string, unknown>; origin?: string; shape?: string;
  /** "param" steps are edited with /api/bindings/param, "field" steps with /api/bindings/field. */
  owner: "param" | "field";
};
export type Target = { broken?: boolean; path: string; kind?: string; required?: boolean; status: string; from: string | null; column?: string | null;
  how: string; issue?: string; error?: string | null; output?: unknown; node: JNode };
export type Catalog = { tables: { name: string; columns: string[] }[]; functions: { name: string; signature: string; doc: string; example: string; group?: string }[] };
export type Graph = { steps: Step[]; targets: Target[]; byId: Map<string, Step>; edges: JEdge[]; layers: number; gaps: Step[] };

/** The journey's nodes as steps and contract targets. Lookups and queries are the same kind of step. */
export function toGraph(nodes: JNode[], edges: JEdge[]): Graph {
  const steps: Step[] = [];
  for (const n of nodes) {
    if (n.type === "param") {
      const kind: StepKind = n.kind === "computed" ? "formula" : n.kind === "looked_up" ? (n.lookup === "api" ? "api" : "query") : "input";
      steps.push({ id: n.id, name: n.name, kind, layer: 0, gives: "value", owner: "param",
        text: kind === "input" ? inputText(n) : kind === "query" ? String(n.sql ?? n.how ?? "") : String(n.how ?? ""),
        reads: n.depends ?? [], readBy: [], fills: [], status: n.status, error: n.error, value: n.value,
        description: n.description, missing: n.origin === "missing", definition: (n as any).definition, origin: n.origin }); // eslint-disable-line @typescript-eslint/no-explicit-any
    } else if (n.type === "query") {
      steps.push({ id: n.id, name: n.name, kind: "query", layer: 0, gives: "rows", owner: "field", text: String(n.sql ?? ""),
        reads: n.reads ?? [], readBy: [], fills: [], status: n.status, error: n.error, rows: n.rows, columns: n.columns,
        shape: n.shape });
    }
  }
  const byId = new Map(steps.map((s) => [s.id, s]));
  const byName = new Map(steps.filter((s) => s.owner === "param").map((s) => [s.name, s]));
  for (const s of steps) for (const r of s.reads) byName.get(r)?.readBy.push(s.name);
  // layers: inputs 0, then one after the latest step read (a loop is cut where it closes)
  const memo = new Map<string, number>();
  const layerOf = (s: Step, seen: Set<string>): number => {
    if (memo.has(s.id)) return memo.get(s.id)!;
    if (seen.has(s.id)) return 0;
    seen.add(s.id);
    const ups = s.reads.map((r) => byName.get(r)).filter(Boolean) as Step[];
    const l = s.kind === "input" || !ups.length ? (s.kind === "input" ? 0 : 1) : 1 + Math.max(...ups.map((u) => layerOf(u, seen)));
    memo.set(s.id, l);
    return l;
  };
  for (const s of steps) s.layer = layerOf(s, new Set());
  const targets: Target[] = nodes.filter((n) => n.type === "field").map((n) => {
    const m = n.mapping ?? { from: "form", how: "typed in the Form" };
    const from = m.from === "query" ? `q:${m.query}` : m.from === "parameter" ? `p:${m.param}` : null;
    const issue = m.issue ?? m.columns?.find((c) => c.issue)?.issue;
    if (from && byId.get(from)) byId.get(from)!.fills.push(n.name);
    const broken = !!from && ["error", "missing", "empty", "skipped"].includes(n.status);
    return { broken, path: n.name, kind: n.kind, required: n.required, status: n.status, from: from && byId.get(from) ? from : null,
      column: m.column, how: m.how, issue, error: n.error, output: n.output, node: n };
  });
  const layers = Math.max(0, ...steps.map((s) => s.layer));
  // a step that fails only because it reads a missing step says so (the gap is the thing to fix)
  const gapNames = new Set(steps.filter((s) => s.missing).map((s) => s.name));
  for (const s of steps) {
    const g = s.reads.find((r) => gapNames.has(r));
    if (g && !s.missing && s.status !== "ok") s.error = `waits for ${g}, which no step gives yet`;
  }
  return { steps, targets, byId, edges, layers, gaps: steps.filter((s) => s.missing) };
}

function inputText(n: JNode): string {
  const t = n.input;
  return Array.isArray(t) ? `one of ${t.join(", ")}` : String(t ?? "text");
}

/** The steps a step reads, directly. */
export function upstream(g: Graph, s: Step): Step[] {
  return s.reads.map((r) => g.byId.get(`p:${r}`)).filter(Boolean) as Step[];
}

/** Everything a step or target depends on, all the way back to the inputs (ids), and everything it feeds. */
export function lineage(g: Graph, id: string): { up: Set<string>; down: Set<string> } {
  const up = new Set<string>(), down = new Set<string>();
  const start = id.startsWith("t:") ? g.targets.find((t) => `t:${t.path}` === id)?.from : id;
  const walkUp = (sid: string | null | undefined) => {
    const s = sid ? g.byId.get(sid) : undefined;
    if (!s || up.has(s.id)) return;
    up.add(s.id);
    upstream(g, s).forEach((u) => walkUp(u.id));
  };
  walkUp(start);
  if (!id.startsWith("t:")) up.delete(id);
  const walkDown = (s: Step) => {
    for (const n of s.readBy) {
      const d = g.byId.get(`p:${n}`) ?? g.steps.find((x) => x.name === n && x.owner === "field");
      if (d && !down.has(d.id)) { down.add(d.id); walkDown(d); }
    }
    for (const f of s.fills) down.add(`t:${f}`);
  };
  const s = g.byId.get(id);
  if (s) walkDown(s);
  return { up, down };
}

/** Names SQL reads (`:name`) or a formula uses, in order. Text in quotes and function names are skipped. */
export function namesIn(kind: "query" | "formula", text: string, functions: string[] = []): string[] {
  if (kind === "query") return [...new Set([...text.matchAll(/(?<![:\w]):([A-Za-z_]\w*)/g)].map((m) => m[1]))];
  const fns = new Set(functions.map((f) => f.toUpperCase()));
  const plain = text.replace(/"[^"]*"|'[^']*'/g, " ");
  const out: string[] = [];
  for (const m of plain.matchAll(/([A-Za-z_]\w*)\s*(\()?/g)) {
    if (m[2] || fns.has(m[1].toUpperCase()) || /^(true|false|and|or|not)$/i.test(m[1])) continue;
    if (!out.includes(m[1])) out.push(m[1]);
  }
  return out;
}

export type Draft = { kind: "input" | "query" | "formula"; name: string; text: string; why: string; input?: string; example?: string };

/** Ready-made ways to define a step called `name` that something needs, best first. The catalog's tables that have
 *  a column of that name become lookups, keyed on the columns that match steps the run already has. */
export function draftsFor(name: string, g: Graph, cat: Catalog | undefined): Draft[] {
  const known = new Set(g.steps.filter((s) => s.owner === "param" && !s.missing && s.name !== name).map((s) => s.name.toLowerCase()));
  const out: Draft[] = [];
  for (const t of cat?.tables ?? []) {
    const col = t.columns.find((c) => c.toLowerCase() === name.toLowerCase());
    if (!col) continue;
    const keys = t.columns.filter((c) => c !== col && known.has(c.toLowerCase()));
    const dated = ["valid_from", "valid_to"].every((c) => t.columns.includes(c)) && known.has("as_of");
    const where = [...keys.map((k) => `${k} = :${k}`), ...(dated ? [":as_of BETWEEN valid_from AND COALESCE(valid_to, :as_of)"] : [])];
    out.push({ kind: "query", name, why: `${t.name} has a ${col} column${keys.length ? `, found by ${keys.join(" and ")}` : ""}${dated ? ", in force on as_of" : ""}`,
      text: `SELECT ${col} FROM ${t.name}${where.length ? ` WHERE ${where.join(" AND ")}` : ""}` });
  }
  out.sort((a, b) => (b.text.match(/:/g)?.length ?? 0) - (a.text.match(/:/g)?.length ?? 0));
  const dateish = /date|_on$|^as_of|start|end/i.test(name);
  out.push({ kind: "input", name, why: "the person (or scheduler) running the report types it", text: dateish ? "date" : "text", input: dateish ? "date" : "text" });
  if (dateish && known.has("as_of"))
    out.push({ kind: "formula", name, why: "worked out from the report date", text: /start/i.test(name) && known.has("frequency") ? "PRIOR_PERIOD_END(as_of, frequency)" : "EOMONTH(as_of, 0)" });
  else out.push({ kind: "formula", name, why: "worked out from other steps", text: "" });
  return out;
}

export type Option = { label: string; why: string; step?: Step; column?: string; draft?: Draft; score: number };

/** Where a contract field could get its value: a step of the same (or a close) name, a column a query already
 *  returns, a catalog column (a new query), or a new input. Best first. */
export function optionsFor(path: string, g: Graph, cat: Catalog | undefined): Option[] {
  const parts = path.toLowerCase().split(".");
  const leaf = parts[parts.length - 1], parent = parts.length > 1 ? parts[parts.length - 2] : "";
  const flat = parts.join("_");
  const generic = GENERIC.has(leaf);
  const out: Option[] = [];
  // the whole name (client_name) beats the group's name (a `client` column for client.name), which beats the last
  // word alone; a generic last word (name, id, value) only counts with the group's name next to it
  const score = (name: string) => {
    const n = name.toLowerCase();
    if (n === flat) return 4;
    if (parent && n === parent) return 3;
    if (n === leaf) return generic ? 1.5 : 3;
    if (parent && n.includes(parent) && n.includes(leaf)) return 3;
    if (!generic && (n.endsWith(leaf) || n.includes(leaf))) return 2;
    return !generic && similar(n, leaf) ? 1 : 0;
  };
  for (const s of g.steps) {
    if (s.missing) continue;
    if (s.gives === "value") {
      const sc = score(s.name);
      if (sc) out.push({ label: `the step ${s.name}`, why: `${kindWord(s)}${s.value !== undefined && s.value !== null ? ` · ${String(s.value)}` : ""}`, step: s, score: sc + 0.5 });
    } else for (const c of s.columns ?? []) {
      const sc = score(c);
      if (sc) out.push({ label: `column ${c} of ${s.name}`, why: `the ${s.name} query already returns it`, step: s, column: c, score: sc });
    }
  }
  for (const t of cat?.tables ?? []) for (const c of t.columns) {
    const sc = score(c) + (parent && t.name.toLowerCase().includes(parent) ? 0.5 : 0);
    if (sc >= 1.5) {
      const d = draftsFor(c, g, cat).find((x) => x.kind === "query" && x.text.includes(` FROM ${t.name}`));
      if (d) out.push({ label: `new lookup: ${c} from ${t.name}`, why: d.why, draft: { ...d, name: flat }, score: sc - 0.5 });
    }
  }
  out.sort((a, b) => b.score - a.score);
  const top = out.slice(0, 5);
  top.push({ label: "a new input", why: "the run is given it", draft: { kind: "input", name: flat, text: "text", input: "text", why: "" }, score: 0 });
  return top;
}

const GENERIC = new Set(["name", "id", "value", "code", "text", "date", "type", "count", "total", "amount"]);

function similar(a: string, b: string): boolean {
  if (a.length < 3 || b.length < 3) return false;
  const grams = (s: string) => new Set(Array.from({ length: s.length - 1 }, (_, i) => s.slice(i, i + 2)));
  const x = grams(a), y = grams(b);
  const both = [...x].filter((g) => y.has(g)).length;
  return (2 * both) / (x.size + y.size) >= 0.6;
}

export function kindWord(s: Step): string {
  if (s.missing) return "not defined yet";
  if (s.kind === "input") return "input";
  if (s.kind === "formula") return "formula";
  if (s.kind === "api") return "API lookup";
  return s.gives === "rows" ? "query → rows" : "query → value";
}

/** A step's result in a few words. */
export function result(s: Step): string {
  if (s.missing) return "not defined";
  if (s.status === "error") return "failed";
  if (s.status === "skipped") return "skipped";
  if (s.gives === "rows") return s.status === "not_run" ? "not run" : `${s.rows ?? 0} row${s.rows === 1 ? "" : "s"} × ${s.columns?.length ?? 0} columns`;
  const v = s.value;
  if (v === null || v === undefined || v === "") return "no value";
  const t = String(v);
  return t.length > 40 ? t.slice(0, 37) + "…" : t;
}

/** Steps by layer, then by name: the order a run works them out. */
export function inOrder(g: Graph): Step[] {
  return [...g.steps].sort((a, b) => a.layer - b.layer || (a.gives === b.gives ? 0 : a.gives === "value" ? -1 : 1) || a.name.localeCompare(b.name));
}

/** Positions for a layered drawing: x by layer, y in order within the layer, with the targets in the last column
 *  (or the first, `contractFirst`). Rows within a layer are ordered by the mean position of what they read, which
 *  keeps lines short. */
export function layout(g: Graph, contractFirst = false): { col: Map<string, number>; row: Map<string, number>; cols: number } {
  const cols = g.layers + 2; // layers 0..L, then the contract
  const col = new Map<string, number>(), row = new Map<string, number>();
  const at = (l: number) => (contractFirst ? cols - 1 - l : l);
  const byLayer: Step[][] = Array.from({ length: g.layers + 1 }, () => []);
  for (const s of g.steps) byLayer[s.layer].push(s);
  byLayer.forEach((list, l) => {
    if (l === 0) list.sort((a, b) => Number(!!a.missing) - Number(!!b.missing) || a.name.localeCompare(b.name));
    if (l > 0) {
      const mean = (s: Step) => { const u = upstream(g, s).map((x) => row.get(x.id) ?? 0); return u.length ? u.reduce((a, b) => a + b, 0) / u.length : 99; };
      list.sort((a, b) => (a.gives === b.gives ? 0 : a.gives === "value" ? -1 : 1) || mean(a) - mean(b) || a.name.localeCompare(b.name));
    }
    list.forEach((s, i) => { col.set(s.id, at(l)); row.set(s.id, i); });
  });
  const ts = [...g.targets].sort((a, b) => (a.from ? row.get(a.from) ?? 99 : 999) - (b.from ? row.get(b.from) ?? 99 : 999) || a.path.localeCompare(b.path));
  ts.forEach((t, i) => { col.set(`t:${t.path}`, at(cols - 1)); row.set(`t:${t.path}`, i); });
  return { col, row, cols };
}
