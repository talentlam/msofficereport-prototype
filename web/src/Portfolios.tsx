/** Setting up a client with many portfolios: one grid says which reports each portfolio gets, then their settings, what is
 *  missing, a few decks to check, and sending. What was decided is kept with the client, by portfolio (portfolioModel.ts). */
import { useEffect, useMemo, useRef, useState } from "react";
import { b64ToFile, download, postJson } from "./api";
import { Badge } from "./components";
import { ClientPages } from "./ClientPages";
import { ClientSettings } from "./ClientSettings";
import { ClientDetails } from "./ReportShared";
import { difference, names, type Insert, type ReportPage } from "./pagesModel";
import { alike, columnsOf, decided, decksOf, forPortfolio, gapsOf, sameTicks, setAll, splitSettings, toggled, usualTicks, whyMissing, type Cell, type DeckRow, type Each, type Grid, type Missing, type Ticks } from "./portfolioModel";
import { sourceLabel } from "./guidedModel";
import { type Client, day, plural, suggestStart } from "./sharedModel";
import type { SharedStore } from "./useShared";
import { kept as named } from "./workspace";

type Made = { portfolio: string; name: string; report: string; report_name: string; ok: boolean; slides: number; problems: string[]; file: string | null };
type Step = { key: string; title: string; what: string; done: boolean; stay?: boolean; summary: React.ReactNode; body: React.ReactNode };
type Props = { c: Client; store: SharedStore; pagesFor: (slug: string) => ReportPage[]; draw: (steps: Step[]) => React.ReactNode;
  /** opens a report with one portfolio's data and settings */ open: (slug: string, portfolio: string, name: string, to?: "journey") => void; toStep: (key: string) => void };

const read = <T,>(k: string): T | null => { try { return JSON.parse(localStorage.getItem(named(k)) ?? "null"); } catch { return null; } };
const write = (k: string, v: unknown) => { try { localStorage.setItem(named(k), JSON.stringify(v)); } catch { /* private mode */ } };
/** A report chosen elsewhere (from a sample, or a report's own page) waits here until the grid is drawn. */
export const askFor = (cid: string, slug: string) => write(`otpl.gj.add.${cid}`, [...new Set([...(read<string[]>(`otpl.gj.add.${cid}`) ?? []), slug])]);

