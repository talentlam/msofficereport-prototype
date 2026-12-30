// The data journey's pure logic (no React, no imports), so it can be unit-tested with node --test:
// which nodes are connected to a selected one, the trace back to the run settings, and short value summaries.

export type JNode = {
  id: string; type: "param" | "query" | "field" | "widget"; name: string; slides?: number[]; fields?: string[];
  mapping?: { from: string; query?: string; column?: string | null; how: string; issue?: string; param?: string;
    columns?: { name: string; column: string | null; how: string; issue?: string }[] };
  columns?: string[]; unused?: string[]; kind?: string; round?: number; stage?: string;
  value?: unknown; origin?: string; how?: string; sql?: string; status: string; error?: string | null; note?: string | null;
  depends?: string[]; lookup?: string | null; reads?: string[]; rows?: number | null; feeds?: string[]; source?: string;
  output?: unknown; required?: boolean; from_settings?: string[]; reaches?: string[]; description?: string;
  input?: unknown; label?: string; set_by?: "client" | "report" | "run"; options?: { value: string; label: string }[]; example?: unknown; shape?: string; rule?: { kind: string; field?: string; column?: string } | null;
};
export type JEdge = { from: string; to: string };

/** Every node upstream of `id` (what it comes from), and every node downstream (what it feeds), with `id` itself. */
export function connected(edges: JEdge[], id: string): { up: Set<string>; down: Set<string>; all: Set<string> } {
  const ups = new Map<string, string[]>(), downs = new Map<string, string[]>();
  for (const e of edges) {
    (ups.get(e.to) ?? ups.set(e.to, []).get(e.to)!).push(e.from);
    (downs.get(e.from) ?? downs.set(e.from, []).get(e.from)!).push(e.to);
  }
  const walk = (start: string, next: Map<string, string[]>) => {
    const seen = new Set<string>();
    const stack = [...(next.get(start) ?? [])];
    while (stack.length) {
      const n = stack.pop()!;
      if (seen.has(n)) continue;
      seen.add(n);
      stack.push(...(next.get(n) ?? []));
    }
    return seen;
  };
  const up = walk(id, ups), down = walk(id, downs);
  return { up, down, all: new Set([id, ...up, ...down]) };
}

/** The column a node sits in: "settings", "enrich-<round>", "queries" or "report". */
export function columnOf(n: JNode): string {
  if (n.type === "query") return "queries";
  if (n.type === "field") return "report";
  if (n.type === "widget") return "slides";
  return n.round ? `enrich-${n.round}` : "settings";
}

/** The columns in pipeline order, for the rounds this journey has. */
export function columns(rounds: number): string[] {
  return ["settings", ...Array.from({ length: rounds }, (_, i) => `enrich-${i + 1}`), "queries", "report", "slides"];
}

/** The nodes a selected one comes from, grouped by column in pipeline order (the "trace" read left to right). */
export function traceBack(nodes: JNode[], edges: JEdge[], id: string, rounds: number): { column: string; nodes: JNode[] }[] {
  const { up } = connected(edges, id);
  up.add(id);
  return columns(rounds)
    .map((c) => ({ column: c, nodes: nodes.filter((n) => up.has(n.id) && columnOf(n) === c) }))
    .filter((g) => g.nodes.length);
}

/** The whole path through a node: what it comes from and what it ends up in, grouped by column in pipeline order. */
export function traceThrough(nodes: JNode[], edges: JEdge[], id: string, rounds: number): { column: string; nodes: JNode[]; self: boolean }[] {
  const { all } = connected(edges, id);
  const self = nodes.find((n) => n.id === id);
  return columns(rounds)
    .map((c) => ({ column: c, nodes: nodes.filter((n) => all.has(n.id) && columnOf(n) === c), self: !!self && columnOf(self) === c }))
    .filter((g) => g.nodes.length);
}

/** A value in a few words: a table's rows, a chart's series, a long text cut. */
export function brief(n: JNode): string {
  if (n.type === "query") {
    if (n.status === "error") return "failed";
    if (n.status === "not_run") return "not run";
    return n.rows === null || n.rows === undefined ? "ran" : `${n.rows} row${n.rows === 1 ? "" : "s"}`;
  }
  const v: any = n.type === "field" ? n.output : n.value; // eslint-disable-line @typescript-eslint/no-explicit-any
  if (v === null || v === undefined || v === "") return n.status === "ok" || n.status === "typed" ? "blank" : "no value";
  if (typeof v !== "object") {
    const s = String(v);
    return s.length > 60 ? s.slice(0, 57) + "…" : s;
  }
  if (Array.isArray(v.series) && v.series.length) return `${v.series.length} series${v.categories ? ` × ${v.categories}` : ""}`;
  if (typeof v.rows === "number") return `${v.rows} row${v.rows === 1 ? "" : "s"}`;
  if (typeof v.categories === "number") return `${v.categories} points`;
  if (typeof v.items === "number") return `${v.items} items`;
  return JSON.stringify(v).slice(0, 60);
}

/** How a parameter was found, in plain words. */
export function how(n: JNode): string {
  if (n.type !== "param") return "";
  if (n.kind === "computed") return "computed";
  if (n.kind === "looked_up") return n.lookup === "sql" ? "SQL lookup" : n.lookup === "api" ? "API lookup" : "table lookup";
  if (n.origin === "run") return "set by the run";
  if (n.origin === "example") return "example value";
  return "not set";
}

const TOKEN = /\{\{\s*([@.]?[A-Za-z_][\w.\[\]-]*|\.)\s*((?:\|[^|}]*)*)\}\}/g;

/** The template's side of the mapping: each widget on the slides (a text box, table or chart, by its shape name) and
 *  the contract fields it shows. A widget repeated on several slides with the same fields (a footer) is one card. */
export function widgetsFrom(analysis: any, fields: Set<string>): { nodes: JNode[]; edges: JEdge[] } { // eslint-disable-line @typescript-eslint/no-explicit-any
  const byKey = new Map<string, JNode>();
  for (const s of analysis?.slides ?? []) {
    for (const sh of s.shapes ?? []) {
      const shown = new Set<string>();
      if (sh.slot_id && fields.has(sh.slot_id)) shown.add(sh.slot_id);
      if (!sh.slot_id) for (const p of sh.paragraphs ?? []) for (const m of String(p.text).matchAll(TOKEN)) {
        const path = m[1].trim();
        if (fields.has(path)) shown.add(path);
      }
      if (!shown.size) continue;
      const name = String(sh.name).replace(/^slot:/, "");
      const list = [...shown].sort();
      const key = `${name}|${list.join(",")}`;
      const w: JNode = byKey.get(key) ?? { id: `w:${key}`, type: "widget", name, kind: sh.kind, status: "ok", slides: [] as number[], fields: list };
      w.slides!.push(s.index + 1);
      byKey.set(key, w);
    }
  }
  const nodes = [...byKey.values()];
  return { nodes, edges: nodes.flatMap((w) => w.fields!.map((f) => ({ from: `f:${f}`, to: w.id }))) };
}

/** "slide 3", "slides 2–8", "slides 1, 4". */
export function slideList(xs: number[]): string {
  const v = [...new Set(xs)].sort((a, b) => a - b);
  if (v.length === 1) return `slide ${v[0]}`;
  const run = v.every((x, i) => i === 0 || x === v[i - 1] + 1);
  return `slides ${run ? `${v[0]}–${v[v.length - 1]}` : v.join(", ")}`;
}
