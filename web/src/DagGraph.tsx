// Data journey 1, "the graph": every step on one canvas, laid out in layers by what it reads. Inputs on one side,
// the data contract on the other (flip it), and lines for every "reads" and "fills". Add a step from anywhere:
// the + on a step ("use this to…"), a missing name (dashed), an unfilled field, or "Add a step".
import { useMemo, useState } from "react";
import type { Json } from "./api";
import { type EditorOpen, FillPicker, InputValue, KindIcon, type Settings, short, StepEditor, StepResult, useGraph } from "./DagShared";
import { draftsFor, kindWord, layout, lineage, type Step } from "./dagModel";

const COL_W = 230, GAP = 70, STEP_H = 74, ROWS_H = 46, T_H = 30, PAD = 12, TOP = 46;

export function DagGraph({ base, manifest, bindings, setBindings, dataWb, payload }: { base?: Settings;
  manifest: Json; bindings: string; setBindings: (b: string) => void; dataWb: File | null; payload: Json;
}) {
  const [tried, setSettings] = useState<Settings>({});
  const settings = useMemo(() => ({ ...base, ...tried }), [base, tried]);
  const { graph, catalog, err, busy } = useGraph(manifest, bindings, dataWb, payload, settings);
  const [flip, setFlip] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorOpen>(null);
  const [fill, setFill] = useState<string | null>(null);
  const [menu, setMenu] = useState<string | null>(null);

  const lay = useMemo(() => (graph ? layout(graph, flip) : null), [graph, flip]);
  const active = sel ?? hover;
  const lit = useMemo(() => {
    if (!graph || !active) return null;
    const { up, down } = lineage(graph, active);
    return new Set([active, ...up, ...down]);
  }, [graph, active]);

  if (err) return <p className="error">{err}</p>;
  if (!graph || !lay) return <p className="muted">Working out the journey…</p>;
  const isT = (id: string) => id.startsWith("t:");
  const colX = (c: number) => PAD + c * (COL_W + GAP);
  // each column stacks its cards: a step that gives one value is taller (it shows its value) than a table query
  const hOf = (id: string) => (isT(id) ? T_H : graph.byId.get(id)?.gives === "rows" ? ROWS_H : STEP_H);
  const ys = new Map<string, number>();
  const byCol = new Map<number, string[]>();
  for (const [id, c] of lay.col) byCol.set(c, [...(byCol.get(c) ?? []), id]);
  let height = 0;
  for (const ids of byCol.values()) {
    let at = TOP;
    for (const id of ids.sort((a, b) => lay.row.get(a)! - lay.row.get(b)!)) { ys.set(id, at); at += hOf(id); }
    height = Math.max(height, at + PAD);
  }
  const y = (id: string) => ys.get(id) ?? TOP;
  const tCol = lay.col.get(`t:${graph.targets[0]?.path}`) ?? lay.cols - 1;
  const width = colX(lay.cols) - GAP + PAD;

  // lines: a step to each step that reads it; a step to each field it fills
  const lines: { key: string; d: string; a: string; z: string; kind: "reads" | "fills" | "bulk" }[] = [];
  const mid = (id: string) => y(id) + (hOf(id) - 8) / 2;
  const link = (a: string, z: string, kind: "reads" | "fills") => {
    if (!lay.col.has(a) || !lay.col.has(z)) return;
    const ca = lay.col.get(a)!, cz = lay.col.get(z)!;
    const right = cz > ca;
    const x1 = colX(ca) + (right ? COL_W : 0), x2 = colX(cz) + (right ? 0 : COL_W);
    const c = Math.max(30, Math.abs(x2 - x1) / 2) * (right ? 1 : -1);
    lines.push({ key: `${a}>${z}`, a, z, kind: kind === "reads" && graph.byId.get(z)?.gives === "rows" ? "bulk" : kind, d: `M${x1},${mid(a)} C${x1 + c},${mid(a)} ${x2 - c},${mid(z)} ${x2},${mid(z)}` });
  };
  for (const s of graph.steps) {
    for (const r of s.reads) link(`p:${r}`, s.id, "reads");
    for (const f of s.fills) link(s.id, `t:${f}`, "fills");
  }
  const lineCls = (l: (typeof lines)[number]) => `dg-line ${l.kind} ${lit ? (lit.has(l.a) && lit.has(l.z) ? "lit" : "dim") : ""}`;
  const pick = (id: string) => { setSel(sel === id ? null : id); setMenu(null); };
  const selStep = sel && !isT(sel) ? graph.byId.get(sel) : null;
  const selT = sel && isT(sel) ? graph.targets.find((t) => `t:${t.path}` === sel) : null;

  const useIt = (s: Step, how: "lookup" | "formula" | "report") => {
    setMenu(null);
    if (how === "report") { setSel(s.id); setEditor({ step: s, why: `Pick the contract field ${s.name} fills, under "Show in the report".` }); return; }
    if (how === "formula") { setEditor({ draft: { kind: "formula", name: "", text: s.name, why: "" }, why: `A new step worked out from ${s.name}` }); return; }
    const t = catalog?.tables.find((x) => x.columns.some((c) => c.toLowerCase() === s.name.toLowerCase()));
    const col = t?.columns.find((c) => c.toLowerCase() !== s.name.toLowerCase() && !c.endsWith("_id")) ?? "…";
    setEditor({ draft: { kind: "query", name: "", text: t ? `SELECT ${col} FROM ${t.name} WHERE ${s.name} = :${s.name}` : `SELECT … FROM … WHERE … = :${s.name}`, why: "" },
      why: t ? `${t.name} has a ${s.name} column: pick the column to look up and name the new step` : `A new lookup that reads ${s.name}` });
  };

  const titles = Array.from({ length: lay.cols }, (_, i) => {
    const l = flip ? lay.cols - 1 - i : i;
    if (l === lay.cols - 1) { const b = graph.targets.filter((x) => x.broken).length; return { t: "Data contract", n: `${graph.targets.filter((x) => x.from).length} of ${graph.targets.length} filled${b ? ` · ${b} get no value` : ""}` }; }
    if (l === 0) return { t: "What the run is given", n: "inputs (layer 0)" };
    return { t: `Layer ${l}`, n: l === 1 ? "reads only the inputs" : `reads layer ${l - 1} or earlier` };
  });

  return (
    <div className="dg-wrap">
      <div className="dg-toolbar">
        <p className="small muted dg-lede">Every value is a <b>step</b>: given by the run <span className="dg-kind dg-kind-input">✎</span>, looked up with SQL <span className="dg-kind dg-kind-query">⛁</span> or worked out <span className="dg-kind dg-kind-formula">ƒ</span>. A step runs once everything it reads is known, so the layers come from the lines, not from a fixed plan. Click a step to see its whole path; use <b>+</b> to build on it.</p>
        <div className="row">
          <button onClick={() => setEditor({})}>+ Add a step</button>
          <button className="link" onClick={() => setFlip(!flip)} aria-pressed={flip}>{flip ? "Inputs on the left" : "Contract on the left"}</button>
          {busy && <span className="small muted">updating…</span>}
        </div>
      </div>
      {graph.gaps.length > 0 && (
        <div className="dg-banner">⚠ {graph.gaps.map((g) => <button key={g.id} className="link" onClick={() => setEditor({ step: g, draft: draftsFor(g.name, graph, catalog)[0], why: `${g.readBy.join(", ")} read${g.readBy.length === 1 ? "s" : ""} ${g.name}, but no step gives it` })}><code>{g.name}</code></button>)} {graph.gaps.length === 1 ? "is" : "are"} read but not defined: define {graph.gaps.length === 1 ? "it" : "them"} to finish the graph.</div>
      )}
      <div className="dg-canvas-scroll">
        <div className="dg-canvas" style={{ width, height }}>
          {titles.map((t, i) => <div key={i} className="dg-coltitle" style={{ left: colX(i), width: COL_W }}><b>{t.t}</b><span className="small muted">{t.n}</span></div>)}
          <svg className="dg-svg" width={width} height={height} aria-hidden>
            <defs><marker id="dg-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#94a3b8" /></marker></defs>
            {lines.map((l) => <path key={l.key} d={l.d} className={lineCls(l)} markerEnd="url(#dg-arrow)" />)}
          </svg>
          {graph.steps.map((s) => (
            <div key={s.id} className={`dg-node dg-n-${s.missing ? "missing" : s.kind} ${s.status === "error" && !s.missing ? "bad" : ""} ${lit ? (lit.has(s.id) ? "lit" : "dim") : ""} ${sel === s.id ? "sel" : ""}`}
              style={{ left: colX(lay.col.get(s.id)!), top: y(s.id), width: COL_W, height: hOf(s.id) - 10 }}
              role="button" tabIndex={0} aria-pressed={sel === s.id} aria-label={`${s.name}, ${kindWord(s)}`}
              onClick={() => pick(s.id)} onKeyDown={(e) => { if (e.key === "Enter") pick(s.id); }}
              onMouseEnter={() => setHover(s.id)} onMouseLeave={() => setHover(null)}>
              <div className="dg-node-head"><KindIcon s={s} /><b className="dg-name">{s.name}</b>{s.kind !== "input" && <StepResult s={s} />}</div>
              {s.kind === "input" && !s.missing ? <InputValue s={s} settings={settings} setSettings={setSettings} />
                : s.gives === "rows" ? null : <div className="dg-def mono" title={s.text}>{s.missing ? `read by ${s.readBy.join(", ")}` : s.error?.startsWith("waits for") ? s.error : short(s.text, 64)}</div>}
              {!s.missing && s.gives === "value" && (
                <button className="dg-plus" style={flip ? { left: -12 } : { right: -12 }} aria-label={`Use ${s.name} for a new step`} onClick={(e) => { e.stopPropagation(); setMenu(menu === s.id ? null : s.id); }}>+</button>
              )}
              {s.missing && <button className="dg-define" onClick={(e) => { e.stopPropagation(); setEditor({ step: s, draft: draftsFor(s.name, graph, catalog)[0], why: `${s.readBy.join(", ")} read${s.readBy.length === 1 ? "s" : ""} ${s.name}, but no step gives it` }); }}>Define…</button>}
              {menu === s.id && (
                <div className="dg-menu" role="menu" onClick={(e) => e.stopPropagation()} style={flip ? { right: "100%" } : { left: "100%" }}>
                  <div className="small muted">Use <code>{s.name}</code> to…</div>
                  <button role="menuitem" onClick={() => useIt(s, "lookup")}>⛁ look something up</button>
                  <button role="menuitem" onClick={() => useIt(s, "formula")}>ƒ work something out</button>
                  <button role="menuitem" onClick={() => useIt(s, "report")}>→ show it in the report</button>
                </div>
              )}
            </div>
          ))}
          {graph.targets.map((t) => {
            const id = `t:${t.path}`;
            const bad = !!t.issue || t.broken || (!t.from && t.required);
            return (
              <div key={id} className={`dg-target ${t.from ? "" : "open"} ${bad ? "bad" : ""} ${lit ? (lit.has(id) ? "lit" : "dim") : ""} ${sel === id ? "sel" : ""}`}
                style={{ left: colX(tCol), top: y(id), width: COL_W, height: T_H - 4 }} role="button" tabIndex={0} aria-pressed={sel === id}
                onClick={() => pick(id)} onKeyDown={(e) => { if (e.key === "Enter") pick(id); }} onMouseEnter={() => setHover(id)} onMouseLeave={() => setHover(null)}
                title={t.issue ?? t.error ?? (t.from ? `${t.from.slice(2)}${t.column ? ` · ${t.column}` : ""}` : "typed in the Form")}>
                <code>{t.path}</code>
                {!t.from ? <span className="small dg-open">{t.required ? "needs a source" : "typed"}</span> : t.issue ? <span className="small dg-open">⚠ name</span> : t.broken ? <span className="small dg-open">no value</span> : null}
              </div>
            );
          })}
        </div>
      </div>
      {(selStep || selT) && !editor && (
        <div className="dg-inspect">
          {selStep && <Inspect s={selStep} onEdit={() => setEditor({ step: selStep })} />}
          {selT && (fill === selT.path || !selT.from
            ? <FillPicker path={selT.path} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings} onNew={(o) => { setFill(null); setEditor(o); }} onDone={() => setFill(null)} />
            : <div className="small"><b><code>{selT.path}</code></b> ← {selT.from!.slice(2)}{selT.column ? <> · column <code>{selT.column}</code></> : ""} <span className="muted">({selT.how})</span>{selT.issue && <span className="error"> ⚠ {selT.issue}</span>} <button className="link" onClick={() => setFill(selT.path)}>change</button></div>)}
        </div>
      )}
      {editor && <div className="dg-sheet"><StepEditor key={JSON.stringify(editor)} open={editor} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings}
        onClose={() => setEditor(null)} onSaved={(name, next) => { setEditor(next); setSel(`p:${name}`); }} /></div>}
    </div>
  );
}

function Inspect({ s, onEdit }: { s: Step; onEdit: () => void }) {
  return (
    <div className="small dg-inspect-step">
      <div><KindIcon s={s} /> <b>{s.name}</b> · {kindWord(s)} · layer {s.layer} · <StepResult s={s} />{s.owner === "param" && !s.missing && <> · <button className="link" onClick={onEdit}>change</button></>}</div>
      {s.description && <div className="muted">{s.description}</div>}
      {s.kind !== "input" && <code className="dg-code">{s.text}</code>}
      {s.error && <div className="error">{s.error}</div>}
      <div className="muted">
        {s.reads.length ? <>Reads {s.reads.join(", ")}. </> : null}
        {s.readBy.length ? <>Read by {s.readBy.join(", ")}. </> : null}
        {s.fills.length ? <>Fills {s.fills.join(", ")}.</> : s.readBy.length ? <>Doesn't reach the report itself: it feeds other steps.</> : <>Nothing uses it yet.</>}
        {s.owner === "field" && <> The SQL of a query that fills report tables is changed under <b>Field by field</b>.</>}
      </div>
    </div>
  );
}