export function PortfolioSteps({ c, store, pagesFor, draw, open, toStep }: Props) {
  const key = `otpl.gj.each.${c.id}`, sending = (c.reports ?? []).length > 0;
  const kept = useMemo<Ticks | null>(() => (sending ? Object.fromEntries((c.portfolios ?? []).map((p) => [p.id, c.each?.[p.id]?.reports ?? c.reports])) : null), [sending, c]);
  const [ticks, setTicks] = useState<Ticks | null>(() => read<Ticks>(key) ?? kept);
  const [extra, setExtra] = useState<string[]>(() => read<string[]>(`otpl.gj.add.${c.id}`) ?? []); // columns nobody is ticked for yet
  const [said, setSaid] = useState(() => read<boolean>(`${key}.done`) === true);
  const [grid, setGrid] = useState<{ key: string; g: Grid } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [start, setStart] = useState(suggestStart(store.today));
  const [pages, setPages] = useState(""); // the report whose pages are being changed
  const [at, setAt] = useState<string>("");
  const [checked, setChecked] = useState<string[]>(() => read<string[]>(`${key}.checked`) ?? []);
  const [made, setMade] = useState<{ key: string; decks: Made[]; of: number; busy: boolean; zip: Blob | null; err?: string } | null>(null);
  const run = useRef(0);
  useEffect(() => () => { run.current++; }, []);
  const put = (t: Ticks) => { setTicks(t); write(key, t); setSaid(false); write(`${key}.done`, false); };
  const keep = (id: string, f: (e: Each | undefined) => Each) => ({ ...c.each, ...each.current, [id]: f(each.current[id] ?? c.each?.[id]) });
  const each = useRef<Record<string, Each>>({}); each.current = c.each ?? {};
  const setEach = (ids: string[], f: (e: Each | undefined) => Each) => { for (const id of ids) each.current = keep(id, f); store.setDetails(c.id, { each: each.current }); };

  const cols = useMemo(() => [...new Set([...columnsOf(ticks ?? {}), ...extra])], [ticks, extra]);
  const asked = { region: c.region, type: c.type, settings: c.settings, off: c.off, inserts: c.inserts, each: c.each };
  const body = JSON.stringify({ reports: cols, client: asked, on: start, doc: store.sent });
  useEffect(() => {
    let live = true;
    postJson(`/api/clients/${encodeURIComponent(c.id)}/portfolios`, JSON.parse(body)).then((g: Grid) => { if (!live) return; setGrid({ key: body, g }); setErr(null); if (!ticks) setTicks(usualTicks(g)); })
      .catch((e) => { if (live) setErr(String(e.message ?? e)); });
    return () => { live = false; };
  }, [c.id, body]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <p className="error-text small">Their portfolios can't be read right now: {err}</p>;
  if (!grid || !ticks) return <p className="muted">Checking the data of {plural(c.portfolios?.length ?? 0, "portfolio")}…</p>;

  const g = grid.g, busy = grid.key !== body, decks = decksOf(g, ticks), held = decks.filter((d) => !d.cell.ready), gaps = gapsOf(decks), todo = gaps.filter((x) => !x.choice);
  const waiting = [...new Map(decks.flatMap((d) => d.cell.waiting.map((w) => [`${d.slug}/${w}`, { title: w, report: d.report, slug: d.slug }] as const))).values()];
  const idle = g.portfolios.filter((p) => !ticks[p.id]?.length), some = g.portfolios.length - idle.length;
  const same = !!kept && sameTicks(kept, ticks);
  const settled = said || same;
  const missing = [!c.region && "region", !c.type && "client type"].filter(Boolean) as string[];
  const unset = decks.filter((d) => d.cell.missing.some((m) => !m.choice && m.fix[0] === "benchmark")).map((d) => d.portfolio);
  const kinds = alike(decks), nameOf = new Map(g.all.map((r) => [r.slug, r.name]));
  const now = at && g.portfolios.some((p) => p.id === at) ? at : (unset[0] ?? decks[0]?.portfolio ?? g.portfolios[0]).id;
  const one = forPortfolio(c, now), mine = ticks[now] ?? [];
  const count = Object.values(ticks).reduce((n, x) => n + x.length, 0); // before each has been checked
  const byReport = cols.map((s) => ({ slug: s, name: nameOf.get(s) ?? s, cadence: g.all.find((r) => r.slug === s)?.cadence.toLowerCase(), n: decks.filter((d) => d.slug === s).length })).filter((x) => x.n);
  const confirm = () => { setSaid(true); write(`${key}.done`, true); write(`otpl.gj.add.${c.id}`, []); };
  const seen = (d: DeckRow) => { const n = [...new Set([...checked, `${d.slug}/${d.portfolio.id}`])]; setChecked(n); write(`${key}.checked`, n); };
  const toSettings = (id: string) => { setAt(id); toStep("settings"); };

  async function make() {
    const me = ++run.current, k = body + JSON.stringify(ticks), only = (ids: string[], slug: string) => Object.fromEntries(g.portfolios.map((p) => [p.id, { ...c.each?.[p.id], reports: ids.includes(p.id) ? [slug] : [] }]));
    const lots = byReport.flatMap((r) => { const ids = decks.filter((d) => d.slug === r.slug).map((d) => d.portfolio.id); return Array.from({ length: Math.ceil(ids.length / 5) }, (_, i) => ({ slug: r.slug, ids: ids.slice(5 * i, 5 * i + 5) })); });
    const { default: JSZip } = await import("jszip");
    const all = new JSZip(), got: Made[] = [];
    setMade({ key: k, decks: [], of: decks.length, busy: true, zip: null });
    try {
      for (const r of lots) { // a few at a time (about a second each), so there is something to see and no answer is too big or too late
        const x = await postJson(`/api/clients/${encodeURIComponent(c.id)}/decks`, { reports: [r.slug], client: { ...asked, each: only(r.ids, r.slug) }, on: start, doc: store.sent });
        if (run.current !== me) return;
        const z = await JSZip.loadAsync(await b64ToFile(x.zip_b64, "part.zip", "application/zip").arrayBuffer());
        for (const d of x.decks as Made[]) { got.push(d); if (d.file) all.file(d.file, await z.file(d.file)!.async("uint8array")); }
        setMade({ key: k, decks: [...got], of: decks.length, busy: true, zip: null });
      }
      setMade({ key: k, decks: got, of: decks.length, busy: false, zip: got.some((d) => d.ok) ? await all.generateAsync({ type: "blob" }) : null });
    } catch (e) { if (run.current === me) setMade({ key: k, decks: got, of: decks.length, busy: false, zip: null, err: String((e as Error).message ?? e) }); }
  }
  const fresh = made && made.key === body + JSON.stringify(ticks) ? made : null;

  const mark = (x: Cell) => {
    const open = x.missing.filter((m) => !m.choice), out = x.missing.filter((m) => m.choice === "out"), fine = x.missing.filter((m) => m.choice === "fine");
    if (x.waiting.length) return <span className="mp-warn">{names(x.waiting)}: say what fills it</span>;
    if (open.length) return <span className="mp-warn">{open.length === 1 ? `${open[0].title}: ${whyMissing(open[0]).replace(/ for .*/, "")}` : `${open.length} pages without data`}</span>;
    if (x.unknown.length) return <span className="mp-warn">details missing</span>;
    return <span className="mp-ok">{out.length ? `ready, without ${names(out.map((m) => m.title))}` : fine.length ? `ready, ${names(fine.map((m) => m.title))} partly empty` : "ready"}</span>;
  };
  const choice = (x: (typeof gaps)[number], m: Missing) => {
    const pick = (v: Missing["choice"]) => setEach(x.who.map((p) => p.id), (e) => decided(e, x.slug, m, v));
    if (x.choice) return <><Badge tone="info">{x.choice === "out" ? "Left out" : "Goes as it is"}</Badge> <button className="link small" aria-label={`Undo ${m.title} for ${names(x.who.map((p) => p.name))}`} onClick={() => pick(null)}>Undo</button></>;
    return <div className="mp-do">{m.fix[0] === "benchmark" && <button className="small" onClick={() => toSettings(x.who[0].id)}>Choose a benchmark</button>}
      <button className={m.fix[0] === "benchmark" ? "secondary small" : "small"} onClick={() => pick("out")}>Leave the page out</button>{!m.all && <button className="secondary small" onClick={() => pick("fine")}>Send it as it is</button>}
      {m.fix[0] !== "benchmark" && <Ask text={`Please load the rows of ${names(x.who.map((p) => `${p.name} (${p.id})`))} into ${names(m.fix.map((t) => `the ${t} table`))}. ${m.title} in the ${x.report} needs them.`} />}</div>;
  };

  return draw([
    { key: "reports", title: "What each portfolio gets", what: "Tick the reports for each one. We start with what is usual for that kind of portfolio.", done: settled && decks.length > 0,
      summary: <span className="muted small">{plural(count, "deck")} for {plural(some, "portfolio")}</span>,
      body: <>
        <div className="mp-wide"><table className={`grid mp-grid ${busy ? "rc-busy" : ""}`}><thead><tr><th>Portfolio</th>{cols.map((s) => {
          const on = g.portfolios.filter((p) => ticks[p.id]?.includes(s)), diff = difference(pagesFor(s), c.off?.[s], c.inserts?.[s]);
          return <th key={s}><b>{nameOf.get(s)}</b><small className="muted">{g.all.find((r) => r.slug === s)?.cadence} · {plural(on.length, "portfolio")}</small>
            <small>{diff ? `${diff.replace(/^./, (x) => x.toUpperCase())} ` : ""}<button className="link small" aria-expanded={pages === s} aria-label={`Change the pages of ${nameOf.get(s)}`} onClick={() => setPages(pages === s ? "" : s)}>{pages === s ? "Done" : "Change pages"}</button>{" · "}
              <button className="link small" aria-label={`${on.length === g.portfolios.length ? "Nobody" : "Every portfolio"} gets ${nameOf.get(s)}`} onClick={() => { if (!extra.includes(s)) setExtra([...extra, s]); put(setAll(ticks, g.portfolios.map((p) => p.id), s, on.length !== g.portfolios.length)); }}>{on.length === g.portfolios.length ? "None" : "All"}</button></small></th>; })}</tr></thead>
          <tbody>{g.portfolios.map((p) => (<tr key={p.id}><td><b>{p.name}</b><small className="muted">{p.kind}</small></td>{cols.map((s) => {
            const x = g.cells[p.id]?.[s], on = !!ticks[p.id]?.includes(s);
            return <td key={s} className={on ? "on" : ""}><label><input type="checkbox" aria-label={`${nameOf.get(s)} for ${p.name}`} checked={on} onChange={() => { if (!extra.includes(s)) setExtra([...extra, s]); put(toggled(ticks, p.id, s)); }} />{on && x && mark(x)}{on && !x && <span className="muted">checking…</span>}</label></td>; })}</tr>))}</tbody></table></div>
        <div className="row small"><label>Add a report <select aria-label="Add a report" value="" onChange={(e) => e.target.value && setExtra([...extra, e.target.value])}><option value="">Choose…</option>{g.all.filter((r) => !cols.includes(r.slug)).map((r) => <option key={r.slug} value={r.slug}>{r.name}</option>)}</select></label>
          {extra.filter((s) => !g.portfolios.some((p) => ticks[p.id]?.includes(s))).map((s) => <span key={s} className="sp-amber">Nobody is ticked for {nameOf.get(s)} yet.</span>)}</div>
        {pages && cols.includes(pages) && <div className="mp-pages"><p className="small"><b>{nameOf.get(pages)}</b>: the pages for all of {c.name}'s portfolios. To leave a page out of one portfolio only, use “Close the data gaps”.</p>
          <ClientPages client={(decks.find((d) => d.slug === pages)?.portfolio ?? g.portfolios[0]).id} report={pages} pages={pagesFor(pages)} off={c.off?.[pages] ?? []} inserts={c.inserts?.[pages] ?? []} who={c.name} many={decks.filter((d) => d.slug === pages).length}
            set={(d: { off?: number[]; inserts?: Insert[] }) => store.setDetails(c.id, { ...(d.off && { off: { ...c.off, [pages]: d.off } }), ...(d.inserts && { inserts: { ...c.inserts, [pages]: d.inserts } }) })} /></div>}
        <div className="row"><button disabled={!count || decks.length !== count} onClick={confirm}>{settled ? "Chosen ✓" : `Use these: ${plural(count, "deck")}`}</button>
          <span className="muted small">{idle.length ? `${names(idle.map((p) => p.name))} ${idle.length === 1 ? "gets" : "get"} nothing yet.` : "Every portfolio gets at least one report."}{held.length ? ` ${plural(held.length, "deck")} ${held.length === 1 ? "waits" : "wait"} for something: that comes next.` : ""}</span></div>
      </> },
    { key: "settings", stay: true, title: "Their settings", what: "Who they are, and each portfolio's benchmark and what it invests in.", done: settled && !missing.length && !unset.length,
      summary: missing.length || unset.length ? <Badge tone="warn">{[...missing, ...(unset.length ? [`benchmark of ${names([...new Set(unset.map((p) => p.name))])}`] : [])].join(", ")} missing</Badge> : null,
      body: <>
        <label className="mp-pick">Portfolio <select aria-label="Portfolio" value={now} onChange={(e) => setAt(e.target.value)}>{g.portfolios.map((p) => <option key={p.id} value={p.id}>{p.name}{unset.some((u) => u.id === p.id) ? " (benchmark missing)" : ""}</option>)}</select>
          <span className="muted small">Region, client type and how often a report comes are the same for all of them.</span></label>
        <ClientSettings key={now} c={one} store={store} reports={mine} on={start} seeJourney={(slug) => open(slug, now, one.portfolio!.name, "journey")}
          keep={(x) => { const s = splitSettings(x); each.current = keep(now, (e) => ({ ...e, settings: s.own })); store.setDetails(c.id, { settings: s.client, each: each.current }); }}
          facts={<ClientDetails c={one} store={store} set={({ holds, ...rest }) => { if (holds) setEach([now], (e) => ({ ...e, holds })); if (Object.keys(rest).length) store.setDetails(c.id, rest); }} />} /></> },
    { key: "gaps", title: "Close the data gaps", what: "A deck with something missing is held back. Load the data, or decide what goes out without it.", done: settled && decks.length > 0 && !todo.length && !waiting.length,
      summary: <span className="muted small">{todo.length + waiting.length ? `${todo.length + waiting.length} to fix` : decks.length ? "none" : ""}</span>,
      body: <>
        {waiting.map((w) => <p key={w.slug + w.title} className="sp-warn"><b>{w.title}</b> in the {w.report} still shows what was typed in their file, so every deck with it is held back. <button className="link" onClick={() => { setPages(w.slug); toStep("reports"); }}>Say what fills it</button></p>)}
        {gaps.length === 0 ? !waiting.length && <p className="small good">Nothing missing: every deck fills completely.</p>
          : <table className="gj-table mp-gaps"><thead><tr><th>Page</th><th>Portfolio</th><th>What's missing</th><th>What to do</th></tr></thead><tbody>{gaps.map((x) => (
            <tr key={x.key}><td><b>{x.m.title}</b><div className="muted small">{x.report}</div></td><td>{names(x.who.map((p) => p.name))}</td>
              <td className="small">{whyMissing(x.m).replace(/^./, (y) => y.toUpperCase())}{x.m.fix.filter((t) => t !== "benchmark").length > 0 && <div className="muted">Nothing in {names(x.m.fix.filter((t) => t !== "benchmark").map((t) => sourceLabel(t).toLowerCase()))} for {x.who.length === 1 ? "it" : "them"}</div>}</td><td>{choice(x, x.m)}</td></tr>))}</tbody></table>}
        {held.length > 0 && <p className="small muted">You can go on: {plural(held.length, "deck")} {held.length === 1 ? "is" : "are"} held back, the other {decks.length - held.length} can go out.</p>}</> },
    { key: "preview", title: "Check a few decks", what: "Decks with the same pages look alike: check one of each.", done: same || (kinds.length > 0 && kinds.every((k) => k.decks.some((d) => checked.includes(`${d.slug}/${d.portfolio.id}`)))),
      summary: <span className="muted small">{kinds.length ? `${plural(kinds.length, "deck")} to look at` : ""}</span>,
      body: <>
        {!kinds.length ? <p className="muted small">No deck is ready yet.</p> : <table className="gj-table"><thead><tr><th>Report</th><th>Check this one</th><th>It stands for</th><th /></tr></thead><tbody>{kinds.map((k) => { const d = k.decks[0]; return (
          <tr key={`${k.slug}/${d.portfolio.id}`}><td><b>{k.report}</b>{k.without.length > 0 && <div className="small">without {names(k.without)}</div>}</td><td>{d.portfolio.name}</td>
            <td className="small">{k.decks.length === 1 ? <span className="muted">only itself</span> : names(k.decks.slice(1).map((x) => `${x.portfolio.name}${x.more.length ? ` (also has the ${names(x.more)} disclosure${x.more.length === 1 ? "" : "s"})` : ""}`))}</td>
            <td>{checked.includes(`${d.slug}/${d.portfolio.id}`) && <Badge tone="good">Looked at</Badge>} <button className="link" aria-label={`Open ${k.report} for ${d.portfolio.name}`} onClick={() => { seen(d); open(d.slug, d.portfolio.id, d.portfolio.name); }}>Open the deck</button></td></tr>); })}</tbody></table>}
        <div className="row"><button className="secondary" disabled={!!made?.busy || !decks.length} onClick={() => void make()}>{made?.busy ? `Making ${made.decks.length} of ${made.of}…` : fresh ? "Make them again" : `Make all ${plural(decks.length, "deck")}`}</button>
          {fresh?.zip && <button className="good" onClick={() => download(fresh.zip!, `${c.name} ${start}.zip`)}>Download {plural(fresh.decks.filter((d) => d.ok).length, "deck")} (.zip)</button>}<span className="muted small">Dated {day(start)}. Nothing is sent.</span></div>
        {made?.err && <p className="error-text small">{made.err}</p>}
        {fresh && fresh.decks.length > 0 && <div role="status"><p className="small"><b>{fresh.decks.filter((d) => d.ok).length} came out right</b>{fresh.decks.some((d) => !d.ok) && <>, {fresh.decks.filter((d) => !d.ok).length} held back</>}.</p>
          {fresh.decks.some((d) => !d.ok) && <ul className="gj-plain small">{fresh.decks.filter((d) => !d.ok).map((d) => <li key={d.report + d.portfolio}><Badge tone="warn">held back</Badge> <b>{d.name}</b>, {d.report_name}: {d.problems.join("; ")}</li>)}</ul>}</div>}</> },
    { key: "assign", title: "Start sending", what: "Each period every portfolio's reports run together.", done: same,
      summary: same ? <span className="muted small">{plural(decks.length, "deck")} going out</span> : null,
      body: <>
        <p className="small">{decks.length ? <>{c.name} {same ? "receives" : "will receive"} <b>{plural(decks.length, "deck")}</b> for {plural(some, "portfolio")}:</> : "Tick the reports first."}</p>
        <ul className="gj-plain small">{byReport.map((r) => <li key={r.slug}><b>{r.name}</b>, {r.cadence}, for {plural(r.n, "portfolio")}</li>)}</ul>
        {held.length > 0 && <p className="sp-warn"><b>{plural(held.length, "deck")} {held.length === 1 ? "is" : "are"} held back</b> until {held.length === 1 ? "it is" : "they are"} complete: {names(held.map((d) => `${d.portfolio.name} (${d.report})`))}. The others go out.</p>}
        {!same && <><div className="sp-field"><label>First decks go out on <input type="date" min={store.today} value={start} onChange={(e) => e.target.value && setStart(e.target.value)} /></label> <span className="muted small">then every period</span></div>
          {missing.length > 0 && <p className="sp-warn">Fill in {names(missing)} first: without it nobody can say which disclosures they need.</p>}
          <div className="row"><button disabled={!decks.length || missing.length > 0} onClick={() => store.setDetails(c.id, { reports: columnsOf(ticks), each: Object.fromEntries(g.portfolios.map((p) => [p.id, { ...c.each?.[p.id], reports: ticks[p.id] ?? [] }])) })}>{sending ? "Change what they receive" : `Start sending ${plural(decks.length, "deck")} on ${day(start)}`}</button>
            <span className="muted small">Prototype: kept in this browser only.</span></div></>}</> },
  ]);
}

function Ask({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return <button className="link small" title={text} onClick={() => { void navigator.clipboard?.writeText(text).catch(() => undefined); setDone(true); }}>{done ? "Copied" : "Copy a request for the data"}</button>;
}
