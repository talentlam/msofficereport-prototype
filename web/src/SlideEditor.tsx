// Edit a template's text on the slide itself. Click a text box to edit it where it sits; select words and a small
// toolbar offers "Make placeholder" (or press Ctrl+K, or type {{). Placeholders show as chips; click one to rename
// it, change its format, take its value from SQL, hard-code it or remove it. Every change goes through
// POST /api/template/edit (the .pptx is edited and re-analyzed), so it can be undone from the app's history.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { type Json, postForm, postJson } from "./api";
import { AddComponent, type DrawBox } from "./AddComponent";
import { Badge, SLOT_COLORS, OptionalTag } from "./components";
import {
  detectFormat, diff, findValues, FORMATS, fmtKind, getPath, NAME_RE, occurrences, seedValue, slug, suggestNames, TOKEN,
} from "./placeholders";
import { useSlideImages } from "./slideRender";
import { formatIn, Output, RuleCell, RuleEditor, useDataMap } from "./DataMap";
import { TYPE_LABEL, useFieldInfo } from "./FieldInfo";
import { toFlat } from "./flat";
import { bindingFor, type BindingIndex, sourceFor } from "./fieldLookup";
import { exampleKey, getExamples, peekExamples, prefetchForSelection, shownFormats, useBindingIndex } from "./lookups";

