// Data catalog: every data point the reports use, and what changing it would touch.
//   data model column -> report fields -> templates (live / draft / open here) -> slides and components, and how
// Built by POST /api/catalog from the template library plus the template open in the editor.
import { Fragment, useEffect, useMemo, useState } from "react";
import { call, download, type Json, postJson } from "./api";
import { Badge } from "./components";
import { TYPE_LABEL } from "./FieldInfo";

const LEVEL: Record<string, [string, "bad" | "warn" | "info" | "neutral", string]> = {
  breaking: ["breaks a report", "bad", "Shown in a required place: removing or renaming it stops the deck being made"],
  shown: ["shown", "warn", "Shown in an optional place: removing it leaves that part empty"],
  structure: ["changes slides", "warn", "Decides whether a slide appears or how often it repeats"],
  visual: ["changes the look", "info", "Used by a format, highlighting rule or merge"],
};

export function CatalogStep({ manifest, analysis, bindings, name, setManifest, run }: {
  manifest: Json; analysis: Json; bindings: string; name?: string; setManifest: (m: Json) => void;
  run: (label: string, fn: () => Promise<void>) => Promise<unknown>;
}) {
  const [cat, setCat] = useState<Json>(null);
  const [view, setView] = useState<"source" | "field">("source");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const body = useMemo(() => ({ manifest: manifest ?? null, analysis: analysis ?? null, bindings: bindings || null, name: name ?? null }), [manifest, analysis, bindings, name]);
  const load = () => postJson("/api/catalog", body).then((c) => { setCat(c); setErr(null); }).catch((e) => setErr(String(e.message ?? e)));
  useEffect(() => { load(); }, [body]); // eslint-disable-line react-hooks/exhaustive-deps

  const points: Json[] = (view === "source" ? cat?.sources : cat?.fields) ?? [];
  const ql = q.trim().toLowerCase();
  const shown = ql ? points.filter((p) => p.key.toLowerCase().includes(ql) || p.fields.some((f: string) => f.toLowerCase().includes(ql))
    || (p.description ?? "").toLowerCase().includes(ql) || p.templates.some((t: string) => t.toLowerCase().includes(ql))) : points;

  // fields of the open template whose source is only suggested: record them so they travel with the template
  const pending = useMemo(() => {
    const out: Record<string, string[]> = {};
    for (const f of cat?.fields ?? []) for (const r of f.used_by) {
      if (r.status === "open in the editor" && r.source_suggested && r.sources?.length) out[r.field] = r.sources;
    }
    return out;
  }, [cat]);

  return (
    <div className="stack">
      <section className="card">
        <h2>Data catalog</h2>
        <p className="muted">Every data point the reports use, and what changing it would touch: which templates (live, draft, or open here), slides and components, and how each one uses it. Search for the column or field that's changing.</p>
        {err && <p className="error-text small">{err}</p>}
        {cat?.note && <p className="muted small">{cat.note}</p>}
        <div className="row small wrap">
          <div className="segmented" role="group" aria-label="Look up by">
            <button className={view === "source" ? "on" : ""} onClick={() => setView("source")}>Data model columns ({cat?.sources?.length ?? 0})</button>
            <button className={view === "field" ? "on" : ""} onClick={() => setView("field")}>Report fields ({cat?.fields?.length ?? 0})</button>
          </div>
          <input className="catalog-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search, e.g. market_value or holdings" aria-label="Search the catalog" />
          <button className="secondary" onClick={() => run("Building the catalog", async () => { await load(); })}>↻ Refresh</button>
          <button className="secondary" onClick={() => run("Exporting", async () => {
            const res = await call("/api/catalog?format=csv", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
            download(await res.blob(), "data-catalog.csv");
          })}>Download (.csv)</button>
        </div>
        <p className="small muted">Templates covered: {(cat?.templates ?? []).map((t: Json) => `${t.name} v${t.version} (${t.status})`).join(" · ") || "none yet"}.</p>
        {cat?.unmapped?.length > 0 && (
          <p className="small"><b>{cat.unmapped.length} field{cat.unmapped.length === 1 ? "" : "s"}</b> have no data model column yet
            ({cat.unmapped.slice(0, 6).join(", ")}{cat.unmapped.length > 6 ? "…" : ""}): they're parameters (supplied each run) or fixed values. Record where they come from under
            <b> 2 · Data → Field by field → about… → Comes from</b>, so the catalog can trace them.</p>
        )}
        {Object.keys(pending).length > 0 && manifest && (
          <p className="small">Sources for {Object.keys(pending).length} field(s) of the open template are worked out from its SQL rules.
            <button className="link small" onClick={() => {
              const fields = { ...(manifest.fields ?? {}) };
              for (const [k, v] of Object.entries(pending)) fields[k] = { ...(fields[k] ?? {}), source: v };
              setManifest({ ...manifest, fields });
            }}>Record them with the template</button> <span className="muted">(so the catalog still knows them once it's saved to the library, without the rules)</span></p>
        )}
      </section>

      <section className="card">
        <table className="grid catalog">
          <thead><tr><th>{view === "source" ? "Data model column" : "Report field"}</th><th>Type · what it is</th><th>{view === "source" ? "Report fields" : "Comes from"}</th><th>Used in</th><th>If it changes</th></tr></thead>
          <tbody>
            {shown.map((p: Json) => {
              const lv = LEVEL[p.level] ?? LEVEL.shown;
              return (
                <Fragment key={p.key}>
                  <tr className="catalog-row" onClick={() => setOpen(open === p.key ? null : p.key)}>
                    <td><code>{p.key}</code></td>
                    <td className="small">{p.type ? <Badge tone="neutral">{TYPE_LABEL[p.type] ?? p.type}</Badge> : null} {p.description}</td>
                    <td className="small mono">{view === "source" ? p.fields.join(", ") : [...new Set(p.used_by.flatMap((r: Json) => r.sources))].join(", ") || <span className="muted">not recorded</span>}</td>
                    <td className="small">{p.templates.length} template{p.templates.length === 1 ? "" : "s"} · {p.components} use{p.components === 1 ? "" : "s"}</td>
                    <td><span title={lv[2]}><Badge tone={lv[1]}>{lv[0]}</Badge></span> <button className="link small">{open === p.key ? "hide" : "details"}</button></td>
                  </tr>
                  {open === p.key && (
                    <tr><td colSpan={5}><Impact point={p} /></td></tr>
                  )}
                </Fragment>
              );
            })}
            {!shown.length && <tr><td colSpan={5} className="muted small">{cat ? "Nothing matches." : "Building the catalog…"}</td></tr>}
          </tbody>
        </table>
      </section>
    </div>
  );
}

/** Templates -> version and status -> slide, component and how it's used. */
function Impact({ point }: { point: Json }) {
  const byTemplate: Record<string, Json[]> = {};
  for (const r of point.used_by) (byTemplate[`${r.name}|${r.version}|${r.status}`] ??= []).push(r);
  return (
    <div className="impact-tree">
      {Object.entries(byTemplate).map(([k, rows]) => {
        const [name, version, status] = k.split("|");
        return (
          <div key={k} className="impact-template">
            <b>{name}</b> <span className="muted small">v{version} · {status}</span>
            <table className="grid compact">
              <tbody>{rows.flatMap((r: Json) => r.uses.map((u: Json, i: number) => (
                <tr key={`${r.field}-${i}`}>
                  <td className="small">{u.slide ? `slide ${u.slide}` : ""}</td>
                  <td className="small">{u.component}</td>
                  <td className="small"><code>{r.field}</code></td>
                  <td className="small">{u.how}{u.detail ? ` · ${u.detail}` : ""}</td>
                  <td><Badge tone={(LEVEL[u.level] ?? LEVEL.shown)[1]}>{(LEVEL[u.level] ?? LEVEL.shown)[0]}</Badge></td>
                </tr>
              )))}</tbody>
            </table>
          </div>
        );
      })}
    </div>
  );
}
