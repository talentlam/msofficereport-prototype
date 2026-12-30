// The data journey: one page for the whole pipeline a run goes through, left to right.
//   1 run settings -> 2 enrichment (looked up / computed parameters, in rounds) -> 3 queries -> 4 report data (JSON) -> 5 render
// Click anything to trace it: where it comes from (back to the run settings) and what it ends up in. Change a run
// setting to see the whole journey for another run. The rules live in the SQL bindings; this page only reads them
// (POST /api/journey is a dry run), except "Render", which runs the pipeline for real (POST /api/run).
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { b64ToFile, download, type Json, postForm, postJson, PPTX } from "./api";
import { Badge } from "./components";
import { type Choice, keepTried, runSettings } from "./clientModel";
import type { Client } from "./sharedModel";
import { brief, columnOf, columns, connected, how, type JEdge, type JNode, slideList, traceThrough, widgetsFrom } from "./journeyModel";

type Tab = "form" | "map" | "params" | "json" | "excel" | "pull" | "journey";

const SOURCE: Record<string, { label: string; tone: "info" | "good" | "warn" | "neutral" }> = {
  query: { label: "query", tone: "info" }, parameter: { label: "parameter", tone: "good" },
  fixed: { label: "fixed", tone: "warn" }, template: { label: "template", tone: "neutral" }, form: { label: "typed in the Form", tone: "neutral" },
};

const STEP_NO: Record<string, number> = { settings: 1, enrich: 2, queries: 3, report: 4, slides: 5, render: 6 };

function colTitle(c: string): { n: number; title: string; note: string } {
  if (c === "settings") return { n: 1, title: "Run settings", note: "Given by the configuration screen or the scheduler. Try others here." };
  if (c === "queries") return { n: 3, title: "Queries", note: "SQL that returns tables and values, with parameters as :name." };
  if (c === "report") return { n: 4, title: "Data contract (JSON)", note: "The fields the template needs. Each is filled by name from:" };
  if (c === "slides") return { n: 5, title: "On the slides", note: "The widgets that show each field: the template's side of the mapping." };
  const r = Number(c.split("-")[1]);
  return { n: 2, title: `Enrichment, round ${r}`, note: r === 1 ? "Looked up or computed from the run settings." : `Looked up or computed using round ${r - 1}.` };
}

function getPath(obj: Json, path: string): Json {
  let v = obj;
  for (const k of path.split(".")) { if (v === null || typeof v !== "object") return undefined; v = v[k]; }
  return v;
}

/** The shared pages follow the client the run is set up for. */
function forRun(shared: string | undefined, config: Record<string, unknown>): string | undefined {
  if (!shared) return undefined;
  const s = JSON.parse(shared), id = config.portfolio_id;
  return typeof id === "string" && id && s.client?.id !== id && s.client?.like !== id ? JSON.stringify({ ...s, client: id }) : shared;
}

