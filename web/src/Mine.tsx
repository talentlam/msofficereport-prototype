/** What one's own workspace shows that the demo firm doesn't: a first step when it is empty, and its clients. */
import { useEffect, useState } from "react";
import { getJson, postJson } from "./api";
import { Badge, FilePick } from "./components";
import type { Draft } from "./drafts";
import { ClientDetails } from "./ReportShared";
import { type Client, day, ownReports, plural, type Release } from "./sharedModel";
import type { SharedStore } from "./useShared";
import { moveTo } from "./workspace";

type Practice = { id: string; name: string; file: string; level: string; about: string };

export function PracticeDecks() {
  const [decks, setDecks] = useState<Practice[]>([]);
  useEffect(() => { getJson("/api/practice").then((r) => setDecks(r.decks)).catch(() => {}); }, []);
  return <ul className="my-decks">{decks.map((d) => <li key={d.id}><div><b>{d.name}</b> <Badge tone={d.level === "Start here" ? "info" : "neutral"}>{d.level}</Badge><small>{d.about}</small></div>
    <a className="button secondary small" href={`/api/practice/${d.id}`} download={d.file} aria-label={`Download ${d.name}`}>Download</a></li>)}</ul>;
}

export function MyHome({ store, drafts, open, newReport, openDraft, openOwn, ready }: { store: SharedStore; drafts: Draft[]; open: React.ReactNode; newReport: (f: File) => void; openDraft: (d: Draft) => void; openOwn: (key: string) => void; ready: boolean }) {
  const sent = ownReports(store.releases), some = drafts.length + sent.length > 0;
  const upload = <FilePick label="Upload a report (.pptx)" accept=".pptx" onFile={newReport} />;
  return (<div className="home">
    <h1>{some ? "Your reports" : "Bring in your first report"}</h1>
    {open}
    {some && <section className="card" aria-label="Your reports"><ul className="my-list">
      {drafts.map((d) => <li key={d.key}><div><b>{d.name}</b> <Badge tone="warn">Not sent yet</Badge><small>Last changed {day(d.at.slice(0, 10))}</small></div><button className="secondary small" aria-label={`Open ${d.name}`} onClick={() => openDraft(d)}>Open</button></li>)}
      {sent.map(({ key, r }) => <li key={key}><div><b>{r.report!.name}</b> <Badge tone="good">{r.effective > store.today ? `Starts ${day(r.effective)}` : "Going out"}</Badge><small>{plural(r.clients, "client")}</small></div><button className="secondary small" aria-label={`Open ${r.report!.name}`} onClick={() => openOwn(key)}>Open</button></li>)}</ul></section>}
    <div className="home-doors my-doors">
      <section className="card" aria-label="Upload a report"><h2>{some ? "Another report" : "Upload a report"}</h2>
        <p>A finished PowerPoint, as it goes to a client today. We find its tables, charts and typed figures, and match them to the data store.</p>
        <div className="my-upload">{ready ? upload : <span className="muted small">Connecting…</span>}</div>
        {!some && <ol className="my-steps small"><li>Upload it</li><li>Confirm what fills each part</li><li>See it for another client</li><li>Choose who gets it, and when</li></ol>}</section>
      <section className="card" aria-label="Practice reports"><h2>No report at hand?</h2>
        <p>Download one of these, look at it in PowerPoint, then upload it as if a client had sent it.</p><PracticeDecks /></section>
    </div>
    <p className="home-sample">This workspace is yours, and starts empty. <button className="secondary" onClick={() => moveTo("demo")}>See the demo firm</button> <span className="muted small">Made-up clients and reports, all set up. Nothing there mixes with what you do here.</span></p>
  </div>);
}

type Gets = { key: string; r: Release };
/** One client here: what of ours goes out to them, and the details the rules look at. */
export function OwnClient({ id, store, openOwn, newReport, back }: { id: string; store: SharedStore; openOwn: (key: string) => void; newReport: (f: File) => void; back: () => void }) {
  const [c, setC] = useState<Client | null>(null);
  const [gets, setGets] = useState<Gets[] | null>(null);
  useEffect(() => { let live = true; setC(null); getJson(`/api/clients/${encodeURIComponent(id)}`).then((x) => { if (live) setC(x); }).catch(() => {}); return () => { live = false; }; }, [id]);
  useEffect(() => {
    let live = true;
    Promise.all(ownReports(store.releases).map(async (x) => ((await postJson("/api/reports/clients", { audience: x.r.report!.aud ?? { clients: [] }, details: store.details, check: [id], limit: 1 })).among.includes(id) ? x : null)))
      .then((x) => { if (live) setGets(x.filter((y): y is Gets => !!y)); }).catch(() => { if (live) setGets([]); });
    return () => { live = false; };
  }, [id, store.releases, store.details]);
  const now = c && { ...c, ...store.details[id] }, many = c?.portfolios?.length ?? 0;
  return (<>
    <button className="link rc-back" onClick={back}>‹ All clients</button>
    <h2>{c?.name ?? "…"}</h2>{now && <p className="muted small gj-lede">{[now.type, now.region ?? "region not filled in", many > 1 && plural(many, "portfolio")].filter(Boolean).join(" · ")}</p>}
    <h3>What they get</h3>
    {!gets ? <p className="muted small">Checking…</p> : gets.length === 0 ? <><p>Nothing yet. Upload a report, match it to the data store, then choose {c?.name ?? "them"} on <b>Release</b>.</p><FilePick label="Upload a report (.pptx)" accept=".pptx" onFile={newReport} /></>
      : <ul className="my-list">{gets.map(({ key, r }) => <li key={key}><div><b>{r.report!.name}</b><small>{r.effective > store.today ? `From ${day(r.effective)}` : `Since ${day(r.effective)}`}</small></div><button className="secondary small" aria-label={`Open ${r.report!.name}`} onClick={() => openOwn(key)}>Open</button></li>)}</ul>}
    {many > 1 && <><h3>Their portfolios</h3><p className="small">{c!.portfolios!.map((p) => p.name).join(", ")}. <span className="muted">Each gets a deck of its own; you choose which on Release.</span></p></>}
    {now && <><h3>Who they are</h3><p className="muted small">Rules for shared disclosures look at these, once you have some.</p><ClientDetails c={now} store={store} set={(d) => store.setDetails(id, d)} /></>}
  </>);
}
