/** After a report is uploaded: whose figures it shows, and what in the data store fills each table, chart and typed value.
 *  Recognised by the figures themselves, so mostly there is only something to confirm. Nothing changes until it is used. */
import { useEffect, useMemo, useState } from "react";
import { getJson, type Json, postForm } from "./api";
import { Badge } from "./components";
import { accepted, type Match, startWith, tally, valueLines } from "./connectModel";
import { PartRow } from "./InsertData";
import { names, type Part, settled } from "./pagesModel";
import { plural } from "./sharedModel";

type Who = { id: string; name: string };
type Props = { template: File; manifest: Json; /** the parts nothing fills yet */ open: string[]; first: boolean; client: Who | null;
  use: (sent: Json, client: string, said: string) => Promise<boolean> };

export function Connect({ template, manifest, open, first, client, use }: Props) {
  const [who, setWho] = useState<string>(first ? "" : client?.id ?? "");
  const [res, setRes] = useState<{ key: string; r: Match } | null>(null);
  const [parts, setParts] = useState<Record<string, Part>>({});
  const [no, setNo] = useState<Set<string>>(new Set());
  const [look, setLook] = useState<Set<string>>(new Set()); // recognised parts opened to be changed
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState<Who[]>([]);
  const [busy, setBusy] = useState(false);
  const [away, setAway] = useState(false);
  const key = JSON.stringify([template.name, template.size, template.lastModified, open, who]);
  useEffect(() => { getJson("/api/clients?limit=60").then((r) => setAll(r.items.flatMap((c: Json) => (c.portfolios?.length > 1 ? c.portfolios.map((p: Json) => ({ id: p.id, name: `${c.name} · ${p.name}` })) : [{ id: c.id, name: c.name }])))).catch(() => {}); }, []);
  useEffect(() => {
    let live = true; setErr(null);
    postForm("/api/store/match", { template, manifest: JSON.stringify(manifest), client: who || undefined }).then((r: Match) => {
      if (!live) return;
      const mine = { ...r, parts: r.parts.filter((p) => open.includes(p.slot)) };
      setRes({ key, r: mine }); setParts(startWith(mine)); setLook(new Set());
    }).catch((e) => { if (live) setErr(String((e as Error).message ?? e).replace(/^\d+: /, "")); });
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const r = res?.key === key ? res.r : null, n = r ? tally(r) : null;
  const lines = useMemo(() => valueLines(r?.values ?? []), [r]);
  const left = r ? r.parts.filter((p) => !settled(parts[p.slot] ?? p.part)) : [];
  const flip = (k: string) => setNo((x) => { const y = new Set(x); if (y.has(k)) y.delete(k); else y.add(k); return y; });
  if (away) return <section className="card cn-away"><p className="small"><b>{plural(open.length, "part")} of this report {open.length === 1 ? "has" : "have"} no data yet</b>, so every client would see the figures typed in the deck. <button className="link" onClick={() => setAway(false)}>Match it to the data store</button></p></section>;
  const send = accepted(r ?? { client: null, found: false, parts: [], values: [], texts: [], contents: null, sections: {} }, parts, no);
  const count = send.parts.length + send.texts.length, id = r?.client?.id ?? "";
  const said = `Connected: ${[send.parts.length && plural(send.parts.length, "table or chart", "tables and charts"), send.values.length && plural(send.values.length, "typed value"), send.texts.length && plural(send.texts.length, "text")].filter(Boolean).join(", ")}`;
  return (
    <section className={`card cn ${first ? "cn-first" : ""}`} aria-label="Match it to the data store">
      <div className="card-head"><div><h2>{first ? "Match it to the data store" : "Still without data"}</h2><p className="muted small gj-lede">{first ? "So the report fills itself every period, for any client. We look for the figures in the deck, not only for headings." : "The figures on these parts are the ones typed in the deck. Say what fills them, or that they never change."}</p></div>
        {first && <button className="link" onClick={() => setAway(true)}>Not now</button>}</div>
      {err && <p className="error-text small">{err}</p>}
      {!r && !err && <p className="muted" role="status">Looking for these figures in the data store…</p>}
      {r && n && <>
        {first && <p className="cn-who">{r.client ? <>This report shows the figures of <select aria-label="Whose figures" value={id} onChange={(e) => setWho(e.target.value)}>{!all.some((c) => c.id === id) && <option value={id}>{r.client.name}</option>}{all.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>{r.found && <span className="muted small"> Their name is in it.</span>}</>
          : <>We can't tell whose figures these are. <select aria-label="Whose figures" value="" onChange={(e) => setWho(e.target.value)}><option value="">Choose the client…</option>{all.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></>}</p>}
        {r.client && <>
          {first && n.all > 0 && <p className="sp-big"><b>{n.sure} of {plural(n.all, "table or chart", "tables and charts")}</b> recognised by {n.sure === 1 ? "its" : "their"} figures{lines.length > 0 && <>, and <b>{plural(r.values.length, "typed value")}</b></>}.{left.length > 0 && ` ${left.length === 1 ? "One needs" : `${left.length} need`} a look.`}</p>}
          <ul className="cn-parts">{r.parts.map((p) => { const mine = parts[p.slot] ?? p.part, ok = settled(mine), sure = p.how === "figures" && mine.link === p.link; return (
            <li key={p.slot} className={ok ? "ok" : "ask"}><div className="cn-line"><span className="gj-num" aria-hidden>{ok ? "✓" : "?"}</span><span><b>{p.title || `Slide ${p.slide + 1}`}</b> <span className="muted small">{p.kind}, slide {p.slide + 1}</span></span>
              <span className="small">{mine.use === "stays" ? "Stays as typed, the same for every client" : mine.use === "off" ? "Comes off the slide" : sure ? <>The same figures as <b>{p.source}</b>{p.link?.first ? <>, the first {p.link.first}</> : ""}</> : ok ? "Filled from what you chose" : p.how ? <>Looks like <b>{p.source}</b></> : "The data store has nothing like it"}</span>
              {ok && <button className="link small" aria-expanded={look.has(p.slot)} aria-label={`Change what fills ${p.title}, ${p.kind}`} onClick={() => setLook((x) => { const y = new Set(x); if (y.has(p.slot)) y.delete(p.slot); else y.add(p.slot); return y; })}>{look.has(p.slot) ? "Done" : "Change"}</button>}</div>
              {(!ok || look.has(p.slot)) && <PartRow part={mine} title={p.title} client={id} who={r.client!.name} set={(d) => setParts((x) => ({ ...x, [p.slot]: { ...(x[p.slot] ?? p.part), ...d } }))} />}</li>); })}</ul>
          {(lines.length > 0 || r.texts.length > 0 || r.contents) && <details className="cn-values" open><summary>Typed in the deck, and different for each client or period</summary>
            <table className="grid"><thead><tr><th>In the deck</th><th>From now on</th><th>Where</th></tr></thead><tbody>
              {lines.map((l) => { const on = [...new Set(l.places.map((v) => v.slide + 1))]; return <tr key={l.key} className={no.has(l.key) ? "po-off" : ""}><td><label><input type="checkbox" checked={!no.has(l.key)} onChange={() => flip(l.key)} /> {l.typed}</label></td><td>{l.label}</td><td className="small muted">{on.length > 3 ? `${on.length} slides` : `slide ${names(on.map(String))}`}</td></tr>; })}
              {r.texts.map((t) => <tr key={`text:${t.slot}`} className={no.has(`text:${t.slot}`) ? "po-off" : ""}><td><label><input type="checkbox" checked={!no.has(`text:${t.slot}`)} onChange={() => flip(`text:${t.slot}`)} /> “{t.typed.slice(0, 60)}…”</label></td><td>{t.name}, as written each period</td><td className="small muted">slide {t.slide + 1}</td></tr>)}
              {r.contents && <tr className={no.has("contents") ? "po-off" : ""}><td><label><input type="checkbox" checked={!no.has("contents")} onChange={() => flip("contents")} /> The contents table</label></td><td>Made from the slide headings, with the right page numbers</td><td className="small muted">slide {r.contents.slide + 1}</td></tr>}
            </tbody></table></details>}
          <div className="row"><button disabled={busy || !(count + send.values.length)} onClick={async () => { setBusy(true); await use(send, id, said); setBusy(false); }}>{busy ? "Connecting…" : first ? "Use these" : "Use what I chose"}</button>
            {left.length > 0 && <span className="muted small">{left.length === 1 ? "One part stays" : `${left.length} parts stay`} open, and can be done later. Until then the report can't go out.</span>}</div>
        </>}</>}
    </section>
  );
}
