// "+ Add component": pick a ready-made table, chart, KPI tile or text block (common in financial reports), tune its
// style and data source, and place it on the slide. Previews are drawn in the deck's own theme (POST
// /api/components/preview); inserting is a template edit (`add_component`), so Undo works and the new component
// is an ordinary one afterwards (settings, row looks, data form, contract).
import { useEffect, useMemo, useState } from "react";
import { b64ToFile, getBlob, getJson, type Json, postForm, postJson, PPTX } from "./api";
import type { Apply } from "./SlideEditor";
import { useSlideImages } from "./slideRender";
import { THEME } from "./StyleEditors";

const CATS = ["Tables", "Charts", "KPIs & text"];
const COLOR_LABEL: Record<string, string> = { accent1: "Accent 1", accent2: "Accent 2", accent3: "Accent 3", accent4: "Accent 4", accent5: "Accent 5", accent6: "Accent 6", dark: "Dark" };

let menu: Promise<Json> | null = null;
const loadMenu = () => (menu ??= getJson("/api/components"));

type Preview = { file: File; boxes: number[][] };
async function previewFile(template: Blob, fields: Record<string, string>): Promise<Preview> {
  const r = await postForm("/api/components/preview", { template: template instanceof File ? template : new File([template], "deck.pptx", { type: PPTX }), ...fields });
  const file = r.file_b64 ? b64ToFile(r.file_b64, "components.pptx", PPTX) : new File([await getBlob(r.download)], "components.pptx", { type: PPTX });
  return { file, boxes: r.boxes ?? [] };
}

/** A slide image cropped to the component on it (with a little margin), so small components are legible. */
function Cropped({ src, box, size }: { src: string; box?: number[]; size: [number, number] }) {
  if (!box) return <img src={src} alt="" />;
  const m = 0.03;
  const l = Math.max(0, box[0] - m), t = Math.max(0, box[1] - m * size[0] / size[1]);
  const w = Math.min(1 - l, box[2] + 2 * m), h = Math.min(1 - t, box[3] + 2 * m * size[0] / size[1]);
  return <div className="cropped" style={{ aspectRatio: `${w * size[0]} / ${h * size[1]}`, backgroundImage: `url(${src})`,
    backgroundSize: `${100 / w}% ${100 / h}%`, backgroundPosition: `${w < 1 ? (l / (1 - w)) * 100 : 0}% ${h < 1 ? (t / (1 - h)) * 100 : 0}%` }} />;
}

export type DrawBox = [number, number, number, number] | null; // EMU: left, top, width, height

