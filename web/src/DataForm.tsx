// A form for the payload, generated from the template's data contract: text boxes for values,
// grids for tables and charts (paste straight from Excel), cards for repeated slides. Plus a data
// dictionary to adjust the shape (rename fields, make them optional) without touching JSON.
import { useEffect, useMemo, useRef, useState } from "react";
import type { Json } from "./api";
import { Badge, OptionalTag, OPTIONAL_HELP } from "./components";
import { toFlat, toInternal } from "./flat";

type Summary = Record<string, Json>;

// ------------------------------------------------------------------ path helpers
function getPath(obj: Json, path: string): Json {
  return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj);
}
function setPath(obj: Json, path: string, value: Json): Json {
  const [k, ...rest] = path.split(".");
  const base = obj && typeof obj === "object" && !Array.isArray(obj) ? obj : {};
  return { ...base, [k]: rest.length ? setPath(base[k], rest.join("."), value) : value };
}
/** "1,234.5" -> 1234.5; "12%" stays text; empty -> null. Keeps typed numbers typed. */
function parseValue(text: string): Json {
  const t = text.trim();
  if (t === "") return null;
  const n = t.replace(/,/g, "");
  return /^-?\d+(\.\d+)?$/.test(n) ? Number(n) : text;
}
const show = (v: Json) => (v === null || v === undefined ? "" : String(v));
const norm = (h: string) => h.trim().toLowerCase().replace(/[\s-]+/g, "_");

/** Tab-separated text as copied from Excel / Google Sheets: header row + data rows. */
function parseTsv(text: string): { header: string[]; rows: string[][] } {
  const lines = text.replace(/\r/g, "").split("\n").filter((l) => l.trim() !== "");
  const split = (l: string) => (l.includes("\t") ? l.split("\t") : l.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map((c) => c.replace(/^"|"$/g, "")));
  const [h, ...r] = lines.map(split);
  return { header: h ?? [], rows: r };
}
async function copyText(text: string) {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}

const FORMAT_HINT: Record<string, string> = {
  currency: "a number, e.g. 524400 (shown as $524,400)",
  pct: "a fraction, e.g. 0.124 (shown as 12.4%)",
  signed_pct: "a fraction, e.g. 0.124 (shown as +12.4%)",
  number: "a number, e.g. 18250",
  date: "a date, e.g. 2026-10-31",
};

// ------------------------------------------------------------------ the form
export function DataForm({ manifest, setManifest, summary, payload, setPayload, highlight, rules, setFixed, contractTick }: {
  manifest: Json; setManifest: (m: Json) => void; summary: Summary | null; payload: Json; setPayload: (p: Json) => void;
  /** Each field's rule (from /api/datamap): fixed values and SQL fields are marked, so nobody types them by mistake. */
  rules?: Record<string, Json>; setFixed?: (path: string, value: Json) => void; contractTick?: number;
  /** A field to scroll to and flash, e.g. a placeholder just added on the Template step. */
  highlight?: string | null;
}) {
  const [tab, setTab] = useState<"values" | "shape">(contractTick ? "shape" : "values");
  useEffect(() => { if (contractTick) setTab("shape"); }, [contractTick]);
  if (!summary) return <p className="muted">Loading the data contract…</p>;
  const p = payload ?? {};
  const repeats: Record<string, string> = {}; // list path -> slide id
  for (const s of manifest.slides ?? []) if (s.repeat) repeats[s.repeat] = s.slide_id;

  // group the contract: scalars by their first segment, slots by kind, list items under their list
  const scalars: Record<string, string[]> = {};
  const slots: [string, Json][] = [];
  const lists: Record<string, { scalars: string[]; slots: [string, Json][] }> = {};
  for (const [path, info] of Object.entries(summary)) {
    if (info.kind === "list") { lists[path.slice(0, -2)] ??= { scalars: [], slots: [] }; continue; }
    const m = path.match(/^(.+?)\[\]\.(.+)$/);
    if (m) { (lists[m[1]] ??= { scalars: [], slots: [] }).slots.push([m[2], info]); continue; }
    if (info.kind === "scalar" && path.startsWith("item.")) {
      for (const l of Object.keys(repeats)) (lists[l] ??= { scalars: [], slots: [] }).scalars.push(path.slice(5));
      continue;
    }
    if (info.kind === "scalar") (scalars[path.includes(".") ? path.split(".")[0] : "general"] ??= []).push(path);
    else slots.push([path, info]);
  }

  return (
    <div className="data-form">
      <div className="tabs">
        <button className={tab === "values" ? "tab on" : "tab"} onClick={() => setTab("values")}>Values</button>
        <button className={tab === "shape" ? "tab on" : "tab"} onClick={() => setTab("shape")}>Data contract</button>
      </div>
      {tab === "values" && rules && Object.keys(rules).length > 0 && (
        <p className="small muted">Tags show where each value comes from in production: <RuleTag rule={{ kind: "value" }} /> is set once for every report (editing it here changes the rule);
          {" "}<RuleTag rule={{ kind: "sql", field: "…" }} /> is filled by a query, so what you type is only for the preview; untagged fields are <b>parameters</b>, supplied each time the report runs (by the scheduler, an upload, or typed here).</p>
      )}
      {tab === "shape" ? <DataShape manifest={manifest} setManifest={setManifest} summary={summary} payload={p} setPayload={setPayload} rules={rules} /> : (<>
        {Object.entries(scalars).map(([group, paths]) => (
          <fieldset key={group} className="group"><legend>{group}</legend>
            <div className="form-grid">{paths.map((path) => (
              <ScalarField key={path} hl={path === highlight} label={path.split(".").slice(1).join(".") || path} path={path} info={summary[path]}
                fmt={manifest.token_formats?.[path]} value={getPath(p, path)} onChange={(v) => setPayload(setPath(p, path, v))}
                rule={rules?.[path]} setFixed={setFixed ? (v) => setFixed(path, v) : undefined} />
            ))}</div>
          </fieldset>
        ))}
        {slots.map(([path, info]) => (
          <SlotField key={path} path={path} info={info} value={getPath(p, path)} onChange={(v) => setPayload(setPath(p, path, v))} rule={rules?.[path]} />
        ))}
        {Object.entries(lists).map(([list, def]) => (
          <ListField key={list} path={list} def={def} manifest={manifest} value={getPath(p, list)} onChange={(v) => setPayload(setPath(p, list, v))} />
        ))}
      </>)}
    </div>
  );
}

