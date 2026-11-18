import { useEffect, useState } from "react";
import type { Json } from "./api";
import { useSlideImages } from "./slideRender";

export const SLOT_COLORS: Record<string, string> = {
  table: "#2563eb",
  chart: "#d97706",
  rich_text: "#059669",
  text: "#059669",
  image: "#7c3aed",
};

export function Badge({ tone = "neutral", children }: { tone?: "neutral" | "good" | "warn" | "bad" | "info"; children: React.ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function SlideView({
  slides, size, manifest, selected, onSelect, compact = false, file,
}: {
  slides: Json[]; size: [number, number]; manifest?: Json; selected?: string | null; onSelect?: (id: string) => void; compact?: boolean;
  /** The .pptx itself: when given, slides are rendered in the browser and the slot boxes are drawn on top. */
  file?: Blob | null;
}) {
  const [mode, setMode] = useState<"rendered" | "wireframe">("rendered");
  const rendered = useSlideImages(file && mode === "rendered" ? file : null, size, compact ? 640 : 960);
  const images = mode === "rendered" ? rendered.images : null;
  // EMU -> points so SVG font sizes stay in a range browsers render
  const K = 12700;
  const [w, h] = [size[0] / K, size[1] / K];
  const slotType: Record<string, string> = {};
  for (const s of manifest?.slots ?? []) slotType[s.id] = s.type;
  const slideSpec: Record<number, Json> = {};
  for (const s of manifest?.slides ?? []) slideSpec[s.slide_id] = s;
  return (
    <>
    {file && (
      <div className="view-toggle row small">
        <div className="segmented" role="group" aria-label="Slide view">
          <button className={mode === "rendered" ? "on" : ""} onClick={() => setMode("rendered")}>Rendered</button>
          <button className={mode === "wireframe" ? "on" : ""} onClick={() => setMode("wireframe")}>Wireframe</button>
        </div>
        {mode === "rendered" && <span className="muted">
          {rendered.status === "rendering" && "Rendering slides in your browser…"}
          {rendered.status === "ready" && "Approximate in-browser rendering (PptxViewJS). PowerPoint may differ slightly; the file itself is checked against the Open XML schemas."}
          {rendered.status === "failed" && <>Could not render in the browser ({rendered.error}); showing the wireframe.</>}
        </span>}
      </div>
    )}
    <div className={compact ? "slides compact" : "slides"}>
      {slides.map((s) => {
        const spec = slideSpec[s.slide_id];
        const img = images?.[s.index];
        return (
          <figure key={`${s.slide_id}-${s.index}`} className="slide">
            <figcaption>
              <span>Slide {s.index + 1}</span>
              {spec?.repeat && <Badge tone="info">repeat: {spec.repeat}</Badge>}
              {spec?.include_if && <Badge tone="info">if: {spec.include_if}</Badge>}
            </figcaption>
            <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Slide ${s.index + 1} wireframe`}>
              <rect x={0} y={0} width={w} height={h} fill="#fff" />
              {img && <image href={img} x={0} y={0} width={w} height={h} preserveAspectRatio="none" />}
              {s.shapes.map((raw: Json) => {
                const sh = { ...raw, left: raw.left / K, top: raw.top / K, width: raw.width / K, height: raw.height / K };
                const sid = manifest && sh.slot_id && slotType[sh.slot_id] ? sh.slot_id : null;
                const color = sid ? SLOT_COLORS[slotType[sid]] ?? "#64748b" : "#94a3b8";
                const isSel = sid && sid === selected;
                const fs = Math.max(h / 40, Math.min(h / 24, sh.height * 0.4));
                if (img) {
                  if (!sid) return null;
                  const label = `${sid} · ${slotType[sid]}`;
                  const lh = h / 26;
                  return (
                    <g key={sh.shape_id} onClick={() => onSelect?.(sid)} style={{ cursor: "pointer" }}>
                      <rect x={sh.left} y={sh.top} width={Math.max(sh.width, 1)} height={Math.max(sh.height, 1)}
                        fill={color} fillOpacity={isSel ? 0.16 : 0.04} stroke={color} strokeWidth={isSel ? h / 140 : h / 300} rx={h / 200} />
                      <rect x={sh.left} y={Math.max(0, sh.top - lh)} width={Math.min(label.length * lh * 0.5 + lh * 0.6, w - sh.left)} height={lh}
                        fill={color} rx={h / 300} />
                      <text x={sh.left + lh * 0.3} y={Math.max(0, sh.top - lh) + lh * 0.72} fontSize={lh * 0.68} fill="#fff" fontWeight={700}>{label}</text>
                    </g>
                  );
                }
                return (
                  <g key={sh.shape_id} onClick={() => sid && onSelect?.(sid)} style={{ cursor: sid ? "pointer" : "default" }}>
                    <rect x={sh.left} y={sh.top} width={Math.max(sh.width, 1)} height={Math.max(sh.height, 1)}
                      fill={sid ? color : "none"} fillOpacity={sid ? (isSel ? 0.22 : 0.1) : 0}
                      stroke={color} strokeWidth={isSel ? h / 120 : h / 400} strokeDasharray={sid ? undefined : `${h / 100} ${h / 160}`} rx={h / 200} />
                    <clipPath id={`c-${s.slide_id}-${s.index}-${sh.shape_id}`}>
                      <rect x={sh.left} y={sh.top} width={sh.width} height={sh.height} />
                    </clipPath>
                    <text x={sh.left + h / 100} y={sh.top + fs * 1.05} fontSize={fs * 0.8} fill={sid ? color : "#475569"}
                      fontWeight={sid ? 700 : 400} clipPath={`url(#c-${s.slide_id}-${s.index}-${sh.shape_id})`}>
                      {sid ? `${sid} · ${slotType[sid]}` : `${sh.kind === "table" && sh.rows ? `[table, ${sh.rows} rows] ` : ""}${sh.text || sh.name}`.slice(0, 90)}
                    </text>
                    {sid && sh.text && !compact && (
                      <text x={sh.left + h / 100} y={sh.top + fs * 2.1} fontSize={fs * 0.62} fill="#475569"
                        clipPath={`url(#c-${s.slide_id}-${s.index}-${sh.shape_id})`}>{String(sh.text).slice(0, 110)}</text>
                    )}
                  </g>
                );
              })}
            </svg>
          </figure>
        );
      })}
    </div>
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
