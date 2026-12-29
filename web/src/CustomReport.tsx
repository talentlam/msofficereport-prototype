/** Putting one client's own report together: our cover, contents and disclosures around the pages chosen in the comparison.
 *  Our pages bring their data; each part of theirs is matched to our data here, or later in the report. */
import { useRef, useState } from "react";
import { makeInsert } from "./ClientPages";
import { InsertData } from "./InsertData";
import { list, pageName, reportNameOf, type Compared, type CustomPage } from "./compareModel";
import { undecided, type Insert } from "./pagesModel";

export type OwnReport = { name: string; client: string; who: string; pages: (Insert | { report: string; page: number })[] };

export function CustomReport({ c, set, pages, cid, who, reportName, make }: { c: Compared; set: (c: Compared) => void; pages: CustomPage[]; cid: string; who: string;
  reportName: (slug: string) => string; make: (r: OwnReport) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const now = useRef(c); now.current = c; // several parts can be guessed before the next drawing
  const put = (own: NonNullable<Compared["own"]>) => { now.current = { ...now.current, own }; set(now.current); };
  const own = c.own ?? { name: reportNameOf(c.name), pages: {} };
  const theirs = pages.filter((p) => !p.report), missing = theirs.filter((p) => !own.pages[p.slide]);
  const title = (p: CustomPage) => (p.report ? c.res.ours.find((x) => x.key === c.choices[p.slide]?.key)?.title ?? "" : pageName(c.res.pages[p.slide]));
  async function work(f: () => Promise<void>) {
    setBusy(true); setErr(null);
    try { await f(); } catch (e) { setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); } finally { setBusy(false); }
  }
  const start = () => work(async () => {
    const made = await Promise.all(missing.map(async (p) => [p.slide, await makeInsert("custom", null, { file: c.file, page: p.page, title: title(p) })] as const));
    put({ ...own, pages: { ...own.pages, ...Object.fromEntries(made) } });
  });
  if (!c.own || missing.length) return (<>
    <div className="row"><button disabled={!cid || busy} title={cid ? undefined : "Choose the client first"} onClick={() => void start()}>{busy ? "Putting it together…" : "Put their report together"}</button></div>
    {err && <p className="error-text">{err}</p>}</>);
  const { must, later } = undecided(theirs.map((p) => own.pages[p.slide]));
  return (<section className="cr" aria-label="Their report">
    <label className="sp-field">Name of the report <input value={own.name} onChange={(e) => put({ ...own, name: e.target.value })} /></label>
    <ol className="cr-pages">
      <li className="muted">Cover <span className="small">shared, always up to date</span></li>
      <li className="muted">Contents <span className="small">made from these pages</span></li>
      {pages.map((p) => <li key={p.slide}><b>{title(p)}</b> <span className="muted small">{p.report ? `ours, from ${reportName(p.report)}, with its data` : "from their file"}</span>
        {!p.report && own.pages[p.slide].parts?.length ? <InsertData insert={own.pages[p.slide]} client={cid} who={who} set={(i) => put({ ...now.current.own!, pages: { ...now.current.own!.pages, [p.slide]: i } })} /> : null}</li>)}
      <li className="muted">Disclosures <span className="small">shared, chosen for {who} by what is on these pages</span></li>
    </ol>
    {must.length > 0 && <p className="sp-warn">First say what happens to the parts of {list(must)} that data can't fill: do they stay, or come off the page?</p>}
    {!must.length && later.length > 0 && <p className="small">{list(later)} still {later.length === 1 ? "has" : "have"} parts to decide. You can open the report now and connect them there; {who}'s deck is held back until then.</p>}
    <div className="row"><button disabled={busy || must.length > 0 || !own.name.trim()} onClick={() => void work(() => make({ name: own.name.trim(), client: cid, who,
      pages: pages.map((p) => (p.report ? { report: p.report, page: p.page } : own.pages[p.slide])) }))}>{busy ? "Opening it…" : "Open their report"}</button></div>
    {err && <p className="error-text">{err}</p>}
  </section>);
}
