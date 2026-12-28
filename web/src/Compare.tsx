/** A client sends a sample: their pages beside ours, one decision per page, then what to start from.
 *  The sample is only read; it doesn't become a report unless someone chooses to start from it. */
import { useEffect, useMemo, useState } from "react";
import { getBlob, getJson, postForm, postJson, PPTX } from "./api";
import { Badge, FilePick } from "./components";
import { useSlideImages } from "./slideRender";
import { plural } from "./sharedModel";
import { sourceLabel } from "./guidedModel";
import { acceptSure, list, nextOpen, outcome, outcomeText, pageName, toDecide, whyText, type Choice, type Compared, type OurPage, type SamplePage, type Suggestion } from "./compareModel";

const decks = new Map<string, Promise<File>>(); // our reports with made-up data, fetched when one of their pages is first shown
function ourDeck(slug: string): Promise<File> {
  let d = decks.get(slug);
  if (!d) {
    d = getBlob(`/api/requests/reports/${slug}`).then((b) => new File([b], `${slug}.pptx`, { type: PPTX }));
    d.catch(() => decks.delete(slug));
    decks.set(slug, d);
  }
  return d;
}
const OURS_SIZE: [number, number] = [12192000, 6858000];

function Shot({ file, n, size, label }: { file: File | null; n: number; size: [number, number]; label: string }) {
  const { images, status } = useSlideImages(file, size, 960);
  const [big, setBig] = useState(false);
  useEffect(() => { if (!big) return; const f = (e: KeyboardEvent) => { if (e.key === "Escape") setBig(false); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [big]);
  return (<div className="sp-slide" style={{ aspectRatio: `${size[0]} / ${size[1]}` }}>
    {images?.[n] ? <button className="sp-zoom" title="Click to enlarge" onClick={() => setBig(true)}><img src={images[n]} alt={label} /></button>
      : <span className="muted small">{status === "failed" || (status === "ready" && images) ? "This page can't be drawn here" : "Drawing the page…"}</span>}
    {big && images && <div className="lightbox" role="dialog" aria-modal="true" aria-label={label} onClick={() => setBig(false)}><img className="sp-bigimg" src={images[n]} alt={`${label}, enlarged`} /></div>}
  </div>);
}
function OurShot({ page }: { page: OurPage }) {
  const [file, setFile] = useState<File | null>(null);
  const [err, setErr] = useState(false);
  useEffect(() => { let live = true; setFile(null); setErr(false); ourDeck(page.report).then((f) => { if (live) setFile(f); }).catch(() => { if (live) setErr(true); }); return () => { live = false; }; }, [page.report]);
  return err ? <p className="muted small">Our page can't be shown right now.</p> : <Shot file={file} n={page.slide} size={OURS_SIZE} label={`Our page: ${page.title}`} />;
}

type Props = { value: Compared | null; set: (c: Compared | null) => void; clients: { id: string; name: string }[]; cid: string; setCid: (id: string) => void; reportName: (slug: string) => string;
  setUp: (slug: string, clientId: string) => void; openReport: (slug: string) => void; openSample: (f: File) => void };

export function CompareStep(p: Props) {
  const [samples, setSamples] = useState<{ id: string; name: string; client: string }[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { let live = true; getJson("/api/requests/samples").then((r) => { if (live) setSamples(r.samples); }).catch(() => {}); return () => { live = false; }; }, []);
  async function start(get: () => Promise<File>, name: string) {
    setErr(null); setBusy(name);
    try {
      const file = await get();
      p.set({ file, name, res: await postForm("/api/requests/compare", { template: file }), choices: {}, also: [] });
    } catch (e) { setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); } finally { setBusy(null); }
  }
  if (p.value) return <Decide key={p.value.name} {...p} c={p.value} />;
  return (<div className="cp-start">
    <h3>What did the client send?</h3>
    <p className="muted">Add their PowerPoint. Each page is put beside the closest pages of our reports, so you only build what we don't have.</p>
    <div className="row"><FilePick label="Choose their .pptx" accept=".pptx" onFile={(f) => void start(async () => f, f.name)} />
      <label className="gj-client">Client <select aria-label="Client" value={p.cid} onChange={(e) => p.setCid(e.target.value)}><option value="">Not chosen</option>{p.clients.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label></div>
    {busy && <p className="muted" aria-live="polite">Comparing {busy} with our reports… The first time takes a few seconds.</p>}
    {err && <p className="error-text">{err}</p>}
    {samples.length > 0 && <><h4>Or try a made-up one</h4><ul className="cp-samples">{samples.map((s) => <li key={s.id}><button className="link" disabled={!!busy} onClick={() => { p.setCid(s.client);
      void start(async () => new File([await getBlob(`/api/requests/samples/${s.id}`)], `${s.id}.pptx`, { type: PPTX }), s.name.split(":")[0]); }}>{s.name}</button></li>)}</ul></>}
    <p className="muted small">The file is only read for the comparison. It doesn't become a report.</p>
  </div>);
}

function Decide({ c, set, clients, cid, setCid, reportName, setUp, openReport, openSample }: Props & { c: Compared }) {
  const { look, sure, shared } = toDecide(c);
  const all = [...look, ...sure];
  const [at, setAt] = useState<number | null>(() => nextOpen(c, c.choices, null));
  const left = all.filter((x) => !c.choices[x.slide]).length;
  const choose = (n: number, ch: Choice) => { const choices = { ...c.choices, [n]: ch }; set({ ...c, choices }); setAt(nextOpen(c, choices, n)); };
  const ours = useMemo(() => new Map(c.res.ours.map((x) => [x.key, x])), [c.res]);
  const clear = sure.filter((x) => !c.choices[x.slide]).length;
  const said = (x: SamplePage) => { const ch = c.choices[x.slide]; if (!ch) return null; return ch.use === "out" ? "Left out" : ch.use === "theirs" ? "Build a page like theirs" : <>Use ours: <b>{ours.get(ch.key!)?.title}</b> <span className="muted">from {reportName(ours.get(ch.key!)!.report)}</span></>; };
  const row = (x: SamplePage) => (
    <li key={x.slide} className={`${at === x.slide ? "open" : ""} ${c.choices[x.slide] ? "done" : ""}`}>
      <button className="gj-step-head" aria-expanded={at === x.slide} onClick={() => setAt(at === x.slide ? null : x.slide)}><span className="gj-num">{c.choices[x.slide] ? "✓" : x.slide + 1}</span>
        <span className="gj-step-title"><b>{pageName(x)}</b><small>{said(x) ?? (x.match === "none" ? "Nothing close found" : <>Closest: {ours.get(x.closest[0].key)?.title}, {reportName(ours.get(x.closest[0].key)!.report)}</>)}</small></span>
        <span className="small muted">{at === x.slide ? "" : c.choices[x.slide] ? "Change" : "Decide"}</span></button>
      {at === x.slide && <Pair x={x} c={c} ours={ours} reportName={reportName} choose={(ch) => choose(x.slide, ch)} />}
    </li>);
  return (<div className="cp">
    <div className="cp-head"><div><h3>{c.name}</h3><p className="muted small">{plural(all.length, "page")} to decide{left > 0 && left < all.length ? `, ${left} left` : left ? "" : ", all done"}.{" "}
      {shared.length > 0 && <>Not compared: {shared.map((x, i) => <span key={x.slide}>{i > 0 && ", "}{pageName(x)} (<button className="link small cp-too" aria-label={`Compare ${pageName(x)} too`} onClick={() => set({ ...c, also: [...c.also, x.slide] })}>compare it too</button>)</span>)}. Our shared {shared.some((x) => x.shared === "disclosures") ? "cover and disclosures are" : "cover is"} used.</>}</p></div>
      <div className="row small"><label className="gj-client">Client <select aria-label="Client" value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Not chosen</option>{clients.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <button className="secondary small" onClick={() => set(null)}>Compare another</button></div></div>
    {!all.length && <p>There is nothing to compare: the file has only a cover, contents or disclosures.</p>}
    {look.length > 0 && <><h4>Needs your eye</h4><ul className="gj-steps">{look.map(row)}</ul></>}
    {sure.length > 0 && <><div className="cp-sure"><h4>Looks the same as ours</h4>{clear > 0 && <button className="secondary small" onClick={() => { const choices = acceptSure(c); set({ ...c, choices }); setAt(nextOpen(c, choices, null)); }}>Use ours for {clear === 1 ? "this page" : `these ${clear}`}</button>}</div>
      <ul className="gj-steps">{sure.map(row)}</ul></>}
    {all.length > 0 && (left ? <p className="muted cp-wait">What to start from appears here once every page is decided.</p>
      : <Outcome c={c} cid={cid} who={clients.find((x) => x.id === cid)?.name ?? ""} reportName={reportName} setUp={setUp} openReport={openReport} openSample={openSample} />)}
  </div>);
}

/** Their page and ours, side by side. */
function Pair({ x, c, ours, reportName, choose }: { x: SamplePage; c: Compared; ours: Map<string, OurPage>; reportName: (s: string) => string; choose: (ch: Choice) => void }) {
  const [key, setKey] = useState<string>(c.choices[x.slide]?.key ?? (x.match === "none" ? "" : x.closest[0].key));
  const near = x.closest.filter((n) => n.score > 0);
  const n = near.find((v) => v.key === key);
  const why = n && whyText(n);
  const mine = key ? ours.get(key) : undefined;
  const others = c.res.ours.filter((o) => !near.some((v) => v.key === o.key));
  return (<div className="cp-pair">
    <div><h5>Theirs</h5><Shot file={c.file} n={x.slide} size={c.res.slide_size} label={`Their page: ${pageName(x)}`} />
      {x.picture && <p className="small">This page is a picture, so only its title could be compared.</p>}</div>
    <div><h5>Ours{mine && <>: {mine.title} <span className="muted">{reportName(mine.report)}</span></>}</h5>
      {mine ? <OurShot page={mine} /> : <div className="sp-slide cp-none"><span className="muted">We found nothing close. Check the pages below before building a new one.</span></div>}
      {why && (why.both || why.missing) && <p className="small">{why.both} {why.missing && <b>{why.missing}</b>}</p>}
      <div className="cp-near" role="group" aria-label="Our closest pages">{near.map((v) => { const o = ours.get(v.key)!; return <button key={v.key} aria-pressed={key === v.key} className={`chip ${key === v.key ? "on" : ""}`} onClick={() => setKey(v.key)}>{o.title}<small>{reportName(o.report)}</small></button>; })}
        <select aria-label="Another of our pages" value={others.some((o) => o.key === key) ? key : ""} onChange={(e) => e.target.value && setKey(e.target.value)}><option value="">Another of our pages…</option>
          {[...new Set(others.map((o) => o.report))].map((r) => <optgroup key={r} label={reportName(r)}>{others.filter((o) => o.report === r).map((o) => <option key={o.key} value={o.key}>{o.title}</option>)}</optgroup>)}</select></div>
    </div>
    <div className="cp-do row"><button disabled={!key} onClick={() => choose({ use: "ours", key })}>Use ours</button><button className="secondary" onClick={() => choose({ use: "theirs" })}>Build theirs</button><button className="secondary" onClick={() => choose({ use: "out" })}>Leave out</button></div>
  </div>);
}

function Outcome({ c, cid, who, reportName, setUp, openReport, openSample }: { c: Compared; cid: string; who: string } & Pick<Props, "reportName" | "setUp" | "openReport" | "openSample">) {
  const [s, setS] = useState<Suggestion | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const { look, sure } = toDecide(c);
  const body = JSON.stringify({ choices: [...look, ...sure].map((x) => ({ slide: x.slide, ...c.choices[x.slide] })), client: cid || null });
  useEffect(() => { let live = true; setS(null); setErr(null); setCopied(false); postJson("/api/requests/suggest", JSON.parse(body)).then((r) => { if (live) setS(r); }).catch((e) => { if (live) setErr(String(e.message ?? e)); }); return () => { live = false; }; }, [body]);
  if (err) return <p className="error-text">{err}</p>;
  if (!s) return <p className="muted">Working out what to start from…</p>;
  if (!s.start) return <p className="sp-big cp-out">Every page is left out, so there is nothing to make.</p>;
  const o = outcome(s, c, reportName, sourceLabel);
  const setUpButton = (cls: string) => <button className={cls} disabled={!cid} title={cid ? undefined : "Choose the client first"} onClick={() => setUp(s.report!.slug, cid)}>Set it up for {who || "a client"}</button>;
  return (<section className="cp-out" aria-label="What to start from">
    <h3>{o.title}</h3><p>{o.why}</p>
    {o.todo.map((t) => <div key={t.label} className="cp-todo"><b>{t.label}</b><ul>{t.items.map((i) => <li key={i}>{i}</li>)}</ul></div>)}
    {cid && s.missing_data?.length === 0 && <p className="small"><Badge tone="good">Data ready</Badge> {who} has the data for every page of ours you chose.</p>}
    {!cid && <p className="small muted">Choose the client above to see whether they have the data.</p>}
    <div className="row">{s.start === "standard" ? setUpButton("") : s.start === "ours" ? <button onClick={() => openReport(s.report!.slug)}>Open {s.report!.name}</button> : <button onClick={() => openSample(c.file)}>Open their sample</button>}
      <button className="secondary" onClick={() => { void navigator.clipboard?.writeText(outcomeText(o, who)).catch(() => undefined); setCopied(true); }}>{copied ? "Copied" : "Copy this list"}</button></div>
    {s.start !== "standard" && <p className="muted small">The pages aren't put together for you yet: the list is what's left to do by hand.</p>}
    {s.start !== "standard" && s.report && <div className="cp-or"><b>Or send the standard {s.report.name} as it is.</b> They would go without {list(o.without)}. {setUpButton("link")}</div>}
  </section>);
}