export function Journey({ shared, manifest, template, bindings, setBindings, dataWb, payload, setPayload, analysis, goTo, client, slug, keep, toClient }: {
  shared?: string; manifest: Json; template: File | null; bindings: string; setBindings: (b: string) => void; dataWb: File | null; payload: Json;
  setPayload: (p: Json) => void; analysis: Json; goTo: (t: Tab) => void;
  client?: Client | null; slug?: string; /** keep what was tried as this client's own settings */ keep?: (s: Choice) => void; toClient?: () => void;
}) {
  const [settings, setSettings] = useState<Record<string, string>>({});
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [rendered, setRendered] = useState<Json>(null);
  const [renderErr, setRenderErr] = useState<string | null>(null);

  // the run is the client's: their portfolio and choices, until something else is tried here
  const theirs = useMemo(() => runSettings(client, slug), [client, slug]);
  useEffect(() => { setSettings({}); }, [client?.id, JSON.stringify(client?.settings)]);
  const config = useMemo(() => Object.fromEntries(Object.entries({ ...theirs, ...settings }).filter(([, v]) => v !== "")), [theirs, settings]);
  useEffect(() => {
    let live = true;
    setBusy(true);
    const t = setTimeout(() => {
      postForm("/api/journey", { manifest: JSON.stringify(manifest), bindings, params: JSON.stringify(config), payload: JSON.stringify(payload ?? {}), data: dataWb ?? undefined })
        .then((r) => { if (live) { setRes(r); setErr(null); } })
        .catch((e) => { if (live) setErr(String((e as Error).message ?? e)); })
        .finally(() => { if (live) setBusy(false); });
    }, 300);
    return () => { live = false; clearTimeout(t); };
  }, [JSON.stringify(manifest), bindings, dataWb, JSON.stringify(config), JSON.stringify(payload)]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setRendered(null); setRenderErr(null); }, [JSON.stringify(config), bindings, dataWb]);

  // the pipeline's nodes (server) plus the template's widgets (from the deck's analysis, in the browser)
  const { nodes, edges } = useMemo(() => {
    const n: JNode[] = res?.nodes ?? [], e: JEdge[] = res?.edges ?? [];
    const w = widgetsFrom(analysis, new Set(n.filter((x) => x.type === "field").map((x) => x.name)));
    return { nodes: [...n, ...w.nodes], edges: [...e, ...w.edges] };
  }, [res, analysis]);
  const rounds: number = res?.rounds ?? 0;
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const active = selected ?? hover; // a pinned selection wins over the mouse
  const lit = useMemo(() => (active && byId.has(active) ? connected(edges, active).all : null), [active, edges, byId]);
  const cols = columns(rounds);

  // ---- connector lines between the cards (only where the target column sits to the right)
  const board = useRef<HTMLDivElement>(null);
  const els = useRef(new Map<string, HTMLElement>());
  const [lines, setLines] = useState<{ key: string; d: string; from: string; to: string }[]>([]);
  const layout = useCallback(() => {
    const b = board.current;
    if (!b) return;
    const box = b.getBoundingClientRect();
    const out: { key: string; d: string; from: string; to: string }[] = [];
    for (const e of edges) {
      const a = els.current.get(e.from), z = els.current.get(e.to);
      if (!a || !z || !a.offsetParent || !z.offsetParent) continue;
      const ra = a.getBoundingClientRect(), rz = z.getBoundingClientRect();
      const x1 = ra.right - box.left, y1 = ra.top + ra.height / 2 - box.top, x2 = rz.left - box.left, y2 = rz.top + rz.height / 2 - box.top;
      if (x2 - x1 < 8) continue; // stacked columns (narrow screens): no lines
      const c = Math.max(24, (x2 - x1) / 2);
      out.push({ key: `${e.from}>${e.to}`, from: e.from, to: e.to, d: `M${x1},${y1} C${x1 + c},${y1} ${x2 - c},${y2} ${x2},${y2}` });
    }
    setLines(out);
  }, [edges]);
  useLayoutEffect(layout, [layout, res, selected]);
  useEffect(() => {
    const b = board.current;
    if (!b || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => layout());
    ro.observe(b);
    return () => ro.disconnect();
  }, [layout]);
  const ref = (id: string) => (el: HTMLElement | null) => { if (el) els.current.set(id, el); else els.current.delete(id); };

  const pick = (id: string) => setSelected(selected === id ? null : id);
  const cls = (n: JNode) => `jr-node jr-${n.type} ${n.status === "error" || n.status === "skipped" || n.status === "missing" ? "bad" : ""} ${lit ? (lit.has(n.id) ? "lit" : "dim") : ""} ${selected === n.id ? "sel" : ""}`;
  const events = (n: JNode) => ({
    onMouseEnter: () => setHover(n.id), onMouseLeave: () => setHover(null), onClick: () => pick(n.id),
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(n.id); } },
    tabIndex: 0, role: "button", "aria-pressed": selected === n.id,
  });

  const setting = (n: JNode) => {
    const ph = n.example === null || n.example === undefined ? "" : String(n.example);
    const v = settings[n.name] ?? theirs[n.name] ?? (n.value === null || n.value === undefined ? "" : String(n.value));
    const set = (x: string) => setSettings({ ...settings, [n.name]: x });
    const stop = { onClick: (e: React.MouseEvent) => e.stopPropagation(), onKeyDown: (e: React.KeyboardEvent) => e.stopPropagation() };
    if (n.options?.length && n.round! > 0) return (
      <select value={settings[n.name] || theirs[n.name] || String(n.value ?? "")} onChange={(e) => set(e.target.value)} aria-label={`Run setting ${n.name}`} {...stop}>
        {!(settings[n.name] || theirs[n.name] || n.value) && <option value="">not set up</option>}
        {n.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    );
    if (Array.isArray(n.input)) return (
      <select value={v} onChange={(e) => set(e.target.value)} aria-label={`Run setting ${n.name}`} {...stop}>
        {!ph && <option value="">—</option>}
        {(n.input as string[]).map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
    return <input type={n.input === "date" ? "date" : "text"} value={v} placeholder={ph} onChange={(e) => set(e.target.value)} aria-label={`Run setting ${n.name}`} {...stop} />;
  };

  const params = nodes.filter((x) => x.type === "param").map((x) => x.name);
  const issueOf = (n: JNode) => n.mapping?.issue || n.mapping?.columns?.some((c) => c.issue);
  const remap = async (body: Json) => {
    try { setBindings((await postJson("/api/bindings/map", { bindings, ...body })).bindings); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const stop = { onClick: (e: React.MouseEvent) => e.stopPropagation(), onKeyDown: (e: React.KeyboardEvent) => e.stopPropagation() };

  /** One line: where this contract field's value comes from, name by name. */
  const MappingLine = ({ n }: { n: JNode }) => {
    const m = n.mapping;
    if (!m) return null;
    const q = m.query;
    if (m.from === "parameter") return <div className="jr-map">← parameter <code>{m.param}</code></div>;
    if (m.from !== "query") return <div className="jr-map muted">{m.how}</div>;
    if (m.how === "missing") return <div className="jr-map issue">⚠ {m.issue}</div>;
    if (m.how === "columns") {
      const bad = m.columns!.filter((c) => c.issue).length;
      return <div className={`jr-map ${bad ? "issue" : ""}`}>← <code>{q}</code> · {m.columns!.length - bad} of {m.columns!.length} columns match{bad ? ` (⚠ ${bad} don't)` : ""}</div>;
    }
    if (m.how === "shaped") return <div className="jr-map">← <code>{q}</code> <span className="muted">({n.kind === "chart" ? "its columns arranged into the chart's categories and series by the binding" : "its rows arranged into the table by the binding"})</span></div>;
    if (m.how === "not run") return <div className="jr-map muted">← <code>{q}</code> (didn't run)</div>;
    return <div className={`jr-map ${m.issue ? "issue" : ""}`}>← <code>{m.column}</code> of <code>{q}</code> <span className={`jr-how-chip ${m.how === "mapped" ? "mapped" : ""}`}>{m.how}</span>{m.issue && <> ⚠ {m.issue}</>}</div>;
  };

  /** Fix a name that doesn't match: pick the query column (or a parameter) that fills the field. */
  const MappingEdit = ({ n }: { n: JNode }) => {
    const m = n.mapping;
    const q = m?.query ? byId.get(`q:${m.query}`) : null;
    const cols = q?.columns ?? [];
    if (!m || m.from !== "query" || !cols.length) return null;
    if (m.how === "columns") return (
      <div className="jr-edit" {...stop}>
        <div className="small muted">Table column ← query column</div>
        {m.columns!.map((c) => (
          <label key={c.name} className={`jr-edit-row ${c.issue ? "issue" : ""}`}><code>{c.name}</code> ←
            <select value={c.column ?? ""} aria-label={`Fill ${n.name} column ${c.name} from`}
              onChange={(e) => remap({ path: n.name, table_column: c.name, column: e.target.value, columns: m.columns!.map((x) => x.name) })}>
              {!c.column && <option value="">choose a column…</option>}
              {cols.map((x) => <option key={x} value={x}>{x}</option>)}
            </select></label>
        ))}
      </div>
    );
    if (n.rule?.field === n.name) return null; // a whole-query value: its first column, change the SQL to change it
    const cur = m.how === "missing" ? "" : m.column ?? "";
    return (
      <label className={`jr-edit-one jr-edit-row ${m.issue ? "issue" : ""}`} {...stop}>Fill from
        <select value={cur} aria-label={`Fill ${n.name} from`} onChange={(e) => {
          const v = e.target.value;
          remap(v.startsWith("param:") ? { path: n.name, param: v.slice(6) } : { path: n.name, column: v });
        }}>
          {!cur && <option value="">choose a column…</option>}
          <optgroup label={`Columns of the ${m.query} query`}>{cols.map((x) => <option key={x} value={x}>{x}</option>)}</optgroup>
          <optgroup label="Parameters">{params.map((x) => <option key={x} value={`param:${x}`}>{x}</option>)}</optgroup>
        </select></label>
    );
  };

  /** A query's columns and the contract fields they fill (the data's side of the mapping). */
  const QueryMap = ({ n }: { n: JNode }) => {
    const into = new Map<string, string[]>();
    for (const f of nodes) {
      if (f.type !== "field" || f.mapping?.query !== n.name) continue;
      if (f.mapping.column) into.set(f.mapping.column.toLowerCase(), [...(into.get(f.mapping.column.toLowerCase()) ?? []), f.name]);
      for (const c of f.mapping.columns ?? []) if (c.column) into.set(c.column.toLowerCase(), [...(into.get(c.column.toLowerCase()) ?? []), `${f.name} · ${c.name}`]);
      if (f.mapping.how === "shaped") for (const c of n.columns ?? []) into.set(c.toLowerCase(), [...(into.get(c.toLowerCase()) ?? []), f.name]);
    }
    return (
      <table className="jr-qmap small"><thead><tr><th>Query column</th><th /><th>Contract field</th></tr></thead><tbody>
        {(n.columns ?? []).map((c) => {
          const to = into.get(c.toLowerCase());
          return <tr key={c}><td><code>{c}</code></td><td>→</td><td>{to ? to.map((x) => <code key={x} className="jr-chip">{x}</code>) : <span className="muted">{(n.unused ?? []).includes(c) ? "not used" : "row kind / sorting"}</span>}</td></tr>;
        })}
      </tbody></table>
    );
  };

  const card = (n: JNode) => {
    if (n.type === "param") return (
      <div key={n.id} ref={ref(n.id)} className={cls(n)} {...events(n)}>
        <div className="jr-head"><code>{n.name}</code><span className="jr-how">{how(n)}</span></div>
        {(n.round === 0 && n.input !== undefined) || (n.options?.length && n.round! > 0 && client)
          ? <div className="jr-input">{setting(n)}</div>
          : <div className="jr-value">{n.status === "ok" ? brief(n) : <span className="error-text">{n.status === "skipped" ? "not worked out" : "problem"}</span>}</div>}
        {n.description && <div className="muted small jr-desc">{n.description}</div>}
        {n.round! > 0 && <div className="small muted">{n.origin === "chosen" ? <>chosen for {client?.name ?? "this run"}{settings[n.name] === undefined ? "" : " (trying)"}, not looked up</> : <>from {(n.depends ?? []).join(", ")}</>}</div>}
        {selected === n.id && n.round! > 0 && <code className="jr-code" title={n.sql}>{n.sql && n.lookup !== "table" ? n.sql : n.how}</code>}
        {n.note && <div className="warn-text small">{n.note}</div>}
        {n.error && <div className="error-text small">{n.error}</div>}
      </div>
    );
    if (n.type === "query") return (
      <div key={n.id} ref={ref(n.id)} className={cls(n)} {...events(n)}>
        <div className="jr-head"><code>{n.name}</code><span className="jr-result">{brief(n)}</span></div>
        {(n.reads ?? []).length > 0 && <div className="jr-reads">{n.reads!.map((r) => <code key={r}>:{r}</code>)}</div>}
        {(n.columns ?? []).length > 0 && <div className="jr-cols-out small muted">returns {n.columns!.length} column{n.columns!.length === 1 ? "" : "s"}{(n.unused ?? []).length > 0 && <> · {n.unused!.length} not used</>}</div>}
        {selected === n.id && <pre className="jr-code">{n.sql}</pre>}
        {n.error && <div className="error-text small">{n.error}</div>}
      </div>
    );
    if (n.type === "widget") return (
      <div key={n.id} ref={ref(n.id)} className={cls(n)} {...events(n)} title={`${n.name} (${n.kind}) on ${slideList(n.slides!)} shows ${n.fields!.join(", ")}`}>
        <div className="jr-head"><span className="jr-wname">{n.name}</span><span className="jr-result">{slideList(n.slides!)}</span></div>
        <div className="small muted">{n.kind === "text" ? "text box" : n.kind} · shows {n.fields!.map((f) => <code key={f} className="jr-chip">{f}</code>)}</div>
      </div>
    );
    const src = SOURCE[n.source ?? "form"] ?? SOURCE.form;
    return (
      <div key={n.id} ref={ref(n.id)} className={`${cls(n)} jr-from-${n.source ?? "form"} ${issueOf(n) ? "issue" : ""}`} {...events(n)} title={`${n.name}: ${brief(n)} (from ${src.label}${n.kind !== "scalar" ? `, a ${n.kind === "rich_text" ? "text" : n.kind}` : ""})`}>
        <div className="jr-head"><code>{n.name}</code><span className="jr-result">{brief(n)}</span></div>
        <MappingLine n={n} />
        {n.error && !issueOf(n) && <div className="error-text small">{n.error}</div>}
        {issueOf(n) && selected !== n.id && <MappingEdit n={n} />}
      </div>
    );
  };

  // report fields sit level with what fills them: in the order of their query or parameter
  const position = useMemo(() => {
    const pos = new Map<string, number>();
    const order = cols.flatMap((c) => nodes.filter((n) => columnOf(n) === c && n.type !== "field"));
    order.forEach((n, i) => pos.set(n.id, i));
    const src = new Map(edges.filter((e) => e.to.startsWith("f:")).map((e) => [e.to, pos.get(e.from) ?? 1e6]));
    const fieldPos = (id: string) => src.get(id) ?? 1e6;
    return (n: JNode) => (n.type === "field" ? fieldPos(n.id) : n.type === "widget" ? Math.min(...n.fields!.map((f) => fieldPos(`f:${f}`))) + (n.slides?.[0] ?? 0) / 100 : 0);
  }, [nodes, edges, rounds]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- the trace of the selected node
  const sel = selected ? byId.get(selected) : null;
  const trace = sel ? traceThrough(nodes, edges, sel.id, rounds) : [];
  const json = sel?.type === "field" ? getPath(res?.payload, sel.name) : undefined;

  const steps: Json[] = res?.steps ?? [];
  const problems = steps.reduce((k: number, s: Json) => k + (s.problems ?? 0), 0);

  async function renderNow() {
    setRenderErr(null); setRendered(null);
    try {
      const r = await postForm("/api/run", { template: template ?? undefined, manifest: JSON.stringify(manifest), bindings, params: JSON.stringify(config), payload: JSON.stringify(payload ?? {}), data: dataWb ?? undefined, shared: forRun(shared, config) });
      setRendered(r);
    } catch (e) { setRenderErr(String((e as Error).message ?? e)); }
  }

  const kept = client ? keepTried(client.settings ?? {}, settings, Object.fromEntries(nodes.filter((n) => n.type === "param").map((n) => [n.name, n.set_by])), slug) : {};
  const keepable = !!keep && !!client && JSON.stringify(kept) !== JSON.stringify(client.settings ?? {});

  return (
    <div className="journey">
      <p className="muted small">How a run produces the report's data, start to finish. The run is given a few <b>settings</b>; <b>enrichment</b> looks up and works out
        more parameters from them (a lookup can feed the next one); <b>queries</b> use the parameters to fetch tables and values. Their columns fill the
        <b> data contract</b> (the JSON) <b>by name</b>: a column fills the field of the same name, and a name that doesn't match is flagged for you to map.
        The widgets <b>on the slides</b> each show contract fields. <b>Click anything</b> to trace it end to end.</p>

      {client && <div className="jr-for" role="status">{!Object.keys(settings).length
        ? <><b>Set for {client.name}.</b> The portfolio and choices are theirs. Try another value to see what it changes, or pick another client under “Preview for”.{toClient && <> <button className="link" onClick={toClient}>All their settings</button></>}</>
        : <><b>Trying other settings.</b> Everything below shows them; {client.name}'s own haven't changed. {keepable && <button className="small" onClick={() => keep!(kept)}>Keep for {client.name}</button>} <button className="secondary small" onClick={() => setSettings({})}>Back to theirs</button>
          {!keepable && <span className="muted small"> The report date comes from the schedule and the portfolio from the client record, so there's nothing to keep.</span>}</>}</div>}
      <ol className="jr-steps" aria-label="Steps of a run">
        {[...steps.filter((s: Json) => s.id !== "render"), { id: "slides", title: "On the slides", count: nodes.filter((x) => x.type === "widget").length, problems: 0, text: "The widgets that show each field." },
          ...steps.filter((s: Json) => s.id === "render")].map((s: Json) => (
          <li key={s.id} className={s.problems ? "bad" : ""} title={s.text}>
            <span className="jr-n">{STEP_NO[s.id.split("-")[0]]}</span>
            <span><b>{s.title}</b>{s.count !== null && s.count !== undefined && <span className="muted"> · {s.count}</span>}
              {s.issues > 0 ? <> · <span className="error-text">{s.issues} name{s.issues === 1 ? "" : "s"} don't match</span></>
                : s.problems > 0 && <> · <span className="error-text">{s.problems} problem{s.problems === 1 ? "" : "s"}</span></>}</span>
          </li>
        ))}
      </ol>

      {!dataWb && <div className="banner warn small">Lookups and queries need data: upload a data workbook on the <button className="link" onClick={() => goTo("pull")}>SQL bindings</button> tab, or load the sample.</div>}
      {err && <div className="banner bad small">{err}</div>}
      {!res && !err && <p className="muted">Working out the journey…</p>}

      {res && (
        <div className="jr-scroll"><div className={`jr-board ${busy ? "busy" : ""}`} ref={board} style={{ minWidth: cols.length * 172 }}>
          <svg className="jr-lines" aria-hidden>
            {lines.map((l) => <path key={l.key} d={l.d} className={lit ? (lit.has(l.from) && lit.has(l.to) ? "lit" : "dim") : ""} />)}
          </svg>
          <div className="jr-cols" style={{ gridTemplateColumns: cols.map((c) => (c === "report" ? "minmax(0, 1.4fr)" : c === "queries" ? "minmax(0, 1.1fr)" : "minmax(0, 1fr)")).join(" ") }}>
            {cols.map((c) => {
              const t = colTitle(c);
              const here = nodes.filter((n) => columnOf(n) === c).map((n, i) => [n, i] as const)
                .sort((a, b) => position(a[0]) - position(b[0]) || a[1] - b[1]).map(([n]) => n);
              return (
                <section key={c} className={`jr-col jr-col-${c.split("-")[0]}`} aria-label={t.title}>
                  <h3><span className="jr-n">{t.n}</span> {t.title} <span className="muted small">({here.length})</span></h3>
                  <p className="muted small jr-note">{t.note}{c === "report" && <span className="jr-legend">{(["query", "parameter", "fixed", "form"] as const).map((k) =>
                    <span key={k} className={`jr-from-${k}`}>{SOURCE[k].label}</span>)}</span>}</p>
                  {here.map(card)}
                  {c === "report" && <p className="small muted">To change a value before it goes in, use the <button className="link" onClick={() => goTo("form")}>Form</button>; the whole JSON is on the <button className="link" onClick={() => goTo("json")}>JSON</button> tab.</p>}
                  {c === "settings" && Object.keys(settings).length > 0 && <button className="link small" onClick={() => setSettings({})}>{client ? `back to ${client.name}'s settings` : "back to the example settings"}</button>}
                </section>
              );
            })}
          </div>
        </div></div>
      )}

      {res && (
        <div className={`jr-trace ${sel ? "" : "idle"}`} aria-live="polite">
          {!sel && <span className="muted small"><b>Trace:</b> click a setting, parameter, query, contract field or widget to follow it from the run settings all the way to the slide.</span>}
          {sel && (<>
            <div className="jr-trace-head"><b>Trace: <code>{sel.name}</code></b>
              <span className="muted small">{sel.type === "field" ? "where this contract field's value comes from, and where it shows" : sel.type === "widget" ? "where this widget's data comes from" : sel.type === "query" ? "what this query uses, and what it fills" : "where this parameter comes from, and what it feeds"}</span>
              <button className="link" onClick={() => setSelected(null)}>clear</button></div>
            <div className="jr-chain">
              {trace.map((g, i) => (
                <Fragment key={g.column}>
                  {i > 0 && <span className="jr-arrow" aria-hidden>→</span>}
                  <div className={`jr-link ${g.self ? "self" : ""}`}><div className="muted small">{colTitle(g.column).n} · {colTitle(g.column).title}</div>
                    {g.nodes.slice(0, 6).map((n) => (
                      <div key={n.id} className="small"><button className="link mono" onClick={() => setSelected(n.id)}>{n.name}</button>{" "}
                        <span className="muted">{n.type === "param" ? `= ${brief(n)}` : n.type === "widget" ? slideList(n.slides!) : brief(n)}</span></div>
                    ))}
                    {g.nodes.length > 6 && <div className="small muted">and {g.nodes.length - 6} more</div>}
                  </div>
                </Fragment>
              ))}
            </div>
            {sel.type === "query" && (sel.columns ?? []).length > 0 && <div className="jr-trace-map"><b className="small">Its columns → the data contract</b> <span className="muted small">(matched by name; a <code>map:</code> in the bindings points a field at another column)</span><QueryMap n={sel} /></div>}
            {sel.type === "field" && sel.mapping?.from === "query" && <div className="jr-trace-map"><b className="small">How it's filled</b> <MappingLine n={sel} /><MappingEdit n={sel} /></div>}
            {(sel.type === "param" || sel.type === "query") && (sel.reaches ?? []).length === 0 && <div className="small warn-text">This doesn't reach the report.</div>}
            {sel.type === "field" && json !== undefined && <pre className="jr-json">{`"${sel.name}": ${JSON.stringify(json, null, 2).split("\n").slice(0, 12).join("\n")}${JSON.stringify(json, null, 2).split("\n").length > 12 ? "\n  …" : ""}`}</pre>}
          </>)}
        </div>
      )}

      {res && (
        <div className="jr-render">
          <span className="jr-n">6</span>
          <div><b>Render</b> <span className="muted small">the deck from this report data{problems ? ` (fix the ${problems} problem${problems === 1 ? "" : "s"} above first)` : ""}.</span></div>
          <button onClick={renderNow} disabled={!template || !!problems}>Render this run</button>
          <button className="secondary" onClick={() => setPayload(res.payload)} title="Copy this report data into the Form, to change values before rendering">Use this data in the Form</button>
          {rendered && <span className="small"><Badge tone={rendered.report?.ok ? "good" : "warn"}>{rendered.report?.ok ? "rendered" : "rendered, with findings"}</Badge> {rendered.report?.slides_out} slides{" "}
            {rendered.file_b64 && <button className="link" onClick={() => download(b64ToFile(rendered.file_b64, rendered.filename, PPTX), rendered.filename)}>download .pptx</button>}
            {rendered.download && <a href={rendered.download}>download .pptx</a>}</span>}
          {renderErr && <span className="error-text small">{renderErr}</span>}
        </div>
      )}
    </div>
  );
}
