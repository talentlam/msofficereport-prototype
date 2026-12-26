// Renders the deck a moment after the data (or the manifest) stops changing, so you see each edit on the slides.
import { useEffect, useRef, useState } from "react";
import { b64ToFile, Json, postForm, PPTX } from "./api";
import { Badge, SlideView } from "./components";

export function LivePreview({ template, manifest, payload, shared }: { shared?: string; template: File; manifest: Json; payload: Json }) {
  const [on, setOn] = useState(true);
  const [state, setState] = useState<{ busy: boolean; result: Json; file: Blob | null; error: string | null }>({ busy: false, result: null, file: null, error: null });
  const seq = useRef(0);

  useEffect(() => {
    if (!on || !payload) return;
    const id = ++seq.current;
    const t = setTimeout(async () => {
      setState((s) => ({ ...s, busy: true }));
      try {
        const r = await postForm("/api/render", { template, manifest: JSON.stringify(manifest), payload: JSON.stringify(payload), shared });
        if (id !== seq.current) return; // a newer edit is already on its way
        let file: Blob | null = null;
        if (r.file_b64) file = b64ToFile(r.file_b64, r.filename, PPTX);
        else if (r.download) { const res = await fetch(r.download); file = res.ok ? await res.blob() : null; }
        setState({ busy: false, result: r, file, error: null });
      } catch (e) {
        if (id === seq.current) setState((s) => ({ ...s, busy: false, error: String((e as Error).message ?? e) }));
      }
    }, 900);
    return () => clearTimeout(t);
  }, [on, template, manifest, payload, shared]);

  const rep = state.result?.report;
  const errors = rep?.findings?.filter((f: Json) => f.level === "error") ?? [];
  const warnings = rep?.findings?.filter((f: Json) => f.level === "warning") ?? [];
  return (
    <section className="card live-preview">
      <div className="card-head">
        <h2>Live preview</h2>
        <div className="row small">
          {state.busy && <span className="muted">updating…</span>}
          {rep && <Badge tone={rep.ok ? "good" : "bad"}>{rep.ok ? `${rep.slides_out} slides` : `${errors.length} error(s)`}</Badge>}
          {warnings.length > 0 && <Badge tone="warn">{warnings.length} warning(s)</Badge>}
          <label className="inline"><input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} /> auto-update</label>
        </div>
      </div>
      {!payload && <p className="muted">Fill in some data to see the deck.</p>}
      {state.error && <div className="banner bad small"><pre>{state.error}</pre></div>}
      {(errors.length > 0 || warnings.length > 0) && (
        <details className="small" open={errors.length > 0}>
          <summary>{errors.length ? "What needs fixing" : "Warnings"}</summary>
          <ul>{[...errors, ...warnings].slice(0, 12).map((f: Json, i: number) => <li key={i}><b>{f.slot ?? f.code}</b>: {f.message}</li>)}</ul>
        </details>
      )}
      {state.result?.preview && (
        <SlideView slides={state.result.preview.slides} size={state.result.preview.slide_size} compact file={state.file} />
      )}
    </section>
  );
}
