// Data journey 3, "the recipe": the steps as a list, in the order a run works them out, with a map of the whole
// graph beside it. A to-do list at the top says what the system found (a name nothing gives, a field with no
// source, a name that doesn't match) and offers ready-made fixes. Add a step anywhere; its place in the order
// follows from what it reads, and the list says where it landed and why.
import { useMemo, useState } from "react";
import type { Json } from "./api";
import { type EditorOpen, FillPicker, InputValue, KindIcon, type Settings, StepEditor, StepResult, useGraph } from "./DagShared";
import { draftsFor, type Graph, inOrder, kindWord, layout, lineage, type Step } from "./dagModel";

export function DagRecipe({ base, manifest, bindings, setBindings, dataWb, payload }: { base?: Settings;
  manifest: Json; bindings: string; setBindings: (b: string) => void; dataWb: File | null; payload: Json;
}) {
  const [tried, setSettings] = useState<Settings>({});
  const settings = useMemo(() => ({ ...base, ...tried }), [base, tried]);
  const { graph, catalog, err, busy } = useGraph(manifest, bindings, dataWb, payload, settings);
  const [sel, setSel] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorOpen>(null);
  const [fill, setFill] = useState<string | null>(null);
  const [landed, setLanded] = useState<string | null>(null);
  const [showRows, setShowRows] = useState(true);

  const lit = useMemo(() => {
    if (!graph || !sel) return null;
    const { up, down } = lineage(graph, sel);
    return { up, down };
  }, [graph, sel]);

  if (err) return <p className="error">{err}</p>;
  if (!graph) return <p className="muted">Working out the journey…</p>;
  const ordered = inOrder(graph).filter((s) => !s.missing);
  const byLayer = Array.from({ length: graph.layers + 1 }, (_, l) => ordered.filter((s) => s.layer === l));
  const todo = todos(graph);
  const where = landed ? graph.byId.get(`p:${landed}`) : null;

  const tag = (s: Step) => (lit ? (s.id === sel ? "sel" : lit.up.has(s.id) ? "up" : lit.down.has(s.id) ? "down" : "dim") : "");
  return (
    <div className="rc-wrap">
      <div className="rc-main">
        <p className="small muted">The recipe a run follows, top to bottom. Each step says what it reads and what it gives; a step can only run after what it reads, so the <b>layers</b> are worked out for you. Click a step to see what it comes from (above, blue) and what it feeds (below, green).</p>
        {todo.length > 0 && (
          <div className="rc-todo" aria-label="To do">
            <b className="small">To do ({todo.length})</b>
            {todo.map((x) => (
              <div key={x.key} className="rc-todo-row small">
                <span>⚠ {x.text}</span>
                {x.gap && draftsFor(x.gap.name, graph, catalog).slice(0, 2).map((d, i) => (
                  <button key={i} className="rc-fix" onClick={() => setEditor({ step: x.gap, draft: d, why: x.text })}>{d.kind === "query" ? `look it up: ${d.why}` : d.kind === "input" ? "the run gives it" : "work it out"}</button>
                ))}
                {x.path && <button className="rc-fix" onClick={() => setFill(x.path!)}>choose a source…</button>}
              </div>
            ))}
          </div>
        )}
        {where && <div className="rc-landed small">✓ <code>{where.name}</code> is in layer {where.layer}{where.reads.length ? <> because it reads {where.reads.map((r, i) => <span key={r}>{i ? (i === where.reads.length - 1 ? " and " : ", ") : ""}<code>{r}</code></span>)}{where.layer > 1 ? ` (layer ${where.layer - 1})` : ""}</> : ""}. <button className="link" onClick={() => setLanded(null)}>ok</button></div>}
        {fill && <div className="rc-fillbox"><FillPicker path={fill} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings} onNew={(o) => { setFill(null); setEditor(o); }} onDone={() => setFill(null)} /><button className="link small" onClick={() => setFill(null)}>cancel</button></div>}
        {byLayer.map((list, l) => {
          const vals = list.filter((s) => s.gives === "value"), rows = list.filter((s) => s.gives === "rows");
          return (
            <section key={l} className="rc-layer">
              <div className="rc-layer-head">
                <span className="rc-layer-no">{l}</span>
                <b>{l === 0 ? "What the run is given" : `Layer ${l}`}</b>
                <span className="small muted">{l === 0 ? "typed on the run screen or set by the scheduler" : l === 1 ? "needs only the inputs" : `needs something from layer ${l - 1}`}</span>
                {busy && l === 0 && <span className="small muted">updating…</span>}
              </div>
              {vals.map((s) => <Row key={s.id} s={s} tag={tag(s)} onSel={() => setSel(sel === s.id ? null : s.id)} onEdit={() => setEditor({ step: s })} settings={settings} setSettings={setSettings} />)}
              {rows.length > 0 && (
                <div className="rc-rows">
                  <button className="link small" onClick={() => setShowRows(!showRows)}>{showRows ? "▾" : "▸"} {rows.length} quer{rows.length === 1 ? "y" : "ies"} that fill report tables and values</button>
                  {showRows && <div className="rc-q small muted"><span /><span>query</span><span>fills</span><span>gives</span></div>}
                  {showRows && <div className="rc-qlist">{rows.map((s) => <QueryLine key={s.id} s={s} tag={tag(s)} onSel={() => setSel(sel === s.id ? null : s.id)} />)}</div>}
                </div>
              )}
              <button className="rc-insert small" onClick={() => setEditor({ why: l === 0 ? "A new input: the run gives it." : `A new step. It lands in layer ${l} if the latest thing it reads is in layer ${l - 1}.`, draft: { kind: l === 0 ? "input" : "query", name: "", text: l === 0 ? "text" : "", why: "" } })}>+ add a step {l === 0 ? "the run is given" : "here"}</button>
            </section>
          );
        })}
        <section className="rc-layer rc-contract">
          <div className="rc-layer-head"><span className="rc-layer-no">✓</span><b>Data contract</b><span className="small muted">{graph.targets.filter((t) => t.from).length} of {graph.targets.length} fields filled from the steps above{graph.targets.some((t) => t.broken) ? <span className="error"> · {graph.targets.filter((t) => t.broken).length} get no value this run</span> : ""}{graph.targets.some((t) => !t.from) ? "; the rest are typed in the Form" : ""}</span></div>
          <div className="rc-targets">
            {graph.targets.map((t) => {
              const id = `t:${t.path}`;
              const on = lit?.down.has(id) || (sel === id);
              return <button key={t.path} className={`rc-t ${t.from ? "" : "open"} ${t.issue || t.broken ? "bad" : ""} ${lit ? (on ? "down" : "dim") : ""}`} onClick={() => (t.from ? setSel(sel === id ? null : id) : setFill(t.path))}
                title={t.issue ?? (t.from ? `${t.from.slice(2)}${t.column ? ` · ${t.column}` : ""}` : "no source: typed in the Form")}><code>{t.path}</code></button>;
            })}
          </div>
        </section>
      </div>
      <aside className="rc-side" aria-label="Map of the steps">
        <MiniMap g={graph} sel={sel} lit={lit} onSel={(id) => setSel(sel === id ? null : id)} />
        {sel && <Detail g={graph} id={sel} />}
      </aside>
      {editor && <div className="dg-sheet"><StepEditor key={JSON.stringify(editor)} open={editor} graph={graph} catalog={catalog} bindings={bindings} setBindings={setBindings}
        onClose={() => setEditor(null)} onSaved={(name, next) => { setEditor(next); setLanded(name); setSel(`p:${name}`); }} /></div>}
    </div>
  );
}

