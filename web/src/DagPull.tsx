// Data journey 2, "work backwards from the contract": start from what the template needs, on the left, and pull.
// Pick a field and its chain unfolds to the right: the step that fills it, the steps that one reads, and so on back
// to what the run is given. A field with no source asks how to get it; a name a step reads that nothing gives
// asks to be defined. Steps that only feed other steps (the benchmark) appear inside the chains that need them.
import { useEffect, useMemo, useState } from "react";
import type { Json } from "./api";
import { type EditorOpen, FillPicker, InputValue, KindIcon, type Settings, short, StepEditor, StepResult, useGraph } from "./DagShared";
import { draftsFor, type Graph, kindWord, lineage, type Step, type Target, upstream } from "./dagModel";

type Filter = "all" | "attention" | "steps";

export function DagPull({ base, manifest, bindings, setBindings, dataWb, payload }: { base?: Settings;
  manifest: Json; bindings: string; setBindings: (b: string) => void; dataWb: File | null; payload: Json;
}) {
  const [tried, setSettings] = useState<Settings>({});
  const settings = useMemo(() => ({ ...base, ...tried }), [base, tried]);
  const { graph, catalog, err, busy } = useGraph(manifest, bindings, dataWb, payload, settings);
  const [sel, setSel] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [editor, setEditor] = useState<EditorOpen>(null);
  const [changing, setChanging] = useState(false);

  const attention = (t: Target) => !!t.issue || !!t.broken || (!t.from && !!t.required) || !!(t.from && graph?.byId.get(t.from)?.status === "error");
  const groups = useMemo(() => {
    const out = new Map<string, Target[]>();
    for (const t of graph?.targets ?? []) {
      if (filter === "attention" && !attention(t)) continue;
      const g = t.path.split(".")[0];
      out.set(g, [...(out.get(g) ?? []), t]);
    }
    return [...out.entries()];
  }, [graph, filter]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { // open on the field that needs attention, else the one with the longest chain: the idea at a glance
    if (sel !== null || !graph) return;
    const deep = (id: string | null, n = 0): number => { const s = id ? graph.byId.get(id) : null; return s ? Math.max(n + 1, ...upstream(graph, s).map((u) => deep(u.id, n + 1))) : n; };
    const first = graph.targets.find(attention) ?? [...graph.targets].sort((a, b) => deep(b.from) - deep(a.from))[0];
    if (first) setSel(first.path);
  }, [graph]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <p className="error">{err}</p>;
  if (!graph) return <p className="muted">Working out the journey…</p>;
  const filled = graph.targets.filter((t) => t.from).length;
  const need = graph.targets.filter(attention).length;
  const inputs = graph.steps.filter((s) => s.kind === "input" && !s.missing);
  const t = sel ? graph.targets.find((x) => x.path === sel) : null;
  const hidden = graph.steps.filter((s) => s.owner === "param" && !s.missing && s.kind !== "input" && !s.fills.length);
  const openStep = (s: Step) => setEditor(s.missing ? { step: s, draft: draftsFor(s.name, graph, catalog)[0], why: `${s.readBy.join(", ")} read${s.readBy.length === 1 ? "s" : ""} ${s.name}, but no step gives it` } : { step: s });

  return (
    <div className="pl-wrap">
      <div className="pl-top">
        <div className="pl-inputs">
          <span className="small muted">The run is given</span>
          {inputs.map((s) => <label key={s.id} className="pl-input"><span className="small"><code>{s.name}</code></span><InputValue s={s} settings={settings} setSettings={setSettings} /></label>)}
          {busy && <span className="small muted">updating…</span>}
        </div>
        <p className="small muted pl-lede">Start from the <b>data contract</b>: what the template needs. Pick a field to pull its chain: the step that fills it, what that step reads, back to what the run is given. Steps that only feed other steps (like a benchmark) appear inside the chains that need them.</p>
      </div>
      <div className="pl-body">
        <aside className="pl-list" aria-label="Data contract">
          <div className="pl-list-head">
            <b>Data contract</b>
            <span className="small muted">{filled} of {graph.targets.length} filled{need ? ` · ${need} need attention` : ""}</span>
            <div className="pl-filter" role="tablist">
              {([["all", "All fields"], ["attention", `Needs attention${need ? ` (${need})` : ""}`], ["steps", "Steps not in the report"]] as const).map(([k, l]) =>
                <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>{l}</button>)}
            </div>
          </div>
          {filter === "steps" ? (
            <div className="pl-group">
              <p className="small muted">These steps never reach the report: they exist to feed other steps. Open one to see who reads it.</p>
              {hidden.map((s) => <button key={s.id} className={`pl-row pl-row-step ${sel === s.id ? "sel" : ""}`} onClick={() => setSel(s.id)}><span><KindIcon s={s} /> <code>{s.name}</code></span><span className="small muted">→ {s.readBy.join(", ") || "nothing uses it yet"}</span></button>)}
              <button className="pl-add" onClick={() => setEditor({})}>+ Add a step that feeds others</button>
            </div>
          ) : groups.map(([g, ts]) => (
            <div key={g} className="pl-group">
              {!(ts.length === 1 && ts[0].path === g) && <div className="pl-group-name small">{g}</div>}
              {ts.map((x) => {
                const src = x.from ? graph.byId.get(x.from) : null;
                return (
                  <button key={x.path} className={`pl-row ${sel === x.path ? "sel" : ""} ${attention(x) ? "bad" : ""}`} onClick={() => { setSel(x.path); setChanging(false); }}>
                    <code>{x.path.slice(g.length + 1) || x.path}</code>
                    <span className="small muted pl-src">{src ? <>← {src.name}{x.column && x.column !== x.path.split(".").pop() ? ` · ${x.column}` : ""}</> : x.required ? "needs a source" : "typed in the Form"}</span>
                    {attention(x) && <span className="pl-dot" aria-label="needs attention" />}
                  </button>
                );
              })}
            </div>
          ))}
        </aside>
        <section className="pl-chain" aria-label="How it's filled">
          {!sel && <div className="pl-empty muted">Pick a field on the left to see how it's filled, step by step.{need > 0 && <> Start with <button className="link" onClick={() => setFilter("attention")}>the {need} that need attention</button>.</>}</div>}
          {t && (
            <div className="pl-tree">
              <div className="pl-branch">
                <div className={`pl-card pl-target ${attention(t) ? "bad" : ""}`}>
                  <div className="small muted">Contract field</div>
                  <b><code>{t.path}</code></b>
                  <div className="small">{t.kind}{t.required ? " · required" : ""}</div>
                  {t.issue && <div className="small error">⚠ {t.issue}</div>}
                  {t.from && <button className="link small" onClick={() => setChanging(!changing)}>{changing ? "keep it" : "fill it from something else"}</button>}
                </div>
                <div className="pl-kids">
                  {(!t.from || changing) ? (
                    <div className="pl-branch"><div className="pl-card pl-ask">
                      <FillPicker path={t.path} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings} onNew={(o) => setEditor(o)} onDone={() => setChanging(false)} />
                    </div></div>
                  ) : <Chain g={graph} s={graph.byId.get(t.from)!} via={t.column ?? undefined} settings={settings} setSettings={setSettings} onOpen={openStep} seen={[]} focus={t.path} />}
                </div>
              </div>
            </div>
          )}
          {sel && !t && graph.byId.get(sel) && (() => {
            const st = graph.byId.get(sel)!;
            const reaches = [...lineage(graph, st.id).down].filter((d) => d.startsWith("t:")).map((d) => d.slice(2));
            return (
              <div className="pl-tree">
                <p className="small pl-uses">
                  <code>{st.name}</code> isn't in the report itself. {st.readBy.length ? <>It is read by {st.readBy.map((r, i) => <span key={r}>{i ? ", " : ""}<code>{r}</code></span>)}, and so reaches {reaches.length ? reaches.map((f, i) => <span key={f}>{i ? ", " : ""}<button className="link" onClick={() => { setFilter("all"); setSel(f); }}><code>{f}</code></button></span>) : "no contract field yet"}.</> : "Nothing reads it yet: add a step that uses it, or show it in the report with change."}
                </p>
                <Chain g={graph} s={st} settings={settings} setSettings={setSettings} onOpen={openStep} seen={[]} />
              </div>
            );
          })()}
        </section>
      </div>
      {editor && <div className="dg-sheet"><StepEditor key={JSON.stringify(editor)} open={editor} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings}
        onClose={() => setEditor(null)} onSaved={(_, next) => { setEditor(next); setChanging(false); }} /></div>}
    </div>
  );
}