/** Where a field's value comes from, as a short tag next to its label. */
export function RuleTag({ rule }: { rule?: Json }) {
  if (!rule) return null;
  if (rule.kind === "value") return <span title="Fixed in the template's rules: the same in every report. Nobody types it."><Badge tone="info">fixed</Badge></span>;
  if (rule.kind === "sql") return <span title={`Looked up by SQL (${rule.field}) in production; what you type here is only for the preview.`}><Badge tone="neutral">from SQL</Badge></span>;
  if (rule.kind === "template") return <span title="Built from other fields by a rule"><Badge tone="neutral">built</Badge></span>;
  return null;
}

function ScalarField({ label, path, info, fmt, value, onChange, hl, rule, setFixed }: {
  label: string; path: string; info?: Json; fmt?: string; value: Json; onChange: (v: Json) => void; hl?: boolean; rule?: Json; setFixed?: (v: Json) => void;
}) {
  const kind = (fmt ?? "").split(":")[0];
  const ref = useRef<HTMLLabelElement>(null);
  useEffect(() => { if (hl) ref.current?.scrollIntoView({ behavior: "smooth", block: "center" }); }, [hl]);
  const fixed = rule?.kind === "value" && rule.exact;
  const [draft, setDraft] = useState<string | null>(null);
  if (fixed) {
    return (
      <label title={path} ref={ref} className={`fixed-field ${hl ? "flash" : ""}`}>{label} <RuleTag rule={rule} />
        <input value={draft ?? show(rule.value)} onChange={(e) => setDraft(e.target.value)} aria-label={`${label} (fixed value)`}
          onBlur={() => { if (draft !== null && draft !== show(rule.value)) setFixed?.(parseValue(draft)); setDraft(null); }}
          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} readOnly={!setFixed} />
        <span className="muted small">Same in every report. Changing it here changes the template's rule.</span>
      </label>
    );
  }
  return (
    <label title={path} ref={ref} className={hl ? "flash" : undefined}>{label}{info && !info.required && <> (<OptionalTag className="muted" />)</>} <RuleTag rule={rule} />
      <input value={show(value)} placeholder={FORMAT_HINT[kind] ?? ""} onChange={(e) => onChange(parseValue(e.target.value))} />
    </label>
  );
}

