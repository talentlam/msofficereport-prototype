// "Production run": what a scheduled run does, with an Excel workbook standing in for the warehouse.
// For each client/portfolio the SQL bindings pull its data, the payload is validated and a deck rendered.
import { useEffect, useState } from "react";
import { b64ToFile, download, getBlob, Json, postForm, PPTX } from "./api";
import { Badge, FilePick, SlideView } from "./components";

export function ProductionRun({ template, manifest, bindings, dataWb, setDataWb, run, shared }: { shared?: string;
  template: File; manifest: Json; bindings: string; dataWb: File | null; setDataWb: (f: File) => void;
  run: <T>(label: string, fn: () => Promise<T>) => Promise<T | undefined>;
}) {
  const [plan, setPlan] = useState<Json[] | null>(null);
  const [param, setParam] = useState("");
  const [chosen, setChosen] = useState<Record<string, boolean>>({});
  const [result, setResult] = useState<Json>(null);
  const [zip, setZip] = useState<Blob | null>(null);
  const [preview, setPreview] = useState<{ name: string; file: Blob; analysis: Json } | null>(null);

  // Find the :parameters in the bindings and the values in the workbook (e.g. every portfolio_id).
  useEffect(() => {
    setPlan(null); setResult(null); setPreview(null);
    if (!bindings.trim()) return;
    run("Reading the data file", async () => {
      const r = await postForm("/api/batch/plan", { bindings, data: dataWb ?? undefined });
      setPlan(r.params);
      const first = r.params.find((p: Json) => p.values.length) ?? r.params[0];
      setParam(first?.name ?? "");
      setChosen(Object.fromEntries((first?.values ?? []).map((v: Json) => [String(v.value), true])));
    });
  }, [bindings, dataWb]); // eslint-disable-line react-hooks/exhaustive-deps

  const p = plan?.find((x) => x.name === param);
  const tables: string[] = (manifest.slots ?? []).filter((s: Json) => s.type === "table").map((s: Json) => s.id);
  const values = (p?.values ?? []).filter((v: Json) => chosen[String(v.value)]).map((v: Json) => v.value);

  async function go() {
    await run(`Rendering ${values.length} deck(s)`, async () => {
      setPreview(null);
      const r = await postForm("/api/batch", {
        template, manifest: JSON.stringify(manifest), bindings, data: dataWb ?? undefined, param, values: JSON.stringify(values), shared,
      });
      setResult(r);
      setZip(r.zip_b64 ? b64ToFile(r.zip_b64, r.filename, "application/zip") : r.download ? await getBlob(r.download) : null);
    });
  }

  async function open(name: string) {
    await run("Opening deck", async () => {
      if (!zip) return;
      const JSZip = (await import("jszip")).default;
      const z = await JSZip.loadAsync(await zip.arrayBuffer()); // bytes, not a Blob: the bundled JSZip has no FileReader path
      const entry = z.file(name) ?? z.file(`failed/${name}`);
      if (!entry) throw new Error(`${name} is not in the batch`);
      const file = new File([await entry.async("uint8array")], name, { type: PPTX });
      const analysis = await postForm("/api/analyze", { template: file, name: manifest.template });
      setPreview({ name, file, analysis });
    });
  }

  if (!bindings.trim()) {
    return (
      <section className="card">
        <h2>Production run</h2>
        <p className="muted">A production run needs SQL bindings: the queries that pull each client's data. Write them in <b>2 · Data → SQL bindings</b> (the sample has them), then come back.</p>
      </section>
    );
  }

  return (
    <section className="card">
      <div className="card-head"><h2>Production run <span className="muted small">(mock)</span></h2></div>
      <p className="small">In production a scheduler runs this template for every client: the <b>SQL bindings</b> pull each client's data from the warehouse, the data is checked against the contract, and a deck is rendered. Here an <b>Excel file stands in for the warehouse</b>: each sheet is a table the queries can read.</p>
      <div className="row">
        <FilePick label={dataWb ? `Data file: ${dataWb.name}` : "Upload data file (.xlsx)"} accept=".xlsx" onFile={setDataWb} />
        <a className="button secondary" href="/api/sample/data.xlsx">Download the sample data file</a>
      </div>
      {plan && plan.length === 0 && <p className="muted small">The bindings don't use any :parameters, so a run renders a single deck.</p>}
      {plan && plan.length > 0 && (<>
        <div className="row small">
          <label className="inline">Render one deck per
            <select value={param} onChange={(e) => {
              setParam(e.target.value);
              const np = plan.find((x) => x.name === e.target.value);
              setChosen(Object.fromEntries((np?.values ?? []).map((v: Json) => [String(v.value), true])));
            }}>{plan.map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}</select>
          </label>
          {p?.source && <span className="muted">values from <code>{p.source}</code> in the data file</span>}
        </div>
        {p && p.values.length > 0 ? (
          <div className="chips">
            {p.values.map((v: Json) => (
              <label key={String(v.value)} className={`chip ${chosen[String(v.value)] ? "on" : ""}`} style={{ borderColor: "var(--accent)" }}>
                <input type="checkbox" checked={!!chosen[String(v.value)]} onChange={(e) => setChosen({ ...chosen, [String(v.value)]: e.target.checked })} />{" "}
                {v.label !== String(v.value) ? <>{v.label} <span className="muted mono">{String(v.value)}</span></> : String(v.value)}
              </label>
            ))}
          </div>
        ) : <p className="muted small">No sheet in the data file has a <code>{param}</code> column to list values from.</p>}
        <div className="row">
          <button disabled={!values.length} onClick={go}>Run for {values.length} {values.length === 1 ? "client" : "clients"}</button>
          {zip && result && <button className="good" onClick={() => download(zip, result.filename)}>Download all (.zip)</button>}
        </div>
      </>)}

      {result && (<>
        <p className="small">{result.ok} rendered{result.failed ? <>, <b>{result.failed} failed</b> (kept apart in the zip's <code>failed/</code> folder, as a scheduler would hold them back)</> : ""}.</p>
        <table className="grid">
          <thead><tr><th>{param}</th><th>Status</th><th>Slides</th><th>Data pulled</th><th>Notes</th><th></th></tr></thead>
          <tbody>{result.runs.map((r: Json) => (
            <tr key={String(r.value)}>
              <td className="mono">{String(r.value)}</td>
              <td>{r.ok ? <Badge tone="good">ready</Badge> : <Badge tone="bad">failed</Badge>}</td>
              <td>{r.slides || ""}</td>
              <td className="small">{r.rows ? tables.filter((t) => t in r.rows).map((t) => `${t}: ${r.rows[t]}`).join(", ") || `${r.queries} queries` : ""}</td>
              <td className="small">{[...r.errors, ...r.warnings].slice(0, 3).join("; ") || (r.notes?.find((n: string) => n.includes("slides")) ?? "")}</td>
              <td>{r.slides > 0 && <button className="link" onClick={() => open(r.filename)}>preview</button>}</td>
            </tr>))}</tbody>
        </table>
      </>)}

      {preview && (
        <div style={{ marginTop: 12 }}>
          <div className="card-head"><h3>{preview.name}</h3><button className="link" onClick={() => setPreview(null)}>close preview</button></div>
          <SlideView slides={preview.analysis.slides} size={preview.analysis.slide_size} compact file={preview.file} />
        </div>
      )}
    </section>
  );
}
