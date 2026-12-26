// "Rules → data": how the deck's data is produced. For every field the template needs: where it's used, the rule
// that supplies it (a SQL query, a fixed value, or typed in the data form), and what that rule returns for the test
// inputs. Run the rules, then use the output as the deck's data, download it, or render a deck from it.
import { Fragment, useEffect, useMemo, useState } from "react";
import { b64ToFile, download, getBlob, type Json, postForm, postJson, PPTX } from "./api";
import { FieldInfoEditor, FieldSummary, useFieldInfo } from "./FieldInfo";
import { Badge, FilePick, SlideView, OptionalTag } from "./components";
import { TOKEN } from "./placeholders";

type Filter = "all" | "sql" | "value" | "typed" | "problems";
const KIND_LABEL: Record<string, string> = { scalar: "value", table: "table", chart: "chart", rich_text: "text", text: "text", image: "image" };
const SQL_SHAPE: Record<string, string> = { scalar: "value", rich_text: "value", text: "value", table: "table", chart: "chart" };

/** SQL rules replaced in this session, so "back to SQL" can restore them (path -> the binding as it was). */
const remembered = new Map<string, Json>();

/** The manifest without its field notes: editing a description must not re-run the queries. */
function rulesKey(manifest: Json): string {
  const { fields: _fields, ...rest } = manifest ?? {}; // eslint-disable-line @typescript-eslint/no-unused-vars
  return JSON.stringify(rest);
}

/** Run the rules (POST /api/datamap) for the current manifest, bindings, data and test inputs. */
export function useDataMap(manifest: Json, bindings: string, payload: Json, dataWb: File | null, params: Record<string, unknown> = {}) {
  const [map, setMap] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setBusy(true); setErr(null);
    postForm("/api/datamap", { manifest: JSON.stringify(manifest), bindings, params: JSON.stringify(params), payload: JSON.stringify(payload ?? {}), data: dataWb ?? undefined })
      .then((m) => { if (live) setMap(m); }).catch((e) => { if (live) setErr(String((e as Error).message ?? e)); }).finally(() => { if (live) setBusy(false); });
    return () => { live = false; };
  }, [rulesKey(manifest), bindings, dataWb, JSON.stringify(params), tick]); // eslint-disable-line react-hooks/exhaustive-deps
  return { map, busy, err, rerun: () => setTick((t) => t + 1) };
}

export function usedIn(analysis: Json, path: string, kind: string): string[] {
  const out: string[] = [];
  for (const s of analysis?.slides ?? []) {
    for (const sh of s.shapes) {
      const hit = kind === "scalar"
        ? (sh.paragraphs ?? []).some((p: Json) => [...p.text.matchAll(TOKEN)].some((m) => m[1].trim() === path))
        : sh.slot_id === path;
      if (hit) out.push(`slide ${s.index + 1} · ${sh.name.replace(/^slot:/, "")}`);
    }
  }
  return [...new Set(out)];
}

/** The format a scalar placeholder is shown with (first place it's used), e.g. "signed_pct:1". */
export function formatIn(analysis: Json, path: string): string | null {
  for (const s of analysis?.slides ?? []) for (const sh of s.shapes) for (const p of sh.paragraphs ?? []) for (const m of p.text.matchAll(TOKEN)) {
    if (m[1].trim() === path) return (m[2] ?? "").replace(/^\|/, "");
  }
  return null;
}

