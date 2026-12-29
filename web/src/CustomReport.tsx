/** Putting one client's own report together: our cover, contents and disclosures around the pages chosen in the comparison,
 *  and any others of ours. Our pages bring their data; each part of theirs is matched to our data here, or later in the report. */
import { useEffect, useRef, useState } from "react";
import { postJson } from "./api";
import { makeInsert } from "./ClientPages";
import { InsertData } from "./InsertData";
import { sourceLabel } from "./guidedModel";
import { arranged, list, pageName, placed, reportNameOf, type Compared, type CustomPage, type Own, type Suggestion } from "./compareModel";
import { undecided, type Insert } from "./pagesModel";

export type OwnReport = { name: string; client: string; who: string; pages: (Insert | { report: string; page: number })[] };
type Row = { id: string; title: string; key?: string; slide?: number }; // key: one of ours

export function CustomReport({ c, set, pages, cid, who, reportName, make }: { c: Compared; set: (c: Compared) => void; pages: CustomPage[]; cid: string; who: string;
  reportName: (slug: string) => string; make: (r: OwnReport) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [found, setFound] = useState<{ at: Record<string, { report: string; page: number }>; missing: Record<string, string[]> }>({ at: {}, missing: {} });
  const now = useRef(c); now.current = c; // several parts can be guessed before the next drawing
  const own: Own = c.own ?? { name: reportNameOf(c.name), pages: {} };
  const put = (d: Partial<Own>) => { now.current = { ...now.current, own: { ...own, ...now.current.own, ...d } }; set(now.current); };
  const theirs = pages.filter((p) => !p.report), unread = theirs.filter((p) => !own.pages[p.slide]);
  const page = (key: string) => c.res.ours.find((x) => x.key === key);
  const chosen: Row[] = pages.map((p) => (p.report ? { id: `s${p.slide}`, slide: p.slide, key: c.choices[p.slide]!.key!, title: page(c.choices[p.slide]!.key!)?.title ?? "" } : { id: `s${p.slide}`, slide: p.slide, title: pageName(c.res.pages[p.slide]) }));
  const added: Row[] = (own.added ?? []).filter((k) => !chosen.some((r) => r.key === k)).map((k) => ({ id: `a:${k}`, key: k, title: page(k)?.title ?? k }));
  const order = arranged(chosen.map((r) => r.id), added.map((r) => r.id), own.order);
  const rows = order.map((id) => [...chosen, ...added].find((r) => r.id === id)!);
  const keys = rows.flatMap((r) => (r.key ? [r.key] : []));
  const ask = JSON.stringify({ choices: [...keys].sort().map((key, slide) => ({ slide, use: "ours", key })), client: cid || null });
  useEffect(() => { // where our pages are, and what this client has no data for
    const sent = JSON.parse(ask) as { choices: { key: string }[] };
    if (!sent.choices.length) return;
    let live = true;
    postJson("/api/requests/suggest", sent).then((r: Suggestion) => { if (live) setFound({ at: Object.fromEntries(r.pages.map((p) => [sent.choices[p.slide].key, { report: p.report!, page: p.page }])), missing: Object.fromEntries((r.missing_data ?? []).map((m) => [m.key, m.fix.map(sourceLabel)])) }); })
      .catch((e) => { if (live) setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); });
    return () => { live = false; };
  }, [ask]);
  async function work(f: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await f(); } catch (e) { setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); } finally { setBusy(false); }
  }
  const start = () => work(async () => {
    const made = await Promise.all(unread.map(async (p) => [p.slide, await makeInsert("custom", null, { file: c.file!, page: p.page, title: pageName(c.res.pages[p.slide]) })] as const));
    put({ pages: { ...own.pages, ...Object.fromEntries(made) } });
  });
  if (!c.own || unread.length) return (<>
    <div className="row"><button disabled={!cid || busy} title={cid ? undefined : "Choose the client first"} onClick={() => void start()}>{busy ? "Putting it together…" : "Put their report together"}</button></div>
    {err && <p className="error-text">{err}</p>}</>);
  const { must, later } = undecided(theirs.map((p) => own.pages[p.slide]));
  const client = who || "the client", free = c.res.ours.filter((o) => !keys.includes(o.key));
  const why = !cid ? "Choose the client first" : !rows.length ? "Add a slide first" : undefined;
  return (<section className="cr" aria-label="Their report">
    <label className="sp-field">Name of the report <input value={own.name} onChange={(e) => put({ name: e.target.value })} /></label>
    <ol className="cr-pages">
      <li className="muted">Cover <span className="small">shared, always up to date</span></li>
      <li className="muted">Contents <span className="small">made from these pages</span></li>
      {rows.map((r, i) => <li key={r.id}><b>{r.title}</b> <span className="muted small">{r.key ? `ours, from ${reportName(page(r.key)?.report ?? "")}, with its data` : "from their file"}</span>
        {r.slide === undefined && <span className="cr-move small"> <label>after <select aria-label={`Where ${r.title} goes`} value={i ? rows[i - 1].id : ""} onChange={(e) => put({ order: placed(order, r.id, e.target.value || null) })}>
          <option value="">Contents</option>{rows.filter((x) => x !== r).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}</select></label>
          {" "}<button className="link small" aria-label={`Remove ${r.title}`} onClick={() => put({ added: own.added!.filter((k) => k !== r.key) })}>Remove</button></span>}
        {r.key && found.missing[r.key] && <p className="small po-wait">{client} doesn't have the data for this page yet: {list(found.missing[r.key])}.</p>}
        {r.slide !== undefined && !r.key && own.pages[r.slide].parts?.length ? <InsertData insert={own.pages[r.slide]} client={cid} who={who} set={(x) => put({ pages: { ...now.current.own!.pages, [r.slide!]: x } })} /> : null}</li>)}
      <li className="muted">Disclosures <span className="small">shared, chosen for {client} by what is on these pages</span></li>
    </ol>
    {adding ? <div className="row small"><select aria-label="Our slide to add" value="" onChange={(e) => { if (!e.target.value) return; put({ added: [...added.map((r) => r.key!), e.target.value], order: [...order, `a:${e.target.value}`] }); setAdding(false); }}><option value="">Choose a slide…</option>
        {[...new Set(free.map((o) => o.report))].map((s) => <optgroup key={s} label={reportName(s)}>{free.filter((o) => o.report === s).map((o) => <option key={o.key} value={o.key}>{o.title}</option>)}</optgroup>)}</select>
        <button className="link small" onClick={() => setAdding(false)}>Cancel</button></div>
      : <button className="link small" disabled={!free.length} onClick={() => setAdding(true)}>Add one of our slides</button>}
    {must.length > 0 && <p className="sp-warn">First say what happens to the parts of {list(must)} that data can't fill: do they stay, or come off the page?</p>}
    {!must.length && later.length > 0 && <p className="small">{list(later)} still {later.length === 1 ? "has" : "have"} parts to decide. You can open the report now and connect them there; {client}'s deck is held back until then.</p>}
    <div className="row"><button title={why} disabled={busy || !!why || must.length > 0 || !own.name.trim() || keys.some((k) => !found.at[k])} onClick={() => void work(() => make({ name: own.name.trim(), client: cid, who,
      pages: rows.map((r) => (r.key ? found.at[r.key] : own.pages[r.slide!])) }))}>{busy ? "Opening it…" : "Open their report"}</button></div>
    {err && <p className="error-text">{err}</p>}
  </section>);
}
