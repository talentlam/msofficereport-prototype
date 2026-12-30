/** What fills a page that came from the client's file: each table, chart, text or picture on it is filled from our data,
 *  stays as typed, or comes off the page. The page is held back until all are decided. */
import { useEffect, useRef, useState } from "react";
import { postJson } from "./api";
import { Badge } from "./components";
import { names, settled, withPart, type Insert, type Link, type Part } from "./pagesModel";

type Source = { id: string; name: string; rows: number; fit: number };
type Found = { sources: Source[]; link: Link | null; columns: string[]; picks: { column: string; values: string[] }[]; rows: number; shows: Record<string, string>; wrong: string[] };
const human = (s: string) => s.replace(/_/g, " ").replace(/^./, (x) => x.toUpperCase());

export function InsertData({ insert, client, who, set, many }: { many?: number; insert: Insert; client: string; who: string; set: (i: Insert) => void }) {
  const parts = insert.parts ?? [], left = parts.filter((p) => !settled(p));
  const [open, setOpen] = useState(left.length > 0);
  const now = useRef(insert); now.current = insert; // two parts can be guessed before the first is drawn: neither may undo the other
  const put = (id: string, d: Partial<Part>) => { now.current = withPart(now.current, id, d); set(now.current); };
  return (<div className="id">
    <div className="row">{left.length ? <Badge tone="warn">{`${left.length} to decide`}</Badge> : <Badge tone="good">Ready</Badge>}
      <span className="small">{left.length ? <>Still as typed in their file, so {who}'s deck is held back.</> : names(parts.map((p) => `${p.name.replace(/^Text “.*/, "Text")} ${p.use === "data" ? "filled from our data" : p.use === "off" ? "taken off" : "stays as typed"}`))}</span>
      <button className="link small" aria-expanded={open} aria-label={`What fills ${insert.title}`} onClick={() => setOpen(!open)}>{open ? "Hide" : "Change"}</button></div>
    {(many ?? 0) > 1 && parts.some((p) => p.use === "stays" && (p.kind !== "text" || /\d/.test(p.name))) && <p className="sp-warn">What stays as typed is <b>the same in all {many} portfolios' decks</b>. Figures of one portfolio would show for the others too.</p>}
    {open && parts.map((p) => <PartRow key={p.id} part={p} title={insert.title} client={client} who={who} set={(d) => put(p.id, d)} />)}
  </div>);
}

export function PartRow({ part: p, title, client, who, set }: { part: Part; title: string; client: string; who: string; set: (d: Partial<Part>) => void }) {
  const [got, setGot] = useState<Found | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const latest = useRef(set); latest.current = set;
  const key = JSON.stringify([p.id, client, p.link]);
  useEffect(() => { // what there is to choose from, a first guess, and what the choice shows
    if (!p.slot) return;
    let gone = false;
    postJson("/api/requests/connect", { client, title, part: p, link: p.link }).then((r: Found) => {
      if (gone) return;
      setGot(r); setErr(null);
      if (r.link && JSON.stringify(r.link) !== JSON.stringify(p.link) && (p.link || p.use === null)) latest.current({ link: r.link, use: "data" });
    }).catch((e) => { if (!gone) setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); });
    return () => { gone = true; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const link = p.use === "data" ? p.link : null, cols = link?.columns ?? {}, id = `id-${p.id}`;
  const change = (d: Partial<Link>) => link && set({ link: { ...link, ...d, guess: undefined } });
  const pick = (v: string) => (v === "stays" || v === "off" ? set({ use: v }) : v ? set({ use: "data", link: { source: v } }) : set({ use: null, link: null }));
  const now = link ? got?.sources.find((s) => s.id === link.source) : undefined;
  const fits = (got?.sources ?? []).filter((s) => s.fit > 0).slice(0, 4), rest = (got?.sources ?? []).filter((s) => !fits.includes(s));
  const group = (label: string, list: Source[]) => list.length > 0 && <optgroup label={label}>{list.map((s) => <option key={s.id} value={s.id}>{s.name}{s.rows ? "" : " (no data for them)"}</option>)}</optgroup>;
  const open = p.columns.filter((c) => !(c.name in cols));
  return (<div className="id-part">
    <div className="row"><label htmlFor={id}><b>{p.name}</b></label>
      <select id={id} value={p.use === "data" ? link?.source ?? "" : p.use ?? ""} onChange={(e) => pick(e.target.value)}>
        <option value="">Choose…</option><option value="stays">Stays as typed, it never changes</option><option value="off">Take it off the page</option>
        {group("Closest in our data", fits)}{group("Already in our reports", rest.filter((s) => s.id.startsWith("field:")))}{group(p.kind === "text" ? "Our commentary" : "Other tables", rest.filter((s) => !s.id.startsWith("field:")))}
        {link && !now && <option value={link.source}>{human(link.source.split(":")[1])} (no data for them)</option>}</select>
      {!p.slot && <span className="muted small">{p.kind === "picture" ? "A picture can't be filled from data." : "This one can't be filled from data here."}</span>}
      {p.slot != null && !got && !err && <span className="muted small">Looking for it in our data…</span>}
      {got && p.use === null && <span className="muted small">{p.kind === "text" ? "None of our commentaries is close." : "Nothing in our data is close."}</span>}</div>
    {link && got && p.kind === "text" && got.shows.text && <p className="small muted">{got.shows.text}…</p>}
    {link && got && p.kind !== "text" && <table className="id-cols"><thead><tr><th>On their page</th><th>Comes from</th><th>First row for {who}</th>{p.total && <th>In the total</th>}</tr></thead>
      <tbody>{p.columns.map((c, k) => (<tr key={c.name}><td>{c.label} <span className="muted">{c.typed}</span></td>
        <td><select aria-label={`Where ${c.label} comes from`} value={c.name in cols ? cols[c.name] ?? "-" : ""} onChange={(e) => change({ columns: { ...Object.fromEntries(Object.entries(cols).filter(([x]) => x !== c.name)), ...(e.target.value && { [c.name]: e.target.value === "-" ? null : e.target.value }) } })}>
          <option value="">Choose…</option>{got.columns.map((x) => <option key={x} value={x}>{human(x)}</option>)}<option value="-">Leave it blank</option></select></td>
        <td>{got.shows[c.name] ?? ""}</td>
        {p.total && <td>{k > 0 && cols[c.name] && <input type="checkbox" aria-label={`${c.label} in the total`} checked={!!link.total?.includes(c.name)} onChange={() => change({ total: link.total?.includes(c.name) ? link.total.filter((x) => x !== c.name) : [...(link.total ?? []), c.name] })} />}</td>}</tr>))}</tbody></table>}
    {link?.guess && got && open.length === 0 && <p className="sp-warn"><b>This is our guess.</b> Compare the values above with their page. <button className="link" onClick={() => change({})}>It's right, use it</button></p>}
    {link && got && got.picks.length > 0 && <label className="small">Rows <select aria-label={`Which rows of ${p.name}`} value={link.where ? `${link.where.column}=${link.where.value}` : ""} onChange={(e) => { const [column, ...v] = e.target.value.split("="); change({ where: e.target.value ? { column, value: v.join("=") } : null }); }}>
      <option value="">All of them</option>{got.picks.map((x) => <optgroup key={x.column} label={human(x.column)}>{x.values.map((v) => <option key={v} value={`${x.column}=${v}`}>Only {human(v)}</option>)}</optgroup>)}</select></label>}
    {link && got && p.kind !== "text" && <p className="small">{open.length > 0 && <b>Choose where {names(open.map((c) => c.label))} {open.length === 1 ? "comes" : "come"} from, or leave {open.length === 1 ? "it" : "them"} blank. </b>}
      {got.rows ? <span className="muted">{got.rows} row{got.rows === 1 ? "" : "s"} for {who} today. It is filled again every time the report runs.</span> : <b className="po-wait">{who} has no data here yet, so their deck would be held back.</b>}</p>}
    {got?.wrong.map((w) => <p key={w} className="error-text small">{w}</p>)}
    {err && <p className="error-text small">{err}</p>}
  </div>);
}