function SlotField({ path, info, value: flatValue, onChange: setFlat, rule }: { path: string; info: Json; value: Json; onChange: (v: Json) => void; rule?: Json }) {
  // the payload holds the flat contract (a list of rows); the grids below edit the renderer's shape
  const value = toInternal(info, flatValue);
  const onChange = (v: Json) => setFlat(toFlat(info, v));
  const head = (
    <legend>{path} <Badge tone="neutral">{info.kind === "rich_text" ? "text" : info.kind}</Badge>{!info.required && <> <OptionalTag /></>} <RuleTag rule={rule} /></legend>
  );
  if (info.kind === "rich_text" || info.kind === "text") {
    return (
      <fieldset className="group">{head}
        <textarea rows={Math.min(8, Math.max(2, show(typeof value === "string" ? value : "").split("\n").length + 1))}
          value={typeof value === "string" ? value : value ? JSON.stringify(value) : ""} onChange={(e) => onChange(e.target.value || null)} />
        {info.kind === "rich_text" && <p className="muted small">Formatting: <code>**bold**</code>, <code>_italic_</code>, <code>[link](https://…)</code>, lines starting with <code>- </code> become bullets.</p>}
      </fieldset>
    );
  }
  if (info.kind === "table" && info.repeat_columns) return <fieldset className="group">{head}<MatrixGrid info={info} value={value} onChange={onChange} /></fieldset>;
  if (info.kind === "table") return <fieldset className="group">{head}<TableGrid info={info} value={value} onChange={onChange} /></fieldset>;
  if (info.kind === "chart" && (info.chart_kind === "xy" || info.chart_kind === "bubble")) return <fieldset className="group">{head}<PointsGrid bubble={info.chart_kind === "bubble"} value={value} onChange={onChange} /></fieldset>;
  if (info.kind === "chart" && info.chart_kind === "waterfall") return <fieldset className="group">{head}<WaterfallGrid value={value} onChange={onChange} /></fieldset>;
  if (info.kind === "chart") return <fieldset className="group">{head}<ChartGrid info={info} value={value} onChange={onChange} /></fieldset>;
  if (info.kind === "image") {
    return (
      <fieldset className="group">{head}
        <input type="file" accept="image/*" onChange={(e) => {
          const f = e.target.files?.[0]; if (!f) return;
          const r = new FileReader(); r.onload = () => onChange(String(r.result)); r.readAsDataURL(f);
        }} />
        {typeof value === "string" && value.startsWith("data:") && <img src={value} alt="" style={{ maxHeight: 80, display: "block", marginTop: 6 }} />}
      </fieldset>
    );
  }
  return null;
}

// ------------------------------------------------------------------ transposed tables: one column per item
/** Edits {columns: [{fund}], rows: [{row_type, cells: {statistic, value: [..one per column..]}}]} as the grid it
 *  becomes on the slide: one column per fund, one row per statistic. */
function MatrixGrid({ info, value, onChange }: { info: Json; value: Json; onChange: (v: Json) => void }) {
  const rep: string = info.repeat_columns.column;
  const key: string = info.repeat_columns.fields?.[0] ?? "name";
  const labels: string[] = (info.columns ?? []).filter((c: string) => c !== rep);
  const types: string[] = info.row_types ?? [];
  const cols: Json[] = Array.isArray(value?.columns) ? value.columns : [];
  const rows: Json[] = Array.isArray(value?.rows) ? value.rows : [];
  const [paste, setPaste] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const set = (c: Json[], r: Json[]) => onChange({ ...(value ?? {}), columns: c, rows: r });
  const vals = (r: Json) => (Array.isArray(r.cells?.[rep]) ? r.cells[rep] : []);
  const setVal = (i: number, j: number, v: Json) => set(cols, rows.map((r, k) => {
    if (k !== i) return r;
    const a = [...vals(r)];
    while (a.length < cols.length) a.push(null);
    a[j] = v;
    return { ...r, cells: { ...(r.cells ?? {}), [rep]: a } };
  }));

  function applyPaste(text: string) {
    // first row: label header(s), then one heading per column (e.g. fund names); optional row_type column
    const { header, rows: data } = parseTsv(text);
    const typeAt = header.findIndex((h) => ["row_type", "type", "kind"].includes(norm(h)));
    const labelAt = header.map((h, i) => (i !== typeAt && labels.some((l) => norm(l) === norm(h)) ? i : -1)).filter((i) => i >= 0);
    const first = Math.max(typeAt, ...labelAt, labelAt.length ? -1 : 0) + 1;
    const names = header.slice(first);
    const newRows = data.map((r) => ({
      ...(typeAt >= 0 && types.includes(r[typeAt]?.trim()) ? { row_type: r[typeAt].trim() } : { row_type: types[0] }),
      cells: {
        ...Object.fromEntries((labelAt.length ? labelAt : [0]).map((i) => [labels.find((l) => norm(l) === norm(header[i])) ?? labels[0], r[i]])),
        [rep]: names.map((_, j) => (r[first + j] ?? "").trim() === "" ? null : parseValue(r[first + j])),
      },
    }));
    set(names.map((n) => ({ [key]: n })), newRows);
    setNote(`${names.length} column(s) × ${newRows.length} row(s) loaded.`);
    setPaste(null);
  }

  return (
    <>
      <p className="muted small">One column per <b>{key}</b> (any number; more than fit continue on the next slide), one row per <b>{labels.join(" / ")}</b>. Each row's type sets how its numbers look.</p>
      <div className="grid-scroll">
        <table className="grid edit">
          <thead><tr><th>Row type</th>{labels.map((l) => <th key={l}>{l}</th>)}
            {cols.map((c, j) => (
              <th key={j}><input value={show(c?.[key])} aria-label={`${key} ${j + 1}`} onChange={(e) => set(cols.map((x, k) => (k === j ? { ...x, [key]: e.target.value } : x)), rows)} />
                <button className="link" title={`Remove this ${key}`} onClick={() => set(cols.filter((_, k) => k !== j), rows.map((r) => ({ ...r, cells: { ...r.cells, [rep]: vals(r).filter((_: Json, k: number) => k !== j) } })))}>✕</button></th>
            ))}
            <th><button className="link" onClick={() => set([...cols, { [key]: `New ${key}` }], rows)}>+ {key}</button></th></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i}>
              <td><select value={r.row_type ?? types[0]} onChange={(e) => set(cols, rows.map((x, k) => (k === i ? { ...x, row_type: e.target.value } : x)))}>
                {types.map((t) => <option key={t}>{t}</option>)}</select></td>
              {labels.map((l) => <td key={l}><input value={show(r.cells?.[l])} aria-label={`${l} row ${i + 1}`}
                onChange={(e) => set(cols, rows.map((x, k) => (k === i ? { ...x, cells: { ...(x.cells ?? {}), [l]: e.target.value } } : x)))} /></td>)}
              {cols.map((_, j) => <td key={j}><input value={show(vals(r)[j])} aria-label={`row ${i + 1} ${key} ${j + 1}`} onChange={(e) => setVal(i, j, parseValue(e.target.value))} /></td>)}
              <td><button className="link" title="Delete row" onClick={() => set(cols, rows.filter((_, k) => k !== i))}>✕</button></td>
            </tr>))}</tbody>
        </table>
      </div>
      <div className="row small">
        <button className="secondary" onClick={() => set(cols, [...rows, { row_type: types[0], cells: { [rep]: cols.map(() => null) } }])}>+ Row</button>
        <button className="secondary" onClick={() => setPaste("")}>Paste from Excel…</button>
        <span className="muted">{cols.length} {key} column(s) × {rows.length} rows · {note}</span>
      </div>
      {paste !== null && (
        <div className="paste-box">
          <p className="small">Paste the grid as it looks on the slide: the first row is <code>{labels[0]}</code> then one heading per {key}; add a <code>row_type</code> column ({types.join(" / ")}) first to set each row's format.</p>
          <textarea rows={6} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={["row_type", labels[0], `${key} 1`, `${key} 2`].join("\t")} autoFocus />
          <div className="row"><button disabled={!paste.trim()} onClick={() => applyPaste(paste)}>Replace the grid</button>
            <button className="link" onClick={() => setPaste(null)}>cancel</button></div>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ tables
function TableGrid({ info, value, onChange }: { info: Json; value: Json; onChange: (v: Json) => void }) {
  const cols: string[] = info.columns ?? [];
  const types: string[] = info.row_types ?? [];
  const styles: string[] = info.style_keys ?? [];
  const rows: Json[] = Array.isArray(value?.rows) ? value.rows : [];
  const [paste, setPaste] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const set = (next: Json[]) => onChange({ ...(value ?? {}), rows: next });
  const defType = types.includes("detail") ? "detail" : types[0];

  function applyPaste(text: string, replace: boolean) {
    const { header, rows: data } = parseTsv(text);
    const map = header.map((h) => {
      const n = norm(h);
      if (["row_type", "type", "row", "kind"].includes(n)) return "@type";
      if (n === "style") return "@style";
      return cols.find((c) => norm(c) === n) ?? null;
    });
    const ignored = header.filter((_, i) => map[i] === null);
    const out = data.map((r) => {
      const cells: Json = {};
      let rt = defType;
      let style: string | undefined;
      r.forEach((v, i) => {
        if (map[i] === "@type") rt = v.trim() && types.includes(v.trim()) ? v.trim() : rt;
        else if (map[i] === "@style") style = v.trim() || undefined;
        else if (map[i] && v.trim() !== "") cells[map[i] as string] = parseValue(v);
      });
      return { row_type: rt, cells, ...(style ? { style } : {}) };
    });
    set(replace ? out : [...rows, ...out]);
    setNote(`${out.length} row(s) ${replace ? "loaded" : "added"}.${ignored.length ? ` Ignored columns not in this table: ${ignored.join(", ")}.` : ""}`);
    setPaste(null);
  }
  const tsv = () => [["row_type", ...cols, "style"].join("\t"),
    ...rows.map((r) => [r.row_type ?? defType, ...cols.map((c) => show(r.cells?.[c])), typeof r.style === "string" ? r.style : ""].join("\t"))].join("\n");

  return (
    <>
      <div className="grid-scroll">
        <table className="grid edit">
          <thead><tr><th>Row type</th>{cols.map((c) => <th key={c}>{c}</th>)}{styles.length > 0 && <th>Style</th>}<th></th></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={i}>
              <td><select value={r.row_type ?? defType} onChange={(e) => set(rows.map((x, j) => (j === i ? { ...x, row_type: e.target.value } : x)))}>
                {types.map((t) => <option key={t}>{t}</option>)}</select></td>
              {cols.map((c) => (
                <td key={c}><input value={show(r.cells?.[c])} aria-label={`${c} row ${i + 1}`}
                  onChange={(e) => set(rows.map((x, j) => (j === i ? { ...x, cells: { ...(x.cells ?? {}), [c]: parseValue(e.target.value) } } : x)))} /></td>
              ))}
              {styles.length > 0 && <td><select value={typeof r.style === "string" ? r.style : ""} onChange={(e) => set(rows.map((x, j) => {
                if (j !== i) return x;
                const { style: _drop, ...rest } = x; // eslint-disable-line @typescript-eslint/no-unused-vars
                return e.target.value ? { ...rest, style: e.target.value } : rest;
              }))}><option value="">–</option>{styles.map((s) => <option key={s}>{s}</option>)}</select></td>}
              <td className="nowrap">
                <button className="link" title="Move up" disabled={i === 0} onClick={() => { const n = [...rows]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; set(n); }}>↑</button>
                <button className="link" title="Duplicate" onClick={() => set([...rows.slice(0, i + 1), structuredClone(r), ...rows.slice(i + 1)])}>⧉</button>
                <button className="link" title="Delete" onClick={() => set(rows.filter((_, j) => j !== i))}>✕</button>
              </td>
            </tr>))}</tbody>
        </table>
      </div>
      <div className="row small">
        <button className="secondary" onClick={() => set([...rows, { row_type: defType, cells: {} }])}>+ Row</button>
        <button className="secondary" onClick={() => setPaste("")}>Paste from Excel…</button>
        <button className="secondary" onClick={async () => setNote((await copyText(tsv())) ? "Copied: paste it into Excel, edit, then paste it back here." : "Couldn't access the clipboard.")}>Copy as spreadsheet</button>
        <span className="muted">{rows.length} rows · {note}</span>
      </div>
      {paste !== null && (
        <div className="paste-box">
          <p className="small">Copy cells from Excel or Google Sheets <b>including the header row</b> and paste below. Headers are matched to the table's columns ({cols.join(", ")}); add a <code>row_type</code> column ({types.join(" / ")}) for group, subtotal and total rows.</p>
          <textarea rows={6} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={["row_type", ...cols].join("\t")} autoFocus />
          <div className="row"><button disabled={!paste.trim()} onClick={() => applyPaste(paste, true)}>Replace rows</button>
            <button className="secondary" disabled={!paste.trim()} onClick={() => applyPaste(paste, false)}>Append rows</button>
            <button className="link" onClick={() => setPaste(null)}>cancel</button></div>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ charts
/** Scatter / bubble: one row per point (series | x | y [| size]), the shape a query returns. */
function PointsGrid({ bubble, value, onChange }: { bubble: boolean; value: Json; onChange: (v: Json) => void }) {
  const flat: Json[] = (Array.isArray(value?.series) ? value.series : []).flatMap((s: Json) => (s.points ?? []).map((p: Json[]) => ({ series: s.name, x: p[0], y: p[1], size: p[2] })));
  const [paste, setPaste] = useState<string | null>(null);
  const set = (rows: Json[]) => {
    const by: Record<string, Json[][]> = {};
    for (const r of rows) (by[String(r.series ?? "Series 1")] ??= []).push(bubble ? [r.x, r.y, r.size ?? null] : [r.x, r.y]);
    onChange({ series: Object.entries(by).map(([name, points]) => ({ name, points })) });
  };
  const cols = ["series", "x", "y", ...(bubble ? ["size"] : [])];
  function applyPaste(text: string) {
    const { header, rows: data } = parseTsv(text);
    const at = cols.map((c) => header.findIndex((h) => norm(h) === c));
    const hasHeader = at.some((i) => i >= 0);
    const body = hasHeader ? data : [header, ...data];
    set(body.map((r) => Object.fromEntries(cols.map((c, k) => [c, k === 0 ? r[hasHeader && at[k] >= 0 ? at[k] : k] : parseValue(r[hasHeader && at[k] >= 0 ? at[k] : k] ?? "")]))));
    setPaste(null);
  }
  const edit = (i: number, c: string, v: string) => set(flat.map((r, k) => (k === i ? { ...r, [c]: c === "series" ? v : parseValue(v) } : r)));
  return (
    <>
      <p className="muted small">One row per point, like the query result: the <b>series</b> it belongs to, <b>x</b>, <b>y</b>{bubble ? <> and the bubble's <b>size</b></> : null}.</p>
      <table className="grid edit">
        <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}<th /></tr></thead>
        <tbody>{flat.map((r, i) => (
          <tr key={i}>{cols.map((c) => <td key={c}><input value={show(r[c])} aria-label={`${c} ${i + 1}`} onChange={(e) => edit(i, c, e.target.value)} /></td>)}
            <td><button className="link" onClick={() => set(flat.filter((_, k) => k !== i))} aria-label={`Remove point ${i + 1}`}>✕</button></td></tr>
        ))}</tbody>
      </table>
      <div className="row small">
        <button className="link" onClick={() => set([...flat, { series: flat[flat.length - 1]?.series ?? "Series 1", x: 0, y: 0, size: bubble ? 1 : undefined }])}>+ point</button>
        <button className="link" onClick={() => setPaste(paste === null ? "" : null)}>Paste from Excel / Snowflake…</button>
      </div>
      {paste !== null && (
        <div className="row small">
          <textarea rows={4} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={cols.join("\t")} aria-label="Paste points" style={{ flex: 1 }} />
          <button onClick={() => applyPaste(paste)}>Use these rows</button>
        </div>
      )}
    </>
  );
}

/** A waterfall: one row per bar, as a fact table holds it (label | value | kind). The chart stacks the bars from
 *  the running total; a total that doesn't add up is reported when the deck is made. */
function WaterfallGrid({ value, onChange }: { value: Json; onChange: (v: Json) => void }) {
  const rows: Json[] = Array.isArray(value?.rows) ? value.rows : [];
  const set = (r: Json[]) => onChange({ rows: r });
  const [paste, setPaste] = useState<string | null>(null);
  let run = 0;
  const running = rows.map((r) => { const v = Number(r.value) || 0; run = r.kind === "change" ? run + v : v; return run; });
  function applyPaste(text: string) {
    const { header, rows: data } = parseTsv(text);
    const at = (n: string) => header.findIndex((h) => norm(h) === n);
    const [li, vi, ki] = [at("label"), at("value"), at("kind")];
    const hasHeader = li >= 0 || vi >= 0;
    const body = hasHeader ? data : [header, ...data];
    set(body.map((r, i) => ({ label: r[hasHeader && li >= 0 ? li : 0], value: parseValue(r[hasHeader && vi >= 0 ? vi : 1] ?? ""),
      kind: (r[hasHeader && ki >= 0 ? ki : 2] ?? "").trim().toLowerCase() || (i === 0 ? "start" : "change") })));
    setPaste(null);
  }
  return (
    <>
      <p className="muted small">One row per bar, like the query result: <b>start</b> is the opening bar, <b>change</b> a rise (+) or fall (−), <b>total</b> a (sub)total that should equal the running total.</p>
      <table className="grid edit">
        <thead><tr><th>Label</th><th>Value</th><th>Kind</th><th className="muted">Running total</th><th /></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i}>
            <td><input value={show(r.label)} aria-label={`Label ${i + 1}`} onChange={(e) => set(rows.map((x, k) => (k === i ? { ...x, label: e.target.value } : x)))} /></td>
            <td><input value={show(r.value)} aria-label={`Value ${i + 1}`} onChange={(e) => set(rows.map((x, k) => (k === i ? { ...x, value: parseValue(e.target.value) } : x)))} /></td>
            <td><select value={r.kind ?? "change"} aria-label={`Kind ${i + 1}`} onChange={(e) => set(rows.map((x, k) => (k === i ? { ...x, kind: e.target.value } : x)))}>
              <option value="start">start</option><option value="change">change</option><option value="total">total</option></select></td>
            <td className={`small ${r.kind === "total" && Math.abs((Number(r.value) || 0) - (running[i - 1] ?? 0)) > 1e-6 ? "error-text" : "muted"}`}>
              {r.kind === "total" && Math.abs((Number(r.value) || 0) - (running[i - 1] ?? 0)) > 1e-6 ? `steps add up to ${running[i - 1] ?? 0}` : running[i]}</td>
            <td><button className="link" onClick={() => set(rows.filter((_, k) => k !== i))} aria-label={`Remove row ${i + 1}`}>✕</button></td>
          </tr>
        ))}</tbody>
      </table>
      <div className="row small">
        <button className="link" onClick={() => set([...rows, { label: "New step", value: 0, kind: rows.length ? "change" : "start" }])}>+ bar</button>
        <button className="link" onClick={() => setPaste(paste === null ? "" : null)}>Paste from Excel / Snowflake…</button>
      </div>
      {paste !== null && (
        <div className="row small">
          <textarea rows={4} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={"label\tvalue\tkind\nOpening value\t100\tstart\nFees\t-1\tchange"} aria-label="Paste waterfall rows" style={{ flex: 1 }} />
          <button onClick={() => applyPaste(paste)}>Use these rows</button>
        </div>
      )}
    </>
  );
}

