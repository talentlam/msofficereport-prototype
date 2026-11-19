// Step 5: the template library. Saved templates, versions, golden payloads, the regression gate,
// publishing, channels (rollback), client pins and render history. Uses only /api/templates/* endpoints.
import { useEffect, useState } from "react";
import { getBlob, getJson, Json, postForm, PPTX, sendJson } from "./api";
import { Badge } from "./components";

export type Link = { slug: string; version: number; status: string; file: File } | null;
type Run = <T>(label: string, fn: () => Promise<T>) => Promise<T | undefined>;

const verdictTone = (v?: string) => (v === "pass" ? "good" : v === "review" ? "warn" : v === "fail" ? "bad" : "neutral");
const compatTone = (c?: string) => (c === "breaking" ? "bad" : c === "additive" ? "info" : "neutral");
const enc = encodeURIComponent;

export function LibraryStep({ health, template, manifest, payload, link, setLink, open, run }: {
  health: Json; template: File | null; manifest: Json; payload: Json; link: Link; setLink: (l: Link) => void;
  open: (file: File, manifest: Json, link: Link) => Promise<void>; run: Run;
}) {
  const [list, setList] = useState<Json[] | null>(null);
  const [slug, setSlug] = useState<string | null>(link?.slug ?? null);
  const [detail, setDetail] = useState<Json>(null);
  const [selV, setSelV] = useState<number | null>(link?.version ?? null);
  const [version, setVersion] = useState<Json>(null);
  const [renders, setRenders] = useState<Json[]>([]);
  const [name, setName] = useState(manifest?.template ?? "");
  const [goldenName, setGoldenName] = useState(`golden-${new Date().toISOString().slice(0, 10)}`);
  const [approve, setApprove] = useState(false);
  const [pin, setPin] = useState({ client: "", target: "published" });

  const reloadList = () => getJson("/api/templates").then(setList);
  async function reload(s = slug, v = selV) {
    if (!s) return;
    const d = await getJson(`/api/templates/${enc(s)}`);
    setDetail(d);
    setRenders(await getJson(`/api/templates/${enc(s)}/renders?limit=10`));
    const pick = v ?? d.versions[0]?.version ?? null;
    setSelV(pick);
    setVersion(pick ? await getJson(`/api/templates/${enc(s)}/versions/${pick}`) : null);
  }
  useEffect(() => { if (health?.library) reloadList().catch(() => setList([])); }, [health?.library]);
  useEffect(() => { if (slug) run("Loading template", () => reload(slug, selV)); }, [slug]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!health?.library) {
    return (
      <section className="card">
        <h2>Template library</h2>
        <p>Saving templates and versions needs a database, which this deployment doesn't have yet.</p>
        <p className="small muted">Connect a Postgres database to the Vercel project (Storage → Neon or Supabase, which sets <code>DATABASE_URL</code>/<code>POSTGRES_URL</code>) and a Blob store, then redeploy. Locally the library uses SQLite under <code>.otpl/</code> automatically.</p>
      </section>
    );
  }

  const base = slug ? `/api/templates/${enc(slug)}` : "";
  const isDraft = version?.status === "draft";
  const reg = version?.regress;

  return (
    <>
      <section className="card">
        <div className="card-head"><h2>Template library</h2>
          {link && <span className="small muted">Editor is linked to <b>{link.slug} v{link.version}</b> ({link.status})</span>}
        </div>
        <div className="two-col">
          <div>
            <h3>Saved templates</h3>
            {list?.length ? (
              <table className="grid">
                <thead><tr><th>Template</th><th>Versions</th><th>Published</th></tr></thead>
                <tbody>{list.map((t) => (
                  <tr key={t.slug} className={t.slug === slug ? "sel" : ""} onClick={() => { setSelV(null); setSlug(t.slug); }} style={{ cursor: "pointer" }}>
                    <td><b>{t.name}</b><br /><span className="muted small mono">{t.slug}</span></td><td>{t.versions}</td>
                    <td>{t.channels.published ? `v${t.channels.published}` : <span className="muted">none</span>}</td>
                  </tr>))}</tbody>
              </table>
            ) : <p className="muted">No saved templates yet.</p>}
          </div>
          <div>
            <h3>Save the template in the editor</h3>
            {template && manifest ? (
              <div className="form">
                <label>Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Monthly client review" /></label>
                <div className="row">
                  <button disabled={!name.trim()} onClick={() => run("Saving template", async () => {
                    const v = await postForm("/api/templates", { name, template, manifest: JSON.stringify(manifest) });
                    setLink({ slug: v.template, version: v.version, status: v.status, file: template });
                    await reloadList(); setSelV(v.version); setSlug(v.template); await reload(v.template, v.version);
                  })}>Save as new template</button>
                  {link && link.status === "draft" && (
                    <button className="secondary" onClick={() => run("Saving draft", async () => {
                      await sendJson("PUT", `/api/templates/${enc(link.slug)}/versions/${link.version}/manifest`, { manifest });
                      await reload(link.slug, link.version);
                    })}>Save edits to draft v{link.version}</button>
                  )}
                  {link && link.status !== "draft" && (
                    <button className="secondary" onClick={() => run("Creating draft", async () => {
                      const fields: Record<string, string | File> = { base_version: String(link.version), manifest: JSON.stringify(manifest), note: "edited in the UI" };
                      if (template !== link.file) fields.template = template; // a new deck: re-matched against the base
                      const v = await postForm(`/api/templates/${enc(link.slug)}/versions`, fields);
                      setLink({ ...link, version: v.version, status: v.status, file: template });
                      setSlug(link.slug); await reload(link.slug, v.version); await reloadList();
                    })}>Save edits as a new draft of {link.slug}</button>
                  )}
                </div>
                <p className="small muted">The template file is stored once by its hash; versions that only change settings share it.</p>
              </div>
            ) : <p className="muted">Load the sample or upload a deck in step 1 first.</p>}
          </div>
        </div>
      </section>

      {detail && (
        <section className="card">
          <div className="card-head"><h2>{detail.name} <span className="muted small mono">{detail.slug}</span></h2>
            <div className="row small">{Object.entries(detail.channels).map(([c, v]) => <Badge key={c} tone="info">{c} → v{String(v)}</Badge>)}</div>
          </div>
          <table className="grid">
            <thead><tr><th>Version</th><th>Status</th><th>Contract vs parent</th><th>Regression</th><th>Channels</th><th>Note</th><th></th></tr></thead>
            <tbody>{detail.versions.map((v: Json) => (
              <tr key={v.version} className={v.version === selV ? "sel" : ""}>
                <td><button className="link" onClick={() => run("Loading version", () => reload(slug, v.version))}>v{v.version}</button>
                  {v.parent_version && <span className="muted small"> from v{v.parent_version}</span>}</td>
                <td><Badge tone={v.status === "published" ? "good" : "neutral"}>{v.status}</Badge></td>
                <td><Badge tone={compatTone(v.compat)}>{v.compat ?? "?"}</Badge></td>
                <td>{v.regression ? <Badge tone={verdictTone(v.regression)}>{v.regression}</Badge> : <span className="muted">not run</span>}</td>
                <td>{v.channels.join(", ")}</td><td className="small">{v.note}</td>
                <td><div className="row">
                  <button className="secondary" onClick={() => run("Opening version", async () => {
                    const full = await getJson(`${base}/versions/${v.version}`);
                    const blob = await getBlob(`${base}/versions/${v.version}/file`);
                    const file = new File([blob], `${detail.slug}-v${v.version}.pptx`, { type: PPTX });
                    await open(file, full.manifest, { slug: detail.slug, version: v.version, status: v.status, file });
                  })}>Open in editor</button>
                  {v.status === "published" && !v.channels.includes("published") && (
                    <button className="secondary" onClick={() => run("Moving channel", async () => {
                      await sendJson("PUT", `${base}/channels/published`, { version: v.version }); await reload();
                    })}>Make published</button>
                  )}
                </div></td>
              </tr>))}</tbody>
          </table>

          {version && (<>
            <h3>v{version.version}: {isDraft ? "draft" : "published (frozen)"}</h3>
            {version.compat?.changes?.length > 0 && (
              <p className="small">Contract changes vs v{version.parent_version}: {version.compat.changes.map((c: Json) => `${c.path} ${c.change}`).join(" · ")}</p>
            )}
            {Object.keys(version.migrations ?? {}).length > 0 && (
              <p className="small">Migrations (old payloads keep working): {Object.entries(version.migrations).map(([a, b]) => `${a} → ${b}`).join(", ")}</p>
            )}
            {isDraft && (
              <div className="row">
                <button onClick={() => run("Running regression", async () => {
                  await sendJson("POST", `${base}/versions/${version.version}/regress`, {}); await reload();
                })} disabled={!detail.golden.length}>Run regression on {detail.golden.length} golden payload{detail.golden.length === 1 ? "" : "s"}</button>
                {reg?.verdict === "review" && !version.regress_stale && (
                  <label className="inline small"><input type="checkbox" checked={approve} onChange={(e) => setApprove(e.target.checked)} /> I reviewed the changes</label>
                )}
                <button className="good" disabled={!reg || version.regress_stale || reg.verdict === "fail" || (reg.verdict === "review" && !approve)}
                  onClick={() => run("Publishing", async () => {
                    await sendJson("POST", `${base}/versions/${version.version}/publish`, { approve_review: approve });
                    setApprove(false); if (link?.slug === slug && link.version === version.version) setLink({ ...link, status: "published" });
                    await reload(); await reloadList();
                  })}>Publish v{version.version}</button>
              </div>
            )}
            {reg && (
              <div className={`banner ${version.regress_stale ? "info" : reg.verdict === "pass" ? "good" : reg.verdict === "review" ? "info" : "bad"}`}>
                <b>Regression: {reg.verdict}</b>{reg.baseline ? ` vs v${reg.baseline}` : " (first version: renders and validates every golden payload)"}
                {version.regress_stale && " · stale: the draft or golden payloads changed since, run it again"}
                {reg.reasons?.length > 0 && <ul className="small">{reg.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul>}
                <table className="grid small">
                  <thead><tr><th>Golden payload</th><th>Slides</th><th>Layout changes</th><th>Open XML</th><th>Contract errors</th></tr></thead>
                  <tbody>{reg.runs.map((r: Json) => (
                    <tr key={r.golden}><td>{r.golden}</td><td>{r.base ? `${r.base.slides} → ` : ""}{r.candidate.slides}</td>
                      <td>{r.changes.length ? r.changes.map((c: Json) => `${c.kind} ${c.slot ?? ""}`).join(", ") : "none"}</td>
                      <td>{r.ooxml ? (r.ooxml.valid ? "valid" : `${r.ooxml.errors.length} issue(s)`) : ""}</td>
                      <td>{r.validation_errors.length || "none"}</td></tr>))}</tbody>
                </table>
              </div>
            )}
          </>)}

          <div className="two-col">
            <div>
              <h3>Golden payloads</h3>
              <p className="small muted">Saved test data. Every new version is rendered against all of them before it can be published.</p>
              <table className="grid small"><tbody>{detail.golden.map((g: Json) => (
                <tr key={g.name}><td>{g.name}</td><td className="muted">{g.source}</td>
                  <td><button className="link" onClick={() => run("Removing", async () => { await sendJson("DELETE", `${base}/golden/${enc(g.name)}`); await reload(); })}>remove</button></td></tr>))}
              </tbody></table>
              <div className="row">
                <input value={goldenName} onChange={(e) => setGoldenName(e.target.value)} aria-label="Golden payload name" />
                <button className="secondary" disabled={!payload} onClick={() => run("Saving golden payload", async () => {
                  await sendJson("PUT", `${base}/golden/${enc(goldenName)}`, { payload }); await reload();
                })}>Add the current payload</button>
              </div>
              {!payload && <p className="small muted">Load or generate a payload in step 2 first.</p>}
            </div>
            <div>
              <h3>Client pins</h3>
              <p className="small muted">A client follows a channel (default <code>published</code>) or stays on one version.</p>
              <table className="grid small"><tbody>{detail.clients.map((c: Json) => (
                <tr key={c.client_key}><td>{c.client_key}</td><td>{c.version ? `pinned to v${c.version}` : `follows ${c.channel}`}</td>
                  <td><button className="link" onClick={() => run("Removing pin", async () => { await sendJson("DELETE", `${base}/clients/${enc(c.client_key)}`); await reload(); })}>remove</button></td></tr>))}
              </tbody></table>
              <div className="row">
                <input placeholder="client key, e.g. ACME" value={pin.client} onChange={(e) => setPin({ ...pin, client: e.target.value })} aria-label="Client key" />
                <select value={pin.target} onChange={(e) => setPin({ ...pin, target: e.target.value })} aria-label="Pin target">
                  {[...new Set(["published", ...Object.keys(detail.channels)])].map((c) => <option key={c} value={c}>follow {c}</option>)}
                  {detail.versions.filter((v: Json) => v.status === "published").map((v: Json) => <option key={v.version} value={`v${v.version}`}>pin v{v.version}</option>)}
                </select>
                <button className="secondary" disabled={!pin.client.trim()} onClick={() => run("Saving pin", async () => {
                  const body = pin.target.startsWith("v") && /^v\d+$/.test(pin.target) ? { version: Number(pin.target.slice(1)) } : { channel: pin.target };
                  await sendJson("PUT", `${base}/clients/${enc(pin.client.trim())}`, body); setPin({ ...pin, client: "" }); await reload();
                })}>Save pin</button>
              </div>
            </div>
          </div>

          <div className="card-head"><h3>Recent renders</h3>
            <div className="row">
              <button className="secondary" disabled={!payload || !Object.keys(detail.channels).length} onClick={() => run("Rendering", async () => {
                const body: Json = { payload };
                if (pin.client.trim()) body.client = pin.client.trim();
                const res = await fetch(`${base}/render?format=pptx`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
                if (!res.ok) throw new Error(`${res.status}: ${(await res.json().catch(() => ({}))).detail ?? res.statusText}`);
                const v = res.headers.get("X-Template-Version");
                const { download } = await import("./api");
                download(await res.blob(), `${detail.slug}-v${v}.pptx`);
                await reload();
              })}>Render the current payload{pin.client.trim() ? ` for ${pin.client.trim()}` : " (published)"}</button>
            </div>
          </div>
          {renders.length ? (
            <table className="grid small">
              <thead><tr><th>When</th><th>Version</th><th>Resolved by</th><th>OK</th><th>Slides</th><th>Payload hash</th></tr></thead>
              <tbody>{renders.map((r) => (
                <tr key={r.id}><td>{new Date(r.created_at).toLocaleString()}</td><td>v{r.version}</td><td>{r.resolved_by}</td>
                  <td>{r.ok ? <Badge tone="good">ok</Badge> : <Badge tone="bad">errors</Badge>}</td><td>{r.slides_out}</td><td className="mono">{r.payload_sha.slice(0, 10)}</td></tr>))}</tbody>
            </table>
          ) : <p className="muted small">No renders through the library yet (POST {base}/render with a payload; it uses the client's pin or the published channel).</p>}
        </section>
      )}
    </>
  );
}