function list(xs: string[], n = 3): string {
  return xs.length > n ? `${xs.slice(0, n).join(", ")} and ${xs.length - n} more` : xs.join(", ");
}

/** One step and, to its right, everything it reads, recursively. */
function Chain({ g, s, via, settings, setSettings, onOpen, seen, focus }: {
  g: Graph; s: Step; via?: string; settings: Settings; setSettings: (s: Settings) => void; onOpen: (s: Step) => void; seen: string[]; focus?: string;
}) {
  const ups = upstream(g, s);
  const others = s.fills.filter((f) => f !== focus);
  const loop = seen.includes(s.id);
  return (
    <div className="pl-branch">
      <div className={`pl-card pl-step pl-n-${s.missing ? "missing" : s.kind} ${s.status === "error" ? "bad" : ""}`}>
        <div className="pl-card-head"><KindIcon s={s} /><b><code>{s.name}</code></b><StepResult s={s} /></div>
        <div className="small muted">{kindWord(s)}{via ? <> · its column <code>{via}</code></> : null}{s.description ? ` · ${s.description}` : ""}</div>
        {s.kind === "input" && !s.missing ? <InputValue s={s} settings={settings} setSettings={setSettings} /> : !s.missing && <div className="dg-def mono" title={s.text}>{short(s.text, 90)}</div>}
        {s.error && <div className="small error">{s.error}</div>}
        {(others.length > 0 || s.readBy.length > 1) && <div className="small muted">shared: {[...(others.length ? [`fills ${list(others)}`] : []), ...(s.readBy.length ? [`read by ${list(s.readBy)}`] : [])].join(" · ")}</div>}
        {s.owner === "param" && <button className="link small" onClick={() => onOpen(s)}>{s.missing ? "Define…" : "change"}</button>}
        {s.owner === "field" && <span className="small muted">change its SQL under Field by field</span>}
      </div>
      {!loop && ups.length > 0 && (
        <div className="pl-kids">
          <span className="pl-hint">{s.name} needs {ups.map((u) => u.name).join(" and ")}</span>
          {ups.map((u) => <Chain key={u.id} g={g} s={u} settings={settings} setSettings={setSettings} onOpen={onOpen} seen={[...seen, s.id]} />)}
        </div>
      )}
    </div>
  );
}