export function AddComponent({ file, size, slide, manifest, bindings, apply, box, startDraw, close }: {
  file: Blob | null; size: [number, number]; slide: Json; manifest: Json; bindings: string; apply: Apply;
  box: DrawBox; startDraw: () => void; close: () => void;
}) {
  const [cat, setCat] = useState(CATS[0]);
  const [data, setData] = useState<Json>(null);
  const [gallery, setGallery] = useState<Preview | null>(null);
  const [pick, setPick] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { loadMenu().then(setData).catch((e) => setErr(String(e.message ?? e))); }, []);
  useEffect(() => {
    if (!file) return;
    let live = true;
    previewFile(file, {}).then((f) => { if (live) setGallery(f); }).catch((e) => setErr(String(e.message ?? e)));
    return () => { live = false; };
  }, [file]);
  const { images, status } = useSlideImages(gallery?.file, size, 1100);
  const order: string[] = data?.order ?? [];

  if (pick) return <Configure comp={pick} data={data} file={file} size={size} slide={slide} manifest={manifest} bindings={bindings} apply={apply}
    box={box} startDraw={startDraw} back={() => setPick(null)} close={close} />;
  return (
    <div className="add-comp">
      <div className="card-head"><b>Add a component to slide {slide.index + 1}</b><button className="link" onClick={close}>close</button></div>
      <p className="muted small">Ready-made pieces common in financial reports, shown in this deck's colours and fonts. Pick one, then adjust its style, data and position.</p>
      <div className="segmented small" role="tablist">
        {CATS.map((c) => <button key={c} className={cat === c ? "on" : ""} onClick={() => setCat(c)}>{c} ({(data?.components ?? []).filter((x: Json) => x.category === c).length})</button>)}
      </div>
      {err && <p className="error-text small">{err}</p>}
      <div className="comp-grid">
        {(data?.components ?? []).filter((c: Json) => c.category === cat).map((c: Json) => {
          const img = images?.[order.indexOf(c.id)];
          return (
            <button key={c.id} className="comp-card" onClick={() => setPick(c)} title={c.description}>
              <span className="thumb">
                {img ? <Cropped src={img} box={gallery?.boxes[order.indexOf(c.id)]} size={size} /> : <span className="muted small">{status === "failed" ? "no preview" : "…"}</span>}
              </span>
              <b>{c.name}</b>
              <span className="small muted">{c.description}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function uniqueId(base: string, manifest: Json): string {
  const taken = new Set<string>([...(manifest.slots ?? []).map((s: Json) => s.id), ...(manifest.tokens ?? []).map((t: string) => t.split(".")[0])]);
  let id = base, k = 2;
  while (taken.has(id)) id = `${base}_${k++}`;
  return id;
}

const SQL_HINT: Record<string, (c: Json) => string> = {
  table: (c) => `SELECT ${c.columns.map((x: Json) => x[1]).join(", ")},\n       'detail' AS row_type   -- or 'total'${c.rows.includes("group0") ? ", 'group0', 'subtotal'" : ""}\nFROM my_table\nWHERE portfolio_id = :portfolio_id`,
  chart: (c) => c.chart === "xy" ? "-- scatter charts take their data from the data form" : `SELECT category, ${c.series.map((s: Json) => `value AS "${s[0]}"`).join(", ")}\nFROM my_table\nWHERE portfolio_id = :portfolio_id\nORDER BY sort`,
  kpi: (c) => `SELECT ${c.fields.map((f: Json) => f[0]).join(", ")}\nFROM my_table\nWHERE portfolio_id = :portfolio_id`,
  text: () => "SELECT commentary FROM commentary WHERE portfolio_id = :portfolio_id",
  callout: () => "SELECT message FROM messages WHERE portfolio_id = :portfolio_id",
};
const SHAPE: Record<string, Json> = { table: { shape: "table", map: { row_type: "row_type" } }, chart: { shape: "chart" }, kpi: { shape: "row" }, text: { shape: "value" }, callout: { shape: "value" } };

function Configure({ comp, data, file, size, slide, manifest, bindings, apply, box, startDraw, back, close }: {
  comp: Json; data: Json; file: Blob | null; size: [number, number]; slide: Json; manifest: Json; bindings: string; apply: Apply;
  box: DrawBox; startDraw: () => void; back: () => void; close: () => void;
}) {
  const [name, setName] = useState(() => uniqueId(comp.id, manifest));
  const [opts, setOpts] = useState<Json>(() => Object.fromEntries((comp.options as string[]).map((k) => [k, data.defaults[k]])));
  const [source, setSource] = useState<"example" | "sql">("example");
  const [sql, setSql] = useState("");
  const [where, setWhere] = useState<"free" | "draw" | "new">("free");
  const [title, setTitle] = useState(comp.name);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string, v: unknown) => setOpts({ ...opts, [k]: v });
  useEffect(() => {
    if (!file) return;
    let live = true;
    const t = setTimeout(() => {
      previewFile(file, { component: comp.id, options: JSON.stringify(opts) }).then((f) => { if (live) setPreview(f); }).catch((e) => setErr(String(e.message ?? e)));
    }, 350);
    return () => { live = false; clearTimeout(t); };
  }, [file, comp.id, JSON.stringify(opts)]); // eslint-disable-line react-hooks/exhaustive-deps
  const { images } = useSlideImages(preview?.file, size, 1400);
  const nameOk = /^[a-z][a-z0-9_]{0,63}$/.test(name) && uniqueId(name, manifest) === name;
  const canSql = !!SHAPE[comp.kind] && !(comp.kind === "chart" && comp.chart === "xy");
  const fields = useMemo(() => comp.kind === "table" ? comp.columns.map((c: Json) => c[1]) : comp.kind === "kpi" ? comp.fields.map((f: Json) => `${name}.${f[0]}`)
    : comp.kind === "kpi_row" ? comp.tiles.map((t: Json) => `${name}.${t[0]}.value`) : [], [comp, name]);

  async function add() {
    setBusy(true); setErr(null);
    try {
      let b: string | undefined;
      if (source === "sql" && sql.trim()) {
        b = (await postJson("/api/bindings/field", { bindings, path: name, set: { query: sql.trim(), ...SHAPE[comp.kind] } })).bindings;
      }
      const sample = comp.sample;
      const ok = await apply(`Added ${comp.name} (${name})`, [{
        op: "add_component", slide_id: slide.slide_id, component: comp.id, slot_id: name, options: opts,
        box: where === "draw" ? box : null, new_slide: where === "new", title: where === "new" ? title : undefined,
      }], { seed: sample !== null && sample !== undefined ? { [name]: sample } : undefined, bindings: b, focus: name });
      if (ok) close();
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(false); }
  }

  return (
    <div className="add-comp">
      <div className="card-head"><b>{comp.name}</b><span className="row small"><button className="link" onClick={back}>‹ all components</button><button className="link" onClick={close}>close</button></span></div>
      <p className="muted small">{comp.description}</p>
      <div className="comp-config">
        <div className="comp-preview">
          {images?.[0] ? <Cropped src={images[0]} box={preview?.boxes[0]} size={size} /> : <span className="muted small">Drawing the preview…</span>}
        </div>
        <div className="form">
          <label>Name <span className="muted small">(its key in the data{comp.kind === "kpi" || comp.kind === "kpi_row" ? `: ${fields.slice(0, 2).join(", ")}…` : ""})</span>
            <input value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))} aria-label="Component name" />
            {!nameOk && <span className="error-text small">Use a-z, 0-9 and _, starting with a letter, not already used in this deck.</span>}
          </label>

          {comp.options.length > 0 && <span className="label">Style</span>}
          {comp.options.includes("color") && (
            <div className="row small swatches" role="group" aria-label="Colour">
              {data.colors.map((c: string) => (
                <button key={c} className={`swatch-btn ${opts.color === c ? "on" : ""}`} title={COLOR_LABEL[c]} aria-label={COLOR_LABEL[c]} aria-pressed={opts.color === c}
                  style={{ background: c === "dark" ? "#111" : THEME[c] }} onClick={() => set("color", c)} />
              ))}
              <span className="muted">theme colours of this deck</span>
            </div>
          )}
          <div className="row small wrap">
            {comp.options.includes("header") && <label className="inline">Header <select value={opts.header} onChange={(e) => set("header", e.target.value)} aria-label="Header style">
              <option value="filled">filled</option><option value="light">light</option><option value="lines">underlined</option></select></label>}
            {comp.options.includes("font_size") && <label className="inline">Text <select value={opts.font_size} onChange={(e) => set("font_size", Number(e.target.value))} aria-label="Text size">
              {[9, 10, 11, 12].map((n) => <option key={n} value={n}>{n} pt</option>)}</select></label>}
            {comp.options.includes("lines") && <label className="inline"><input type="checkbox" checked={!!opts.lines} onChange={(e) => set("lines", e.target.checked)} /> row lines</label>}
            {comp.options.includes("total") && <label className="inline"><input type="checkbox" checked={!!opts.total} onChange={(e) => set("total", e.target.checked)} /> total row</label>}
            {comp.options.includes("legend") && <label className="inline">Legend <select value={opts.legend} onChange={(e) => set("legend", e.target.value)} aria-label="Legend">
              <option value="bottom">below</option><option value="right">right</option><option value="none">none</option></select></label>}
            {comp.options.includes("labels") && <label className="inline"><input type="checkbox" checked={!!opts.labels} onChange={(e) => set("labels", e.target.checked)} /> value labels</label>}
            {comp.options.includes("tile") && <label className="inline">Tile <select value={opts.tile} onChange={(e) => set("tile", e.target.value)} aria-label="Tile style">
              <option value="tint">tinted</option><option value="filled">filled</option><option value="outline">outline</option></select></label>}
          </div>

          {comp.kind !== "title" && (<>
            <span className="label">Data</span>
            <label className="inline small"><input type="radio" checked={source === "example"} onChange={() => setSource("example")} /> Start with example data <span className="muted">(edit it in 2 · Data, or connect a query later)</span></label>
            {canSql && <label className="inline small"><input type="radio" checked={source === "sql"} onChange={() => { setSource("sql"); if (!sql) setSql(SQL_HINT[comp.kind](comp)); }} /> A SQL query</label>}
            {source === "sql" && (<>
              <textarea rows={5} className="mono small" value={sql} onChange={(e) => setSql(e.target.value)} aria-label="SQL query" />
              <span className="muted small">{comp.kind === "table" ? <>Return one column per table column ({fields.join(", ")}); a <code>row_type</code> column marks total{comp.rows.includes("group0") ? ", group and subtotal" : ""} rows.</>
                : comp.kind === "chart" ? "First column: the categories; one more column per series (its name is the column name)."
                  : comp.kind === "kpi" ? "One row; a column per value." : "One value: the text (light Markdown)."} Test and refine it afterwards on 2 · Data → Field by field.</span>
            </>)}
          </>)}

          <span className="label">Where</span>
          <label className="inline small"><input type="radio" checked={where === "free"} onChange={() => setWhere("free")} /> On this slide, in free space</label>
          <label className="inline small"><input type="radio" checked={where === "draw"} onChange={() => { setWhere("draw"); startDraw(); }} /> On this slide, where I draw it
            {where === "draw" && <> · {box ? <span className="good-text">box drawn</span> : <span className="muted">drag on the slide below</span>} <button className="link" onClick={startDraw}>{box ? "redraw" : "draw"}</button></>}</label>
          <label className="inline small"><input type="radio" checked={where === "new"} onChange={() => setWhere("new")} /> On a new slide after this one</label>
          {where === "new" && <label className="small">Slide title<input value={title} onChange={(e) => setTitle(e.target.value)} aria-label="New slide title" /></label>}

          {err && <p className="error-text small">{err}</p>}
          <div className="row">
            <button disabled={busy || !nameOk || (where === "draw" && !box)} onClick={add}>{busy ? "Adding…" : `Add ${comp.name.toLowerCase()}`}</button>
            <span className="muted small">You can restyle rows, change formats and rules afterwards in its settings.</span>
          </div>
        </div>
      </div>
    </div>
  );
}