function Row({ s, tag, onSel, onEdit, settings, setSettings }: { s: Step; tag: string; onSel: () => void; onEdit?: () => void; settings: Settings; setSettings: (s: Settings) => void }) {
  return (
    <div className={`rc-step ${tag} ${s.status === "error" ? "bad" : ""}`} role="button" tabIndex={0} onClick={onSel} onKeyDown={(e) => { if (e.key === "Enter") onSel(); }}>
      <KindIcon s={s} />
      <div className="rc-step-main">
        <div className="rc-step-head"><b><code>{s.name}</code></b><span className="small muted">{kindWord(s)}</span>{s.description && <span className="small muted">· {s.description}</span>}</div>
        {s.kind === "input" ? <InputValue s={s} settings={settings} setSettings={setSettings} /> : <code className={`rc-def ${s.text.split("\n").length > 2 ? "long" : ""}`}>{s.text}</code>}
        {s.error && <div className="small error">{s.error}</div>}
        <div className="rc-io small">
          {s.reads.length > 0 && <span>reads {s.reads.map((r) => <span key={r}> <code className="rc-chip">{r}</code></span>)}</span>}
          <span>gives <StepResult s={s} /></span>
          {s.readBy.length > 0 && <span>→ read by {s.readBy.slice(0, 4).map((r) => <span key={r}> <code className="rc-chip">{r}</code></span>)}{s.readBy.length > 4 && <span className="muted"> and {s.readBy.length - 4} more</span>}</span>}
          {s.fills.length > 0 && <span>→ fills {s.fills.slice(0, 4).map((f) => <span key={f}> <code className="rc-chip t">{f}</code></span>)}{s.fills.length > 4 && ` +${s.fills.length - 4}`}</span>}
          {!s.fills.length && !s.readBy.length && <span className="muted">nothing uses it yet</span>}
        </div>
      </div>
      {onEdit && <button className="link small" onClick={(e) => { e.stopPropagation(); onEdit(); }}>change</button>}
    </div>
  );
}