export function Output({ row, shown }: { row: Json; shown?: string | null }) {
  const [open, setOpen] = useState(false);
  if (row.status === "error") return <span className="error-text small">{row.error}</span>;
  const v = row.output;
  if (v === null || v === undefined || v === "") {
    return <span className={row.status === "missing" || row.status === "empty" ? "error-text small" : "muted small"}>
      {row.status === "missing" ? "no value: type it in the form" : row.error ?? "empty"}</span>;
  }
  if (row.kind === "table") {
    return (
      <div className="small">
        <button className="link" onClick={() => setOpen(!open)}>{v.rows} row{v.rows === 1 ? "" : "s"}</button>
        {v.repeated ? <> × {v.repeated.length} columns this time ({v.repeated.slice(0, 3).join(", ")}{v.repeated.length > 3 ? "…" : ""})</>
          : <> · {v.columns.filter((c: string) => c !== "row_type").join(", ")}</>}
        {open && (
          <table className="grid compact mini"><thead><tr>{v.columns.map((c: string) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>{v.sample.map((r: Json, i: number) => <tr key={i}>{v.columns.map((c: string) => <td key={c}>{r[c] === null || r[c] === undefined ? "" : String(r[c])}</td>)}</tr>)}</tbody>
          </table>
        )}
        {open && v.rows > v.sample.length && <div className="muted">… and {v.rows - v.sample.length} more</div>}
      </div>
    );
  }
  if (row.kind === "chart") return <span className="small">{v.series ? <>{v.series.length} series ({v.series.join(", ")}){v.categories != null ? <> × {v.categories} categories</> : null}</> : <>{v.rows ?? v.categories} rows{v.columns ? <> ({v.columns.join(", ")})</> : null}</>}</span>;
  if (typeof v === "object") return <code className="small">{JSON.stringify(v).slice(0, 120)}</code>;
  return <span className="small out-val">{String(v)}{shown && shown !== String(v) && <span className="muted"> → shows as <b>{shown}</b></span>}</span>;
}

export function RuleCell({ row, edit, bindings, onSaved }: { row: Json; edit: () => void; bindings?: string; onSaved?: (b: string) => void }) {
  const r = row.rule;
  const back = !(r?.kind === "sql" && r.exact) ? remembered.get(row.path) : null;
  return (
    <div className="small rule-cell">
      {!r && <><Badge tone="neutral">parameter</Badge> <span className="muted">supplied each run</span></>}
      {r?.kind === "value" && <><Badge tone="warn">fixed</Badge> <code>{JSON.stringify(r.value).slice(0, 60)}</code></>}
      {r?.kind === "template" && <><Badge tone="info">template</Badge> <code>{r.template}</code></>}
      {r?.kind === "param" && <><Badge tone="good">from parameter</Badge> <code>{r.param}</code> <span className="muted">worked out before the queries (Data → Parameters)</span></>}
      {r?.kind === "sql" && <>
        <Badge tone="info">SQL</Badge>{" "}
        {!r.exact && <span className="muted">column <code>{r.column}</code> of the <code>{r.field}</code> query </span>}
        <code className="sql" title={r.query}>{String(r.query).replace(/\s+/g, " ").slice(0, 70)}{r.query.length > 70 ? "…" : ""}</code>
      </>}
      {" "}<button className="link" onClick={edit}>change</button>
      {back && bindings !== undefined && onSaved && (
        <> · <button className="link" title={back.query} onClick={async () => {
          const r2 = await postJson("/api/bindings/field", { bindings, path: row.path, set: back });
          remembered.delete(row.path); onSaved(r2.bindings);
        }}>↺ back to the SQL query</button></>
      )}
    </div>
  );
}

/** A starting query for a field: the columns a table or chart needs, from the data file's table of that name if any. */
function suggestQuery(row: Json, columns: string[]): string {
  const where = "WHERE portfolio_id = :portfolio_id";
  if (row.kind === "table" && columns.length) return `SELECT ${columns.join(", ")}, 'detail' AS row_type\nFROM ${row.path}\n${where}`;
  if (row.kind === "chart") return `SELECT category, value AS "Series 1"\nFROM ${row.path}\n${where}`;
  const leaf = row.path.split(".").slice(-1)[0];
  return `SELECT ${leaf} FROM ${row.path.split(".")[0]} ${where}`;
}

export function RuleEditor({ row, bindings, onSaved, cancel, columns = [] }: {
  row: Json; bindings: string; onSaved: (b: string) => void; cancel: () => void; columns?: string[];
}) {
  const r = row.rule;
  const exact = r?.exact ? r : (remembered.get(row.path) ? { ...remembered.get(row.path), kind: "sql", exact: true } : null);
  const current = r?.exact ? r.kind : "typed";
  const [kind, setKind] = useState<"typed" | "value" | "sql">(current === "value" ? "value" : current === "sql" ? "sql" : "typed");
  const [value, setValue] = useState(exact?.kind === "value" ? (typeof exact.value === "string" ? exact.value : JSON.stringify(exact.value)) : "");
  const [sql, setSql] = useState(exact?.kind === "sql" ? exact.query : "");
  const [err, setErr] = useState<string | null>(null);
  const shape = row.kind === "chart" ? ({ xy: "points", bubble: "points", waterfall: "steps" } as Record<string, string>)[row.chart_kind] ?? "chart" : SQL_SHAPE[row.kind] ?? "value";
  const [map, setMap] = useState<Json>(exact?.map ?? {});
  const cleanMap = (): Json | undefined => {
    if (shape === "chart") {
      const series = Object.fromEntries(Object.entries(map.series ?? {}).filter(([, v]) => String(v ?? "").trim()));
      return Object.keys(series).length ? { ...(map.category ? { category: map.category } : {}), series } : undefined;
    }
    const flat = Object.fromEntries(Object.entries(map).filter(([k, v]) => k !== "series" ? String(v ?? "").trim() : String(v ?? "").trim()));
    return Object.keys(flat).length ? flat : undefined;
  };

  async function save() {
    setErr(null);
    try {
      let body: Json = { bindings, path: row.path };
      if (kind === "typed") body = { ...body, remove: true };
      else if (kind === "value") {
        let v: unknown = value;
        try { if (/^[\[{\d-]|^(true|false|null)$/.test(value.trim())) v = JSON.parse(value); } catch { /* keep text */ }
        body = { ...body, set: { value: v } };
      } else { const m = cleanMap(); body = { ...body, set: { query: sql, shape, ...(m ? { map: m } : {}), ...(exact?.pivot && shape === "chart" && !m ? { pivot: exact.pivot } : {}) } }; }
      if (r?.exact && r.kind === "sql" && kind !== "sql") {  // remember it, so switching back is one click
        remembered.set(row.path, { query: r.query, shape: r.shape, ...(r.map ? { map: r.map } : {}), ...(r.pivot ? { pivot: r.pivot } : {}) });
      }
      onSaved((await postJson("/api/bindings/field", body)).bindings);
    } catch (e) { setErr(String((e as Error).message ?? e)); }
  }

  return (
    <div className="rule-editor">
      <div className="row small">
        <b>Where does <code>{row.path}</code> come from?</b>
        <label className="inline"><input type="radio" checked={kind === "typed"} onChange={() => setKind("typed")} /> a parameter, supplied each time the report runs{r && !r.exact ? ` (or the ${r.field} query)` : ""}</label>
        <label className="inline"><input type="radio" checked={kind === "value"} onChange={() => setKind("value")} /> a fixed value</label>
        <label className="inline"><input type="radio" checked={kind === "sql"} onChange={() => setKind("sql")} /> a SQL query</label>
      </div>
      {kind === "value" && <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="The same in every deck" aria-label="Fixed value" />}
      {kind === "sql" && (<>
        <textarea rows={Math.min(8, Math.max(3, sql.split("\n").length + 1))} className="mono small" value={sql} onChange={(e) => setSql(e.target.value)} aria-label="SQL"
          placeholder={shape === "value" ? "SELECT name FROM clients WHERE portfolio_id = :portfolio_id" : "SELECT … FROM … WHERE portfolio_id = :portfolio_id"} />
        {!sql.trim() && <button className="link small" onClick={() => setSql(suggestQuery(row, columns))}>start from a suggested query</button>}
        {["chart", "points", "steps"].includes(shape) && <ColumnMap shape={shape} bubble={row.chart_kind === "bubble"} series={row.chart_series ?? []} map={map} setMap={setMap} />}
        <p className="muted small">{shape === "value" ? "The first column of the first row is used." : shape === "table" ? "One row per table row; column names match the table's columns (add row_type for group, subtotal and total rows)."
          : shape === "points" ? `One row per point: series, x, y${row.chart_kind === "bubble" ? ", size" : ""} (or wire other column names above).`
          : shape === "steps" ? "One row per bar: label, value, kind (start / change / total), in order."
          : "Unless you wire columns above: first column = categories, every other column a series, in order."}{" "}
          Each sheet of the data file is a table; <code>:portfolio_id</code> and other <code>:params</code> are the test parameters above.</p>
      </>)}
      {err && <div className="error-text small">{err}</div>}
      <div className="row"><button onClick={save}>Save rule</button><button className="link" onClick={cancel}>cancel</button></div>
    </div>
  );
}

/** Which query column feeds which part of the chart. Blank = the default (by name, or by position for series).
 *  Column names match whatever their case, so Snowflake's upper-case names work as typed. */
function ColumnMap({ shape, bubble, series, map, setMap }: { shape: string; bubble: boolean; series: string[]; map: Json; setMap: (m: Json) => void }) {
  const fields: [string, string][] = shape === "points" ? [["series", "series"], ["x", "x"], ["y", "y"], ...(bubble ? [["size", "size"]] as [string, string][] : [])]
    : shape === "steps" ? [["label", "label"], ["value", "value"], ["kind", "kind"]] : [];
  return (
    <div className="column-map small">
      <b>Wire the query's columns</b> <span className="muted">(leave blank for the default)</span>
      <table className="grid compact"><tbody>
        {shape === "chart" ? (<>
          <tr><td>Categories (the axis labels)</td><td>←</td><td><input value={map.category ?? ""} placeholder="first column" aria-label="Category column" onChange={(e) => setMap({ ...map, category: e.target.value })} /></td></tr>
          {(series.length ? series : ["Series 1"]).map((s, i) => (
            <tr key={s}><td>Series <b>{s}</b></td><td>←</td><td><input value={map.series?.[s] ?? ""} placeholder={`column ${i + 2}`} aria-label={`Column for ${s}`}
              onChange={(e) => setMap({ ...map, series: { ...(map.series ?? {}), [s]: e.target.value } })} /></td></tr>
          ))}
        </>) : fields.map(([k, d]) => (
          <tr key={k}><td>{k}</td><td>←</td><td><input value={map[k] ?? ""} placeholder={d} aria-label={`Column for ${k}`} onChange={(e) => setMap({ ...map, [k]: e.target.value })} /></td></tr>
        ))}
      </tbody></table>
      {shape === "chart" && <p className="muted">Wire every series you want, in the order you want them; e.g. Open ← OP, Close ← CL. Wired series keep their look from the template.</p>}
    </div>
  );
}

export function DataMap({ shared, manifest, setManifest, analysis, template, payload, setPayload, bindings, setBindings, dataWb, setDataWb, dev }: {
  shared?: string; manifest: Json; setManifest: (m: Json) => void; analysis: Json; template: File | null; payload: Json; setPayload: (p: Json) => void;
  bindings: string; setBindings: (b: string) => void; dataWb: File | null; setDataWb: (f: File) => void; dev: boolean;
}) {
  const [map, setMap] = useState<Json>(null);
  const [plan, setPlan] = useState<Json[]>([]);
  const [params, setParams] = useState<Record<string, unknown>>({});
  const [filter, setFilter] = useState<Filter>("all");
  const [editing, setEditing] = useState<string | null>(null);
  const [about, setAbout] = useState<string | null>(null);
  const fieldInfo = useFieldInfo(manifest, payload, bindings);
  const infos: Record<string, Json> = fieldInfo?.fields ?? {};
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [deck, setDeck] = useState<{ file: File; preview: Json; report: Json } | null>(null);
  const [looks, setLooks] = useState<Record<string, string | null>>({});

  // the :parameters the rules use, and the values the data file has for them
  useEffect(() => {
    if (!bindings.trim()) { setPlan([]); return; }
    postForm("/api/batch/plan", { bindings, data: dataWb ?? undefined }).then((r) => setPlan(r.params)).catch(() => setPlan([]));
  }, [bindings, dataWb]);

  async function runRules(b = bindings) {
    setBusy("Running the rules"); setErr(null); setDeck(null);
    try {
      setMap(await postForm("/api/datamap", { manifest: JSON.stringify(manifest), bindings: b, params: JSON.stringify(params), payload: JSON.stringify(payload ?? {}), data: dataWb ?? undefined }));
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(null); }
  }
  useEffect(() => { runRules(); }, [rulesKey(manifest), bindings, dataWb, JSON.stringify(params)]); // eslint-disable-line react-hooks/exhaustive-deps

  // how each value will look on the slide, using the placeholder's format in the template
  useEffect(() => {
    if (!map) return;
    let live = true;
    const todo = (map.fields as Json[]).filter((r) => r.kind === "scalar" && r.output !== null && r.output !== undefined && typeof r.output !== "object")
      .map((r) => [r.path, r.output, formatIn(analysis, r.path)] as const).filter(([, , f]) => f);
    Promise.all(todo.map(([p, v, f]) => postJson("/api/format", { value: v, formats: [f], locale: manifest.locale })
      .then((r) => [p, r.results[f!]] as const).catch(() => [p, null] as const)))
      .then((pairs) => { if (live) setLooks(Object.fromEntries(pairs)); });
    return () => { live = false; };
  }, [map, analysis, manifest.locale]);

  async function renderDeck() {
    if (!template || !map) return;
    setBusy("Rendering a deck from the output"); setErr(null);
    try {
      const r = await postForm("/api/render", { template, manifest: JSON.stringify(manifest), payload: JSON.stringify(map.payload), shared });
      const name = `${manifest.template}-${Object.values(map.params).join("-") || "rules"}.pptx`;
      const f = r.file_b64 ? b64ToFile(r.file_b64, name, PPTX) : new File([await getBlob(r.download)], name, { type: PPTX });
      setDeck({ file: f, preview: r.preview, report: r.report });
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(null); }
  }

  const rows: Json[] = map?.fields ?? [];
  const problems = rows.filter((r) => ["error", "missing", "empty"].includes(r.status));
  const shown = rows.filter((r) => filter === "all" ? true : filter === "problems" ? problems.includes(r)
    : filter === "typed" ? !r.rule : r.rule?.kind === filter);
  const where = useMemo(() => Object.fromEntries(rows.map((r) => [r.path, usedIn(analysis, r.path, r.kind)])), [rows, analysis]);
  const c = map?.counts ?? {};
  // only what a run is configured with: looked-up and computed parameters follow from these
  const testParams = plan.length ? plan : ((map?.param_trace ?? []) as Json[]).filter((t) => t.kind === "configured").map((t) => ({ name: t.name, values: [] }));

  return (
    <div className="datamap">
      <div className="pipeline">
        <div className="stage">
          <div className="stage-n">1</div>
          <div><b>Rules</b> <span className="muted small">where each value comes from</span>
            <div className="small">{c.sql ?? 0} from SQL · {c.value ?? 0} fixed{c.param ? ` · ${c.param} from computed or looked-up parameters` : ""} · {c.typed ?? 0} parameters{c.template ? ` · ${c.template} built from a pattern` : ""}</div>
            <div className="muted small">Saved with the template (the SQL bindings). {dev ? "Edit them as YAML on the SQL bindings tab." : ""}</div>
          </div>
        </div>
        <div className="arrow">+</div>
        <div className="stage">
          <div className="stage-n">2</div>
          <div><b>Test parameters</b> <span className="muted small">only for trying the rules here; the scheduler sets them per report</span>
            {testParams.map((p: Json) => (
              <label key={p.name} className="inline small">{p.name}
                {p.values?.length ? (
                  <select value={String(params[p.name] ?? map?.params?.[p.name] ?? p.default ?? "")} onChange={(e) => setParams({ ...params, [p.name]: p.values.find((v: Json) => String(v.value) === e.target.value)?.value ?? e.target.value })}>
                    {p.values.map((v: Json) => <option key={String(v.value)} value={String(v.value)}>{v.label !== String(v.value) ? `${v.value} · ${v.label}` : String(v.value)}</option>)}
                  </select>
                ) : <input style={{ width: 110 }} value={String(params[p.name] ?? map?.params?.[p.name] ?? "")} onChange={(e) => setParams({ ...params, [p.name]: e.target.value })} />}
              </label>
            ))}
            <div className="row small">
              <span>Data file: <b>{dataWb?.name ?? "none"}</b></span>
              <FilePick label={dataWb ? "Replace" : "Upload .xlsx"} accept=".xlsx" onFile={setDataWb} />
            </div>
            <div className="muted small">In production a scheduler sets these for each client and the queries run against the warehouse.</div>
          </div>
        </div>
        <div className="arrow">→</div>
        <div className="stage">
          <div className="stage-n">3</div>
          <div><b>Output data</b> <span className="muted small">what the deck is filled with</span>
            {map && <div className="small">{rows.length - problems.length} of {rows.length} fields ready{problems.length ? <>, <span className="error-text">{problems.length} need attention</span></> : ""}
              {map.errors?.length ? <span className="error-text"> · {map.errors.length} contract issue(s)</span> : ""}</div>}
            <div className="row small">
              <button className="secondary" disabled={!map} onClick={() => setPayload(map.payload)}>Use as the deck's data</button>
              <button className="secondary" disabled={!map} onClick={() => download(new Blob([JSON.stringify(map.payload, null, 2)], { type: "application/json" }), `${manifest.template}-data.json`)}>Download output (.json)</button>
              <button disabled={!map || !template} onClick={renderDeck}>Render a deck from it</button>
            </div>
          </div>
        </div>
      </div>

      <div className="row small">
        <button className="secondary" onClick={() => runRules()} disabled={!!busy}>↻ Run the rules again</button>
        {busy && <span className="muted">{busy}…</span>}
        {err && <span className="error-text">{err}</span>}
        <div className="segmented" role="group" aria-label="Show">
          {([["all", `All (${rows.length})`], ["sql", "SQL"], ["value", "Fixed"], ["typed", "Parameters"], ["problems", `Problems (${problems.length})`]] as const).map(([k, l]) => (
            <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{l}</button>))}
        </div>
      </div>

      {deck && (
        <div className="deck-out">
          <div className="row"><b>Deck rendered from the output</b>
            <Badge tone={deck.report.ok ? "good" : "bad"}>{deck.report.ok ? "ok" : "has errors"}</Badge>
            <span className="small">{deck.report.slides_out} slides</span>
            <button className="good" onClick={() => download(deck.file, deck.file.name)}>Download {deck.file.name}</button>
            <button className="link" onClick={() => setDeck(null)}>close</button></div>
          {deck.preview && <SlideView slides={deck.preview.slides} size={deck.preview.slide_size} compact file={deck.file} />}
        </div>
      )}

      <table className="grid datamap-table">
        <thead><tr><th>Field</th><th>Used in the template</th><th>Rule</th><th>Output for these inputs</th></tr></thead>
        <tbody>
          {shown.map((r) => (<Fragment key={r.path}>
            <tr className={`dm-${r.status}`}>
              <td><code>{r.path}</code><div className="small muted">{KIND_LABEL[r.kind] ?? r.kind}{r.format ? ` · ${r.format}` : ""}{r.required ? "" : <> · <OptionalTag className="" /></>}</div>
                <FieldSummary info={infos[r.path]} open={about === r.path} onOpen={() => setAbout(about === r.path ? null : r.path)} /></td>
              <td className="small">{where[r.path]?.length ? where[r.path].join(", ") : <span className="muted">—</span>}</td>
              <td><RuleCell row={r} edit={() => setEditing(editing === r.path ? null : r.path)} bindings={bindings} onSaved={setBindings} /></td>
              <td><Output row={r} shown={looks[r.path]} /></td>
            </tr>
            {about === r.path && infos[r.path] && (
              <tr><td colSpan={4}>
                <FieldInfoEditor path={r.path} info={infos[r.path]} all={infos} manifest={manifest} setManifest={setManifest} usedIn={where[r.path] ?? []} close={() => setAbout(null)} />
              </td></tr>
            )}
            {editing === r.path && (
              <tr><td colSpan={4}>
                <RuleEditor row={r} bindings={bindings} columns={manifest.slots.find((x: Json) => x.id === r.path)?.columns ?? []} cancel={() => setEditing(null)} onSaved={(b) => { setBindings(b); setEditing(null); }} />
              </td></tr>
            )}
          </Fragment>))}
        </tbody>
      </table>
      {map?.unused?.length > 0 && (
        <p className="small muted">Rules no field of the template uses: {map.unused.map((u: Json) => <code key={u.field}>{u.field}</code>).reduce((a: Json[], x: Json) => a.length ? [...a, ", ", x] : [x], [])}.</p>
      )}
      {dev && map && <details className="small"><summary>Output data (JSON)</summary><pre className="code">{JSON.stringify(map.payload, null, 2)}</pre></details>}
    </div>
  );
}
