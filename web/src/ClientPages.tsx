/** Which pages of a standard report one client gets, and the pages of their own put in between. They stay on the standard
 *  report: pages are only left out or added, never edited here. */
import { useRef, useState } from "react";
import { getJson, postForm } from "./api";
import { Badge } from "./components";
import { InsertData } from "./InsertData";
import { inOrder, names, type Insert, type ReportPage } from "./pagesModel";

type Inv = { reports: { slug: string; name: string; own?: boolean; pages: ReportPage[] }[] };
let inventory: Promise<Inv> | null = null;

/** Make one page into an insert for the report `into`: a page of another of our reports, or one of the client's file. */
export async function makeInsert(into: string, after: number | null, from: { report: string; page: number } | { file: File; page: number; title: string }): Promise<Insert> {
  const r = await postForm("/api/requests/insert", { into, page: String(from.page), ...("file" in from ? { template: from.file, title: from.title } : { report: from.report }) });
  return { ...r, after };
}

type Props = { /** how many portfolios get it, when more than one */ many?: number; client: string; report: string; pages: ReportPage[]; who: string; noData?: Set<number>; off: number[]; inserts: Insert[]; set: (d: { off?: number[]; inserts?: Insert[] }) => void };

export function ClientPages({ client, report, pages, off, inserts, set, who, noData, many }: Props) {
  const [inv, setInv] = useState<Inv | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const on = pages.filter((p) => !p.fixed && !off.includes(p.id));
  const always = pages.filter((p) => p.fixed).map((p) => p.fixed as string);
  const places = pages.filter((p) => p.fixed !== "disclosures" && p.fixed !== "cover");
  const now = useRef(inserts); now.current = inserts; // several can change before the next drawing
  const change = (id: string, d: Partial<Insert>) => { now.current = now.current.map((i) => (i.id === id ? { ...i, ...d } : i)); set({ inserts: now.current }); };
  function openAdd() {
    setAdding(true); setErr(null);
    inventory ??= getJson("/api/demo/inventory") as Promise<Inv>;
    inventory.then(setInv).catch((e) => { inventory = null; setErr(String(e.message ?? e)); });
  }
  async function add(value: string) {
    const [slug, page] = value.split("/");
    setBusy(true); setErr(null);
    try {
      const x = await makeInsert(report, on[on.length - 1]?.id ?? places[places.length - 1]?.id ?? null, { report: slug, page: Number(page) });
      if (inserts.some((i) => i.id === x.id)) setErr(`${x.title} is already inserted.`); else { set({ inserts: [...inserts, x] }); setAdding(false); }
    } catch (e) { setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); } finally { setBusy(false); }
  }
  return (<fieldset className="po"><legend>Pages {who} gets</legend>
    {inOrder(pages, inserts).map((x) => {
      if ("insert" in x) {
        const i = x.insert;
        return (<div key={i.id} className="po-ins"><div className="row"><b>{i.title}</b> <Badge tone="info">insert</Badge><span className="muted small">from {i.from}</span>
          <label className="small">after <select aria-label={`Where ${i.title} goes`} value={x.lost ? "" : String(i.after)} onChange={(e) => change(i.id, { after: Number(e.target.value) })}>{x.lost && <option value="">Choose a page</option>}{places.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}</select></label>
          <button className="link small" aria-label={`Remove the insert ${i.title}`} onClick={() => set({ inserts: inserts.filter((y) => y.id !== i.id) })}>Remove</button></div>
          {x.lost && <p className="small">The page it came after is no longer in the report, so it comes last.</p>}
          {i.parts?.length ? <InsertData insert={i} client={client} who={who} many={many} set={(x) => change(i.id, x)} />
            : !i.ready && <label className="small"><input type="checkbox" checked={false} onChange={() => change(i.id, { ready: true })} /> Nothing on this page changes from period to period</label>}</div>);
      }
      const p = x.page;
      if (p.fixed) return null;
      const yes = !off.includes(p.id), last = yes && on.length === 1;
      return (<label key={p.id}><input type="checkbox" checked={yes} disabled={last} title={last ? "A report needs at least one page" : undefined}
        onChange={() => set({ off: yes ? [...off, p.id] : off.filter((y) => y !== p.id) })} /> <span className={yes ? "" : "po-off"}>{p.title}</span>{noData?.has(p.id) && <> <Badge tone="warn">data missing</Badge></>}</label>);
    })}
    {!adding ? <button className="link small" onClick={openAdd}>Insert a page from another report</button>
      : <div className="row small">{inv ? <select aria-label="Page to insert" disabled={busy} value="" onChange={(e) => e.target.value && void add(e.target.value)}><option value="">{busy ? "Inserting…" : "Choose a page…"}</option>
        {inv.reports.filter((r) => r.slug !== report && !r.own).map((r) => <optgroup key={r.slug} label={r.name}>{r.pages.filter((p) => !p.fixed && !pages.some((q) => q.title === p.title)).map((p) => <option key={p.id} value={`${r.slug}/${p.id}`}>{p.title}</option>)}</optgroup>)}</select> : !err && <span className="muted">Loading our pages…</span>}
        <button className="link small" onClick={() => setAdding(false)}>Cancel</button></div>}
    {err && <p className="error-text small">{err}</p>}
    <p className="muted small">{names(always).replace(/^./, (x) => x.toUpperCase())} {always.length === 1 ? "is" : "are"} always included. {who} stays on the standard report: our pages keep getting our changes, and any page added to it. An insert is theirs alone.</p>
  </fieldset>);
}