/** A query that fills report tables, on one line; its SQL opens when it is picked. */
function QueryLine({ s, tag, onSel }: { s: Step; tag: string; onSel: () => void }) {
  return (
    <div className={`rc-q ${tag}`} role="button" tabIndex={0} onClick={onSel} onKeyDown={(e) => { if (e.key === "Enter") onSel(); }} title={`reads ${s.reads.join(", ")}`}>
      <KindIcon s={s} /><code>{s.name}</code>
      <span className="rc-q-fills">→ {s.fills.join(", ") || "nothing"}</span>
      <StepResult s={s} />
      {tag === "sel" && <code className="rc-def rc-q-sql">{s.text}</code>}
      {tag === "sel" && <span className="rc-q-sql small">reads {s.reads.map((r) => <span key={r}> <code className="rc-chip">{r}</code></span>)} · change its SQL under <b>Field by field</b></span>}
    </div>
  );
}

/** What the system found that needs a decision, in words. */
function todos(g: Graph): { key: string; text: string; gap?: Step; path?: string }[] {
  const out: { key: string; text: string; gap?: Step; path?: string }[] = [];
  for (const s of g.gaps) out.push({ key: s.id, gap: s, text: `${s.readBy.join(", ")} read${s.readBy.length === 1 ? "s" : ""} ${s.name}, but no step gives it.` });
  for (const t of g.targets) {
    if (t.issue) out.push({ key: `i:${t.path}`, path: t.path, text: `${t.path}: ${t.issue}.` });
    else if (t.broken && !g.gaps.length) out.push({ key: `b:${t.path}`, path: t.path, text: `${t.path} gets no value: ${t.error ?? "its step failed"}.` });
    else if (!t.from && t.required) out.push({ key: `t:${t.path}`, path: t.path, text: `${t.path} is required and nothing fills it.` });
  }
  for (const s of g.steps) if (s.status === "error" && !s.missing && !s.error?.startsWith("waits for")) out.push({ key: `e:${s.id}`, text: `${s.name} failed: ${s.error}` });
  return out;
}

