/** A client sends a sample: their pages beside ours, one decision per page, then what to start from.
 *  The sample is only read; its pages go into a report only where someone chooses them. */
import { useEffect, useMemo, useState } from "react";
import { getBlob, getJson, postForm, postJson, PPTX } from "./api";
import { Badge, FilePick } from "./components";
import { useSlideImages } from "./slideRender";
import { plural } from "./sharedModel";
import { makeInsert } from "./ClientPages";
import { CustomReport, type OwnReport } from "./CustomReport";
import type { Insert } from "./pagesModel";
import { sourceLabel } from "./guidedModel";
import { decideKind, firstLook, guess, list, nextOpen, SWITCHED_OFF, outcome, outcomeText, pageName, toDecide, whyText, type Choice, type Compared, type OurPage, type SamplePage, type Suggestion } from "./compareModel";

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
  setUp: (slug: string, clientId: string, mine?: { off: number[]; inserts: Insert[] }) => void; makeOwn: (r: OwnReport) => Promise<void> };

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
  async function fromOurs() {
    setErr(null);
    try { p.set({ file: null, name: "Custom report", res: { pages: [], slide_size: OURS_SIZE, ...await getJson("/api/requests/pages") }, choices: {}, also: [], kind: "custom", own: { name: "Custom report", pages: {} } }); } catch (e) { setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); }
  }
  if (p.value && !p.value.file) return (<div className="cp">
    <div className="cp-head"><div><h3>A custom report from our slides</h3><p className="muted small">Our cover, contents and disclosures are already in it. Add the slides this client wants. Each one is a copy, so later changes to ours won't reach it.</p></div>
      <div className="row small"><label className="gj-client">Client <select aria-label="Client" value={p.cid} onChange={(e) => p.setCid(e.target.value)}><option value="">Not chosen</option>{p.clients.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <button className="secondary small" onClick={() => p.set(null)}>Start again</button></div></div>
    <CustomReport c={p.value} set={p.set} pages={[]} cid={p.cid} who={p.clients.find((x) => x.id === p.cid)?.name ?? ""} reportName={p.reportName} make={p.makeOwn} /></div>);
  if (p.value) return <Decide key={p.value.name} {...p} c={p.value} />;
  return (<div className="cp-start">
    <h3>What did the client send?</h3>
    <p className="muted">Add their PowerPoint. First you see whether one of our reports is close enough, or if this needs a custom one. Then you only look at the pages that differ.</p>
    <div className="row"><FilePick label="Choose their .pptx" accept=".pptx" onFile={(f) => void start(async () => f, f.name)} />
      <label className="gj-client">Client <select aria-label="Client" value={p.cid} onChange={(e) => p.setCid(e.target.value)}><option value="">Not chosen</option>{p.clients.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label></div>
    {busy && <p className="muted" aria-live="polite">Comparing {busy} with our reports… The first time takes a few seconds.</p>}
    {err && <p className="error-text">{err}</p>}
    {samples.length > 0 && <><h4>Or try a made-up one</h4><ul className="cp-samples">{samples.map((s) => <li key={s.id}><button className="link" disabled={!!busy} onClick={() => { p.setCid(s.client);
      void start(async () => new File([await getBlob(`/api/requests/samples/${s.id}`)], `${s.id}.pptx`, { type: PPTX }), s.name.split(":")[0]); }}>{s.name}</button></li>)}</ul></>}
    <p className="muted small">The file is only read for the comparison. It doesn't become a report.</p>
    <p><b>No sample?</b> <button className="link" disabled={!!busy} onClick={() => void fromOurs()}>Make a custom report from our slides</button></p>
  </div>);
}

function Decide({ c, set, clients, cid, setCid, reportName, setUp, makeOwn }: Props & { c: Compared }) {
  const { look, sure, shared } = toDecide(c);
  const all = [...look, ...sure];
  const [at, setAt] = useState<number | null>(() => nextOpen(c, c.choices, null));
  const left = all.filter((x) => !c.choices[x.slide]).length;
  const choose = (n: number, ch: Choice) => { const choices = { ...c.choices, [n]: ch }; set({ ...c, choices }); setAt(nextOpen(c, choices, n)); };
  const ours = useMemo(() => new Map(c.res.ours.map((x) => [x.key, x])), [c.res]);
  const said = (x: SamplePage) => { const ch = c.choices[x.slide]; if (!ch) return null; return ch.use === "out" ? "Left out" : ch.use === "theirs" ? "Use their page" : <>Use ours: <b>{ours.get(ch.key!)?.title}</b> <span className="muted">from {reportName(ours.get(ch.key!)!.report)}</span></>; };
  const row = (x: SamplePage) => (
    <li key={x.slide} className={`${at === x.slide ? "open" : ""} ${c.choices[x.slide] ? "done" : ""}`}>
      <button className="gj-step-head" aria-expanded={at === x.slide} onClick={() => setAt(at === x.slide ? null : x.slide)}><span className="gj-num">{c.choices[x.slide] ? "✓" : x.slide + 1}</span>
        <span className="gj-step-title"><b>{pageName(x)}</b><small>{said(x) ?? (x.match === "none" ? "Nothing close found" : <>Closest: {ours.get(x.closest[0].key)?.title}, {reportName(ours.get(x.closest[0].key)!.report)}</>)}</small></span>
        <span className="small muted">{at === x.slide ? "" : c.choices[x.slide] ? "Change" : "Decide"}</span></button>
      {at === x.slide && <Pair x={x} c={c} ours={ours} reportName={reportName} choose={(ch) => choose(x.slide, ch)} />}
    </li>);
  const again = (next: Compared) => { set(next); setAt(nextOpen(next, next.choices, null)); };
  return (<div className="cp">
    <div className="cp-head"><div><h3>{c.name}</h3><p className="muted small">{plural(all.length, "page")} compared{!c.kind ? "" : left ? `, ${left} left to decide` : ", all decided"}.{" "}
      {shared.length > 0 && <>Not compared: {shared.map((x, i) => <span key={x.slide}>{i > 0 && ", "}{pageName(x)} (<button className="link small cp-too" aria-label={`Compare ${pageName(x)} too`} onClick={() => again({ ...c, also: [...c.also, x.slide] })}>compare it too</button>)</span>)}. Our shared {shared.some((x) => x.shared === "disclosures") ? "cover and disclosures are" : "cover is"} used.</>}</p></div>
      <div className="row small"><label className="gj-client">Client <select aria-label="Client" value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Not chosen</option>{clients.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <button className="secondary small" onClick={() => set(null)}>Compare another</button></div></div>
    {!all.length && <p>There is nothing to compare: the file has only a cover, contents or disclosures.</p>}
    {all.length > 0 && !c.kind && <First c={c} ours={ours} reportName={reportName} pick={(kind) => again(decideKind(c, kind))} />}
    {c.kind && <p className="cp-kind">{c.kind === "standard" ? <>Starting from <b>our standard report</b>.</> : <>Making a <b>custom report</b> for this client.</>} <button className="link" onClick={() => again({ ...c, kind: undefined, choices: {} })}>Change this decision</button></p>}
    {c.kind && look.length > 0 && <><h4>Needs your eye</h4><ul className="gj-steps">{look.map(row)}</ul></>}
    {c.kind && sure.length > 0 && <><h4>Looks the same as ours</h4>
      <ul className="gj-steps">{sure.map(row)}</ul></>}
    {c.kind && (left ? <p className="muted cp-wait">What to do next appears here once every page is decided.</p>
      : <Outcome c={c} cid={cid} who={clients.find((x) => x.id === cid)?.name ?? ""} reportName={reportName} setUp={setUp} custom={() => set({ ...c, kind: "custom" })} set={set} makeOwn={makeOwn} />)}
  </div>);
}

/** The first decision: is one of our reports close enough, or is this a custom report? */
function First({ c, ours, reportName, pick }: { c: Compared; ours: Map<string, OurPage>; reportName: (s: string) => string; pick: (k: "standard" | "custom") => void }) {
  const [s, setS] = useState<Suggestion | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const body = JSON.stringify({ choices: Object.entries(guess(c)).map(([k, v]) => ({ slide: Number(k), ...v })) });
  useEffect(() => { let live = true; setS(null); setErr(null); postJson("/api/requests/suggest", JSON.parse(body)).then((r) => { if (live) setS(r); }).catch((e) => { if (live) setErr(String(e.message ?? e)); }); return () => { live = false; }; }, [body]);
  if (err) return <p className="error-text">{err}</p>;
  if (!s) return <p className="muted">Looking for the closest report…</p>;
  const f = firstLook(s, c), { look, sure } = toDecide(c), std = f.lean === "standard";
  return (<section className="cp-first" aria-label="Standard or custom">
    <h3>{f.title}</h3><p>{f.why}</p>
    <div className="cp-ways">
      <div className={std ? "on" : ""}><b>Start from {s.report ? `our ${s.report.name}` : "a standard report"}</b>{std && <Badge tone="info">Suggested</Badge>}
        <ul><li>Pages that match stay ours and keep getting our changes</li><li>Pages they don't want are switched off</li>{f.rest.length > 0 && <li>It doesn't have {list(f.rest)}: inserted for this client if they need {f.rest.length === 1 ? "it" : "them"}</li>}</ul>
        <button className={std ? "" : "secondary"} disabled={!s.report} onClick={() => pick("standard")}>Start from the standard</button></div>
      <div className={std ? "" : "on"}><b>Make a custom report</b>{!std && <Badge tone="info">Suggested</Badge>}
        <ul><li>Every page is the way they want it</li><li>Our cover, contents and disclosures are used</li><li>Someone looks after every page of it, for one client</li><li>Changes to our reports won't reach it</li></ul>
        <button className={std ? "secondary" : ""} onClick={() => pick("custom")}>Make it custom</button></div></div>
    <table className="grid cp-table"><thead><tr><th>Their page</th><th>Closest of ours</th><th /></tr></thead><tbody>
      {[...sure, ...look].sort((a, b) => a.slide - b.slide).map((x) => { const o = x.match === "none" ? null : ours.get(x.closest[0].key); return <tr key={x.slide}><td><b>{pageName(x)}</b></td><td>{o ? <>{o.title} <span className="muted small">{reportName(s.report && o.reports.includes(s.report.slug) ? s.report.slug : o.report)}</span></> : <span className="muted">Nothing close found</span>}</td>
        <td>{x.match === "sure" ? <Badge tone="good">Looks the same</Badge> : x.match === "check" ? <Badge tone="warn">Needs a look</Badge> : <Badge>Not found</Badge>}</td></tr>; })}</tbody></table>
    <p className="muted small">A first guess. It can miss a page we have, so you check the unclear ones next, and you can change this decision.</p>
  </section>);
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
    <div className="cp-do row"><button disabled={!key} onClick={() => choose({ use: "ours", key })}>Use ours</button><button className="secondary" onClick={() => choose({ use: "theirs" })}>Use theirs</button><button className="secondary" onClick={() => choose({ use: "out" })}>Leave out</button></div>
  </div>);
}

