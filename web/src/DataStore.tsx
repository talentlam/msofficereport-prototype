/** The data store: the tables every report is filled from, in either workspace. Only to look at; a firm connects its own. */
import { useEffect, useState } from "react";
import { getJson } from "./api";
import { Badge } from "./components";

type Table = { name: string; about: string; columns: { name: string; type: string }[]; rows: number; sample: string[][] };

export function DataStoreStep() {
  const [got, setGot] = useState<{ kind: string; tables: Table[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { getJson("/api/store").then(setGot).catch((e) => setErr(String(e.message ?? e))); }, []);
  const ql = q.trim().toLowerCase();
  const shown = (got?.tables ?? []).filter((t) => !ql || [t.name, t.about, ...t.columns.map((c) => c.name)].some((x) => x.toLowerCase().includes(ql)));
  return (
    <section className="card">
      <h2>Data store</h2>
      <p className="muted gj-lede">Every report is filled from here, in your own workspace and in the demo firm. A report asks for its data with SQL; when you upload one, its figures are looked up here.</p>
      <p className="small"><Badge tone="good">Connected</Badge> {got?.kind ?? "…"}. <span className="muted">A firm puts its own in its place: Snowflake, Databricks, Postgres or another that speaks SQL. In this prototype only the built-in one is connected.</span></p>
      {err && <p className="error-text small">{err}</p>}
      {!got ? !err && <p className="muted">Reading the tables…</p> : <>
        <div className="row small"><input type="search" className="rc-find" aria-label="Find a table or column" placeholder="Find a table or column" value={q} onChange={(e) => setQ(e.target.value)} />
          <span className="muted">{shown.length} of {got.tables.length} tables</span><a className="button secondary small" href="/api/store/file">Download as Excel</a></div>
        <ul className="ds-tables">{shown.map((t) => (<li key={t.name}><button className="ds-head" aria-expanded={open === t.name} onClick={() => setOpen(open === t.name ? "" : t.name)}><b>{t.name}</b><span>{t.about}</span><small className="muted">{t.rows.toLocaleString("en-US")} rows · {t.columns.length} columns</small></button>
          {open === t.name && <div className="ds-rows"><table className="grid"><thead><tr>{t.columns.map((c) => <th key={c.name}>{c.name}<small> {c.type}</small></th>)}</tr></thead><tbody>{t.sample.map((r, i) => <tr key={i}>{r.map((v, k) => <td key={k}>{v}</td>)}</tr>)}</tbody></table>{t.rows > t.sample.length && <p className="muted small">The first {t.sample.length} rows.</p>}</div>}</li>))}</ul></>}
    </section>
  );
}