function ChartGrid({ info, value, onChange }: { info: Json; value: Json; onChange: (v: Json) => void }) {
  const v = value ?? {};
  const cats: Json[] = v.categories ?? [];
  const series: Json[] = v.series ?? [];
  const seriesStyles: string[] = info.series_styles ?? [];
  const [paste, setPaste] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const set = (patch: Json) => onChange({ ...v, ...patch });
  const highlight = v.highlight?.[0]?.category ?? "";

  function applyPaste(text: string) {
    const { header, rows } = parseTsv(text);
    const names = header.slice(1);
    const newCats = rows.map((r) => parseValue(r[0] ?? "") ?? "");
    const newSeries = names.map((n, k) => ({
      ...(series.find((s) => s.name === n) ?? {}), name: n.trim(), values: rows.map((r) => parseValue(r[k + 1] ?? "")),
    }));
    set({ categories: newCats, series: newSeries });
    setNote(`${newCats.length} categories × ${newSeries.length} series loaded.`);
    setPaste(null);
  }
  const tsv = () => [["category", ...series.map((s) => s.name)].join("\t"),
    ...cats.map((c, i) => [show(c), ...series.map((s) => show(s.values?.[i]))].join("\t"))].join("\n");
  const setSeries = (k: number, patch: Json) => set({ series: series.map((s, j) => (j === k ? { ...s, ...patch } : s)) });

  return (
    <>
      <div className="grid-scroll">
        <table className="grid edit">
          <thead>
            <tr><th>Category</th>{series.map((s, k) => (
              <th key={k}><input value={show(s.name)} aria-label={`Series ${k + 1} name`} onChange={(e) => setSeries(k, { name: e.target.value })} />
                {seriesStyles.length > 0 && <select value={s.style ?? ""} aria-label={`Series ${k + 1} style`} onChange={(e) => setSeries(k, { style: e.target.value || undefined })}>
                  <option value="">default style</option>{seriesStyles.map((st) => <option key={st}>{st}</option>)}</select>}
                <button className="link" title="Remove series" onClick={() => set({ series: series.filter((_, j) => j !== k) })}>✕</button></th>))}
              <th></th></tr>
          </thead>
          <tbody>{cats.map((c, i) => (
            <tr key={i}>
              <td><input value={show(c)} aria-label={`Category ${i + 1}`} onChange={(e) => set({ categories: cats.map((x, j) => (j === i ? parseValue(e.target.value) ?? "" : x)) })} /></td>
              {series.map((s, k) => (
                <td key={k}><input value={show(s.values?.[i])} aria-label={`${s.name} ${show(c)}`} onChange={(e) => {
                  const vals = [...(s.values ?? [])]; vals[i] = parseValue(e.target.value); setSeries(k, { values: vals });
                }} /></td>))}
              <td><button className="link" title="Remove category" onClick={() => set({
                categories: cats.filter((_, j) => j !== i), series: series.map((s) => ({ ...s, values: (s.values ?? []).filter((_: Json, j: number) => j !== i) })),
              })}>✕</button></td>
            </tr>))}</tbody>
        </table>
      </div>
      <div className="row small">
        <button className="secondary" onClick={() => set({ categories: [...cats, ""], series: series.map((s) => ({ ...s, values: [...(s.values ?? []), null] })) })}>+ Category</button>
        <button className="secondary" onClick={() => set({ series: [...series, { name: `Series ${series.length + 1}`, values: cats.map(() => null) }] })}>+ Series</button>
        <button className="secondary" onClick={() => setPaste("")}>Paste from Excel…</button>
        <button className="secondary" onClick={async () => setNote((await copyText(tsv())) ? "Copied: paste it into Excel, edit, then paste it back." : "Couldn't access the clipboard.")}>Copy as spreadsheet</button>
        <label className="inline">Highlight <select value={highlight} onChange={(e) => set({ highlight: e.target.value ? [{ category: e.target.value, style: "highlight" }] : [] })}>
          <option value="">none</option>{cats.map((c, i) => <option key={i} value={show(c)}>{show(c)}</option>)}</select></label>
        <span className="muted">{note}</span>
      </div>
      {paste !== null && (
        <div className="paste-box">
          <p className="small">Paste a block from Excel: first column = categories (e.g. months), one column per series, with a header row naming the series.</p>
          <textarea rows={6} value={paste} onChange={(e) => setPaste(e.target.value)} placeholder={"month\tRevenue\tTarget\nAug\t455\t460"} autoFocus />
          <div className="row"><button disabled={!paste.trim()} onClick={() => applyPaste(paste)}>Load into chart</button><button className="link" onClick={() => setPaste(null)}>cancel</button></div>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------------ repeated slides
function ListField({ path, def, manifest, value, onChange }: {
  path: string; def: { scalars: string[]; slots: [string, Json][] }; manifest: Json; value: Json; onChange: (v: Json) => void;
}) {
  const items: Json[] = Array.isArray(value) ? value : [];
  const set = (i: number, patch: Json) => onChange(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (
    <fieldset className="group"><legend>{path} <Badge tone="info">one slide per item</Badge></legend>
      {items.map((it, i) => (
        <details key={i} className="list-item" open={items.length <= 3}>
          <summary><b>{show(it?.[def.scalars[0]]) || `Item ${i + 1}`}</b>
            <span className="row small" style={{ display: "inline-flex", marginLeft: 8 }}>
              <button className="link" onClick={(e) => { e.preventDefault(); onChange([...items.slice(0, i + 1), structuredClone(it), ...items.slice(i + 1)]); }}>duplicate</button>
              <button className="link" onClick={(e) => { e.preventDefault(); onChange(items.filter((_, j) => j !== i)); }}>remove</button>
            </span></summary>
          <div className="form-grid">{def.scalars.map((k) => (
            <ScalarField key={k} label={k} path={`item.${k}`} fmt={manifest.token_formats?.[`item.${k}`]} value={it?.[k]} onChange={(v) => set(i, { [k]: v })} />
          ))}</div>
          {def.slots.map(([k, info]) => <SlotField key={k} path={k} info={info} value={it?.[k]} onChange={(v) => set(i, { [k]: v })} />)}
        </details>
      ))}
      <button className="secondary" onClick={() => onChange([...items, items.length ? structuredClone(items[items.length - 1]) : {}])}>+ Add item (copies the last one)</button>
    </fieldset>
  );
}

/** A chart's shape in the contract, from its own data: "rows: category | Series 1 | Series 2 (4 rows)". */
function ChartShapeNote({ slot }: { slot?: Json }) {
  const sm = slot?.sample ?? {};
  const k = slot?.chart_kind;
  if (k === "waterfall") return <>rows: <code>label | value | kind</code> ({(sm.rows ?? []).length} bars)</>;
  if (k === "xy" || k === "bubble") return <>rows: <code>series | x | y{k === "bubble" ? " | size" : ""}</code> ({(sm.series ?? []).map((x: Json) => x.name).join(", ")})</>;
  const ser = (sm.series ?? []).map((x: Json) => x.name);
  return <>rows: <code>category | {ser.join(" | ") || "series…"}</code> ({(sm.categories ?? []).length} categories)</>;
}

// ------------------------------------------------------------------ data dictionary
function DataShape({ manifest, setManifest, summary, payload, setPayload, rules }: {
  manifest: Json; setManifest: (m: Json) => void; summary: Summary; payload: Json; setPayload: (p: Json) => void; rules?: Record<string, Json>;
}) {
  const [renaming, setRenaming] = useState<{ id: string; to: string } | null>(null);
  const slotById = useMemo(() => Object.fromEntries((manifest.slots ?? []).map((s: Json) => [s.id, s])), [manifest]);
  const repeatList = (manifest.slides ?? []).find((s: Json) => s.repeat)?.repeat;
  const KIND: Record<string, string> = { scalar: "value", rich_text: "text", text: "text", table: "table", chart: "chart", image: "image" };
  const slideNo = useMemo(() => Object.fromEntries((manifest.slides ?? []).map((s: Json, i: number) => [s.slide_id, i + 1])), [manifest]);
  const [err, setErr] = useState("");
  useEffect(() => setErr(""), [manifest]);

  function rename(id: string, to: string) {
    if (!/^[a-z][a-z0-9_]{0,63}$/.test(to)) return setErr("Names: lower_snake_case, starting with a letter (a-z, 0-9, _).");
    if (slotById[to]) return setErr(`'${to}' is already used.`);
    setManifest({ ...manifest, slots: manifest.slots.map((s: Json) => (s.id === id ? { ...s, id: to } : s)) });
    // move the current data along so the preview keeps working
    const moveIn = (o: Json) => (o && id in o ? Object.fromEntries(Object.entries(o).map(([k, v]) => [k === id ? to : k, v])) : o);
    let p = moveIn(payload);
    for (const s of manifest.slides ?? []) if (s.repeat && Array.isArray(getPath(p, s.repeat))) p = setPath(p, s.repeat, getPath(p, s.repeat).map(moveIn));
    setPayload(p);
    setRenaming(null);
  }
  function toggleOptional(path: string, info: Json) {
    const id = path.includes("[].") ? path.split("[].")[1] : path;
    if (slotById[id]) {
      setManifest({ ...manifest, slots: manifest.slots.map((s: Json) => (s.id === id ? { ...s, optional: info.required } : s)) });
    } else if (info.kind === "scalar") {
      const opt = new Set<string>(manifest.optional_tokens ?? []);
      if (info.required) opt.add(path); else opt.delete(path);
      setManifest({ ...manifest, optional_tokens: [...opt] });
    }
  }

  return (
    <>
      <div className="contract-explain small">
        <div><b>Template</b><span className="muted">slides, components, placeholders</span></div>
        <span aria-hidden>reads →</span>
        <div className="mid"><b>Data contract</b><span className="muted">this list: names, kinds, columns</span></div>
        <span aria-hidden>← fills</span>
        <div><b>Data</b><span className="muted">SQL rules, uploads, the scheduler, parameters</span></div>
      </div>
      <p className="small">The contract is the agreement in the middle. The template never talks to the database, and the data side never needs the slides: each only has to match this list. Edit a component and its row here changes; rename or make something optional here and the template follows.</p>
      <p className="small">What the template expects. Rename a component or make it optional here: the preview and the contract update immediately, and your current data follows the rename. <b>Adding or removing fields, or table columns, happens in PowerPoint:</b> type <code>{"{{client.name}}"}</code> where a value goes, or add a column with <code>{"{{.field}}"}</code> in its data row, then upload the deck again (your settings carry over).</p>
      {err && <div className="banner bad small">{err}</div>}
      <table className="grid small">
        <thead><tr><th>Field</th><th>Kind</th><th>Required</th><th>Details</th><th>Shown on</th><th>Filled by</th><th></th></tr></thead>
        <tbody>{Object.entries(summary).filter(([, info]) => info.kind !== "list").map(([path, info]) => {
          const id = path.includes("[].") ? path.split("[].")[1] : path;
          const slot = slotById[id];
          return (
            <tr key={path}>
              <td className="mono">{renaming?.id === id ? (
                <span className="row"><input value={renaming.to} onChange={(e) => setRenaming({ id, to: e.target.value })} aria-label="New name" autoFocus />
                  <button onClick={() => rename(id, renaming.to)}>Rename</button><button className="link" onClick={() => setRenaming(null)}>cancel</button></span>
              ) : (path.startsWith("item.") && repeatList ? `${repeatList}[].${path.slice(5)}` : path)}</td>
              <td>{KIND[info.kind] ?? info.kind}</td>
              <td>{info.kind === "scalar" || info.kind === "text" || info.kind === "rich_text"
                ? <WhenMissing path={path} info={info} slot={slot} manifest={manifest} setManifest={setManifest} />
                : <label className="inline" title={OPTIONAL_HELP}><input type="checkbox" checked={!!info.required} onChange={() => toggleOptional(path, info)} /> <OptionalTag required={!!info.required} className="" /></label>}</td>
              <td>{info.kind === "table" ? <>columns: {info.columns.join(", ")}<br />row types: {info.row_types.join(", ")}</>
                : info.kind === "chart" ? <ChartShapeNote slot={slot} />
                : info.kind === "scalar" && manifest.token_formats?.[path] ? <>shown as <code>{manifest.token_formats[path]}</code></> : ""}</td>
              <td>{slot ? `slide ${slideNo[slot.locator.slide_id] ?? "?"}` : path.startsWith("item.") ? "each repeated slide" : "text in the slides"}</td>
              <td>{rules?.[path] ? <RuleTag rule={rules[path]} /> : <Badge tone="neutral">parameter</Badge>}</td>
              <td>{slot && !renaming && <button className="link" onClick={() => setRenaming({ id, to: id })}>rename</button>}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </>
  );
}


/** A placeholder or text box with no value in the data: report a problem, leave it empty, or show a set text. */
function WhenMissing({ path, info, slot, manifest, setManifest }: { path: string; info: Json; slot: Json | undefined; manifest: Json; setManifest: (m: Json) => void }) {
  const dflt: string | undefined = slot ? slot.missing_text ?? undefined : manifest.token_defaults?.[path];
  const choice = info.required ? "fail" : dflt != null ? "text" : "skip";
  const set = (v: string, text?: string) => {
    if (slot) {
      const patch = v === "fail" ? { optional: false, missing_text: null } : v === "skip" ? { optional: true, missing_text: null } : { optional: true, missing_text: text ?? dflt ?? "n/a" };
      setManifest({ ...manifest, slots: manifest.slots.map((s: Json) => (s.id === slot.id ? { ...s, ...patch } : s)) });
      return;
    }
    const opt = new Set<string>(manifest.optional_tokens ?? []);
    const defs: Record<string, string> = { ...(manifest.token_defaults ?? {}) };
    if (v === "fail") { opt.delete(path); delete defs[path]; }
    else if (v === "skip") { opt.add(path); delete defs[path]; }
    else { opt.add(path); defs[path] = text ?? dflt ?? "n/a"; }
    setManifest({ ...manifest, optional_tokens: [...opt], token_defaults: defs });
  };
  return (
    <span className="row" title={`${OPTIONAL_HELP} “Shows…”: a text of your choice (such as n/a) appears instead.`}>
      <select aria-label={`When ${path} has no value`} value={choice} onChange={(e) => set(e.target.value)}>
        <option value="fail">required</option>
        <option value="skip">optional, empty</option>
        <option value="text">optional, shows…</option>
      </select>
      {choice === "text" && <input aria-label={`Text shown when ${path} has no value`} value={dflt ?? ""} style={{ width: 110 }} onChange={(e) => set("text", e.target.value)} />}
    </span>
  );
}
