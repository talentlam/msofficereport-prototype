// What the three data-journey prototypes share: the dry run (POST /api/journey) as a graph of steps, the step
// editor (add or change a step: an input, a query, a formula), and the picker that fills a contract field.
// Steps are saved in the SQL bindings through public endpoints only: /api/bindings/param (steps before the
// report), /api/bindings/map (a contract field shows a step).
import { useEffect, useMemo, useState } from "react";
import { type Json, postForm, postJson } from "./api";
import { type Catalog, type Draft, draftsFor, type Graph, kindWord, namesIn, optionsFor, result, type Step, toGraph } from "./dagModel";

export type Settings = Record<string, string>;

/** The dry run for these run settings, as a graph. Re-runs when the bindings, data or settings change. */
export function useGraph(manifest: Json, bindings: string, dataWb: File | null, payload: Json, settings: Settings) {
  const [res, setRes] = useState<Json>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const config = useMemo(() => Object.fromEntries(Object.entries(settings).filter(([, v]) => v !== "")), [settings]);
  useEffect(() => {
    let live = true;
    setBusy(true);
    const t = setTimeout(() => {
      postForm("/api/journey", { manifest: JSON.stringify(manifest), bindings, params: JSON.stringify(config), payload: JSON.stringify(payload ?? {}), data: dataWb ?? undefined })
        .then((r) => { if (live) { setRes(r); setErr(null); } })
        .catch((e) => { if (live) setErr(String((e as Error).message ?? e)); })
        .finally(() => { if (live) setBusy(false); });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [JSON.stringify(manifest), bindings, dataWb, JSON.stringify(config), JSON.stringify(payload)]); // eslint-disable-line react-hooks/exhaustive-deps
  const graph = useMemo<Graph | null>(() => (res ? toGraph(res.nodes ?? [], res.edges ?? []) : null), [res]);
  const catalog: Catalog | undefined = res?.catalog;
  return { res, graph, catalog, err, busy };
}

const KIND_ICON: Record<string, string> = { input: "✎", query: "⛁", formula: "ƒ", api: "⇄" };
export function KindIcon({ s }: { s: Step }) {
  return <span className={`dg-kind dg-kind-${s.missing ? "missing" : s.kind}`} title={kindWord(s)} aria-hidden>{s.missing ? "?" : KIND_ICON[s.kind]}</span>;
}

/** The value a run is given, editable in place (the run settings). */
export function InputValue({ s, settings, setSettings }: { s: Step; settings: Settings; setSettings: (s: Settings) => void }) {
  const def = s.definition ?? {};
  const choices = Array.isArray(def.input) ? (def.input as string[]) : null;
  const v = settings[s.name] ?? (s.value === null || s.value === undefined ? "" : String(s.value));
  const set = (x: string) => setSettings({ ...settings, [s.name]: x });
  const stop = { onClick: (e: React.MouseEvent) => e.stopPropagation(), onKeyDown: (e: React.KeyboardEvent) => e.stopPropagation() };
  if (choices) return <select className="dg-value" value={v} onChange={(e) => set(e.target.value)} aria-label={`Value of ${s.name}`} {...stop}>{choices.map((o) => <option key={o}>{o}</option>)}</select>;
  return <input className="dg-value" type={def.input === "date" ? "date" : def.input === "number" ? "number" : "text"} value={v} onChange={(e) => set(e.target.value)} aria-label={`Value of ${s.name}`} {...stop} />;
}

export type EditorOpen = { step?: Step; draft?: Draft; fill?: string; why?: string } | null;

/** Add or change a step. The names it reads are checked as you type: one that no step gives is offered as the next
 *  step to define, with ready-made drafts (a lookup in a table that has that column, an input, a formula). */
export function StepEditor({ open, graph, catalog, bindings, setBindings, onClose, onSaved }: {
  open: NonNullable<EditorOpen>; graph: Graph; catalog?: Catalog; bindings: string; setBindings: (b: string) => void;
  onClose: () => void; onSaved?: (name: string, next: EditorOpen) => void;
}) {
  const s = open.step;
  const def = (s?.definition ?? {}) as Json;
  const start = open.draft ?? (s ? { kind: s.kind === "api" ? "query" : s.kind, name: s.name, text: s.kind === "input" ? String(Array.isArray(def.input) ? def.input.join(", ") : def.input ?? "text") : s.kind === "query" ? (def.lookup?.query ?? s.text) : String(def.formula ?? s.text) } as Draft : { kind: "query", name: "", text: "" } as Draft);
  const [kind, setKind] = useState<Draft["kind"]>(start.kind);
  const [name, setName] = useState(start.name);
  const [text, setText] = useState(start.text);
  const [example, setExample] = useState(String(s?.missing ? "" : def.example ?? start.example ?? ""));
  const [desc, setDesc] = useState(String(def.description ?? ""));
  const [fill, setFill] = useState(open.fill ?? "");
  const [err, setErr] = useState<string | null>(null);
  const tableLookup = s && !s.missing && s.kind === "query" && def.lookup && !def.lookup.query;
  const fns = (catalog?.functions ?? []).map((f) => f.name);
  const reads = kind === "input" ? [] : namesIn(kind, text, fns);
  const byName = new Map(graph.steps.filter((x) => x.owner === "param" && !x.missing).map((x) => [x.name, x]));
  const unknown = reads.filter((r) => !byName.has(r) && r !== name);
  const layer = kind === "input" ? 0 : 1 + Math.max(-1, ...reads.map((r) => byName.get(r)?.layer ?? 0));
  const drafts = s?.missing || (!s && !open.fill) ? draftsFor(name || "x", graph, catalog).filter(() => !!name) : [];
  const unfilled = graph.targets.filter((t) => !t.from || t.path === fill).map((t) => t.path);
  const fnHint = kind === "formula" ? (catalog?.functions ?? []).filter((f) => text.toUpperCase().includes(f.name + "(")).slice(0, 3) : [];

  async function save() {
    setErr(null);
    try {
      const choices = kind === "input" && text.includes(",") ? text.split(",").map((x) => x.trim()).filter(Boolean) : null;
      const step = kind === "input" ? { kind, input: choices ?? (text.trim() || "text"), example: example || undefined }
        : kind === "query" ? (tableLookup ? { kind, lookup: def.lookup } : { kind, query: text }) : { kind, formula: text };
      let b = (await postJson("/api/bindings/param", { bindings, name: s && !s.missing ? s.name : name, step: { ...step, description: desc || undefined },
        rename_to: s && !s.missing && name !== s.name ? name : undefined })).bindings;
      if (fill) b = (await postJson("/api/bindings/map", { bindings: b, path: fill, param: name })).bindings;
      setBindings(b);
      const next = unknown[0];
      onSaved?.(name, next ? { draft: draftsFor(next, graph, catalog)[0], why: `${name} reads ${next}, which no step gives yet` } : null);
    } catch (e) { setErr(String((e as Error).message ?? e)); }
  }
  async function remove() {
    if (!s) return;
    try { setBindings((await postJson("/api/bindings/param", { bindings, name: s.name, step: null })).bindings); onClose(); } catch (e) { setErr(String((e as Error).message ?? e)); }
  }

  return (
    <div className="dg-editor" role="dialog" aria-label={s && !s.missing ? `Change the step ${s.name}` : "Add a step"}>
      <div className="dg-editor-head">
        <b>{s && !s.missing ? <>Change <code>{s.name}</code></> : name ? <>Define <code>{name}</code></> : "Add a step"}</b>
        <button className="link" onClick={onClose} aria-label="Close">✕</button>
      </div>
      {open.why && <p className="small dg-why">{open.why}</p>}
      {drafts.length > 0 && (
        <div className="dg-drafts">
          <div className="small muted">Ways to get it, best first</div>
          {drafts.map((d, i) => (
            <button key={i} className={`dg-draft ${d.kind === kind && d.text === text ? "on" : ""}`} onClick={() => { setKind(d.kind); setText(d.text); }}>
              <span className="dg-draft-kind">{d.kind === "query" ? "⛁ look it up" : d.kind === "input" ? "✎ the run gives it" : "ƒ work it out"}</span>
              <span className="small">{d.why}</span>
            </button>
          ))}
        </div>
      )}
      <div className="dg-kindpick" role="radiogroup" aria-label="How the step gets its value">
        {(["input", "query", "formula"] as const).map((k) => (
          <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => { setKind(k); if (k !== kind) setText(k === "input" ? "text" : ""); }}>
            {k === "input" ? "✎ The run gives it" : k === "query" ? "⛁ Look it up (SQL)" : "ƒ Work it out (formula)"}
          </button>
        ))}
      </div>
      <label className="dg-field">Name <input value={name} onChange={(e) => setName(e.target.value.replace(/[^\w]/g, "_"))} placeholder="benchmark_id" aria-label="Step name" /></label>
      {kind === "input" && (<>
        <label className="dg-field">Type <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Input type" placeholder="text, date, number, or choices: a, b, c" /></label>
        <label className="dg-field">Example <input value={example} onChange={(e) => setExample(e.target.value)} aria-label="Example value" placeholder="used when the run doesn't say" /></label>
      </>)}
      {kind === "query" && (tableLookup
        ? <p className="small muted">Looked up in <code>{def.lookup.table}</code> (an effective-dated table lookup); the SQL it runs: <code className="dg-code">{s?.text}</code></p>
        : <label className="dg-field col">SQL <span className="small muted">one row, the first column is the value; read other steps as <code>:name</code></span>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} aria-label="SQL" spellCheck={false} placeholder="SELECT benchmark_id FROM portfolio_benchmarks WHERE portfolio_id = :portfolio_id" /></label>)}
      {kind === "formula" && (<label className="dg-field col">Formula <span className="small muted">use other steps by name</span>
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Formula" spellCheck={false} placeholder="PRIOR_PERIOD_END(as_of, frequency)" />
        {fnHint.map((f) => <span key={f.name} className="small muted"><code>{f.signature}</code> {f.doc}</span>)}
      </label>)}
      {kind !== "input" && (
        <div className="dg-readsline small">
          {reads.length ? <>Reads {reads.map((r) => <code key={r} data-x="" className={byName.has(r) ? "ok" : "bad"} title={byName.has(r) ? kindWord(byName.get(r)!) : "no step gives this yet"}>{r}{!byName.has(r) && " ?"}</code>).flatMap((c, i) => (i ? [" ", c] : [c]))}</> : <span className="muted">Reads no other step.</span>}
          {name && <span className="muted"> · runs in layer {layer}{reads.length ? ", after what it reads" : ""}</span>}
        </div>
      )}
      {unknown.length > 0 && <p className="small dg-warn">{unknown.map((u) => <code key={u}>{u}</code>)} {unknown.length === 1 ? "isn't" : "aren't"} a step yet. Save, and you'll be asked how to get {unknown.length === 1 ? "it" : "the first"}.</p>}
      <label className="dg-field">Description <input value={desc} onChange={(e) => setDesc(e.target.value)} aria-label="Description" placeholder="What it is, in words" /></label>
      <label className="dg-field">Show in the report <select value={fill} onChange={(e) => setFill(e.target.value)} aria-label="Contract field it fills">
        <option value="">no: it only feeds other steps</option>
        {unfilled.map((p) => <option key={p} value={p}>{p}</option>)}
      </select></label>
      {err && <p className="error small">{err}</p>}
      <div className="row">
        <button className="primary" disabled={!name || (kind !== "input" && !text.trim() && !tableLookup)} onClick={save}>{s && !s.missing ? "Save step" : "Add step"}</button>
        {s && !s.missing && <button className="link danger" onClick={remove}>Remove step</button>}
        {s && !s.missing && s.readBy.length > 0 && <span className="small muted">{s.readBy.join(", ")} read{s.readBy.length === 1 ? "s" : ""} it</span>}
      </div>
    </div>
  );
}

/** Where a contract field could get its value, best first; picking one fills it (or opens the step editor for a new
 *  step, with the field already chosen). */
export function FillPicker({ path, graph, catalog, bindings, setBindings, onNew, onDone }: {
  path: string; graph: Graph; catalog?: Catalog; bindings: string; setBindings: (b: string) => void;
  onNew: (o: NonNullable<EditorOpen>) => void; onDone?: () => void;
}) {
  const [err, setErr] = useState<string | null>(null);
  const t = graph.targets.find((x) => x.path === path);
  const opts = optionsFor(path, graph, catalog).filter((o) => !o.column || path.startsWith(o.step!.name + ".")).slice(0, 6);
  async function pick(o: (typeof opts)[number]) {
    setErr(null);
    try {
      if (o.draft) return onNew({ draft: o.draft, fill: path, why: `A new step for ${path}` });
      const body = o.column ? { path, column: o.column } : { path, param: o.step!.name };
      setBindings((await postJson("/api/bindings/map", { bindings, ...body })).bindings);
      onDone?.();
    } catch (e) { setErr(String((e as Error).message ?? e)); }
  }
  return (
    <div className="dg-fill">
      <div className="small"><b>Fill <code>{path}</code> from</b>{t?.from && <span className="muted"> (now: {t.from.slice(2)}{t.column ? ` · ${t.column}` : ""})</span>}</div>
      {opts.map((o, i) => (
        <button key={i} className="dg-draft" onClick={() => pick(o)}>
          <span className="dg-draft-kind">{o.label}</span><span className="small muted">{o.why}</span>
        </button>
      ))}
      <button className="dg-draft" onClick={() => onNew({ draft: { kind: "query", name: path.replace(/\./g, "_"), text: "", why: "" }, fill: path })}>
        <span className="dg-draft-kind">something else…</span><span className="small muted">write the query or formula</span>
      </button>
      {err && <p className="error small">{err}</p>}
    </div>
  );
}

export function StepResult({ s }: { s: Step }) {
  return <span className={`dg-result ${s.status === "error" || s.missing ? "bad" : ""}`}>{result(s)}</span>;
}

export function short(text: string, n = 70): string {
  const t = text.replace(/\s+/g, " ").trim();
  return t.length > n ? t.slice(0, n - 1) + "…" : t;
}
