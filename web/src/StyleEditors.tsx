// Friendly editors for formats and styles. The raw config (JSON) stays one "Developer view" tick away.
import { useEffect, useState } from "react";
import { type Json, postJson } from "./api";
import { FORMATS, fmtKind } from "./placeholders";

const SAMPLE: Record<string, unknown> = { number: 1234567.891, date: "2026-10-31", text: "Sample text" };
export const THEME: Record<string, string> = {
  accent1: "#4472C4", accent2: "#ED7D31", accent3: "#A5A5A5", accent4: "#FFC000", accent5: "#5B9BD5", accent6: "#70AD47",
  tx1: "#000000", tx2: "#44546A", bg1: "#FFFFFF", bg2: "#E7E6E6",
};
const THEME_LABEL: Record<string, string> = {
  accent1: "Accent 1", accent2: "Accent 2", accent3: "Accent 3", accent4: "Accent 4", accent5: "Accent 5", accent6: "Accent 6",
  tx1: "Text (dark)", tx2: "Text 2", bg1: "Background (light)", bg2: "Background 2",
};
const css = (c?: string | null) => (!c ? undefined : c.startsWith("#") ? c : THEME[c] ?? (c.length === 6 ? `#${c}` : undefined));

// ------------------------------------------------------------------ number / date formats
/** A format picker that shows each option with a live example, e.g. "dollars — $1,234,568". */
export function FormatSelect({ value, onChange, kindHint, locale, label }: {
  value: string; onChange: (f: string) => void; kindHint?: "number" | "date" | "text"; locale?: string; label?: string;
}) {
  const kind = kindHint ?? fmtKind(value);
  const [ex, setEx] = useState<Record<string, string | null>>({});
  const opts = FORMATS.filter((f) => f.kind === kind || f.value === "" || f.value === value);
  const mixed = value === "__mixed";
  const custom = value && !mixed && !FORMATS.some((f) => f.value === value);
  useEffect(() => {
    // percentages are fractions in the data: show them with 0.1234, other numbers with 1234567.891
    const all = [...opts.map((f) => f.value), ...(custom ? [value] : [])];
    const pct = all.filter((f) => /pct/.test(f)), rest = all.filter((f) => !/pct/.test(f));
    Promise.all([
      postJson("/api/format", { value: SAMPLE[kind], formats: rest, locale }),
      pct.length ? postJson("/api/format", { value: 0.1234, formats: pct, locale }) : Promise.resolve({ results: {} }),
    ]).then(([a, b]) => setEx({ ...a.results, ...b.results })).catch(() => {});
  }, [kind, locale, value]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label ?? "Format"}>
      {mixed && <option value="__mixed" disabled>shown in different ways: pick one</option>}
      {opts.map((f) => <option key={f.value} value={f.value}>{f.label}{ex[f.value] ? ` — ${ex[f.value]}` : ""}</option>)}
      {custom && <option value={value}>{value}{ex[value] ? ` — ${ex[value]}` : ""}</option>}
      {kind !== "number" && <optgroup label="numbers">{FORMATS.filter((f) => f.kind === "number").map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}</optgroup>}
      {kind !== "date" && <optgroup label="dates">{FORMATS.filter((f) => f.kind === "date").map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}</optgroup>}
    </select>
  );
}

