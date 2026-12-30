// The parameter flow, read-only: what a run is configured with, what is looked up and computed from it, and where
// every parameter goes (into the SQL as :name, into the report as a field). "Try with" re-works the values for
// another configuration (POST /api/params/resolve, a dry run: nothing but the parameter step runs).
// The rules themselves live in the SQL bindings (`params:`); see docs/PARAMETERS.md.
import { useEffect, useMemo, useState } from "react";
import { type Json, postForm } from "./api";
import { Badge } from "./components";

const COLS = [
  { kind: "configured", title: "Configured", note: "Set by the run (configuration screen, scheduler). Examples are used when the run doesn't give one." },
  { kind: "looked_up", title: "Looked up", note: "Found at run time, from a table (or an API), as of the report date." },
  { kind: "computed", title: "Computed", note: "Worked out from other parameters by a formula." },
] as const;

const ORIGIN: Record<string, string> = { run: "from the run", example: "example value", formula: "formula", lookup: "lookup", missing: "no value" };

export function ParamFlow({ bindings, dataWb, base }: { bindings: string; dataWb: File | null; base?: Record<string, string> }) {
  const [tryWith, setTryWith] = useState<Record<string, string>>({});
  const [res, setRes] = useState<{ params: Json[]; problems: Json[]; ok: boolean } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      const config = Object.fromEntries(Object.entries({ ...base, ...tryWith }).filter(([, v]) => v !== ""));
      postForm("/api/params/resolve", { bindings, params: JSON.stringify(config), data: dataWb ?? undefined })
        .then((r) => { if (live) { setRes(r); setErr(null); } })
        .catch((e) => { if (live) setErr(String((e as Error).message ?? e)); });
    }, 300);
    return () => { live = false; clearTimeout(t); };
  }, [bindings, dataWb, JSON.stringify([base, tryWith])]);

  const params: Json[] = res?.params ?? [];
  const byName = useMemo(() => Object.fromEntries(params.map((p) => [p.name, p])), [params]);
  // hovering a parameter lights up everything it comes from and everything it feeds
  const related = useMemo(() => {
    if (!focus || !byName[focus]) return null;
    const out = new Set<string>([focus]);
    const up = (n: string) => { for (const d of byName[n]?.depends ?? []) if (!out.has(d)) { out.add(d); up(d); } };
    const down = (n: string) => { for (const d of byName[n]?.used_by?.params ?? []) if (!out.has(d)) { out.add(d); down(d); } };
    up(focus); down(focus);
    return out;
  }, [focus, byName]);

  const toSql = params.filter((p) => p.used_by?.sql?.length);
  const toReport = params.flatMap((p) => (p.used_by?.report ?? []).map((f: string) => ({ field: f, p })));
  const configured = params.filter((p) => p.kind === "configured");
  const problems: Json[] = (res?.problems ?? []).filter((p: Json) => p.level === "error");
  const unused: Json[] = (res?.problems ?? []).filter((p: Json) => p.level === "info");

  const card = (p: Json) => (
    <div key={p.name} className={`pf-card ${p.status !== "ok" ? "bad" : ""} ${related ? (related.has(p.name) ? "lit" : "dim") : ""}`}
      onMouseEnter={() => setFocus(p.name)} onMouseLeave={() => setFocus(null)} tabIndex={0} onFocus={() => setFocus(p.name)} onBlur={() => setFocus(null)}
      aria-label={`${p.name}: ${p.value ?? "no value"}`}>
      <div className="pf-name"><code>{p.name}</code>{p.origin && <span className="muted small">{ORIGIN[p.origin] ?? p.origin}</span>}</div>
      <div className="pf-value">{p.status === "ok" ? (p.value === null || p.value === undefined || p.value === "" ? <span className="muted">blank</span> : String(p.value))
        : <span className="error-text small">{p.status === "skipped" ? "not worked out" : "problem"}</span>}</div>
      {p.description && <div className="muted small">{p.description}</div>}
      {p.kind !== "configured" && <code className="pf-how" title={p.sql ? `Runs: ${p.sql}` : p.how}>{p.how}</code>}
      {p.depends?.length > 0 && <div className="small muted">from {p.depends.join(", ")}</div>}
      {p.note && <div className="warn-text small">{p.note}</div>}
      {p.error && <div className="error-text small">{p.error}</div>}
      <div className="pf-uses small">
        {p.used_by?.sql?.length > 0 && <span title={`SQL for: ${p.used_by.sql.join(", ")}`}><Badge tone="info">SQL ×{p.used_by.sql.length}</Badge></span>}
        {p.used_by?.report?.length > 0 && <span title={`Report fields: ${p.used_by.report.join(", ")}`}><Badge tone="good">report</Badge></span>}
      </div>
    </div>
  );

  return (
    <div className="param-flow">
      <p className="muted small">Before any query runs, the run's <b>configured</b> values are turned into every parameter the report needs:
        some are <b>looked up</b> (e.g. the benchmark in force on the report date), some <b>computed</b> (e.g. where the period starts).
        Each then goes <b>into the SQL</b> (as <code>:name</code>), <b>into the report</b> (as a field), or both. Hover a parameter to see what it comes from and what it feeds.
        The rules are in the SQL bindings (<code>params:</code>).</p>

      {configured.length > 0 && (
        <div className="pf-try row small">
          <b>Try with</b>
          {configured.map((p) => {
            const v = tryWith[p.name] ?? "";
            const ph = base?.[p.name] ?? (p.example === null || p.example === undefined ? "" : String(p.example));
            const set = (x: string) => setTryWith({ ...tryWith, [p.name]: x });
            return (
              <label key={p.name} className="inline">{p.name}{" "}
                {Array.isArray(p.input) ? (
                  <select value={v} onChange={(e) => set(e.target.value)} aria-label={`Try ${p.name}`}>
                    <option value="">{ph ? `${ph}${base?.[p.name] ? "" : " (example)"}` : "—"}</option>
                    {p.input.map((o: string) => <option key={o} value={o}>{o}</option>)}
                  </select>
                ) : (
                  <input type={p.input === "date" ? "date" : "text"} value={v} placeholder={ph} onChange={(e) => set(e.target.value)}
                    aria-label={`Try ${p.name}`} style={{ width: p.input === "date" ? 150 : 110 }} />
                )}
              </label>
            );
          })}
          {Object.keys(tryWith).length > 0 && <button className="link" onClick={() => setTryWith({})}>{base?.portfolio_id ? "back to theirs" : "back to examples"}</button>}
          {!dataWb && <span className="muted">Lookups need the data workbook (load the sample or upload one).</span>}
        </div>
      )}

      {err && <div className="banner bad small">{err}</div>}
      {problems.length > 0 && <div className="banner bad small"><b>Doesn't add up</b><ul>{problems.map((p, i) => <li key={i}>{p.message}</li>)}</ul></div>}
      {!params.length && !err && <p className="muted">{res ? "No parameters in these bindings yet." : "Working out the parameters…"}</p>}

      {params.length > 0 && (
        <div className="pf-grid">
          {COLS.map((c) => (
            <div key={c.kind} className="pf-col">
              <h3>{c.title} <span className="muted small">({params.filter((p) => p.kind === c.kind).length})</span></h3>
              <p className="muted small pf-note">{c.note}</p>
              {params.filter((p) => p.kind === c.kind).map(card)}
            </div>
          ))}
          <div className="pf-col pf-out">
            <h3>Goes to</h3>
            <p className="muted small pf-note">Into the SQL as <code>:name</code>, and into the report as a field.</p>
            <div className="pf-dest">
              <b className="small">Into the SQL</b>
              {toSql.length ? toSql.map((p) => (
                <div key={p.name} className={`pf-row small ${related ? (related.has(p.name) ? "lit" : "dim") : ""}`} onMouseEnter={() => setFocus(p.name)} onMouseLeave={() => setFocus(null)}>
                  <code>:{p.name}</code> <span className="muted">→ {p.used_by.sql.join(", ")}</span>
                </div>
              )) : <div className="muted small">none</div>}
            </div>
            <div className="pf-dest">
              <b className="small">Into the report</b>
              {toReport.length ? toReport.map(({ field, p }) => (
                <div key={field} className={`pf-row small ${related ? (related.has(p.name) ? "lit" : "dim") : ""}`} onMouseEnter={() => setFocus(p.name)} onMouseLeave={() => setFocus(null)}>
                  <code>{`{{${field}}}`}</code> <span className="muted">← {p.name}</span>
                </div>
              )) : <div className="muted small">none: add <code>{"field: {param: name}"}</code> under <code>fields:</code></div>}
            </div>
            {unused.length > 0 && <div className="pf-dest"><b className="small">Not used</b>{unused.map((u: Json) => <div key={u.where} className="muted small"><code>{u.where}</code></div>)}</div>}
          </div>
        </div>
      )}
    </div>
  );
}
