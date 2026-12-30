/** Start from a report: every report with how many clients get it, then who they are. Nothing is opened or changed by looking. */
import { Fragment, useEffect, useMemo, useState } from "react";
import { postJson } from "./api";
import { Badge } from "./components";
import { day, ownReports, plural, type Release } from "./sharedModel";
import type { SharedStore } from "./useShared";
import type { Draft } from "./drafts";
import { mine, moveTo } from "./workspace";
import { ClientPages } from "./ClientPages";
import { difference, type ReportPage } from "./pagesModel";

type Row = { key: string; name: string; kind: string; clients: number; purpose: string; cadence?: string; own?: Release };
type Split = { value: string; clients: number }[];
type Got = { total: number; matching: number; types: Split; regions: Split; among: string[]; with_off: number; items: { id: string; name: string; type: string | null; region: string | null; new: boolean; also: string[]; off: Record<string, number[]>; portfolios?: { id: string; name: string }[] }[] };
const PAGE = 25;
const NOT_SET = "Not filled in";

type Props = { drafts: Draft[]; openDraft: (d: Draft) => void; dropDraft: (key: string) => void; store: SharedStore; picked: string; pick: (key: string) => void; canSetUp: { id: string; name: string }[]; setUp: (slug: string, clientId: string) => void;
  pages: (slug: string) => ReportPage[]; open: (slug: string, c?: { id: string; name: string }) => void; openOwn: (key: string) => void; toClient: (id: string) => void };

export function ReportClients(p: Props) {
  const { store } = p;
  const [list, setList] = useState<Row[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    postJson("/api/reports/usage", { details: store.details }).then((r) => { if (live) setList(r.reports.map((x: Row & { slug: string }) => ({ ...x, key: x.slug }))); }).catch((e) => { if (live) setErr(String(e.message ?? e)); });
    return () => { live = false; };
  }, [store.details]);
  const rows = useMemo<Row[]>(() => [...(list ?? []), ...ownReports(store.releases).map(({ key, r }) => ({ key, name: r.report!.name, kind: r.report!.kind, clients: r.clients, purpose: "Started here.", own: r }))]
    .sort((a, b) => b.clients - a.clients), [list, store.releases]);
  if (err) return <p className="error-text">The reports can't be listed right now: {err}</p>;
  if (!list) return <p className="muted">Getting the reports…</p>;
  const r = rows.find((x) => x.key === p.picked);
  if (r) return <Receivers key={r.key} {...p} r={r} />;
  const used = rows.filter((x) => x.clients > 0), none = rows.filter((x) => !x.clients);
  const next = (k: string) => (store.releases[k] ?? []).filter((x) => x.effective > store.today).sort((a, b) => (a.effective < b.effective ? -1 : 1))[0];
  const soon = rows.some((x) => next(x.key));
  const table = (xs: Row[]) => (
    <table className="grid rc-list"><thead><tr><th>Report</th><th>Who gets it</th>{soon && <th>Coming up</th>}<th /></tr></thead><tbody>
      {xs.map((x) => <tr key={x.key}><td><b>{x.name}</b><div className="muted small">{x.purpose}</div></td>
        <td><button className="link" aria-label={`See who gets ${x.name}`} onClick={() => p.pick(x.key)}>{x.clients ? plural(x.clients, "client") : "Nobody yet"}</button> <Badge tone={x.kind === "standard" ? "info" : "neutral"}>{x.kind === "standard" ? "Standard" : "Custom"}</Badge></td>
        {soon && <td className="small">{next(x.key) ? `Version ${next(x.key).v} starts ${day(next(x.key).effective)}` : ""}</td>}
        <td className="rc-do">{!mine && !x.own && x.kind === "custom" && <a className="link small" href={`/api/demo/reports/${x.key}/deck`} download aria-label={`Download ${x.name} as PowerPoint`} title="As its client gets it. Upload it in your own workspace to see how a new report comes in">Download</a>} <button className="secondary small" aria-label={`Open ${x.name}`} onClick={() => (x.own ? p.openOwn(x.key) : p.open(x.key))}>Open</button></td></tr>)}</tbody></table>);
  return (<div>
    {p.drafts.length > 0 && <><h3>Not sent yet</h3><table className="grid rc-list"><tbody>{p.drafts.map((d) => <tr key={d.key}><td><b>{d.name}</b><div className="muted small">Last changed {day(d.at.slice(0, 10))}</div></td>
      <td className="rc-do"><button className="link small" aria-label={`Delete ${d.name}`} onClick={() => { if (window.confirm(`Delete “${d.name}”? It is only kept in this browser.`)) p.dropDraft(d.key); }}>Delete</button> <button className="secondary small" aria-label={`Open ${d.name}`} onClick={() => p.openDraft(d)}>Open</button></td></tr>)}</tbody></table></>}
    {mine && used.length > 0 && <h3>Going out</h3>}
    {mine && !used.length && !p.drafts.length && <p>No reports yet. Upload one, or download a practice report on <b>Home</b> first.</p>}
    {used.length > 0 && table(used)}
    {none.length > 0 && <><h3>No client gets these yet</h3>{table(none)}</>}
    {!mine && rows.some((x) => x.kind === "custom" && !x.own) && <p className="small">Custom reports can be downloaded as their client gets them: a good file to upload in <button className="link" onClick={() => moveTo("mine")}>your own workspace</button>, as if it were new.</p>}
    <p className="muted small" hidden={mine}>Made-up reports and clients. To change a cover or a disclosure in every report at once, use Shared pages.</p></div>);
}