function Outcome({ c, cid, who, reportName, setUp, custom, set, makeOwn }: { c: Compared; cid: string; who: string; custom: () => void } & Pick<Props, "reportName" | "setUp" | "set" | "makeOwn">) {
  const [s, setS] = useState<Suggestion | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [keep, setKeep] = useState<string[]>([]); // pages they didn't ask for but get anyway
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState<string | null>(null);
  const { look, sure } = toDecide(c);
  const body = JSON.stringify({ choices: [...look, ...sure].map((x) => ({ slide: x.slide, ...c.choices[x.slide] })), client: cid || null });
  useEffect(() => { let live = true; setS(null); setErr(null); setCopied(false); postJson("/api/requests/suggest", JSON.parse(body)).then((r) => { if (live) setS(r); }).catch((e) => { if (live) setErr(String(e.message ?? e)); }); return () => { live = false; }; }, [body]);
  if (err) return <p className="error-text">{err}</p>;
  if (!s) return <p className="muted">Working out what to start from…</p>;
  if (!s.start) return <p className="sp-big cp-out">Every page is left out, so there is nothing to make.</p>;
  const o = outcome(s, c, reportName, sourceLabel, keep);
  const start = c.kind === "custom" ? "sample" : s.start, extra = s.report?.extra ?? [];
  const off = extra.flatMap((k, i) => (keep.includes(k) ? [] : [s.report!.extra_ids[i]]));
  /** Set up on the standard report; with `add`, the pages it doesn't have are made into inserts first. */
  async function send(add: boolean) {
    setBusy(true); setFail(null);
    try {
      const inserts: Insert[] = [];
      for (const x of add ? s!.inserts : []) inserts.push(await makeInsert(s!.report!.slug, x.after, x.report ? { report: x.report, page: x.page } : { file: c.file!, page: x.page, title: pageName(c.res.pages[x.slide]) }));
      setUp(s!.report!.slug, cid, { off, inserts });
    } catch (e) { setFail(String((e as Error).message ?? e).replace(/^\d+: /, "")); setBusy(false); }
  }
  const title = (k: string) => c.res.ours.find((x) => x.key === k)?.title ?? k;
  const setUpButton = (cls: string, add = false, text = `Set it up for ${who || "a client"}`) => <button className={cls} disabled={!cid || busy} title={cid ? undefined : "Choose the client first"} onClick={() => void send(add)}>{busy && add ? "Setting it up…" : text}</button>;
  return (<section className="cp-out" aria-label="What to start from">
    <h3>{o.title}</h3><p>{o.why}</p>
    {start !== "sample" && extra.length > 0 && <fieldset className="po"><legend>Pages they didn't ask for</legend>{extra.map((k) => <label key={k}><input type="checkbox" checked={keep.includes(k)} onChange={() => setKeep(keep.includes(k) ? keep.filter((x) => x !== k) : [...keep, k])} /> {title(k)}</label>)}
      <p className="muted small">Switched off for this client. Tick a page to send it anyway. They stay on the standard report either way.</p></fieldset>}
    {!(start === "sample" && c.own) && o.todo.filter((t) => start === "sample" || ![SWITCHED_OFF, "They also get"].includes(t.label)).map((t) => <div key={t.label} className="cp-todo"><b>{t.label}</b><ul>{t.items.map((i) => <li key={i}>{i}</li>)}</ul></div>)}
    {cid && !(start === "sample" && c.own) && s.missing_data?.length === 0 && <p className="small"><Badge tone="good">Data ready</Badge> {who} has the data for every page of ours you chose.</p>}
    {cid && start !== "sample" && !!s.portfolios && <p className="small">{who} has {s.portfolios} portfolios. Next you tick which of them get this report, and see what each one has data for.</p>}
    {!cid && <p className="small muted">Choose the client above to see whether they have the data.</p>}
    {start === "sample" && <CustomReport c={c} set={set} pages={s.pages} cid={cid} who={who} reportName={reportName} make={makeOwn} />}
    <div className="row">{start !== "sample" && setUpButton("", start === "ours")}
      <button className="secondary" onClick={() => { void navigator.clipboard?.writeText(outcomeText(o, who)).catch(() => undefined); setCopied(true); }}>{copied ? "Copied" : "Copy this list"}</button></div>
    {fail && <p className="error-text">{fail}</p>}
    {start === "ours" && <div className="cp-or"><b>Can they do without {o.without.length === 1 ? "it" : "them"}?</b> {setUpButton("link", false, "Send the standard report alone")} <b>Do they want our pages changed too?</b> <button className="link" onClick={custom}>Make it a custom report</button></div>}
    {start === "sample" && s.report && <div className="cp-or"><b>Or keep them on the standard {s.report.name}.</b> {o.without.length > 0 && `They would go without ${list(o.without)}. `}{extra.length > 0 && `${list(extra.map(title))} would be switched off. `}{setUpButton("link")}</div>}
  </section>);
}