/** The whole graph, small: one dot per step in its layer, lines for "reads", the contract as a bar. */
function MiniMap({ g, sel, lit, onSel }: { g: Graph; sel: string | null; lit: { up: Set<string>; down: Set<string> } | null; onSel: (id: string) => void }) {
  const lay = layout(g);
  const W = 260, colW = W / Math.max(2, lay.cols), rowH = 18;
  const steps = g.steps.filter((s) => !s.missing || true);
  const maxRow = Math.max(1, ...steps.map((s) => lay.row.get(s.id) ?? 0)) + 1;
  const H = maxRow * rowH + 30;
  const pos = (id: string) => ({ x: (lay.col.get(id) ?? 0) * colW + colW / 2, y: 22 + (lay.row.get(id) ?? 0) * rowH });
  const filled = g.targets.filter((t) => t.from).length;
  return (
    <div className="rc-map">
      <div className="small"><b>Map</b> <span className="muted">inputs → layers → contract</span></div>
      <svg width={W} height={H} role="img" aria-label="Map of the steps by layer">
        {Array.from({ length: lay.cols - 1 }, (_, c) => <text key={c} x={c * colW + colW / 2} y={10} textAnchor="middle" className="rc-map-l">{c === 0 ? "in" : c}</text>)}
        <text x={(lay.cols - 1) * colW + colW / 2} y={10} textAnchor="middle" className="rc-map-l">contract</text>
        {steps.flatMap((s) => s.reads.map((r) => {
          const a = pos(`p:${r}`), z = pos(s.id);
          const on = lit && (sel === s.id || lit.up.has(s.id) || lit.down.has(s.id)) && (sel === `p:${r}` || lit.up.has(`p:${r}`) || lit.down.has(`p:${r}`));
          return <line key={`${r}>${s.id}`} x1={a.x} y1={a.y} x2={z.x} y2={z.y} className={`rc-map-e ${on ? "on" : ""}`} />;
        }))}
        {steps.map((s) => {
          const p = pos(s.id);
          const st = sel === s.id ? "sel" : lit?.up.has(s.id) ? "up" : lit?.down.has(s.id) ? "down" : lit ? "dim" : "";
          return <g key={s.id} onClick={() => onSel(s.id)} className={`rc-map-n ${st} k-${s.missing ? "missing" : s.kind}`} style={{ cursor: "pointer" }}>
            <circle cx={p.x} cy={p.y} r={s.gives === "rows" ? 4 : 6} /><title>{s.name} · {kindWord(s)}</title>
          </g>;
        })}
        <rect x={(lay.cols - 1) * colW + 6} y={16} width={colW - 12} height={H - 24} rx={4} className="rc-map-c" />
        <text x={(lay.cols - 1) * colW + colW / 2} y={H / 2 + 4} textAnchor="middle" className="rc-map-l">{filled}/{g.targets.length}</text>
      </svg>
    </div>
  );
}

function Detail({ g, id }: { g: Graph; id: string }) {
  const s = g.byId.get(id);
  const t = id.startsWith("t:") ? g.targets.find((x) => `t:${x.path}` === id) : null;
  const { up } = lineage(g, id);
  const chain = [...up].map((u) => g.byId.get(u)!).filter(Boolean).sort((a, b) => a.layer - b.layer);
  return (
    <div className="rc-detail small">
      <b><code>{s?.name ?? t?.path}</code></b>
      {t && <div>← {t.from?.slice(2)}{t.column ? ` · ${t.column}` : ""} <span className="muted">({t.how})</span></div>}
      <div className="muted">Comes from {chain.length ? chain.map((c) => <code key={c.id} className="rc-chip">{c.name}</code>) : "nothing before it: the run gives it"}</div>
      {s && (s.fills.length > 0 || s.readBy.length > 0) && <div className="muted">Ends up in {[...lineage(g, id).down].filter((d) => d.startsWith("t:")).length} contract field(s)</div>}
    </div>
  );
}
