// Edit a shape's text in place, without going back to PowerPoint: change a label, turn part of it into a
// {{placeholder}}, hard-code a placeholder back into text, or switch the shape between fixed and component.
// Every change goes through POST /api/template/edit, which edits the .pptx and re-analyzes it.
import { useState } from "react";
import type { Json } from "./api";
import { Badge, SLOT_COLORS } from "./components";

export type EditOp = Json;
export type Seed = Record<string, unknown>;

const TOKEN = /\{\{\s*([^}|]+?)\s*(\|[^}]*)?\}\}/g;
const FORMATS: [string, string][] = [
  ["", "as typed"], ["number", "number (18,250)"], ["currency", "currency ($524,400)"], ["pct:1", "percent (12.4%)"],
  ["signed_pct:1", "signed percent (+12.4%)"], ["date:%B %Y", "date (October 2026)"], ["date:%B %d, %Y", "date (October 31, 2026)"],
];

export function getPath(obj: Json, path: string): unknown {
  return path.split(".").reduce((o: Json, k) => (o && typeof o === "object" ? o[k] : undefined), obj);
}
export function setPath(obj: Json, path: string, value: unknown): Json {
  const out = { ...(obj ?? {}) };
  const keys = path.split(".");
  let cur: Json = out;
  for (const k of keys.slice(0, -1)) {
    cur[k] = cur[k] && typeof cur[k] === "object" && !Array.isArray(cur[k]) ? { ...cur[k] } : {};
    cur = cur[k];
  }
  cur[keys[keys.length - 1]] = value;
  return out;
}

/** The starting data value for text that becomes a placeholder: "$524,400" -> 524400 with |currency, "12.4%" -> 0.124. */
export function seedValue(text: string, fmt: string): unknown {
  const t = text.trim();
  const num = Number(t.replace(/[^0-9.\-]/g, ""));
  if (/^(number|currency)/.test(fmt) && t && !Number.isNaN(num)) return num;
  if (/pct/.test(fmt) && t && !Number.isNaN(num)) return t.includes("%") ? Math.round(num * 1e6) / 1e8 : num;
  if (fmt.startsWith("date")) {
    const d = new Date(t);
    if (!Number.isNaN(d.getTime())) return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }
  return t;
}

function suggestName(text: string, shapeName: string) {
  const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 30);
  const group = slug(shapeName.replace(/^slot:/, "")).split("_")[0] || "text";
  return `${group}.${slug(text) || "value"}`;
}