/** Excel-style number formats for chart values and axes. */
const CHART_FORMATS: [string, string][] = [
  ["", "General (as stored)"], ["#,##0", "1,235"], ["#,##0.0", "1,234.6"], ["#,##0.00", "1,234.57"], ["$#,##0", "$1,235"],
  ["$#,##0.00", "$1,234.57"], ["0%", "12%"], ["0.0%", "12.3%"], ["0.00%", "12.35%"], ['#,##0,"K"', "1K"], ['$#,##0.0,,"M"', "$1.2M"],
];
export function ChartFormatSelect({ value, onChange, dev }: { value: string | null; onChange: (v: string | null) => void; dev: boolean }) {
  const v = value ?? "";
  const known = CHART_FORMATS.some(([k]) => k === v);
  return (
    <span className="row">
      <select value={known ? v : "__custom"} onChange={(e) => e.target.value !== "__custom" && onChange(e.target.value || null)} aria-label="Chart number format">
        {CHART_FORMATS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        <option value="__custom">custom…</option>
      </select>
      {(dev || !known) && <input className="mono" style={{ width: 160 }} value={v} placeholder="Excel format code" onChange={(e) => onChange(e.target.value || null)} aria-label="Excel format code" />}
    </span>
  );
}

// ------------------------------------------------------------------ colours and the style map
export function ColorField({ value, onChange, label }: { value?: string | null; onChange: (v: string | null) => void; label: string }) {
  const mode = !value ? "" : value.startsWith("#") ? "custom" : value;
  return (
    <span className="color-field">
      <span className="swatch" style={{ background: css(value) ?? "transparent" }} />
      <select value={mode} aria-label={label} onChange={(e) => {
        const v = e.target.value;
        onChange(!v ? null : v === "custom" ? (value?.startsWith("#") ? value : "#C00000") : v);
      }}>
        <option value="">none</option>
        <option value="custom">custom colour</option>
        <optgroup label="theme colours">{Object.keys(THEME).map((k) => <option key={k} value={k}>{THEME_LABEL[k]}</option>)}</optgroup>
      </select>
      {mode === "custom" && <input type="color" value={value!.length === 7 ? value! : "#c00000"} onChange={(e) => onChange(e.target.value.toUpperCase())} aria-label={`${label} colour`} />}
    </span>
  );
}

export function StylePreview({ spec, text = "1,234" }: { spec: Json; text?: string }) {
  return (
    <span className="style-preview" style={{
      background: css(spec?.fill) ?? "#fff", color: css(spec?.font_color) ?? "#111",
      fontWeight: spec?.bold ? 700 : 400, fontStyle: spec?.italic ? "italic" : "normal", textDecoration: spec?.underline ? "underline" : "none",
    }}>{text}</span>
  );
}

/** The style map as a table: name, fill, text colour, bold / italic / underline, and a preview. */
export function StyleMapEditor({ value, onChange, used = [] }: { value: Record<string, Json>; onChange: (v: Record<string, Json>) => void; used?: string[] }) {
  const [name, setName] = useState("");
  const set = (k: string, p: Json) => onChange({ ...value, [k]: { ...value[k], ...p } });
  return (
    <div className="style-map">
      <table className="grid compact">
        <thead><tr><th>Style</th><th>Fill</th><th>Text colour</th><th>Text</th><th>Looks like</th><th></th></tr></thead>
        <tbody>
          {Object.entries(value ?? {}).map(([k, s]) => (
            <tr key={k}>
              <td><code>{k}</code>{used.includes(k) && <div className="muted small">used by a rule</div>}</td>
              <td><ColorField label={`${k} fill`} value={s?.fill} onChange={(v) => set(k, { fill: v })} /></td>
              <td><ColorField label={`${k} text colour`} value={s?.font_color} onChange={(v) => set(k, { font_color: v })} /></td>
              <td className="toggles">
                {([["bold", "B"], ["italic", "I"], ["underline", "U"]] as const).map(([p, l]) => (
                  <button key={p} className={`toggle ${s?.[p] ? "on" : ""}`} title={p} aria-pressed={!!s?.[p]} onClick={() => set(k, { [p]: s?.[p] ? null : true })}
                    style={{ fontWeight: p === "bold" ? 700 : 400, fontStyle: p === "italic" ? "italic" : "normal", textDecoration: p === "underline" ? "underline" : "none" }}>{l}</button>
                ))}
              </td>
              <td><StylePreview spec={s} /></td>
              <td><button className="link" onClick={() => { const { [k]: _, ...rest } = value; onChange(rest); }}>remove</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row small">
        <input value={name} placeholder="new style, e.g. best" onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, ""))} style={{ width: 180 }} aria-label="New style name" />
        <button className="link" disabled={!name || name in (value ?? {})} onClick={() => { onChange({ ...value, [name]: { bold: true } }); setName(""); }}>+ add style</button>
        <span className="muted">Theme colours follow the deck's theme; the preview shows them approximately.</span>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ conditional formatting rules
const OPS: [string, string][] = [["<", "is below"], ["<=", "is at most"], [">", "is above"], [">=", "is at least"], ["==", "equals"], ["!=", "is not"]];
const SIMPLE = /^\s*([A-Za-z_]\w*)\s*(<=|>=|==|!=|<|>)\s*(.+?)\s*$/;

function sentence(r: Json): string {
  const target = r.cell ? `the ${r.cell} cell` : r.cells?.length ? `cells ${r.cells.join(", ")}` : "the whole row";
  const within = r.scope === "group" ? (r.group_by ? ` within each ${r.group_by}` : " within each group") : "";
  if (r.scale) return `Colour scale on ${r.cell ?? r.cells?.[0]}: ${r.scale.stops.map(([v, c]: [number, string]) => `${v} → ${c}`).join(", ")}`;
  if (r.top || r.bottom) return `${r.top ? `Top ${r.top}` : `Bottom ${r.bottom}`} by ${r.by ?? r.cell}${within}: apply the style “${r.style}” to ${target}`;
  return `When ${r.when}${within}: apply the style “${r.style}” to ${target}`;
}

/** "red text, bold" — what a style does, in words. */
function describe(spec: Json): string {
  if (!spec) return "";
  const colour = (c?: string | null) => {
    if (!c) return "";
    if (!c.startsWith("#")) return THEME_LABEL[c]?.toLowerCase() ?? c;
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));
    if (r > 150 && g < 90 && b < 90) return "red";
    if (g > 100 && r < 90 && b < 140) return "green";
    if (b > 150 && r < 100) return "blue";
    if (r > 200 && g > 160 && b < 120) return "amber";
    if (r > 230 && g > 230 && b > 200) return "pale yellow";
    return c;
  };
  return [spec.font_color && `${colour(spec.font_color)} text`, spec.fill && `${colour(spec.fill)} fill`,
    spec.bold && "bold", spec.italic && "italic", spec.underline && "underlined"].filter(Boolean).join(", ");
}

export function RulesEditor({ rules, columns, styles, specs = {}, onChange }: {
  rules: Json[]; columns: string[]; styles: string[]; specs?: Record<string, Json>; onChange: (r: Json[]) => void;
}) {
  const set = (i: number, p: Json) => onChange(rules.map((r, k) => (k === i ? { ...r, ...p } : r)));
  const del = (i: number) => onChange(rules.filter((_, k) => k !== i));
  return (
    <div className="rules-editor">
      {!rules?.length && <p className="muted small">No rules yet. Rules colour cells or rows from the data on every render, e.g. negative amounts in red.</p>}
      {(rules ?? []).map((r, i) => {
        const m = typeof r.when === "string" && !/\b(and|or)\b/i.test(r.when) ? r.when.match(SIMPLE) : null;
        // the style is a named look (from the style map), not another value: say so and show it
        const styleSel = (
          <span className="rule-style">
            <span className="muted">apply the style</span>
            <select value={r.style ?? ""} onChange={(e) => set(i, { style: e.target.value })} aria-label="Style to apply">
              {[...new Set([...(styles ?? []), ...(r.style ? [r.style] : [])])].map((s) => (
                <option key={s} value={s}>“{s}”{describe(specs[s]) ? ` (${describe(specs[s])})` : ""}</option>))}
            </select>
            <StylePreview spec={specs[r.style]} text="Aa 1.2%" />
          </span>
        );
        const targetSel = (
          <select value={r.cell ?? (r.cells?.length ? "__cells" : "")} onChange={(e) => set(i, e.target.value === "" ? { cell: null, cells: [] } : { cell: e.target.value, cells: [] })} aria-label="Apply to">
            <option value="">the whole row</option>
            {r.cells?.length > 0 && <option value="__cells">cells {r.cells.join(", ")}</option>}
            {columns.map((c) => <option key={c} value={c}>the {c} cell</option>)}
          </select>
        );
        if (m && r.style) {
          const [, field, op, val] = m;
          const when = (f: string, o: string, v: string) => set(i, { when: `${f} ${o} ${v}` });
          return (
            <div key={i} className="rule-row small">
              <b>When</b> <select value={field} onChange={(e) => when(e.target.value, op, val)} aria-label="Field">{[...new Set([...columns, field])].map((c) => <option key={c}>{c}</option>)}</select>
              <select value={op} onChange={(e) => when(field, e.target.value, val)} aria-label="Comparison">{OPS.map(([o, l]) => <option key={o} value={o}>{l}</option>)}</select>
              <input list="rule-values" value={val} onChange={(e) => when(field, op, e.target.value)} style={{ width: 90 }} aria-label="Value" />
              <span className="muted">→ then on</span> {targetSel} {styleSel}
              {r.scope === "group" && <span className="muted"> (within each group)</span>}
              {r.row_types?.length > 0 && <span className="muted"> · only {r.row_types.join(", ")} rows</span>}
              <button className="link" onClick={() => del(i)}>remove</button>
            </div>
          );
        }
        if ((r.top || r.bottom) && r.style) {
          const n = r.top ?? r.bottom;
          return (
            <div key={i} className="rule-row small">
              <select value={r.top ? "top" : "bottom"} onChange={(e) => set(i, e.target.value === "top" ? { top: n, bottom: null } : { bottom: n, top: null })} aria-label="Top or bottom">
                <option value="top">Top</option><option value="bottom">Bottom</option></select>
              <input type="number" min={1} value={n} onChange={(e) => set(i, r.top ? { top: Number(e.target.value) } : { bottom: Number(e.target.value) })} style={{ width: 56 }} aria-label="How many" />
              by <select value={r.by ?? r.cell ?? ""} onChange={(e) => set(i, { by: e.target.value })} aria-label="Ranked by">{columns.map((c) => <option key={c}>{c}</option>)}</select>
              <label className="inline"><input type="checkbox" checked={r.scope === "group"} onChange={(e) => set(i, { scope: e.target.checked ? "group" : "table" })} /> within each group</label>
              <span className="muted">→ then on</span> {targetSel} {styleSel}
              <button className="link" onClick={() => del(i)}>remove</button>
            </div>
          );
        }
        return (
          <div key={i} className="rule-row small">
            {r.scale && <span className="scale">{r.scale.stops.map(([v, c]: [number, string]) => <i key={v} style={{ background: css(c) }} title={`${v}`} />)}</span>}
            {sentence(r)}
            {r.when && !r.scale && <> · condition <input value={r.when} onChange={(e) => set(i, { when: e.target.value })} style={{ width: 220 }} aria-label="Condition" /></>}
            <span className="muted"> (edit the details in Developer view)</span>
            <button className="link" onClick={() => del(i)}>remove</button>
          </div>
        );
      })}
      <datalist id="rule-values"><option value="0" /><option value="@avg" /><option value="@median" /><option value="@min" /><option value="@max" /></datalist>
      <div className="row small">
        <button className="link" disabled={!columns.length || !styles.length} onClick={() => onChange([...(rules ?? []), { when: `${columns[columns.length - 1]} < 0`, cell: columns[columns.length - 1], style: styles.includes("negative") ? "negative" : styles[0] }])}>+ when a value…</button>
        <button className="link" disabled={!columns.length || !styles.length} onClick={() => onChange([...(rules ?? []), { top: 1, by: columns[columns.length - 1], style: styles.includes("highlight") ? "highlight" : styles[0] }])}>+ highlight the top rows</button>
        {!styles.length && <span className="muted">Add a style first.</span>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ chart series styles
export function SeriesStylesEditor({ value, series, onChange }: { value: Record<string, number>; series: string[]; onChange: (v: Record<string, number>) => void }) {
  const [name, setName] = useState("");
  return (
    <div className="small">
      <table className="grid compact">
        <thead><tr><th>Style name (sent in the data)</th><th>Looks like the template's series</th><th></th></tr></thead>
        <tbody>{Object.entries(value ?? {}).map(([k, idx]) => (
          <tr key={k}><td><code>{k}</code></td>
            <td><select value={idx} onChange={(e) => onChange({ ...value, [k]: Number(e.target.value) })} aria-label={`${k} series`}>
              {(series.length ? series : ["series 1", "series 2", "series 3"]).map((s, i) => <option key={i} value={i}>{i + 1}. {s}</option>)}</select></td>
            <td><button className="link" onClick={() => { const { [k]: _, ...rest } = value; onChange(rest); }}>remove</button></td></tr>
        ))}</tbody>
      </table>
      <div className="row">
        <input value={name} placeholder="e.g. benchmark" onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, ""))} style={{ width: 160 }} aria-label="New series style" />
        <button className="link" disabled={!name} onClick={() => { onChange({ ...value, [name]: 0 }); setName(""); }}>+ add</button>
      </div>
    </div>
  );
}
