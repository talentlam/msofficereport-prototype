/** A report's own cover: a PowerPoint slide someone uploads. First shown as it will look, with what each client sees
 *  for the names and dates typed on it; it is used only when they say so. */
import { useEffect, useState } from "react";
import { b64ToFile, Json, postForm, PPTX } from "./api";
import { FilePick } from "./components";
import { useSlideImages } from "./slideRender";

type Choice = { start: number; end: number; text: string };
export type CoverLine = { shape_id: number; frame: number; para: number; text: string; looks_like: string | null; fills_in: boolean; choices: Record<string, Choice> };
export type CoverRead = { file: File; size: [number, number]; slides: number; slide: number; lines: CoverLine[]; notes: string[] };

const errText = (e: unknown) => String((e as Error).message ?? e).replace(/^\d+: /, "");

export async function readCover(file: File, slide = 1, size?: [number, number], values?: string): Promise<CoverRead> {
  const r: Json = await postForm("/api/shared/cover/read", { cover: file, slide: String(slide), size: size?.join(","), values });
  return { file: b64ToFile(r.file_b64, "cover.pptx", PPTX), size: r.slide_size, slides: r.slides, slide: r.slide, lines: r.lines, notes: r.notes };
}

/** The cover slide the report's file holds itself. */
export function OwnThumb({ file, values }: { file: File | null; values: Json }) {
  const shown = JSON.stringify(values);
  const [c, setC] = useState<CoverRead | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!file) return;
    let live = true;
    setFailed(false);
    readCover(file, 1, undefined, shown).then((x) => { if (live) setC(x); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [file, shown]);
  return <CoverImage c={c} width={520} failed={failed} />;
}

function CoverImage({ c, width, failed }: { c: CoverRead | null; width: number; failed?: boolean }) {
  const { images } = useSlideImages(c?.file, c?.size, width);
  return <span className="sp-thumb">{images?.[0] ? <img src={images[0]} alt="The cover" /> : <span className="muted small">{failed ? "Slide 1" : "…"}</span>}</span>;
}

const WHAT: [string, string][] = [["client", "The client's name"], ["portfolio", "The portfolio's name"], ["date", "The period's date"]];

export function UploadCover({ size, client, show, use, again }: { size?: [number, number]; client: string; again: boolean;
  show: (text: string) => string; use: (cover: File, lines: { line: CoverLine; pick: Choice }[]) => Promise<boolean> }) {
  const [src, setSrc] = useState<File | null>(null);
  const [c, setC] = useState<CoverRead | null>(null);
  const [picks, setPicks] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const load = async (f: File, slide = 1) => {
    setSrc(f); setBusy(true); setErr("");
    try {
      const x = await readCover(f, slide, size);
      setC(x); setPicks(Object.fromEntries(x.lines.map((l, i) => [i, l.looks_like ?? ""])));
    } catch (e) { setC(null); setErr(errText(e)); } finally { setBusy(false); }
  };
  const became = (l: CoverLine, k: string) => { const p = l.choices[k]; return p ? l.text.slice(0, p.start) + p.text + l.text.slice(p.end) : l.text; };
  const accept = async () => {
    setBusy(true);
    const ok = await use(c!.file, c!.lines.flatMap((line, i) => (picks[i] && line.choices[picks[i]] ? [{ line, pick: line.choices[picks[i]] }] : [])));
    setBusy(false);
    if (ok) { setC(null); setSrc(null); }
  };
  if (!c) return (
    <div className="sp-up">
      <b>{again ? "Upload another cover" : "Upload your own cover"}</b>
      <ol className="small"><li>Make the cover in PowerPoint, on one slide.</li><li>Upload it and check how it looks.</li><li>Choose what changes for each client, such as their name.</li></ol>
      <FilePick label={busy ? "Reading…" : "Upload a slide (.pptx)"} accept=".pptx" onFile={(f) => void load(f)} />
      {err && <p className="error-text small" role="alert">{err}</p>}
    </div>);
  return (
    <section className="sp-check" aria-label="Check your cover">
      <div><CoverImage key={c.slide} c={c} width={900} />
        {c.slides > 1 && <label className="small">Slide to use <select aria-label="Slide to use" value={c.slide} disabled={busy} onChange={(e) => void load(src!, Number(e.target.value))}>
          {Array.from({ length: c.slides }, (_, i) => <option key={i} value={i + 1}>{i + 1} of {c.slides}</option>)}</select></label>}
        {c.notes.filter((n) => !n.startsWith("The file has")).map((n) => <p key={n} className="muted small">{n}</p>)}</div>
      <div><h3>What changes for each client?</h3>
        <p className="muted small">Every client who gets this report has this cover. Text you leave as typed is the same for all of them.</p>
        {c.lines.length === 0 && <p className="small">There is no text on this slide, so every client sees exactly this.</p>}
        <ul>{c.lines.map((l, i) => (
          <li key={i}><span className="sp-line">“{l.text}”</span>
            {l.fills_in ? <small className="muted">Fills in by itself for each client.</small> : <>
              <select aria-label={`What “${l.text}” shows`} value={picks[i] ?? ""} onChange={(e) => setPicks({ ...picks, [i]: e.target.value })}>
                <option value="">Same for everyone</option>{WHAT.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
              {picks[i] && <small className="muted">{client} sees “{show(became(l, picks[i]))}”</small>}</>}</li>))}</ul>
        <div className="row"><button disabled={busy} onClick={() => void accept()}>{busy ? "One moment…" : "Use this cover"}</button>
          <button className="secondary" disabled={busy} onClick={() => { setC(null); setErr(""); }}>Choose another file</button></div>
        {err && <p className="error-text small" role="alert">{err}</p>}</div>
    </section>);
}