function Receivers({ r, store, pick, canSetUp, setUp, pages, open, openOwn, toClient }: Props & { r: Row }) {
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [region, setRegion] = useState("");
  const [n, setN] = useState(PAGE);
  const [fewer, setFewer] = useState(false); // only those with pages switched off
  const [picking, setPicking] = useState("");
  const [got, setGot] = useState<Got | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  // clients who moved from this standard report to a version of their own
  const forks = ownReports(store.releases).filter((x) => x.key.startsWith(`${r.key}:`));
  const gone = forks.filter((x) => x.r.effective <= store.today).map((x) => x.r.report!.aud ?? { clients: [] });
  const body = JSON.stringify({ ...(r.own ? { audience: r.own.report!.aud ?? { clients: [] } } : { report: r.key, without: gone }), details: store.details, q, type, region, off: fewer, limit: Math.min(n, 200), check: canSetUp.map((c) => c.id) });
  useEffect(() => {
    let live = true; setBusy(true);
    const t = setTimeout(() => postJson("/api/reports/clients", JSON.parse(body)).then((x) => { if (live) { setGot(x); setErr(null); } }).catch((e) => { if (live) setErr(String(e.message ?? e)); }).finally(() => { if (live) setBusy(false); }), q ? 200 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [body]); // eslint-disable-line react-hooks/exhaustive-deps
  const narrow = (f: () => void) => { f(); setN(PAGE); };
  const pgs = r.own ? [] : pages(r.key), titles = pgs.map((p) => p.title);
  const more = got ? canSetUp.filter((c) => !got.among.includes(c.id)) : [];
  const filtered = !!(q || type || region || fewer);
  const later = r.own && r.own.effective > store.today;
  const bars = (title: string, xs: Split, on: string, set: (v: string) => void) => {
    const max = Math.max(1, ...xs.map((x) => x.clients));
    return (<div><h4>{title}</h4><div className="rc-bars" role="group" aria-label={title}>{xs.map((x) => (
      <button key={x.value} aria-pressed={on === x.value} className={`${on === x.value ? "on" : ""} ${x.value === NOT_SET ? "unset" : ""}`} onClick={() => narrow(() => set(on === x.value ? "" : x.value))}>
        <span>{x.value}</span><span className="rc-bar"><i style={{ width: `${Math.max(1.5, 100 * x.clients / max)}%` }} /></span><span>{x.clients.toLocaleString("en-US")}</span></button>))}</div></div>);
  };
  return (<div className="rc">
    <button className="link rc-back" onClick={() => pick("")}>‹ All reports</button>
    <div className="rc-head"><div><h3>{r.name} <Badge tone={r.kind === "standard" ? "info" : "neutral"}>{r.kind === "standard" ? "Standard" : "Custom"}</Badge></h3>
      <p className="muted small">{r.purpose}{r.cadence ? ` ${r.cadence}.` : ""}{titles.length ? ` Pages: ${titles.slice(1).join(", ")}.` : ""}</p></div>
      <button className="secondary" onClick={() => (r.own ? openOwn(r.key) : open(r.key))}>Open the report</button></div>
    {err && <p className="error-text">{err}</p>}
    {!got ? !err && <p className="muted">Finding the clients…</p> : got.total === 0 ? <p className="sp-big">No client gets this report{later ? "" : " yet"}.</p> : <>
      <p className="sp-big"><b>{plural(got.total, "client")}</b> {later ? <>will get this report from <b>{day(r.own!.effective)}</b></> : got.total === 1 ? "gets this report" : "get this report"}.</p>
      {got.total > PAGE && <div className="rc-split">{bars("Client type", got.types, type, setType)}{bars("Region", got.regions, region, setRegion)}</div>}
      {got.total > PAGE && <div className="row"><input className="rc-find" type="search" aria-label="Find a client" placeholder="Find a client by name" value={q} onChange={(e) => narrow(() => setQ(e.target.value))} />
        <span className="small" aria-live="polite">{filtered ? <><b>{got.matching.toLocaleString("en-US")}</b> of {plural(got.total, "client")}{type && ` · ${type}`}{region && ` · ${region === NOT_SET ? "region not filled in" : region}`}{fewer && " · pages switched off or inserted"} <button className="link" onClick={() => narrow(() => { setQ(""); setType(""); setRegion(""); setFewer(false); })}>Show everyone</button></> : "Click a type or region to narrow the list."}</span></div>}
      {!r.own && got.with_off > 0 && !fewer && <p className="small"><button className="link" onClick={() => narrow(() => setFewer(true))}>{plural(got.with_off, "client")}</button> {got.with_off === 1 ? "has" : "have"} pages switched off or inserted.</p>}
      {got.matching === 0 ? <p className="muted">No client matches.</p> : <div className="sp-scroll"><table className={`grid ${busy ? "rc-busy" : ""}`}><thead><tr><th>Client</th><th>Type</th><th>Region</th><th>Also gets</th>{!r.own && <th>Pages</th>}<th /></tr></thead><tbody>
        {got.items.map((c) => { const off = { ...c.off, ...store.details[c.id]?.off }, inserts = store.details[c.id]?.inserts ?? {}, diff = difference(pgs, off[r.key], inserts[r.key]); // what was just ticked, before the list is read again
           return <Fragment key={c.id}><tr><td><button className="link" title="What they get, and their settings" onClick={() => toClient(c.id)}><b>{c.name}</b></button>{!!c.portfolios?.length && <div className="muted small" title={c.portfolios.map((p) => p.name).join(", ")}>for {plural(c.portfolios.length, "portfolio")}</div>}</td><td>{c.type ?? NOT_SET}</td>
          <td>{c.region ?? <select className="rc-unset" aria-label={`Region of ${c.name}`} title="It decides which disclosures they get. Their deck is held back until it's filled in." value="" onChange={(e) => store.setDetails(c.id, { region: e.target.value })}>
            <option value="">Not filled in</option>{store.fields.region?.values.map((v) => <option key={v}>{v}</option>)}</select>}</td>
          <td className="small">{c.also.join(", ") || <span className="muted">Nothing else</span>}</td>
          {!r.own && <td className="small">{diff ? <b>{diff.replace(/^./, (x) => x.toUpperCase())}</b> : "All"} <button className="link small" aria-expanded={picking === c.id} aria-label={`Change the pages of ${c.name}`} onClick={() => setPicking(picking === c.id ? "" : c.id)}>{picking === c.id ? "Done" : "Change"}</button></td>}
          <td>{!r.own && <button className="secondary small" aria-label={`See the deck of ${c.name}`} onClick={() => open(r.key, c)}>See their deck</button>}</td></tr>
          {picking === c.id && <tr><td colSpan={6}><ClientPages client={c.id} report={r.key} pages={pgs} off={off[r.key] ?? []} inserts={inserts[r.key] ?? []} who={c.name} set={(d) => store.setDetails(c.id, { ...(d.off && { off: { ...off, [r.key]: d.off } }), ...(d.inserts && { inserts: { ...inserts, [r.key]: d.inserts } }) })} /></td></tr>}</Fragment>; })}</tbody></table></div>}
      {got.matching > got.items.length && <div className="row"><button className="secondary" disabled={busy || n >= 200} onClick={() => setN(n + PAGE)}>Show {Math.min(PAGE, got.matching - got.items.length)} more</button>
        <span className="muted small">{got.items.length} of {got.matching.toLocaleString("en-US")} shown{n >= 200 ? ". Search or narrow the list to see others" : ""}.</span></div>}
    </>}
    {forks.length > 0 && <p className="small">{forks.map((x) => <span key={x.key}>{plural(x.r.clients, "client")} {x.r.effective > store.today ? `move${x.r.clients === 1 ? "s" : ""} to a version of their own on ${day(x.r.effective)}` : `${x.r.clients === 1 ? "has" : "have"} a version of their own`}: <button className="link" onClick={() => pick(x.key)}>{x.r.report!.name}</button>. </span>)}</p>}
    {!r.own && more.length > 0 && <div className="rc-add"><label><b>Set it up for another client</b>{" "}
      <select value="" aria-label="Set it up for" onChange={(e) => e.target.value && setUp(r.key, e.target.value)}><option value="">Choose a client…</option>{more.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      <span className="muted small">Checks their data and details first. The demo has data for these clients only.</span></div>}
  </div>);
}