export type EditOp = Json;
export type EditExtra = { seed?: Record<string, unknown>; move?: { from: string; to: string; copy?: boolean }; bindings?: string; focus?: string; manifest?: Record<string, unknown>; cover?: File };
export type Apply = (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>;
type History = { past: string[]; future: string[]; undo: () => void; redo: () => void };

const K = 12700; // EMU per point
const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const isSpecial = (path: string) => path.startsWith(".") || path.startsWith("@") || path.startsWith("slide.");
const filtersOf = (raw: string) => raw.replace(/^\|/, "");

// ------------------------------------------------------------------ contenteditable <-> text with tokens
function serialize(n: Node): string {
  let s = "";
  n.childNodes.forEach((c) => {
    if (c.nodeType === Node.TEXT_NODE) s += c.nodeValue ?? "";
    else if (c instanceof HTMLElement) s += c.dataset.tok ?? (c.tagName === "BR" ? "" : serialize(c));
  });
  return s;
}
const lenOf = (n: Node): number => (n.nodeType === Node.TEXT_NODE ? (n.nodeValue ?? "").length
  : n instanceof HTMLElement && n.dataset.tok ? n.dataset.tok.length : n instanceof HTMLElement && n.tagName === "BR" ? 0 : serialize(n).length);

/** Character offset of a DOM position inside `root`, in the serialized text (a chip counts as its whole token). */
function offsetOf(root: Node, node: Node, offset: number, side: "start" | "end"): number {
  const chip = (node instanceof HTMLElement ? node : node.parentElement)?.closest?.("[data-tok]");
  if (chip && root.contains(chip)) {
    const before = offsetOf(root, chip, 0, "start");
    return side === "end" ? before + lenOf(chip) : before;
  }
  let total = 0;
  const walk = (n: Node): boolean => {
    if (n === node) {
      if (n.nodeType === Node.TEXT_NODE) total += offset;
      else for (let i = 0; i < offset && i < n.childNodes.length; i++) total += lenOf(n.childNodes[i]);
      return true;
    }
    if (n.nodeType === Node.TEXT_NODE || (n instanceof HTMLElement && n.dataset.tok)) { total += lenOf(n); return false; }
    for (const c of Array.from(n.childNodes)) if (walk(c)) return true;
    return false;
  };
  walk(root);
  return total;
}

/** A short badge for a placeholder's format: $, %, ±%, #, date, Aa. */
function fmtHint(f: string) {
  const n = f.split("|")[0].split(":")[0];
  return ({ currency: f.includes("EUR") ? "€" : f.includes("GBP") ? "£" : "$", pct: "%", signed_pct: "±%", number: "#", date: "date",
    arrow: "▲▼", upper: "AA", title: "Aa" } as Record<string, string>)[n] ?? "";
}

function html(text: string, labels: Record<string, string>) {
  let out = "", k = 0;
  for (const m of text.matchAll(TOKEN)) {
    out += esc(text.slice(k, m.index));
    const path = m[1].trim();
    const kind = path.startsWith(".") ? "col" : path.startsWith("slide.") || path.startsWith("@") ? "sys" : "val";
    const label = kind === "val" ? labels[m[0]] ?? path : kind === "col" ? path.slice(1) : path.replace("slide.", "slide ");
    const hint = kind === "val" && !(m[0] in labels) ? fmtHint(filtersOf(m[2] ?? "")) : "";
    out += `<span class="tok tok-${kind}" contenteditable="false" data-tok="${esc(m[0])}" data-start="${m.index}" data-end="${m.index! + m[0].length}" title="${esc(m[0])}">${esc(label)}${hint ? `<i class="tok-fmt">${esc(hint)}</i>` : ""}</span>`;
    k = m.index! + m[0].length;
  }
  return out + esc(text.slice(k));
}

function ParaEdit({ p, labels, reset, onDirty, onKeyDown, onChip, style }: {
  p: Json; labels: Record<string, string>; reset: number; style: React.CSSProperties;
  onDirty: (text: string) => void; onKeyDown: (e: React.KeyboardEvent<HTMLDivElement>, el: HTMLDivElement) => void;
  onChip: (chip: HTMLElement) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const labelKey = JSON.stringify(labels);
  useLayoutEffect(() => { if (ref.current) ref.current.innerHTML = html(p.text, labels) || ""; }, [p.text, labelKey, reset]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div ref={ref} className="para-edit" contentEditable suppressContentEditableWarning spellCheck={false} data-para={`${p.frame}:${p.para}`}
      aria-label={`Text ${p.frame}:${p.para}`} style={style}
      onInput={(e) => onDirty(serialize(e.currentTarget))}
      onKeyDown={(e) => onKeyDown(e, e.currentTarget)}
      onClick={(e) => { const c = (e.target as HTMLElement).closest("[data-tok]"); if (c) onChip(c as HTMLElement); }} />
  );
}

// ------------------------------------------------------------------ the editor
type Sel = { key: string; start: number; end: number; rect: DOMRect };
type Pop = { mode: "new" | "edit"; shape: Json; para: Json; start: number; end: number; rect: DOMRect; raw?: string; path?: string; filters?: string };

const CHART_TAB_HINT = {
  series: "What this chart is and the series it was designed with.",
  colors: "Colours that follow names (Equity is always purple) and highlight rules (negative values red).",
  axis: "How values, labels and the value axis are shown.",
  data: "What this chart needs from the data contract, and the rule on the data side that fills it.",
  more: "The chart's name in the data and its description.",
} as const;

const TABLE_TAB_HINT = {
  columns: "What each column shows and how its numbers look. Click a header to rename it.",
  rows: "Which example row each kind of data row copies, what happens with no data or too many rows, and merging.",
  look: "Colour or bold cells when the data meets a condition, e.g. negative returns in red.",
  data: "What this table needs from the data contract, and the rule on the data side that fills it (a SQL query, a fixed value, or a parameter).",
  more: "The table's name in the data, transposed tables, and every cell's text.",
} as const;

export function SlideEditor({ slides, size, file, manifest, payload, bindings, dataWb, picked, setPicked, apply, history, close, slotPanel, values, setValues }: {
  slides: Json[]; size: [number, number]; file: Blob | null; manifest: Json; payload: Json; bindings: string; dataWb: File | null;
  picked: { slide: number; shape: number | null }; setPicked: (p: { slide: number; shape: number | null } | null) => void;
  apply: Apply; history: History; close: () => void;
  /** The settings editor for a component, shown beside the slide when one is selected. */
  slotPanel?: (slotId: string, part?: "columns" | "rows" | "look" | "more" | "series" | "colors" | "axis") => React.ReactNode;
  /** Placeholders show sample values (true) or their names; shared with the slide view on the Template step. */
  values: boolean; setValues: (v: boolean) => void;
}) {
  const slide = slides.find((s) => s.slide_id === picked.slide) ?? slides[0];
  const idx = slides.indexOf(slide);
  const shape = slide?.shapes.find((s: Json) => s.shape_id === picked.shape) ?? null;
  const { images, status } = useSlideImages(file, size, 1920);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [sel, setSel] = useState<Sel | null>(null);
  const [pop, setPop] = useState<Pop | null>(null);
  const [tableTab, setTableTab] = useState<"columns" | "rows" | "look" | "data" | "more">("columns");
  const [chartTab, setChartTab] = useState<"series" | "colors" | "axis" | "data" | "more">("series");
  const [find, setFind] = useState(false);
  const [hint, setHint] = useState<string | null>(null);
  const [reset, setReset] = useState(0);
  const [adding, setAdding] = useState(false);
  const [drawing, setDrawing] = useState(false);
  const [drawBox, setDrawBox] = useState<DrawBox>(null);
  const [drag, setDrag] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const scale = width / (size[0] / K); // px per point
  // fetched once when the editor opens, so the placeholder popover knows each field's source without asking
  const bindingIndex = useBindingIndex(bindings);
  const slotById = useMemo(() => Object.fromEntries((manifest.slots ?? []).map((s: Json) => [s.id, s])), [manifest]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // typing {{ in a line with unsaved changes saves them first, then opens the popover where the braces were typed
  const pending = useRef<{ key: string; start: number } | null>(null);
  useEffect(() => {
    setDrafts({}); setSel(null); setPop(null); setHint(null);
    const pend = pending.current;
    pending.current = null;
    const p = pend && (shape?.paragraphs ?? []).find((x: Json) => `${x.frame}:${x.para}` === pend.key);
    if (p && shape) {
      setTimeout(() => {
        const el = document.querySelector(`.edit-box [data-para="${pend!.key}"]`);
        setPop({ mode: "new", shape, para: p, start: pend!.start, end: pend!.start, rect: (el ?? document.body).getBoundingClientRect() });
      }, 0);
    }
  }, [picked.slide, picked.shape, slides]); // eslint-disable-line react-hooks/exhaustive-deps

  // chip labels: each placeholder's current value, formatted as on the slide
  useEffect(() => {
    if (!shape || !values) { setLabels({}); return; }
    const raws = new Map<string, [string, string]>();
    for (const p of shape.paragraphs ?? []) for (const m of p.text.matchAll(TOKEN)) if (!isSpecial(m[1].trim())) raws.set(m[0], [m[1].trim(), filtersOf(m[2] ?? "")]);
    let cancelled = false;
    Promise.all([...raws].map(async ([raw, [path, f]]) => {
      const v = getPath(payload, path);
      if (v === undefined || v === null || v === "") return [raw, `${path} (no data)`];
      const r = await getExamples(exampleKey(v, [f], manifest.locale)).catch(() => null); // cached: same chip, one call
      return [raw, r?.[f] ?? String(v)];
    })).then((pairs) => { if (!cancelled) setLabels(Object.fromEntries(pairs)); });
    return () => { cancelled = true; };
  }, [shape, values, payload, manifest.locale]);

  // the floating toolbar follows a text selection inside the open text box; once the selection settles, what the
  // popover will show for it is fetched ahead, so "Make placeholder" opens complete
  const prefetch = useRef<number | undefined>(undefined);
  useEffect(() => {
    const onSel = () => {
      window.clearTimeout(prefetch.current);
      if (pop) return;
      const s = document.getSelection();
      const el = s?.anchorNode && (s.anchorNode instanceof HTMLElement ? s.anchorNode : s.anchorNode.parentElement)?.closest("[data-para]");
      if (!s || !el || s.isCollapsed || !s.rangeCount || !el.contains(s.focusNode)) { setSel(null); return; }
      const r = s.getRangeAt(0);
      const a = offsetOf(el, r.startContainer, r.startOffset, "start"), b = offsetOf(el, r.endContainer, r.endOffset, "end");
      if (b > a) {
        setSel({ key: (el as HTMLElement).dataset.para!, start: a, end: b, rect: r.getBoundingClientRect() });
        const text = serialize(el).slice(a, b);
        if (!/\{\{|\}\}/.test(text)) prefetch.current = window.setTimeout(() => prefetchForSelection(text, manifest.locale), 120);
      } else setSel(null);
    };
    document.addEventListener("selectionchange", onSel);
    return () => { document.removeEventListener("selectionchange", onSel); window.clearTimeout(prefetch.current); };
  }, [pop, manifest.locale]);

  if (!slide) return null;
  const paraOf = (key: string) => (shape?.paragraphs ?? []).find((p: Json) => `${p.frame}:${p.para}` === key);
  const dirty = Object.entries(drafts).filter(([k, v]) => paraOf(k) && v !== paraOf(k).text);
  const base = shape ? { slide_id: slide.slide_id, shape_id: shape.shape_id } : null;

  async function save(more: Record<string, string> = {}) {
    const all = Object.entries({ ...drafts, ...more }).filter(([k, v]) => paraOf(k) && v !== paraOf(k).text);
    if (!base || !all.length) return false;
    const ops = all.map(([k, v]) => { const p = paraOf(k); return { op: "replace_range", ...base, frame: p.frame, para: p.para, ...diff(p.text, v) }; });
    const ok = await apply(all.length > 1 ? "Changed text" : `Changed “${all[0][1].slice(0, 30)}”`, ops);
    if (ok) setDrafts({});
    return ok;
  }
  function openNew(s: { key: string; start: number; end: number; rect: DOMRect }) {
    const p = paraOf(s.key);
    if (!p || !shape) return;
    if (drafts[s.key] !== undefined && drafts[s.key] !== p.text) { setHint("Save your text change first (Enter), then make the placeholder."); return; }
    if (/\{\{|\}\}/.test(p.text.slice(s.start, s.end))) { setHint("The selection includes a placeholder: select only plain text, or click the chip to change that placeholder."); return; }
    setPop({ mode: "new", shape, para: p, start: s.start, end: s.end, rect: s.rect });
  }
  function onKeyDown(e: React.KeyboardEvent<HTMLDivElement>, el: HTMLDivElement) {
    if (e.key === "Enter") { e.preventDefault(); save({ [el.dataset.para!]: serialize(el) }); return; }
    if (e.key === "Escape") { e.preventDefault(); setDrafts({}); setPicked({ slide: slide.slide_id, shape: null }); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && sel) { e.preventDefault(); openNew(sel); return; }
    if (e.key === "{") {
      const s = document.getSelection();
      if (!s?.rangeCount || !s.isCollapsed) return;
      const off = offsetOf(el, s.anchorNode!, s.anchorOffset, "start");
      if (serialize(el)[off - 1] !== "{") return;
      e.preventDefault();
      document.execCommand("delete"); // remove the first "{": the placeholder is inserted by the popover
      const key = el.dataset.para!;
      const now = serialize(el);
      setDrafts((d) => ({ ...d, [key]: now }));
      const rect = s.rangeCount ? s.getRangeAt(0).getBoundingClientRect() : el.getBoundingClientRect();
      const p = paraOf(key);
      if (p && now === p.text) setPop({ mode: "new", shape, para: p, start: off - 1, end: off - 1, rect: rect.width || rect.height ? rect : el.getBoundingClientRect() });
      else if (p) { pending.current = { key, start: off - 1 }; save({ [key]: now }).then((ok) => { if (!ok) pending.current = null; }); }
    }
  }
  function onChip(p: Json, chip: HTMLElement) {
    const raw = chip.dataset.tok!;
    const m = [...raw.matchAll(TOKEN)][0];
    const path = m?.[1].trim() ?? "";
    if (isSpecial(path)) {
      setHint(path.startsWith(".")
        ? `“${path.slice(1)}” is a column of this table: each data row fills one copy of this row. Where the rows come from is shown under “Data” on the right.`
        : `${raw} is filled in automatically (page numbers, contents).`);
      return;
    }
    if (drafts[`${p.frame}:${p.para}`] !== undefined && drafts[`${p.frame}:${p.para}`] !== p.text) { setHint("Save your text change first (Enter)."); return; }
    setPop({ mode: "edit", shape, para: p, start: Number(chip.dataset.start), end: Number(chip.dataset.end), rect: chip.getBoundingClientRect(), raw, path, filters: filtersOf(m?.[2] ?? "") });
  }

  const paraEditors = (table: boolean) => (<>
    {(shape?.paragraphs ?? []).filter((p: Json) => !table || p.text.trim()).map((p: Json) => (
      <div key={`${p.frame}:${p.para}`} className="para-row">
        {p.cell && <span className="cellref">r{p.cell[0] + 1}c{p.cell[1] + 1}</span>}
        <ParaEdit p={p} labels={labels} reset={reset}
          style={table ? {} : { fontSize: Math.max(11, Math.min(64, (p.size ?? 18) * scale)), fontWeight: p.bold ? 700 : 400 }}
          onDirty={(t) => setDrafts((d) => ({ ...d, [`${p.frame}:${p.para}`]: t }))}
          onKeyDown={onKeyDown} onChip={(c) => onChip(p, c)} />
      </div>
    ))}
    {dirty.length > 0 && (
      <div className="row small edit-actions">
        <button onClick={() => save()}>Save ⏎</button>
        <button className="link" onClick={() => { setDrafts({}); setReset((r) => r + 1); }}>Cancel</button>
      </div>
    )}
  </>);
  const shapeBox = (sh: Json) => ({ left: (sh.left / K) * scale, top: (sh.top / K) * scale, width: (sh.width / K) * scale, height: (sh.height / K) * scale });
  const editable = (sh: Json) => (sh.paragraphs ?? []).some((p: Json) => p.text.trim()) || sh.kind === "chart" || sh.kind === "picture" || sh.fixed;

  return (
    <section className="card slide-editor">
      <div className="card-head">
        <h2>Edit slide {idx + 1} <span className="muted small">of {slides.length}</span></h2>
        <span className="row small">
          <button className="secondary" disabled={idx === 0} onClick={() => setPicked({ slide: slides[idx - 1].slide_id, shape: null })}>‹ Prev</button>
          <button className="secondary" disabled={idx === slides.length - 1} onClick={() => setPicked({ slide: slides[idx + 1].slide_id, shape: null })}>Next ›</button>
          <button className="link" onClick={close}>close</button>
        </span>
      </div>
      <div className="row small editor-bar">
        <div className="segmented" role="group" aria-label="Placeholders show">
          <button className={!values ? "on" : ""} onClick={() => setValues(false)}>Placeholder names</button>
          <button className={values ? "on" : ""} onClick={() => setValues(true)}>Sample values</button>
        </div>
        <button className={adding ? "" : "secondary"} onClick={() => { setAdding(!adding); setDrawing(false); setDrawBox(null); }}>{adding ? "Cancel adding" : "+ Add component"}</button>
        <button className="secondary" onClick={() => setFind(!find)}>{find ? "Hide" : "Find"} values to turn into placeholders</button>
        <span className="row">
          <button className="secondary" disabled={!history.past.length} onClick={history.undo} title="Ctrl+Z">↶ Undo{history.past.length ? `: ${history.past[history.past.length - 1]}` : ""}</button>
          <button className="secondary" disabled={!history.future.length} onClick={history.redo} title="Ctrl+Shift+Z">↷ Redo</button>
          {history.past.length > 0 && (
            <details className="history"><summary>History ({history.past.length})</summary>
              <ol>{history.past.map((l, i) => <li key={i}>{l}</li>)}</ol>
            </details>
          )}
        </span>
      </div>
      <p className="muted small">Click any text to edit it in place. <b>Select words</b> to turn them into a placeholder (or press <kbd>Ctrl</kbd>+<kbd>K</kbd>, or type <kbd>{"{{"}</kbd>). Click a <span className="tok tok-val">chip</span> to change a placeholder. <kbd>Enter</kbd> saves, <kbd>Esc</kbd> cancels.</p>
      {hint && <div className="banner info small" onClick={() => setHint(null)}>{hint}</div>}
      {adding && <AddComponent file={file ?? null} size={size} slide={slide} manifest={manifest} bindings={bindings} apply={apply}
        box={drawBox} startDraw={() => { setDrawBox(null); setDrawing(true); }} close={() => { setAdding(false); setDrawing(false); setDrawBox(null); }} />}
      {drawing && <div className="banner info small">Drag on the slide to mark where the component goes.</div>}

      <div className="editor-layout">
      <div className="edit-main">
      <div className="edit-canvas" ref={box} style={{ aspectRatio: `${size[0]} / ${size[1]}`, maxWidth: `calc((100vh - 250px) * ${(size[0] / size[1]).toFixed(4)})` }}
        onClick={() => { if (!dirty.length) setPicked({ slide: slide.slide_id, shape: null }); }}>
        {(drawing || drawBox) && adding && (() => {
          const k = width / size[0]; // px per EMU
          const r = drag ?? (drawBox ? { x0: drawBox[0] * k, y0: drawBox[1] * k, x1: (drawBox[0] + drawBox[2]) * k, y1: (drawBox[1] + drawBox[3]) * k } : null);
          const at = (e: React.PointerEvent) => { const b = (e.currentTarget as HTMLElement).getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
          return (
            <div className={`draw-layer ${drawing ? "on" : ""}`} onClick={(e) => e.stopPropagation()}
              onPointerDown={(e) => { if (!drawing) return; (e.target as HTMLElement).setPointerCapture(e.pointerId); const [x, y] = at(e); setDrag({ x0: x, y0: y, x1: x, y1: y }); }}
              onPointerMove={(e) => { if (drag) { const [x, y] = at(e); setDrag({ ...drag, x1: x, y1: y }); } }}
              onPointerUp={() => {
                if (!drag) return;
                const l = Math.min(drag.x0, drag.x1), t = Math.min(drag.y0, drag.y1), w = Math.abs(drag.x1 - drag.x0), h = Math.abs(drag.y1 - drag.y0);
                setDrag(null);
                if (w > 12 && h > 12) { setDrawBox([Math.round(l / k), Math.round(t / k), Math.round(w / k), Math.round(h / k)]); setDrawing(false); }
              }}>
              {r && <div className="draw-box" style={{ left: Math.min(r.x0, r.x1), top: Math.min(r.y0, r.y1), width: Math.abs(r.x1 - r.x0), height: Math.abs(r.y1 - r.y0) }} />}
            </div>
          );
        })()}
        {images?.[slide.index] ? <img src={images[slide.index]} alt={`Slide ${idx + 1}`} draggable={false} />
          : <div className="muted small edit-loading">{status === "rendering" ? "Rendering the slide…" : "Wireframe (the slide could not be drawn in this browser)"}</div>}
        {slide.shapes.filter(editable).map((sh: Json) => {
          const b = shapeBox(sh);
          const sid = sh.slot_id;
          const on = shape?.shape_id === sh.shape_id;
          return (
            <div key={sh.shape_id} className={`hot ${sid ? "is-slot" : ""} ${on ? "on" : ""}`} title={sid ? `${sid} (component)` : `${sh.name}: click to edit`}
              style={{ ...b, borderColor: sid ? SLOT_COLORS[slotById[sid]?.type] : undefined }}
              onClick={(e) => { e.stopPropagation(); if (!dirty.length) setPicked({ slide: slide.slide_id, shape: sh.shape_id }); }}>
              {!images?.[slide.index] && <span className="wire">{(sh.field ? sh.text : (sh.paragraphs ?? []).map((p: Json) => p.text).join(" ")).slice(0, 80) || sh.name}</span>}
            </div>
          );
        })}
        {shape && shape.kind === "text" && !shape.field && (() => {
          const b = shapeBox(shape);
          const w = Math.min(width - 8, Math.max(b.width, 240));
          return (
            <div className="edit-box" onClick={(e) => e.stopPropagation()}
              style={{ left: Math.max(0, Math.min(b.left, width - w - 4)), top: b.top, width: w, minHeight: b.height }}>
              {paraEditors(false)}
            </div>
          );
        })()}
      </div>
      </div>

      <aside className="editor-side" aria-label="Selected shape">
        {shape ? (<>
          <ComponentBar key={`${slide.slide_id}:${shape.shape_id}`} shape={shape} slot={shape.slot_id ? slotById[shape.slot_id] : null} base={base!} apply={apply} payload={payload} />
          {shape.slot_id && slotById[shape.slot_id]?.type === "table" && slotPanel ? (<>
            <div className="tabs side-tabs" role="tablist" aria-label="Table settings">
              {([["columns", "Columns"], ["rows", "Rows"], ["look", "Highlighting"], ["data", "Data"], ["more", "More"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={tableTab === k} className={tableTab === k ? "tab on" : "tab"} onClick={() => setTableTab(k)}>{l}</button>
              ))}
            </div>
            <p className="muted small tab-hint">{TABLE_TAB_HINT[tableTab]}</p>
            {tableTab === "data" ? <ShapeData shape={shape} slot={slotById[shape.slot_id]} manifest={manifest} payload={payload} bindings={bindings} dataWb={dataWb} apply={apply} />
              : <div className="side-section">{slotPanel(shape.slot_id, tableTab)}</div>}
            {tableTab === "more" && (shape.paragraphs ?? []).some((p: Json) => p.text.trim()) && (
              <div className="side-section">
                <h3>Every cell's text</h3>
                <p className="muted small">Headers and typed labels can be edited; <span className="tok tok-col">column</span> chips are filled from each row.</p>
                <div className="side-paras">{paraEditors(true)}</div>
              </div>
            )}
          </>) : shape.slot_id && slotById[shape.slot_id]?.type === "chart" && slotPanel ? (<>
            <div className="tabs side-tabs" role="tablist" aria-label="Chart settings">
              {([["series", "Series"], ["colors", "Colours"], ["axis", "Numbers & axis"], ["data", "Data"], ["more", "More"]] as const).map(([k, l]) => (
                <button key={k} role="tab" aria-selected={chartTab === k} className={chartTab === k ? "tab on" : "tab"} onClick={() => setChartTab(k)}>{l}</button>
              ))}
            </div>
            <p className="muted small tab-hint">{CHART_TAB_HINT[chartTab]}</p>
            {chartTab === "data" ? <ShapeData shape={shape} slot={slotById[shape.slot_id]} manifest={manifest} payload={payload} bindings={bindings} dataWb={dataWb} apply={apply} />
              : <div className="side-section">{slotPanel(shape.slot_id, chartTab)}</div>}
          </>) : (<>
          <ShapeData shape={shape} slot={shape.slot_id ? slotById[shape.slot_id] : null} manifest={manifest} payload={payload}
            bindings={bindings} dataWb={dataWb} apply={apply} />
          {shape.kind === "table" && (shape.paragraphs ?? []).some((p: Json) => p.text.trim()) && (
            <div className="side-section">
              <h3>Text in this table</h3>
              <p className="muted small">Headers and typed labels can be edited; <span className="tok tok-col">column</span> chips are filled from each row.</p>
              <div className="side-paras">{paraEditors(true)}</div>
            </div>
          )}
          {shape.kind === "text" && <p className="muted small side-section">Editing the text on the slide. Select words to make a placeholder; click a chip to change one.</p>}
          {shape.slot_id && slotPanel && <div className="side-section"><h3>Component settings</h3>{slotPanel(shape.slot_id)}</div>}
          </>)}
        </>) : (
          <div className="muted small">
            <p><b>Click text</b> on the slide to edit it where it is, or a <b>component</b> (coloured outline on hover) to see its settings here.</p>
            <p>Placeholders show as <span className="tok tok-val">‹name›</span> chips; anything else is fixed text.</p>
          </div>
        )}
      </aside>
      </div>

      {sel && !pop && shape && (
        <div className="float-bar" style={{ left: Math.max(8, sel.rect.left), top: Math.max(8, sel.rect.top - 40) }} onMouseDown={(e) => e.preventDefault()}>
          <button onClick={() => openNew(sel)}>{"{ }"} Make placeholder <kbd>Ctrl K</kbd></button>
        </div>
      )}

      {pop && (
        <PlaceholderPopover key={`${pop.mode}-${pop.para.frame}-${pop.para.para}-${pop.start}`} pop={pop} slide={slide} slides={slides} manifest={manifest}
          payload={payload} bindings={bindings} bindingIndex={bindingIndex} dataWb={dataWb} close={() => setPop(null)}
          submit={async (label, ops, extra) => { const ok = await apply(label, ops, extra); if (ok) setPop(null); return ok; }} />
      )}


      {find && <FindValues slides={slides} slide={slide} payload={payload} tokens={manifest.tokens ?? []} apply={apply} />}
    </section>
  );
}

// ------------------------------------------------------------------ the placeholder popover
function PlaceholderPopover({ pop, slide, slides, manifest, payload, bindings, bindingIndex, dataWb, close, submit }: {
  pop: Pop; slide: Json; slides: Json[]; manifest: Json; payload: Json; bindings: string; bindingIndex: BindingIndex | null; dataWb: File | null;
  close: () => void; submit: (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>;
}) {
  const isNew = pop.mode === "new";
  const original = isNew ? pop.para.text.slice(pop.start, pop.end) : "";
  const tokens: string[] = manifest.tokens ?? [];
  const suggestions = useMemo(() => isNew ? suggestNames({ slide, shape: pop.shape, para: pop.para, start: pop.start, end: pop.end, payload, tokens }) : [],
    [isNew, slide, pop, payload, tokens]);
  const [name, setName] = useState(isNew ? suggestions[0]?.name ?? "" : pop.path!);
  const [fmt, setFmt] = useState(isNew ? detectFormat(original) : pop.filters ?? "");
  const [seedText, setSeedText] = useState<string | null>(() => {
    if (!bindingIndex || !NAME_RE.test(isNew ? suggestions[0]?.name ?? "" : pop.path!)) return null;
    return sourceFor(bindingFor(bindingIndex, isNew ? suggestions[0]?.name ?? "" : pop.path!)).value ?? null;
  }); // null = derived from the selection
  const [allFormats, setAllFormats] = useState(false);
  // where the value comes from, known at once from the bindings index (fetched when the editor opened)
  const first = useMemo(() => bindingIndex && NAME_RE.test(name) ? bindingFor(bindingIndex, name) : null, []); // eslint-disable-line react-hooks/exhaustive-deps
  const firstSource = sourceFor(first);
  const [binding, setBinding] = useState<Json>(first);
  const [source, setSource] = useState<"typed" | "value" | "sql">(firstSource.source);
  const [sql, setSql] = useState(firstSource.sql ?? "");
  const [test, setTest] = useState<{ value?: unknown; error?: string } | null>(null);
  const [everywhere, setEverywhere] = useState(true);
  const [hard, setHard] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // other places with the same text (new) or the same placeholder (edit)
  const others = useMemo(() => {
    if (!isNew || !original.trim()) return [];
    return occurrences(slides, original).map((o) => ({ ...o, count: o.slide === slide && o.shape === pop.shape ? o.count - 1 : o.count })).filter((o) => o.count > 0);
  }, [isNew, original, slides, slide, pop.shape]);
  const [skip, setSkip] = useState<Record<string, boolean>>({});
  const tokenUses = useMemo(() => !isNew ? slides.reduce((n, s) => n + s.shapes.reduce((m: number, sh: Json) =>
    m + (sh.paragraphs ?? []).reduce((k: number, p: Json) => k + [...p.text.matchAll(TOKEN)].filter((x) => x[1].trim() === pop.path).length, 0), 0), 0) : 0, [isNew, slides, pop.path]);

  const current = getPath(payload, isNew ? name : pop.path!);
  const seed: unknown = seedText !== null ? seedValue(seedText, fmt) : isNew ? (original ? seedValue(original, fmt) : current ?? "") : current;
  const kind = fmtKind(fmt);
  const shown = shownFormats(fmt, allFormats);

  // how the value looks in each format: fetched ahead when the text was selected (or cached); until it arrives the
  // chosen format shows the selected text itself, which is what that format produces by construction
  const exKey = exampleKey(seed, shown.map((f) => f.value), manifest.locale);
  const [examples, setExamples] = useState<Record<string, string | null>>(() => peekExamples(exKey) ?? (isNew && original.trim() && seedText === null ? { [fmt]: original.trim() } : {}));
  const asked = useRef(false);
  useEffect(() => { ref.current?.querySelector<HTMLInputElement>("input")?.focus(); }, []);
  useEffect(() => {
    const hit = peekExamples(exKey);
    if (hit) { setExamples(hit); asked.current = true; return; }
    let live = true;
    const t = setTimeout(() => { getExamples(exKey).then((r) => { if (live) setExamples(r); }).catch(() => {}); }, asked.current ? 200 : 0);
    asked.current = true;
    return () => { live = false; clearTimeout(t); };
  }, [exKey]);

  // where the value comes from follows the name: looked up in the bindings index, or asked when it isn't loaded
  const decided = useRef<string | null>(first !== null || bindingIndex ? name : null);
  useLayoutEffect(() => {
    if (decided.current === name) return;
    const use = (b: Json) => {
      decided.current = name;
      setBinding(b);
      const s = sourceFor(b);
      setSource(s.source);
      if (s.sql !== undefined) setSql(s.sql);
      if (s.value !== undefined) setSeedText((t) => t ?? s.value!);
    };
    if (!NAME_RE.test(name)) { setBinding(null); return; }
    if (bindingIndex) { use(bindingFor(bindingIndex, name)); return; }
    const t = setTimeout(() => {
      postJson("/api/bindings/field", { bindings, path: name }).then((r) => use(r.binding)).catch(() => setBinding(null));
    }, 250);
    return () => clearTimeout(t);
  }, [name, bindings, bindingIndex]);

  // checks on the name
  const slotIds: string[] = (manifest.slots ?? []).map((s: Json) => s.id);
  const problems: string[] = [], notes: string[] = [];
  if (!NAME_RE.test(name)) problems.push("Use letters, digits and _; dots group related values (client.name).");
  const slotClash = slotIds.find((s) => name === s || name.startsWith(`${s}.`));
  if (slotClash) problems.push(`“${slotClash}” is a component (${manifest.slots.find((s: Json) => s.id === slotClash).type}); pick another name.`);
  const group = tokens.filter((t) => t.startsWith(`${name}.`));
  if (group.length) problems.push(`“${name}” is a group (${group.slice(0, 2).join(", ")}…); add a part after a dot.`);
  const prevFmt = manifest.token_formats?.[name];
  if (prevFmt !== undefined && name !== pop.path && fmtKind(prevFmt) !== kind) notes.push(`“${name}” is shown as a ${fmtKind(prevFmt)} elsewhere (${prevFmt}); you chose ${kind === "text" ? "text" : FORMATS.find((f) => f.value === fmt)?.label ?? fmt}.`);
  if (isNew && tokens.includes(name) && current !== undefined) notes.push(`Reusing “${name}”: it already has a value (${String(current).slice(0, 40)}).`);

  const tok = `{{${name}${fmt ? `|${fmt}` : ""}}}`;
  const base = { slide_id: slide.slide_id, shape_id: pop.shape.shape_id, frame: pop.para.frame, para: pop.para.para, start: pop.start, end: pop.end };

  async function newBindings(target: string): Promise<string | undefined> {
    if (source === "sql") {
      if (!sql.trim()) throw new Error("Write the SQL query, or choose “Parameter”.");
      return (await postJson("/api/bindings/field", { bindings, path: target, set: { query: sql, shape: "value" } })).bindings;
    }
    if (source === "value") {
      if (seed === undefined || seed === null || seed === "") throw new Error("Type the fixed value in “In every report”.");
      return (await postJson("/api/bindings/field", { bindings, path: target, set: { value: seed } })).bindings;
    }
    if (binding?.exact) return (await postJson("/api/bindings/field", { bindings, path: target, remove: true })).bindings;
    return undefined;
  }

  async function go(fn: () => Promise<unknown>) {
    setBusy(true);
    try { await fn(); } catch (e) { setTest({ error: String((e as Error).message ?? e) }); } finally { setBusy(false); }
  }

  async function runTest() {
    await go(async () => {
      if (!dataWb) throw new Error("Load a data file first (Render step → Production run, or the sample) to test a query.");
      const b = (await postJson("/api/bindings/field", { bindings, path: name, set: { query: sql, shape: "value" } })).bindings;
      const r = await postForm("/api/resolve", { bindings: b, data: dataWb });
      setTest({ value: getPath(r.payload, name) });
    });
  }

  const create = () => go(async () => {
    const ops: EditOp[] = [{ op: "replace_range", ...base, text: tok }];
    const shapes = others.filter((o) => !skip[`${o.slide.slide_id}:${o.shape.shape_id}`]).map((o) => [o.slide.slide_id, o.shape.shape_id]);
    if (shapes.length) ops.push({ op: "replace_all", find: original, replace: tok, shapes });
    const b = await newBindings(name);
    await submit(`Added ${tok}${shapes.length ? ` (${shapes.length + 1} places)` : ""}`, ops, {
      seed: current === undefined || seedText !== null ? { [name]: seed } : undefined, bindings: b, focus: name,
    });
  });

  const saveEdit = () => go(async () => {
    const oldPath = pop.path!;
    const renamed = name !== oldPath;
    const ops: EditOp[] = [];
    if (renamed || fmt !== (pop.filters ?? "")) ops.push({ op: "replace_range", ...base, text: tok });
    if (renamed && everywhere && tokenUses > 1) ops.push({ op: "retoken", path: oldPath, to: name });
    let b: string | undefined;
    if (renamed && everywhere) {
      const r = await postJson("/api/bindings/field", { bindings, path: oldPath, rename_to: name });
      b = r.bindings !== bindings ? r.bindings : undefined;
    }
    const nb = await newBindings(name);
    b = nb ?? b;
    const extra: EditExtra = { bindings: b };
    if (renamed && getPath(payload, name) === undefined && current !== undefined) extra.move = { from: oldPath, to: name, copy: !everywhere && tokenUses > 1 };
    if (seedText !== null) extra.seed = { [name]: seed };
    const label = renamed ? `Renamed ${oldPath} → ${name}` : fmt !== (pop.filters ?? "") ? `Changed format of ${name}` : `Changed source of ${name}`;
    await submit(label, ops, extra);
  });

  // below the selection if it fits, else above; if neither, beside it, so the text being changed stays visible
  const [pos, setPos] = useState({ left: Math.min(Math.max(8, pop.rect.left), window.innerWidth - 420), top: pop.rect.bottom + 8 });
  useLayoutEffect(() => {
    const h = ref.current?.offsetHeight ?? 480, W = window.innerWidth, H = window.innerHeight, r = pop.rect;
    let left = Math.min(Math.max(8, r.left), W - 412), top = r.bottom + 8;
    if (top + h > H - 8) {
      if (r.top - 8 - h >= 8) top = r.top - 8 - h;
      else { top = Math.max(8, H - h - 8); left = r.right + 12 + 400 < W ? r.right + 12 : Math.max(8, r.left - 412); }
    }
    setPos({ left, top });
  }, [pop.rect, source, allFormats, hard !== null]); // eslint-disable-line react-hooks/exhaustive-deps
  const { left, top } = pos;

  return (
    <div className="popover" ref={ref} style={{ left, top }} role="dialog" aria-label={isNew ? "Make placeholder" : "Edit placeholder"}
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
        const t = e.target as HTMLElement;
        if (e.key === "Enter" && !(t instanceof HTMLTextAreaElement) && !t.dataset.noenter && !problems.length && !busy) { e.preventDefault(); (isNew ? create : saveEdit)(); }
      }}>
      <div className="card-head"><b>{isNew ? (original ? <>Make “{original.slice(0, 40)}” a placeholder</> : "Insert a placeholder") : <>Placeholder <code>{pop.raw}</code></>}</b>
        <button className="link" onClick={close} aria-label="Close">✕</button></div>

      <label className="small">Name
        <input value={name} onChange={(e) => setName(e.target.value.replace(/[^A-Za-z0-9_.]/g, ""))} aria-label="Placeholder name" />
      </label>
      <NameAnatomy name={name} tokens={tokens} seed={seed} />
      {tokens.length > 0 && (
        <label className="small">…or reuse one that already exists
          <select value={tokens.includes(name) ? name : ""} onChange={(e) => e.target.value && setName(e.target.value)} aria-label="Existing placeholders">
            <option value="">choose a placeholder ({tokens.length})…</option>
            {Object.entries(tokens.reduce<Record<string, string[]>>((g, t) => {
              const k = t.includes(".") ? t.split(".")[0] : "other"; (g[k] ??= []).push(t); return g;
            }, {})).map(([group, ts]) => (
              <optgroup key={group} label={group}>
                {ts.map((t) => { const v = getPath(payload, t); return <option key={t} value={t}>{t}{v !== undefined && v !== null && typeof v !== "object" ? ` = ${String(v).slice(0, 30)}` : ""}</option>; })}
              </optgroup>
            ))}
          </select>
        </label>
      )}
      {suggestions.length > 1 && (
        <div className="chips small">{suggestions.map((s) => (
          <button key={s.name} className={`chip ${s.name === name ? "on" : ""}`} title={s.why} onClick={() => setName(s.name)}>{s.name}</button>
        ))}</div>
      )}
      {suggestions[0] && name === suggestions[0].name && <div className="muted small">Suggested {suggestions[0].why}.</div>}
      {problems.map((p) => <div key={p} className="error-text small">{p}</div>)}
      {notes.map((p) => <div key={p} className="warn-text small">{p}</div>)}
      {!isNew && name !== pop.path && tokenUses > 1 && (
        <label className="inline small"><input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} /> rename it in all {tokenUses} places</label>
      )}

      <div className="small fmt-head">Where the value comes from</div>
      <div className="source-pick" role="radiogroup" aria-label="Where the value comes from">
        <label className={`source-opt ${source === "value" ? "on" : ""}`}><input type="radio" checked={source === "value"} onChange={() => setSource("value")} />
          <span><b>Fixed value</b><span className="muted"> the same in every report (a firm name, a disclaimer date); change it once here</span></span></label>
        <label className={`source-opt ${source === "typed" ? "on" : ""}`}><input type="radio" checked={source === "typed"} onChange={() => setSource("typed")} />
          <span><b>Parameter</b><span className="muted"> supplied each time the report runs (by the scheduler, an upload or the data form){binding && !binding.exact ? "; or the existing SQL binding" : ""}</span></span></label>
        <label className={`source-opt ${source === "sql" ? "on" : ""}`}><input type="radio" checked={source === "sql"} onChange={() => setSource("sql")} />
          <span><b>From a SQL query</b><span className="muted"> looked up from the data each run</span></span></label>
      </div>
      {binding?.exact && binding.param && source === "typed" && (
        <div className="muted small">Filled from the parameter <code>{binding.param}</code>, worked out before the queries run (see <b>Data → Parameters</b>).</div>
      )}
      {binding && !binding.exact && source === "typed" && (
        <div className="muted small">In production it already comes from the SQL binding <code>{binding.field}</code>: <code className="sql">{String(binding.query ?? "").split("\n")[0].slice(0, 90)}</code></div>
      )}
      {source === "sql" && (<>
        <textarea rows={3} className="mono small" value={sql} onChange={(e) => setSql(e.target.value)} aria-label="SQL query"
          placeholder={"SELECT client AS name FROM portfolios\nWHERE portfolio_id = :portfolio_id"} />
        <div className="row small">
          <button className="secondary" disabled={!sql.trim() || busy} onClick={runTest}>Test query</button>
          {test?.value !== undefined && <span>returns <b>{String(test.value)}</b> <button className="link" onClick={() => setSeedText(String(test.value))}>use as value</button></span>}
          <span className="muted">The first column of the first row is used. Each sheet of the data file is a table; <code>:params</code> come from the SQL bindings.</span>
        </div>
      </>)}
      {test?.error && <div className="error-text small">{test.error}</div>}
      <div className="value-look">
        <div className="vl-box">
          <span className="vl-cap">{source === "value" ? "In every report" : "In the data"} <span className="muted">(one plain {kind === "date" ? "date" : kind === "number" ? "number" : "value"})</span></span>
          <input value={seedText ?? (seed === undefined || seed === null ? "" : String(seed))} onChange={(e) => setSeedText(e.target.value)} aria-label="Starting value" className="mono" />
          <span className="muted vl-note">{source === "value" ? "fixed: the same in every report, nobody types it" : source === "sql" ? "the query's answer replaces it every run" : isNew ? "sample value; each run supplies its own" : "this run's value"}</span>
        </div>
        <span className="vl-arrow" aria-hidden>→</span>
        <div className="vl-box vl-out">
          <span className="vl-cap">Shown here as</span>
          <span className="vl-shown">{examples[fmt] ?? "…"}</span>
          <span className="muted vl-note">{FORMATS.find((f) => f.value === fmt)?.label ?? (fmt || "unchanged")}</span>
        </div>
      </div>
      <p className="muted small vl-help">The format only changes how the value looks <b>here</b>. The same {kind === "date" ? "date" : "value"} can be shown differently elsewhere
        {kind === "date" ? <> (e.g. “Q2 2026” in a footer, “June” in a chart title)</> : null}: reuse the name and pick another format.
        {kind === "date" && /%[QKkO]/.test(fmt) ? <> A quarter is stored as its last day; any day in the quarter shows the same.</> : null}</p>
      <div className="small fmt-head">Choose how it's shown {!allFormats && <button className="link" onClick={() => setAllFormats(true)}>more formats</button>}</div>
      <div className="fmt-list">
        {shown.map((f) => (
          <label key={f.value} className={`fmt ${fmt === f.value ? "on" : ""} ${examples[f.value] === null ? "bad" : ""}`}>
            <input type="radio" name="fmt" checked={fmt === f.value} onChange={() => setFmt(f.value)} />
            <span>{f.label}</span><span className="ex">{examples[f.value] ?? (examples[f.value] === null ? "doesn't fit this value" : "…")}</span>
          </label>
        ))}
      </div>


      {isNew && others.length > 0 && (
        <details className="small" open>
          <summary>Also replace “{original.slice(0, 30)}” in {others.reduce((n, o) => n + o.count, 0)} other place(s)</summary>
          {others.map((o) => {
            const k = `${o.slide.slide_id}:${o.shape.shape_id}`;
            return <label key={k} className="inline"><input type="checkbox" checked={!skip[k]} onChange={(e) => setSkip({ ...skip, [k]: !e.target.checked })} /> slide {o.slide.index + 1}, {o.shape.name}{o.count > 1 ? ` (×${o.count})` : ""}</label>;
          })}
        </details>
      )}

      <div className="row pop-actions">
        <button disabled={!!problems.length || busy} onClick={isNew ? create : saveEdit}>{isNew ? "Make placeholder" : "Save"} ⏎</button>
        {!isNew && (<>
          <button className="secondary" disabled={busy} onClick={() => setHard(hard === null ? (examples[pop.filters ?? ""] ?? (current === undefined ? "" : String(current))) : null)}>Hard-code…</button>
          <button className="secondary" disabled={busy} onClick={() => go(() => submit(`Removed ${pop.raw}`, [{ op: "replace_range", ...base, text: "" }]))}>Remove</button>
        </>)}
      </div>
      {hard !== null && (
        <div className="row small">
          <input value={hard} onChange={(e) => setHard(e.target.value)} aria-label="Fixed text" style={{ flex: 1 }} data-noenter="1" />
          <button disabled={busy} onClick={() => go(() => submit(`Hard-coded ${pop.raw}`, [{ op: "replace_range", ...base, text: hard }]))}>Replace with this text</button>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ find data-looking text
function FindValues({ slides, slide, payload, tokens, apply }: { slides: Json[]; slide: Json; payload: Json; tokens: string[]; apply: Apply }) {
  const [scope, setScope] = useState<"slide" | "deck">("slide");
  const found = useMemo(() => findValues(scope === "slide" ? [slide] : slides, payload, tokens), [scope, slide, slides, payload, tokens]);
  const fresh = useMemo(() => found.map((f) => ({ on: f.sure, name: f.name, fmt: f.fmt })), [found]);
  const [edited, setRows] = useState<{ for: unknown; rows: { on: boolean; name: string; fmt: string }[] }>({ for: null, rows: [] });
  const rows = edited.for === found ? edited.rows : fresh;
  const chosen = found.map((f, i) => ({ f, r: rows[i] })).filter((x) => x.r?.on && NAME_RE.test(x.r.name));

  async function go() {
    // right to left within each paragraph, so earlier offsets stay valid
    const sorted = [...chosen].sort((a, b) => a.f.slide.index - b.f.slide.index || a.f.shape.shape_id - b.f.shape.shape_id
      || a.f.para.frame - b.f.para.frame || a.f.para.para - b.f.para.para || b.f.start - a.f.start);
    const ops = sorted.map(({ f, r }) => ({ op: "replace_range", slide_id: f.slide.slide_id, shape_id: f.shape.shape_id, frame: f.para.frame, para: f.para.para,
      start: f.start, end: f.end, text: `{{${r.name}${r.fmt ? `|${r.fmt}` : ""}}}` }));
    const seed = Object.fromEntries(chosen.map(({ f, r }) => [r.name, seedValue(f.text, r.fmt)]));
    await apply(`Made ${ops.length} placeholder(s)`, ops, { seed, focus: chosen[0]?.r.name });
  }

  return (
    <div className="find-values">
      <div className="card-head"><h3>Values that could be placeholders</h3>
        <div className="segmented small" role="group" aria-label="Where to look">
          <button className={scope === "slide" ? "on" : ""} onClick={() => setScope("slide")}>This slide</button>
          <button className={scope === "deck" ? "on" : ""} onClick={() => setScope("deck")}>Whole deck</button>
        </div>
      </div>
      {!found.length ? <p className="muted small">No amounts, percentages, dates or large numbers in fixed text {scope === "slide" ? "on this slide" : "in the deck"}.</p> : (<>
        <table className="grid small">
          <thead><tr><th></th><th>Where</th><th>Text</th><th>Placeholder name</th><th>Shown as</th></tr></thead>
          <tbody>{found.map((f, i) => rows[i] && (
            <tr key={i}>
              <td><input type="checkbox" checked={rows[i].on} onChange={(e) => setRows({ for: found, rows: rows.map((r, k) => k === i ? { ...r, on: e.target.checked } : r) })} aria-label={`Use ${f.text}`} /></td>
              <td>slide {f.slide.index + 1}, {f.shape.name}</td>
              <td>{f.para.text.slice(Math.max(0, f.start - 20), f.start)}<mark>{f.text}</mark>{f.para.text.slice(f.end, f.end + 20)}</td>
              <td><input value={rows[i].name} onChange={(e) => setRows({ for: found, rows: rows.map((r, k) => k === i ? { ...r, name: e.target.value.replace(/[^A-Za-z0-9_.]/g, "") } : r) })} aria-label={`Name for ${f.text}`} /></td>
              <td><select value={rows[i].fmt} onChange={(e) => setRows({ for: found, rows: rows.map((r, k) => k === i ? { ...r, fmt: e.target.value } : r) })}>
                {FORMATS.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}</select></td>
            </tr>))}</tbody>
        </table>
        <div className="row"><button disabled={!chosen.length} onClick={go}>Make {chosen.length} placeholder{chosen.length === 1 ? "" : "s"}</button>
          <span className="muted small">Each starts with the value shown on the slide, so the deck looks the same until the data changes.</span></div>
      </>)}
    </div>
  );
}

// ------------------------------------------------------------------ fixed <-> component
/** PowerPoint's own fields a text box can become. PowerPoint keeps them up to date itself. */
const FIELD_STYLES: [string, string, string, string][] = [
  ["n", "3", "", ""], ["page_n", "Page 3", "Page ", ""], ["n_of_m", "3 of 12", "", " of {{slide.count}}"],
  ["page_n_of_m", "Page 3 of 12", "Page ", " of {{slide.count}}"], ["n_slash_m", "3 / 12", "", " / {{slide.count}}"],
];

function FieldButton({ shape, base, apply }: { shape: Json; base: { slide_id: number; shape_id: number }; apply: Apply }) {
  const [open, setOpen] = useState(false);
  const [style, setStyle] = useState("page_n");
  if (shape.field) return <><Badge tone="info">PowerPoint field: {shape.field === "slide_number" ? "slide number" : "date"}</Badge>
    <span className="muted">PowerPoint fills the number on each slide and keeps it right when slides move. To change the words around it, use Undo or edit the box in PowerPoint.</span></>;
  if (!open) return <button className="secondary" onClick={() => setOpen(true)} title="Turn this box into PowerPoint's own slide number, which stays right when slides are added or moved">Make it a page number…</button>;
  const pick = FIELD_STYLES.find((f) => f[0] === style)!;
  return (
    <span className="row">
      <label className="inline">Shown as <select aria-label="Page number style" value={style} onChange={(e) => setStyle(e.target.value)}>
        {FIELD_STYLES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
      <button onClick={() => { setOpen(false); apply("Made it a page number", [{ op: "make_field", ...base, field: "slide_number", before: pick[2], after: pick[3] }]); }}>Make page number</button>
      <button className="link" onClick={() => setOpen(false)}>cancel</button>
    </span>
  );
}

function ComponentBar({ shape, slot, base, apply, payload }: { shape: Json; slot: Json | null; base: { slide_id: number; shape_id: number }; apply: Apply; payload: Json }) {
  const [slotId, setSlotId] = useState(slug(shape.name.replace(/^slot:/, "")) || "component");
  const text = (shape.paragraphs ?? []).map((p: Json) => p.text).join("\n");
  return (
    <div className="row small component-bar">
      <b>{shape.name}</b>
      {shape.kind === "text" && <FieldButton shape={shape} base={base} apply={apply} />}
      {shape.field ? null : slot ? <>
        <Badge tone="info">component <span style={{ color: SLOT_COLORS[slot.type] }}>{slot.id}</span> ({slot.type})</Badge>
        <button className="secondary" onClick={() => {
          if (window.confirm(`Make "${slot.id}" fixed? It will show exactly as designed in the template, and its data is no longer needed.`))
            apply(`Made ${slot.id} fixed`, [{ op: "make_fixed", ...base }]);
        }}>Make fixed (hard-code)</button>
      </> : shape.fixed ? <>
        <Badge tone="warn">marked fixed</Badge>
        <button className="secondary" onClick={() => apply("Made it a component again", [{ op: "make_component", ...base }])}>Make it a component again</button>
      </> : shape.kind === "text" || shape.kind === "picture" ? <>
        <Badge tone="neutral">fixed</Badge>
        <span>Fill the whole {shape.kind === "text" ? "box" : "picture"} from the data as</span>
        <input value={slotId} onChange={(e) => setSlotId(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, ""))} style={{ width: 150 }} aria-label="Component id" />
        <button className="secondary" disabled={!/^[a-z][a-z0-9_]*$/.test(slotId)} onClick={() => apply(`Made ${slotId} a component`, [{ op: "make_component", ...base, slot_id: slotId }],
          shape.kind === "text" && getPath(payload, slotId) === undefined ? { seed: { [slotId]: text } } : undefined)}>Make it a component</button>
      </> : <Badge tone="neutral">fixed</Badge>}
    </div>
  );
}


// ------------------------------------------------------------------ a chart's part of the contract, as rows
/** What a chart needs, shown the way a query returns it (one row per category / bar / point), from the chart's own
 *  data, with the JSON it's packaged as. */
function ChartContract({ slot }: { slot: Json }) {
  const sm = slot.sample ?? {};
  let head: string[] = [], rows: unknown[][] = [], total = 0, note = "";
  if (slot.chart_kind === "waterfall") {
    head = ["label", "value", "kind"]; const r: Json[] = sm.rows ?? [];
    rows = r.map((x) => [x.label, x.value, x.kind]); total = r.length;
    note = "One row per bar, in order. kind: start, change (+ rise / − fall) or total.";
  } else if (slot.chart_kind === "xy" || slot.chart_kind === "bubble") {
    const bubble = slot.chart_kind === "bubble";
    head = ["series", "x", "y", ...(bubble ? ["size"] : [])];
    rows = (sm.series ?? []).flatMap((x: Json) => (x.points ?? []).map((pt: unknown[]) => [x.name, ...pt.slice(0, bubble ? 3 : 2)]));
    total = rows.length; note = "One row per point; the series column groups them.";
  } else {
    const ser: Json[] = sm.series ?? [];
    head = ["category", ...ser.map((x) => String(x.name))];
    rows = (sm.categories ?? []).map((c: unknown, i: number) => [c, ...ser.map((x) => x.values?.[i])]); total = rows.length;
    note = `One row per category (the axis), one column per series. Or long form: category, series, value. Wire other column names under Data side → change.`;
  }
  if (!head.length) return null;
  const show = rows.slice(0, 4);
  return (
    <div className="chart-contract small">
      <div className="muted">As a query result <span className="muted">(the template's own data as the example)</span></div>
      <table className="grid compact mono-cells">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{show.map((r, i) => <tr key={i}>{r.map((v, k) => <td key={k}>{v === null || v === undefined ? "" : String(v)}</td>)}</tr>)}
          {total > show.length && <tr><td colSpan={head.length} className="muted">… {total - show.length} more row(s)</td></tr>}</tbody>
      </table>
      <div className="muted">{note}</div>
      <details><summary>As JSON</summary><pre className="code">{JSON.stringify(toFlat({ kind: "chart", chart_kind: slot.chart_kind }, sm), null, 1).slice(0, 1200)}</pre></details>
    </div>
  );
}

// ------------------------------------------------------------------ where the selected shape's data comes from
/** The template says WHAT a component needs (columns, formats, styles); a rule says WHERE the values come from
 *  (a SQL query, a fixed value, or a parameter). This shows the rule next to the shape, the same rule
 *  as on the Data step's "Field by field" tab, with its output for the test parameters. */
function ShapeData({ shape, slot, manifest, payload, bindings, dataWb, apply }: {
  shape: Json; slot: Json | null; manifest: Json; payload: Json; bindings: string; dataWb: File | null; apply: Apply;
}) {
  const { map, busy, err } = useDataMap(manifest, bindings, payload, dataWb);
  const fields = useFieldInfo(manifest, payload, bindings);
  const [editing, setEditing] = useState<string | null>(null);
  const [looks, setLooks] = useState<Record<string, string | null>>({});
  const paths: string[] = slot ? [slot.id] : [...new Set((shape.paragraphs ?? []).flatMap((p: Json) =>
    [...p.text.matchAll(TOKEN)].map((m) => m[1].trim()).filter((x: string) => !isSpecial(x))))] as string[];
  const rows: Json[] = (map?.fields ?? []).filter((r: Json) => paths.includes(r.path));
  useEffect(() => {
    let live = true;
    const todo = rows.filter((r) => r.kind === "scalar" && r.output != null && typeof r.output !== "object").map((r) => [r.path, r.output, formatIn({ slides: [{ shapes: [shape] }] }, r.path)] as const).filter(([, , f]) => f);
    Promise.all(todo.map(([p, v, f]) => postJson("/api/format", { value: v, formats: [f], locale: manifest.locale }).then((r) => [p, r.results[f!]] as const).catch(() => [p, null] as const)))
      .then((pairs) => { if (live) setLooks(Object.fromEntries(pairs)); });
    return () => { live = false; };
  }, [map, shape]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!paths.length) return null;
  const save = (path: string) => (b: string) => { apply(`Changed where ${path} comes from`, [], { bindings: b }); setEditing(null); };

  return (
    <div className="side-section shape-data">
      <h3>Data {slot ? "for this " + ({ table: "table", chart: "chart", rich_text: "text box", text: "text box", image: "picture", toc: "contents" } as Record<string, string>)[slot.type] : "in this text"}</h3>
      <p className="muted small">The slide reads only from the <b>data contract</b>: the agreed name, kind{slot?.type === "table" ? " and columns" : ""} of the data. On the data side, a <b>rule</b> fills the contract: a SQL query, a fixed value, or a <b>parameter</b> supplied each run. The SQL is shown here for convenience; it's the same rule as on <b>2 · Data → Field by field</b> and in the <b>Data journey</b>, which shows the whole chain from the run settings to this widget. Swapping it (for an upload, another query) doesn't touch the slide as long as it still fills the contract.</p>
      {slot?.type === "toc" && <p className="small">Filled by the engine from the slides' sections and page numbers; no data needed.</p>}
      {busy && !map && <p className="muted small">Running the rules…</p>}
      {err && <p className="error-text small">{err}</p>}
      {rows.map((r) => {
        const cols: string[] = slot?.type === "table" ? slot.columns : [];
        const got: string[] = r.output?.columns ?? [];
        const fi = fields?.fields?.[r.path] ?? {};
        const extra = got.filter((c) => c !== "row_type" && !cols.includes(c));
        return (
          <div key={r.path} className="data-row contract-flow">
            <div className="cf-box"><span className="cf-cap">On the slide</span>
              <span className="small">{slot ? <>the {({ table: "table", chart: "chart", image: "picture" } as Record<string, string>)[slot.type] ?? "text box"} <b>“{String(shape.name ?? slot.id).replace(/^slot:/, "")}”</b>{cols.length ? <>, {cols.length} columns</> : null}</>
                : <>the text box <b>“{shape.name}”</b>, through its placeholder <span className="tok tok-val">{r.path}</span></>}</span></div>
            <div className="cf-arrow" title={slot ? "Set under More → Name in the data" : "The placeholder's name is the contract field"}>shows the contract field ↑</div>
            <div className="cf-box contract"><span className="cf-cap">Data contract</span>
              <div className="small"><code>{r.path}</code> {fi.type && <Badge tone="neutral">{TYPE_LABEL[fi.type] ?? fi.type}</Badge>} {r.required ? <span className="muted">required</span> : <>(<OptionalTag className="muted" />)</>}</div>
              {fi.description && <div className="muted small">{fi.description}</div>}
              {cols.length > 0 && (
                <ul className="col-map small">
                  {cols.map((c) => { const t = fields?.fields?.[`${r.path}[].${c}`]?.type; return (
                    <li key={c}><span className="tok tok-col">{c}</span> {t && <span className="muted">{TYPE_LABEL[t] ?? t}</span>}</li>
                  ); })}
                </ul>
              )}
              {slot?.type === "chart" && <ChartContract slot={slot} />}
              <div className="muted small">The same for every data source. Change the {slot ? "component" : "placeholder"} and this changes with it.</div>
            </div>
            <div className="cf-arrow">filled by ↑</div>
            <div className="cf-box"><span className="cf-cap">Data side</span>
              <RuleCell row={r} edit={() => setEditing(editing === r.path ? null : r.path)} bindings={bindings} onSaved={save(r.path)} />
              {editing === r.path && <RuleEditor row={r} bindings={bindings} columns={cols} cancel={() => setEditing(null)} onSaved={save(r.path)} />}
              <div className="small"><span className="muted">Returns now: </span><Output row={r} shown={looks[r.path]} /></div>
              {cols.length > 0 && r.output && (
                <ul className="col-map small">
                  {cols.map((c) => <li key={c} className={got.includes(c) ? "ok" : "miss"}>
                    {got.includes(c) ? <>contract <span className="tok tok-col">{c}</span> ← {r.rule ? <>query column <code>{c}</code></> : "the data"}</>
                      : <>contract <span className="tok tok-col">{c}</span>: {r.rule ? "the query doesn't return it" : "not in the data"}, so this column arrives empty</>}
                  </li>)}
                  {extra.length > 0 && <li className="muted">also returned, not in the contract (ignored): {extra.join(", ")}</li>}
                </ul>
              )}
              {r.rule && map?.payload && (
                <button className="link small" onClick={() => apply(`Used the ${r.path} rule's output as sample data`, [], { seed: { [r.path]: getPath(map.payload, r.path) } })}>
                  use this output in the sample data</button>
              )}
            </div>
          </div>
        );
      })}
      {map && !rows.length && <p className="muted small">Nothing in this shape is filled from data.</p>}
    </div>
  );
}

/** What a dotted name means: "period.end" is the value `end` in the group `period`, which arrives in the data as
 * {"period": {"end": …}} together with the group's other values. */
function NameAnatomy({ name, tokens, seed }: { name: string; tokens: string[]; seed: unknown }) {
  if (!NAME_RE.test(name)) return null;
  const parts = name.split(".");
  const group = parts.slice(0, -1).join(".");
  const siblings = group ? [...new Set(tokens.filter((t) => t.startsWith(`${group}.`) && t !== name).map((t) => t.slice(group.length + 1)))] : [];
  const json = parts.reduceRight<unknown>((acc, k) => ({ [k]: acc }), seed === undefined || seed === "" ? "…" : seed);
  return (
    <div className="name-anatomy small">
      <div className="na-parts">
        {parts.map((p, i) => (
          <span key={i} className="na-seg">
            {i > 0 && <span className="na-dot" title="a dot = inside the group before it">›</span>}
            <span className={i < parts.length - 1 ? "na-group" : "na-leaf"}>{p}</span>
          </span>
        ))}
        <span className="muted">{group ? <>the value <b>{parts[parts.length - 1]}</b> in the group <b>{group}</b></> : <>a value on its own (no group)</>}</span>
      </div>
      <div className="muted">
        {group ? <>A dot puts it in a group: everything starting with <code>{group}.</code> arrives together{siblings.length ? <> (here also {siblings.slice(0, 4).join(", ")}{siblings.length > 4 ? "…" : ""})</> : null}.</>
          : <>Add a dot to group related values, e.g. <code>period.end</code> next to <code>period.start</code>.</>}
        {" "}In the data: <code className="na-json">{JSON.stringify(json)}</code>
      </div>
    </div>
  );
}
