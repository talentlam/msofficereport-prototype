import { useEffect, useState } from "react";
import type { Json } from "./api";
import { howRendered, previewFidelity, previewPdf, useSlideImages } from "./slideRender";
import { BAR, compareWithPowerPoint, type SlideMatch } from "./fidelity";
import { serverRenderer } from "./api";

export const SLOT_COLORS: Record<string, string> = {
  table: "#2563eb",
  chart: "#d97706",
  rich_text: "#059669",
  text: "#059669",
  image: "#7c3aed",
  toc: "#0e7490",
};

export function Badge({ tone = "neutral", children }: { tone?: "neutral" | "good" | "warn" | "bad" | "info"; children: React.ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

type SlideCtx = {
  w: number; h: number; slotType: Record<string, string>; manifest?: Json; selected?: string | null; onSelect?: (id: string) => void;
  /** "slideId:shapeId" of the shape open in the text editor, and the callback that opens one (any shape, fixed or not). */
  picked?: string | null; onPick?: (slideId: number, shapeId: number) => void;
};

/** Fixed shapes worth editing: text with some text in it, tables, charts and pictures (not empty background boxes). */
function pickable(sh: Json) {
  return sh.kind === "table" || sh.kind === "chart" || sh.kind === "picture" || sh.fixed ||
    (sh.kind === "text" && (sh.paragraphs ?? []).some((p: Json) => p.text.trim()));
}

/** One slide: the rendered image (when available) with the slot boxes on top, or the analyzer's wireframe. */
function SlideSvg({ s, img, ctx, boxes, detail }: { s: Json; img?: string | null; ctx: SlideCtx; boxes: boolean; detail: boolean }) {
  const K = 12700; // EMU -> points so SVG font sizes stay in a range browsers render
  const { w, h, slotType, manifest, selected, onSelect, picked, onPick } = ctx;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Slide ${s.index + 1}`}>
      <rect x={0} y={0} width={w} height={h} fill="#fff" />
      {img && <image href={img} x={0} y={0} width={w} height={h} preserveAspectRatio="none" />}
      {s.shapes.map((raw: Json) => {
        const sh = { ...raw, left: raw.left / K, top: raw.top / K, width: raw.width / K, height: raw.height / K };
        const sid = manifest && sh.slot_id && slotType[sh.slot_id] ? sh.slot_id : null;
        const color = sid ? SLOT_COLORS[slotType[sid]] ?? "#64748b" : "#94a3b8";
        const isSel = sid && sid === selected;
        const fs = Math.max(h / 40, Math.min(h / 24, sh.height * 0.4));
        const isPicked = picked === `${s.slide_id}:${sh.shape_id}`;
        const pick = (e: React.MouseEvent) => { e.stopPropagation(); if (sid) onSelect?.(sid); onPick?.(s.slide_id, sh.shape_id); };
        if (img) {
          if (!sid && onPick && boxes && pickable(sh)) {
            return (
              <rect key={sh.shape_id} className={`pick ${isPicked ? "on" : ""}`} x={sh.left} y={sh.top} width={Math.max(sh.width, 1)} height={Math.max(sh.height, 1)}
                strokeWidth={isPicked ? h / 160 : h / 300} strokeDasharray={`${h / 100} ${h / 160}`} rx={h / 200} onClick={pick}>
                <title>{sh.fixed ? "Marked fixed" : "Fixed"}: {sh.name}. Click to edit its text or make it a component.</title>
              </rect>
            );
          }
          if (!sid || !boxes) return null;
          const label = `${sid} · ${slotType[sid]}`;
          const lh = h / (detail ? 34 : 26);
          return (
            <g key={sh.shape_id} onClick={pick} style={{ cursor: onSelect ? "pointer" : "default" }}>
              <rect x={sh.left} y={sh.top} width={Math.max(sh.width, 1)} height={Math.max(sh.height, 1)}
                fill={color} fillOpacity={isSel ? 0.12 : 0.03} stroke={color} strokeWidth={isSel ? h / 160 : h / 360} rx={h / 200} />
              <rect x={sh.left} y={Math.max(0, sh.top - lh)} width={Math.min(label.length * lh * 0.5 + lh * 0.6, w - sh.left)} height={lh}
                fill={color} rx={h / 300} />
              <text x={sh.left + lh * 0.3} y={Math.max(0, sh.top - lh) + lh * 0.72} fontSize={lh * 0.68} fill="#fff" fontWeight={700}>{label}</text>
            </g>
          );
        }
        return (
          <g key={sh.shape_id} onClick={(e) => { if (sid || (onPick && pickable(sh))) pick(e); }}
            style={{ cursor: (sid && onSelect) || (onPick && pickable(sh)) ? "pointer" : "default" }}>
            <rect x={sh.left} y={sh.top} width={Math.max(sh.width, 1)} height={Math.max(sh.height, 1)}
              fill={sid ? color : isPicked ? "#0f172a" : "none"} fillOpacity={sid ? (isSel ? 0.22 : 0.1) : isPicked ? 0.06 : 0}
              stroke={isPicked && !sid ? "#0f172a" : color} strokeWidth={isSel || isPicked ? h / 120 : h / 400} strokeDasharray={sid ? undefined : `${h / 100} ${h / 160}`} rx={h / 200} />
            <clipPath id={`c-${s.slide_id}-${s.index}-${sh.shape_id}${detail ? "-d" : ""}`}>
              <rect x={sh.left} y={sh.top} width={sh.width} height={sh.height} />
            </clipPath>
            <text x={sh.left + h / 100} y={sh.top + fs * 1.05} fontSize={fs * 0.8} fill={sid ? color : "#475569"}
              fontWeight={sid ? 700 : 400} clipPath={`url(#c-${s.slide_id}-${s.index}-${sh.shape_id}${detail ? "-d" : ""})`}>
              {sid ? `${sid} · ${slotType[sid]}` : `${sh.kind === "table" && sh.rows ? `[table, ${sh.rows} rows] ` : ""}${sh.text || sh.name}`.slice(0, 90)}
            </text>
            {sid && sh.text && detail && (
              <text x={sh.left + h / 100} y={sh.top + fs * 2.1} fontSize={fs * 0.62} fill="#475569"
                clipPath={`url(#c-${s.slide_id}-${s.index}-${sh.shape_id}${detail ? "-d" : ""})`}>{String(sh.text).slice(0, 110)}</text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

type Size = "s" | "m" | "l";
function stored<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  try { const v = localStorage.getItem(key) as T | null; return v && allowed.includes(v) ? v : fallback; } catch { return fallback; }
}
function store(key: string, v: string) { try { localStorage.setItem(key, v); } catch { /* private mode */ } }

export function SlideView({
  slides, size, manifest, selected, onSelect, compact = false, file, picked, onPick, inline, controls, extraCaption,
}: {
  slides: Json[]; size: [number, number]; manifest?: Json; selected?: string | null; onSelect?: (id: string) => void; compact?: boolean;
  picked?: string | null; onPick?: (slideId: number, shapeId: number) => void;
  /** Shown in place of one slide, full width, right under its row (the slide editor). */
  inline?: { slideId: number; node: React.ReactNode } | null;
  /** Extra view controls (e.g. placeholder names / sample values), shown in the toolbar and the full-size view. */
  controls?: React.ReactNode;
  /** Extra caption content per slide (e.g. "from template slide 4 · edit"). */
  extraCaption?: (s: Json) => React.ReactNode;
  /** The .pptx itself: when given, slides are rendered in the browser and the slot boxes are drawn on top. */
  file?: Blob | null;
}) {
  const [mode, setMode] = useState<"rendered" | "wireframe">("rendered");
  const [grid, setGrid] = useState<Size>(() => stored("otpl.slideSize", compact ? "s" : "m", ["s", "m", "l"] as const));
  const [boxes, setBoxes] = useState(true);
  const [open, setOpen] = useState<number | null>(null); // position in `slides` shown full screen
  // Scores against PowerPoint's own PDF export of this file (Compare with PowerPoint), by slide number.
  const [measured, setMeasured] = useState<{ file: Blob; rows: SlideMatch[] } | { file: Blob; busy: true } | { file: Blob; error: string } | null>(null);
  // Render about twice the on-screen size so slides stay sharp in the large view and on high-DPI screens.
  const rendered = useSlideImages(file && mode === "rendered" ? file : null, size, compact ? 1600 : 1920);
  const images = mode === "rendered" ? rendered.images : null;
  const ctx: SlideCtx = { w: size[0] / 12700, h: size[1] / 12700, slotType: {}, manifest, selected, onSelect, picked, onPick };
  for (const s of manifest?.slots ?? []) ctx.slotType[s.id] = s.type;
  const slideSpec: Record<number, Json> = {};
  for (const s of manifest?.slides ?? []) slideSpec[s.slide_id] = s;
  const hasSlots = !!manifest?.slots?.length;

  useEffect(() => {
    if (open === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(null);
      if (e.key === "ArrowRight") setOpen((i) => (i === null ? i : Math.min(slides.length - 1, i + 1)));
      if (e.key === "ArrowLeft") setOpen((i) => (i === null ? i : Math.max(0, i - 1)));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, slides.length]);

  const fid = rendered.status === "ready" ? previewFidelity(file) : null;
  const scores = measured && measured.file === file && "rows" in measured ? measured.rows : null;
  const slideNotes = (n: number) => ({
    filled: (fid?.filled ?? []).filter((f) => f.slide === n),
    risks: (fid?.risks ?? []).filter((f) => f.slide === n),
    score: scores?.find((r) => r.slide === n) ?? null,
  });
  const compare = async (ref: File) => {
    const pdf = previewPdf(file);
    if (!file || !pdf) return;
    setMeasured({ file, busy: true });
    try { setMeasured({ file, rows: await compareWithPowerPoint(ref, pdf) }); }
    catch (e) { setMeasured({ file, error: String((e as Error)?.message ?? e) }); }
  };
  const caption = (s: Json) => {
    const spec = slideSpec[s.slide_id];
    const n = slideNotes(s.index + 1);
    return (<>
      <span>Slide {s.index + 1}</span>
      {n.score && <span className="help" title={n.score.note ?? (n.score.ok
        ? "Measured against PowerPoint's own PDF export: the preview matches."
        : `Measured against PowerPoint's own PDF export: below ${Math.round(BAR * 100)}%, so this slide's preview doesn't look like PowerPoint. The downloaded .pptx is not affected.`)}>
        <Badge tone={n.score.ok ? "good" : "bad"}>{Math.round(n.score.match * 100)}% like PowerPoint</Badge></span>}
      {n.risks.length > 0 && <span className="help" title={"This preview may not look like PowerPoint here:\n• " + n.risks.map((r) => r.what).join("\n• ") + "\nThe downloaded .pptx is not affected."}>
        <Badge tone="warn">preview may differ</Badge></span>}
      {n.filled.length > 0 && !n.risks.length && !n.score && <span className="help" title={"Left on automatic in the file, so the preview fills in what PowerPoint would draw:\n• " + n.filled.map((f) => f.what).join("\n• ")}>
        <Badge tone="neutral">PowerPoint defaults</Badge></span>}
      {spec?.section && <Badge tone="neutral">{spec.section}</Badge>}
      {spec?.repeat && <Badge tone="info">repeat: {spec.repeat}</Badge>}
      {spec?.include_if && <Badge tone="info">if: {spec.include_if}</Badge>}
      {extraCaption?.(s)}
    </>);
  };
  const cur = open !== null ? slides[open] : null;

  return (
    <>
    <div className="view-toggle row small">
      {controls}
      {file && (
        <div className="segmented" role="group" aria-label="Slide view">
          <button className={mode === "rendered" ? "on" : ""} onClick={() => setMode("rendered")}>Rendered</button>
          <button className={mode === "wireframe" ? "on" : ""} onClick={() => setMode("wireframe")}>Wireframe</button>
        </div>
      )}
      <div className="segmented" role="group" aria-label="Slide size">
        {(["s", "m", "l"] as const).map((k) => (
          <button key={k} className={grid === k ? "on" : ""} onClick={() => { setGrid(k); store("otpl.slideSize", k); }}>{{ s: "Small", m: "Medium", l: "Large" }[k]}</button>
        ))}
      </div>
      {hasSlots && images && <label className="inline"><input type="checkbox" checked={boxes} onChange={(e) => setBoxes(e.target.checked)} /> component boxes</label>}
      {file && mode === "rendered" && <span className="muted">
        {rendered.status === "rendering" && (serverRenderer() ? "Laying out the slides with LibreOffice…" : "Rendering slides in your browser…")}
        {rendered.status === "ready" && (howRendered(file) === "browser"
          ? "Click a slide to see it full size. Drawn in your browser (approximate); connect a LibreOffice renderer for an exact layout."
          : <>Click a slide to see it full size. Laid out by LibreOffice with PowerPoint's chart defaults filled in.
            {fid && fid.risks.length > 0 && <> {new Set(fid.risks.map((r) => r.slide)).size} slide(s) marked <em>preview may differ</em>.</>}</>)}
        {rendered.status === "failed" && <>Could not render in the browser ({rendered.error}); showing the wireframe.</>}
      </span>}
      {file && mode === "rendered" && rendered.status === "ready" && previewPdf(file) && <span className="row small">
        <span className="help" title="Export the same .pptx from PowerPoint (File › Export › PDF) and pick it here: each slide of the preview is scored against it, and slides below 95% are marked.">
          <FilePick label="Compare with PowerPoint PDF…" accept="application/pdf,.pdf" onFile={compare} /></span>
        {measured?.file === file && "busy" in measured && <span className="muted">Comparing…</span>}
        {measured?.file === file && "error" in measured && <span className="error-text">Could not compare: {measured.error}</span>}
        {scores && <span className={scores.every((r) => r.ok) ? "muted" : "error-text"}>
          {scores.filter((r) => r.ok).length} of {scores.length} slides look like PowerPoint (≥{Math.round(BAR * 100)}%)
          {scores.some((r) => !r.ok) && <>; below: {scores.filter((r) => !r.ok).map((r) => r.slide).join(", ")}</>}</span>}
      </span>}
    </div>
    <div className={`slides size-${grid}`}>
      {slides.map((s, i) => inline && inline.slideId === s.slide_id ? (
        <div key={`${s.slide_id}-${s.index}-inline`} className="slide-inline">{inline.node}</div>
      ) : (
        <figure key={`${s.slide_id}-${s.index}`} className="slide">
          <figcaption>{caption(s)}<button className="link zoom" onClick={() => setOpen(i)} aria-label={`Open slide ${s.index + 1} full size`}>⤢ full size</button></figcaption>
          <div className="slide-click" onClick={() => setOpen(i)}>
            <SlideSvg s={s} img={images?.[s.index]} ctx={ctx} boxes={boxes} detail={grid !== "s"} />
          </div>
        </figure>
      ))}
    </div>
    {cur && (
      <div className="lightbox" role="dialog" aria-modal="true" aria-label={`Slide ${cur.index + 1}`} onClick={() => setOpen(null)}>
        <div className="lightbox-inner" onClick={(e) => e.stopPropagation()}>
          <div className="lightbox-bar">
            <span className="row">{caption(cur)}<span className="muted small">{open! + 1} of {slides.length} · ← → to move, Esc to close</span></span>
            <span className="row">
              {controls}
              {hasSlots && images && <label className="inline small"><input type="checkbox" checked={boxes} onChange={(e) => setBoxes(e.target.checked)} /> component boxes</label>}
              <button className="secondary" disabled={open === 0} onClick={() => setOpen(open! - 1)}>‹ Prev</button>
              <button className="secondary" disabled={open === slides.length - 1} onClick={() => setOpen(open! + 1)}>Next ›</button>
              <button onClick={() => setOpen(null)}>Close</button>
            </span>
          </div>
          <div className="lightbox-slide" style={{ aspectRatio: `${size[0]} / ${size[1]}` }}>
            <SlideSvg s={cur} img={images?.[cur.index]} ctx={ctx} boxes={boxes} detail />
          </div>
        </div>
      </div>
    )}
    </>
  );
}

export function Findings({ items }: { items: Json[] }) {
  if (!items?.length) return <p className="muted">No findings.</p>;
  const tone = (l: string) => (l === "error" ? "bad" : l === "warning" ? "warn" : "info");
  return (
    <table className="grid">
      <thead><tr><th>Level</th><th>Code</th><th>Slot</th><th>Message</th></tr></thead>
      <tbody>
        {items.map((f, i) => (
          <tr key={i}><td><Badge tone={tone(f.level)}>{f.level}</Badge></td><td><code>{f.code}</code></td><td>{f.slot ?? ""}</td><td>{f.message}</td></tr>
        ))}
      </tbody>
    </table>
  );
}

export function JsonEditor({ value, onChange, rows = 18, label }: { value: Json; onChange: (v: Json) => void; rows?: number; label: string }) {
  const [text, setText] = useState(() => JSON.stringify(value, null, 2));
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => setText(JSON.stringify(value, null, 2)), [value]);
  return (
    <div className="json-editor">
      <textarea aria-label={label} rows={rows} value={text} spellCheck={false} onChange={(e) => setText(e.target.value)} />
      <div className="row">
        <button className="secondary" onClick={() => {
          try { onChange(JSON.parse(text)); setErr(null); } catch (e) { setErr(String(e)); }
        }}>Apply JSON</button>
        {err && <span className="error-text">{err}</span>}
      </div>
    </div>
  );
}

export function FilePick({ label, accept, onFile }: { label: string; accept: string; onFile: (f: File) => void }) {
  return (
    <label className="button secondary file">
      {label}
      <input type="file" accept={accept} onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
    </label>
  );
}

/** What "optional" means, everywhere it's shown. */
export const OPTIONAL_HELP = "Optional: a deck can be made without this data. When it's missing, a table keeps only its header row, "
  + "a text box or placeholder is left blank, and a chart or picture is removed; the render isn't flagged. "
  + "Required: missing data is reported as an error, so the deck isn't marked ready.";

/** "optional" / "required" with the explanation as a tooltip (dotted underline = hover for help). */
export function OptionalTag({ required, className = "muted small" }: { required?: boolean; className?: string }) {
  return <span className={`${className} help`} title={OPTIONAL_HELP}>{required ? "required" : "optional"}</span>;
}