/** The smallest range to replace to turn `a` into `b`, so formatting outside it is kept. */
function diff(a: string, b: string) {
  let s = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s++;
  let e = 0;
  while (e < a.length - s && e < b.length - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
  return { start: s, end: a.length - e, text: b.slice(s, b.length - e) };
}

export function ShapeEditor({ slideIndex, slideId, shape, slot, payload, apply, close }: {
  slideIndex: number; slideId: number; shape: Json; slot: Json | null; payload: Json;
  apply: (label: string, ops: EditOp[], seed?: Seed) => Promise<void>; close: () => void;
}) {
  const base = { slide_id: slideId, shape_id: shape.shape_id };
  const paras: Json[] = (shape.paragraphs ?? []).filter((p: Json) => p.text.trim() || shape.kind === "text").slice(0, 40);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [sel, setSel] = useState<{ key: string; start: number; end: number } | null>(null);
  const [phName, setPhName] = useState("");
  const [phFmt, setPhFmt] = useState("");
  const [slotId, setSlotId] = useState(shape.name.replace(/^slot:/, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "component");
  const key = (p: Json) => `${p.frame}:${p.para}`;
  const isTableSlot = slot && (slot.type === "table" || slot.type === "toc");

  const status = slot
    ? <Badge tone="info">component <b style={{ color: SLOT_COLORS[slot.type] }}>{slot.id}</b> ({slot.type})</Badge>
    : shape.fixed ? <Badge tone="warn">marked fixed</Badge> : <Badge tone="neutral">fixed</Badge>;

  function selectionOf(p: Json, el: HTMLInputElement) {
    const a = el.selectionStart ?? 0, b = el.selectionEnd ?? 0;
    if (b > a && (drafts[key(p)] ?? p.text) === p.text) {
      setSel({ key: key(p), start: a, end: b });
      setPhName(suggestName(p.text.slice(a, b), shape.name));
    } else if (sel?.key === key(p)) setSel(null);
  }

  return (
    <section className="card shape-editor">
      <div className="card-head">
        <h2>Edit “{shape.name}” <span className="muted small">slide {slideIndex + 1}</span></h2>
        <span className="row">{status}<button className="link" onClick={close}>close</button></span>
      </div>

      {paras.length > 0 && (<>
        <p className="small muted">
          Change a label and press <b>Save</b>. Select part of a line to turn it into a <code>{"{{placeholder}}"}</code> filled from the data.
          {isTableSlot && " In a table component, only the header and the text you typed in the example rows are labels; dot placeholders are the columns."}
        </p>
        {paras.map((p) => {
          const k = key(p);
          const draft = drafts[k] ?? p.text;
          const tokens = [...p.text.matchAll(TOKEN)];
          return (
            <div key={k}>
              <div className="para">
                <span>
                  {p.cell && <span className="cellref">row {p.cell[0] + 1}, column {p.cell[1] + 1}</span>}
                  <input aria-label={`Text ${k}`} value={draft} onChange={(e) => setDrafts({ ...drafts, [k]: e.target.value })}
                    onSelect={(e) => selectionOf(p, e.currentTarget)} />
                </span>
                <span className="row">
                  {draft !== p.text && <>
                    <button onClick={() => apply("Saving label", [{ op: "replace_range", ...base, frame: p.frame, para: p.para, ...diff(p.text, draft) }])
                      .then(() => setDrafts({}))}>Save</button>
                    <button className="link" onClick={() => setDrafts({ ...drafts, [k]: p.text })}>undo</button>
                  </>}
                </span>
              </div>
              {tokens.filter((m) => !m[1].trim().startsWith(".") && !m[1].trim().startsWith("@") && !m[1].trim().startsWith("slide.")).map((m) => {
                const path = m[1].trim();
                const current = getPath(payload, path);
                return (
                  <div key={m.index} className="small row" style={{ marginLeft: 8 }}>
                    <code className="tok">{m[0]}</code>
                    <button className="link" onClick={() => {
                      const value = window.prompt(`Replace ${m[0]} with fixed text:`, current === undefined || current === null ? "" : String(current));
                      if (value === null) return;
                      apply("Hard-coding placeholder", [{ op: "replace_range", ...base, frame: p.frame, para: p.para, start: m.index!, end: m.index! + m[0].length, text: value }]);
                    }}>hard-code it</button>
                  </div>
                );
              })}
              {sel?.key === k && (
                <div className="mkph small">
                  Make “<b>{p.text.slice(sel.start, sel.end)}</b>” a placeholder:{" "}
                  <label className="inline">name <input value={phName} onChange={(e) => setPhName(e.target.value.replace(/[^A-Za-z0-9_.]/g, ""))} style={{ width: 180 }} /></label>{" "}
                  <label className="inline">shown as <select value={phFmt} onChange={(e) => setPhFmt(e.target.value)}>{FORMATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>{" "}
                  <button disabled={!/^[A-Za-z_][\w]*(\.[A-Za-z_]\w*)*$/.test(phName)} onClick={() => {
                    const original = p.text.slice(sel.start, sel.end);
                    const tok = `{{${phName}${phFmt ? `|${phFmt}` : ""}}}`;
                    apply(`Adding ${tok}`, [{ op: "replace_range", ...base, frame: p.frame, para: p.para, start: sel.start, end: sel.end, text: tok }],
                      { [phName]: seedValue(original, phFmt) }).then(() => setSel(null));
                  }}>Make placeholder</button>
                  <div className="muted">The data gets <code>{phName || "…"}</code> = <code>{JSON.stringify(seedValue(p.text.slice(sel.start, sel.end), phFmt))}</code> to start with, so the deck looks the same until you change it.</div>
                </div>
              )}
            </div>
          );
        })}
      </>)}
      {!paras.length && <p className="small muted">This {shape.kind} has no text to edit here.</p>}

      <h3>Fixed or component?</h3>
      {slot ? (
        <div className="row small">
          <span>Filled from the data as <code>{slot.id}</code>.</span>
          <button className="secondary" onClick={() => {
            if (window.confirm(`Make "${slot.id}" fixed? It will show exactly as designed in the template, and its data is no longer needed.`))
              apply(`Making ${slot.id} fixed`, [{ op: "make_fixed", ...base }]);
          }}>Make fixed (hard-code)</button>
        </div>
      ) : shape.fixed ? (
        <div className="row small">
          <span>You marked this {shape.kind} fixed; it stays fixed when the deck is uploaded again.</span>
          <button className="secondary" onClick={() => apply("Making it a component", [{ op: "make_component", ...base }])}>Make it a component again</button>
        </div>
      ) : shape.kind === "text" || shape.kind === "picture" ? (
        <div className="row small">
          <span>{shape.kind === "text" ? "Fill the whole box from the data (e.g. a commentary paragraph):" : "Fill this picture from the data (e.g. a client logo):"}</span>
          <label className="inline">component id <input value={slotId} onChange={(e) => setSlotId(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, ""))} style={{ width: 160 }} /></label>
          <button className="secondary" disabled={!/^[a-z][a-z0-9_]*$/.test(slotId)} onClick={() => apply(`Making ${slotId} a component`, [{ op: "make_component", ...base, slot_id: slotId }],
            shape.kind === "text" ? { [slotId]: paras.map((p) => p.text).join("\n") } : undefined)}>Make it a component</button>
        </div>
      ) : <p className="small muted">This shape can't be filled from data.</p>}
    </section>
  );
}
