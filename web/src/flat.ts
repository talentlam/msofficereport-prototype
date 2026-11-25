// The data contract is flat: a table (or chart) is a list of rows whose keys are the columns, the shape a query
// returns and a spreadsheet pastes as. The form's grids edit the renderer's internal shapes, so these convert at the
// edge (mirrors otpl/flat.py). Older nested values are accepted and written back flat.
import type { Json } from "./api";

const ROW_KEYS = new Set(["row_type", "style", "raw_style"]);

/** Contract-summary info -> which flat shape a value has. */
export function toInternal(info: Json, v: Json): Json {
  if (!Array.isArray(v)) return v;
  const rows = v.filter((r) => r && typeof r === "object");
  if (info.kind === "table" && info.repeat_columns) {
    const rep: string = info.repeat_columns.column;
    const fields: string[] = info.repeat_columns.fields?.length ? info.repeat_columns.fields : ["name"];
    const labels: string[] = (info.columns ?? []).filter((c: string) => c !== rep);
    const cols: string[] = [], colObj: Record<string, Json> = {}, out: Record<string, Json> = {}, order: string[] = [];
    for (const r of rows) {
      const ck = JSON.stringify(fields.map((f) => r[f] ?? null));
      if (!cols.includes(ck)) { cols.push(ck); colObj[ck] = Object.fromEntries(fields.map((f) => [f, r[f] ?? null])); }
      const rk = JSON.stringify([r.row_type ?? null, ...labels.map((c) => r[c] ?? null)]);
      if (!out[rk]) { order.push(rk); out[rk] = { ...(r.row_type ? { row_type: r.row_type } : {}), cells: { ...Object.fromEntries(labels.map((c) => [c, r[c] ?? null])), [rep]: {} } }; }
      out[rk].cells[rep][ck] = r[rep] ?? null;
    }
    for (const k of order) out[k].cells[rep] = cols.map((ck) => out[k].cells[rep][ck] ?? null);
    return { columns: cols.map((ck) => colObj[ck]), rows: order.map((k) => out[k]) };
  }
  if (info.kind === "table") {
    return { rows: rows.map((r) => r.cells ? r : {
      cells: Object.fromEntries(Object.entries(r).filter(([k]) => !ROW_KEYS.has(k))),
      ...Object.fromEntries(Object.entries(r).filter(([k, x]) => ROW_KEYS.has(k) && x != null)),
    }) };
  }
  if (info.kind === "chart" && info.chart_kind === "waterfall") return { rows };
  if (info.kind === "chart" && (info.chart_kind === "xy" || info.chart_kind === "bubble")) {
    const by: Record<string, Json[]> = {};
    for (const r of rows) (by[String(r.series ?? "Series 1")] ??= []).push(info.chart_kind === "bubble" ? [r.x ?? null, r.y ?? null, r.size ?? null] : [r.x ?? null, r.y ?? null]);
    return { series: Object.entries(by).map(([name, points]) => ({ name, points })) };
  }
  if (info.kind === "chart") {
    if (!rows.length) return { categories: [], series: [] };
    const keys = new Set(rows.flatMap((r) => Object.keys(r)));
    if (keys.has("series") && keys.has("value") && [...keys].every((k) => ["category", "series", "value", "highlight"].includes(k))) {
      const cats: Json[] = [], vals: Record<string, Map<Json, Json>> = {};
      for (const r of rows) { if (!cats.includes(r.category)) cats.push(r.category); (vals[String(r.series)] ??= new Map()).set(r.category, r.value); }
      return { categories: cats, series: Object.entries(vals).map(([name, m]) => ({ name, values: cats.map((c) => m.get(c) ?? null) })) };
    }
    const catKey = "category" in rows[0] ? "category" : Object.keys(rows[0])[0];
    const names: string[] = [];
    for (const r of rows) for (const k of Object.keys(r)) if (k !== catKey && k !== "highlight" && !names.includes(k)) names.push(k);
    const hl = rows.filter((r) => r.highlight).map((r) => ({ category: r[catKey], style: r.highlight }));
    return { categories: rows.map((r) => r[catKey]), series: names.map((n) => ({ name: n, values: rows.map((r) => r[n] ?? null) })), ...(hl.length ? { highlight: hl } : {}) };
  }
  return v;
}

/** The grids' internal value -> the flat contract. */
export function toFlat(info: Json, v: Json): Json {
  if (!v || typeof v !== "object" || Array.isArray(v)) return v;
  if (info.kind === "table" && Array.isArray(v.rows)) {
    const cols: Json[] = v.columns ?? [];
    return v.rows.flatMap((r: Json) => {
      const cells = r.cells ?? {};
      const head = r.row_type ? { row_type: r.row_type } : {};
      const rep = Object.keys(cells).find((c) => Array.isArray(cells[c]));
      if (rep && cols.length) return cols.map((col, j) => ({ ...head, ...Object.fromEntries(Object.entries(cells).filter(([c]) => c !== rep)), ...(col ?? {}), [rep]: cells[rep][j] ?? null }));
      return [{ ...head, ...cells, ...(r.style != null ? { style: r.style } : {}), ...(r.raw_style != null ? { raw_style: r.raw_style } : {}) }];
    });
  }
  if (info.kind === "chart" && Array.isArray(v.rows)) return v.rows;
  if (info.kind === "chart" && Array.isArray(v.series) && !Array.isArray(v.categories)) {
    return v.series.flatMap((s: Json) => (s.points ?? []).map((p: Json[]) => ({ series: s.name, x: p[0] ?? null, y: p[1] ?? null, ...(info.chart_kind === "bubble" ? { size: p[2] ?? null } : {}) })));
  }
  if (info.kind === "chart" && Array.isArray(v.categories)) {
    const hl = new Map((v.highlight ?? []).map((h: Json) => [h.category, h.style ?? "highlight"]));
    return v.categories.map((c: Json, i: number) => ({ category: c, ...Object.fromEntries((v.series ?? []).map((s: Json) => [String(s.name), s.values?.[i] ?? null])), ...(hl.has(c) ? { highlight: hl.get(c) } : {}) }));
  }
  return v;
}
