/** Pieces used by every shared-pages screen: finding a client, who a change reaches, trying it, before and after. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { b64ToFile, download, getJson, PPTX } from "./api";
import { Badge } from "./components";
import { useSlideImages } from "./slideRender";
import { changesText, pagesText, Client, day, Deck, Group, Impact, plural, popupPlace, TryResult, verdict } from "./sharedModel";
import type { SharedStore } from "./useShared";

export function ClientSearch({ value, onPick, label, report, placeholder = "Choose a client", main }: { value: Client | null; onPick: (c: Client) => void; label: string; report?: string; placeholder?: string; main?: boolean }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [res, setRes] = useState<{ total: number; items: Client[] } | null>(null);
  const box = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState<ReturnType<typeof popupPlace> | null>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const fit = () => { if (box.current) setAt(popupPlace(box.current.getBoundingClientRect(), Math.min(290, window.innerWidth - 16), { width: document.documentElement.clientWidth, height: window.innerHeight })); };
    fit();
    window.addEventListener("resize", fit); window.addEventListener("scroll", fit, true);
    return () => { window.removeEventListener("resize", fit); window.removeEventListener("scroll", fit, true); };
  }, [open]);
  useEffect(() => {
    if (!open) return;
    let live = true;
    const t = setTimeout(() => getJson(`/api/clients?limit=8&q=${encodeURIComponent(q)}${report ? `&report=${report}` : ""}`).then((r) => { if (live) setRes(r); }).catch(() => {}), 150);
    return () => { live = false; clearTimeout(t); };
  }, [open, q, report]);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [open]);
  return (
    <span className="sp-search" ref={box} onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}>
      <button className={main ? "" : "secondary sp-pick"} aria-label={label} aria-expanded={open} onClick={() => { setOpen(!open); setQ(""); }}>{value ? value.name : placeholder} <span aria-hidden>▾</span></button>
      {open && at && <span className={`sp-pop ${at.up ? "up" : ""}`} style={{ left: at.left, maxHeight: at.maxHeight }}>
        <input autoFocus placeholder="Type a name" aria-label={`${label}: search`} value={q} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && res?.items[0]) { onPick(res.items[0]); setOpen(false); } }} />
        <span className="sp-opts">{(res?.items ?? []).map((c) => <button key={c.id} className="sp-opt" onClick={() => { onPick(c); setOpen(false); }}><b>{c.name}</b><small>{[c.type, c.region ?? "region not filled in", (c.portfolios?.length ?? 0) > 1 && plural(c.portfolios!.length, "portfolio")].filter(Boolean).join(" · ")}</small></button>)}</span>
        {res && <small className="muted">{res.total === 0 ? "No client by that name" : res.total > 8 ? `${res.total.toLocaleString("en-US")} clients; type to narrow` : ""}</small>}
      </span>}
    </span>
  );
}

/** The path every change takes, whatever it reaches. A step that's done can be reopened; later ones wait. */
export function Path({ steps, at, go }: { steps: { key: string; title: string; done: boolean; note?: string }[]; at: string; go: (k: string) => void }) {
  const reachable = (i: number) => i === 0 || steps.slice(0, i).every((s) => s.done);
  return (
    <ol className="sp-path">
      {steps.map((s, i) => (
        <li key={s.key} className={`${s.done ? "done" : ""} ${at === s.key ? "on" : ""}`}>
          <button disabled={!reachable(i)} aria-current={at === s.key ? "step" : undefined} onClick={() => go(s.key)}><i>{s.done ? "✓" : i + 1}</i><span><b>{s.title}</b><small>{s.note ?? ""}</small></span></button>
        </li>
      ))}
    </ol>
  );
}

/** Clients nobody can decide for yet. Filling in the detail here is enough: they join the count at once. */
function Held({ impact, store }: { impact: Impact; store: SharedStore }) {
  const [show, setShow] = useState(impact.cannot_tell.count <= 3);
  const { count, sample } = impact.cannot_tell;
  if (!count) return null;
  return (<div className="sp-warn"><b>{plural(count, "client")} {count === 1 ? "is" : "are"} waiting for a detail.</b> It decides which disclosures they get, so their decks are held back until it's filled in. Everyone else goes ahead. {!show && <button className="link" onClick={() => setShow(true)}>Fill in now</button>}
    {show && <ul className="sp-held">{sample.map((c) => <li key={c.id}><span>{c.name}</span>{(["region", "type"] as const).filter((f) => c.missing.includes(f)).map((f) => (
      <label key={f}>{store.fields[f]?.label ?? f} <select className="missing" value="" onChange={(e) => store.setDetails(c.id, { [f]: e.target.value })}><option value="">Choose…</option>{store.fields[f]?.values.map((v) => <option key={v}>{v}</option>)}</select></label>))}</li>)}
      {count > sample.length && <li className="muted">and {count - sample.length} more</li>}</ul>}</div>);
}

/** The one client a change reaches; with a single deck, which portfolio it is for too. */
const clientOf = (i: Impact) => (i.decks > 1 ? i.groups[0]?.sample[0]?.client : undefined) ?? i.groups[0]?.sample[0]?.name;
export function Reach({ impact, what, store }: { impact: Impact; what: string; store: SharedStore }) {
  const max = Math.max(1, ...impact.reports.map((r) => r.clients));
  const one = impact.clients === 1 ? clientOf(impact) : null;
  return (
    <div className="sp-reach">
      <p className="sp-big">{impact.clients === 0 ? (impact.cannot_tell.count ? <>Nobody can get it yet.</> : <>No client would see a difference on {day(impact.on)}.</>)
        : one ? <>Only <b>{one}</b> {what}{impact.decks > 1 && <span className="muted">, in {plural(impact.decks, "deck")}: one for each portfolio</span>}.</>
        : <><b>{plural(impact.clients, "client")}</b> {what}{impact.reports.length > 1 && <span className="muted">, in {plural(impact.decks, "deck")} each time these reports run</span>}.</>}</p>
      {impact.reports.length > 1 && !one && <table className="sp-bars"><tbody>{impact.reports.map((r) => (
        <tr key={r.slug}><td>{r.name}{r.kind === "custom" && <> <Badge>custom</Badge></>}</td><td><i style={{ width: `${Math.max(1.5, 100 * r.clients / max)}%` }} /></td><td>{r.clients.toLocaleString("en-US")}</td></tr>
      ))}</tbody></table>}
      <Held impact={impact} store={store} />
      {impact.off === null && (impact.inserts ?? []).some((x) => x.waiting.length) && <p className="sp-warn"><b>Held back anyway:</b> {impact.inserts!.filter((x) => x.waiting.length).map((x) => `${x.name} (the insert ${x.waiting.join(", ")} still shows typed values)`).join("; ")}.</p>}
    </div>
  );
}

function Slides({ deck, show, label }: { deck: Deck; show: (number | null)[]; label: string }) {
  const file = useMemo(() => b64ToFile(deck.file_b64, `${label}.pptx`, PPTX), [deck, label]);
  const { images, status, error } = useSlideImages(file, deck.slide_size, 1600);
  const [big, setBig] = useState<number | null>(null);
  useEffect(() => { if (big === null) return; const f = (e: KeyboardEvent) => { if (e.key === "Escape") setBig(null); }; window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f); }, [big]);
  return <>{big !== null && images?.[big] && <div className="lightbox" role="dialog" aria-modal="true" aria-label={`Slide ${big + 1}`} onClick={() => setBig(null)}><img className="sp-bigimg" src={images[big]} alt={`Slide ${big + 1}, enlarged`} /></div>}{show.map((n, k) => (
    <div key={k} className="sp-slide" style={{ aspectRatio: `${deck.slide_size[0]} / ${deck.slide_size[1]}` }}>
      {n === null ? <span className="muted small">not in this version</span> : images?.[n] ? <button className="sp-zoom" title="Click to enlarge" onClick={() => setBig(n)}><img src={images[n]} alt={`${label}, slide ${n + 1}`} /></button> : <span className="muted small">{status === "failed" ? `Can't draw the slide (${error})` : "Drawing the slide…"}</span>}
    </div>))}</>;
}

/** The two decks side by side: only the slides that differ, or all of them. */
export function BeforeAfter({ r, left, right }: { r: TryResult; left: string; right: string }) {
  const [all, setAll] = useState(false);
  const { before, after } = r;
  if (!after) return null;
  const pairs = all || !before ? after.slides.map((_, i) => ({ before: r.changed.find((c) => c.after === i)?.before ?? (before ? i - (r.changed.filter((c) => c.how === "added" && c.after! < i).length) : null), after: i as number | null })) : r.changed;
  return (
    <div className="sp-ba">
      <div className="row small">
        {before && <div className="segmented" role="group" aria-label="Which slides">
          <button className={!all ? "on" : ""} onClick={() => setAll(false)}>Slides that change ({r.changed.length})</button>
          <button className={all ? "on" : ""} onClick={() => setAll(true)}>All {after.slides.length}</button></div>}
        <button className="link" onClick={() => download(b64ToFile(after.file_b64, "trial.pptx", PPTX), `TRIAL ${r.client.name} ${r.on}.pptx`)}>Download the trial deck</button>
        <span className="muted">Marked “do not send” on every slide.</span>
      </div>
      {!all && before && r.changed.length === 0 && <p>Nothing changes for {r.client.name}.</p>}
      {(all || !before || r.changed.length > 0) && <div className={`sp-cols ${before ? "" : "one"}`}>
        {before && <div><h4>{left}</h4><Slides deck={before} show={pairs.map((p) => p.before)} label="before" /></div>}
        <div><h4>{right}</h4><Slides deck={after} show={pairs.map((p) => p.after)} label="after" /></div>
      </div>}
    </div>
  );
}

export type TryOne = (clientId: string, report: string, files: boolean) => Promise<TryResult>;

/** Try a change: one real deck per different combination of clients, so a handful of decks covers thousands. */
export function TryIt({ impact, tryOne, left, right, onDone, passed, note, without }: { impact: Impact; without?: (off: number[]) => string; tryOne: TryOne; left: string; right: string; note?: React.ReactNode;
  onDone: (r: { ok: boolean; decks: number; clients: number; tested: string[] }) => void; passed: boolean }) {
  const [results, setResults] = useState<Record<string, TryResult>>({});
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<{ key: string; r: TryResult | null; err?: string } | null>(null);
  const [any, setAny] = useState<Client | null>(null);
  const [more, setMore] = useState(false);
  const live = useRef(0);
  useEffect(() => () => { live.current++; }, []);
  const v = verdict(impact.groups, results);
  const few = impact.clients <= 5; // a custom report or a client's own wording: just show their decks

  async function show(key: string, id: string, report: string) {
    setOpen({ key, r: null });
    try { const r = await tryOne(id, report, true); setOpen((o) => (o?.key === key ? { key, r } : o)); return r; }
    catch (e) { setOpen({ key, r: null, err: String((e as Error).message ?? e) }); }
  }
  async function runAll() {
    const me = ++live.current;
    setBusy(true); setResults({}); setOpen(null);
    const got: Record<string, TryResult> = {};
    const queue = [...impact.groups];
    await Promise.all([0, 1, 2].map(async () => {
      for (let g = queue.shift(); g; g = queue.shift()) {
        const c = g.sample[0];
        let r: TryResult;
        try { r = await tryOne(c.id, g.report, false); }
        catch (e) { r = { client: c, on: impact.on, ok: false, slides: 0, slides_before: null, problems: [String((e as Error).message ?? e)], changed: [] }; }
        if (live.current !== me) return;
        got[g.key] = r;
        setResults({ ...got });
      }
    }));
    if (live.current !== me) return;
    setBusy(false);
    const done = verdict(impact.groups, got);
    if (few) { const g = done.bad[0] ?? impact.groups[0]; void show(g.key, g.sample[0].id, g.report); }
    onDone({ ok: done.bad.length === 0, decks: impact.groups.length, clients: impact.clients, tested: impact.groups.map((g) => g.sample[0].name) });
  }
  useEffect(() => { if (few && !passed) void runAll(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const same = impact.groups.every((g) => !g.changes.length); // a change to the report itself: the shared pages stay
  const rows = more || impact.groups.length <= 8 ? impact.groups : [...v.bad, ...impact.groups.filter((g) => !v.bad.includes(g))].slice(0, 6);
  return (
    <div className="sp-try">
      {!few && <p>{plural(impact.clients, "client")} fall into <b>{plural(impact.groups.length, "combination")}</b> of {impact.reports.length > 1 ? "report, disclosures and data" : impact.off?.clients ? "pages, disclosures and data" : "disclosures and data"}. One deck of each, dated {day(impact.on)}, covers them all. Each client's own numbers are still checked when their report runs.</p>}
      {(!few || v.bad.length > 0) && <div className="row">
        <button onClick={runAll} disabled={busy} className={v.finished || passed ? "secondary" : ""}>{busy ? `Making deck ${v.done + 1} of ${impact.groups.length}…` : v.finished || passed ? "Run the test decks again" : `Make the ${impact.groups.length} test decks`}</button>
        {(busy || v.done > 0) && <span className="sp-prog" aria-label={`${v.done} of ${impact.groups.length} done`}><i style={{ width: `${100 * v.done / impact.groups.length}%` }} /></span>}
        {v.finished && !busy && (v.bad.length ? <Badge tone="bad">{plural(v.bad.length, "combination")} with problems</Badge> : <Badge tone="good">All {impact.groups.length} came out right, covering {plural(impact.clients, "client")}</Badge>)}
      </div>}
      {few && <p>{busy ? "Making" : impact.groups.length === 1 ? "This is" : "These are"} the {impact.groups.length === 1 ? "deck" : plural(impact.groups.length, "deck")} as {impact.groups.length === 1 ? "it" : "they"} will go out on <b>{day(impact.on)}</b>{impact.clients === 1 ? <>, for <b>{clientOf(impact)}</b></> : ""}{busy ? "…" : "."}</p>}
      {impact.groups.length > 1 && <table className="grid sp-groups">
        <thead><tr>{impact.reports.length > 1 && <th>Report</th>}<th>{same ? "Disclosures" : "What they'd see"}</th>{!few && <th>Clients</th>}<th>{few ? "Client" : "Tested with"}</th><th>Result</th><th /></tr></thead>
        <tbody>{rows.map((g) => {
          const r = results[g.key];
          return (<tr key={g.key} className={open?.key === g.key ? "on" : ""}>
            {impact.reports.length > 1 && <td>{g.report_name}</td>}<td className="small">{same ? pagesText(g, impact.groups) : changesText(g)}{!!g.off?.length && without && <>; <b>{without(g.off)}</b></>}{!!g.inserts?.length && <>; <b>with {g.inserts.join(", ")}</b></>}</td>{!few && <td>{g.clients.toLocaleString("en-US")}</td>}<td>{few ? g.sample.map((x) => x.name).join(", ") : g.sample[0].name}</td>
            <td>{!r ? <span className="muted small">{passed && !busy ? "passed earlier" : "not yet"}</span> : r.ok ? <Badge tone="good">{r.changed.length ? `${plural(r.changed.length, "slide")} change` : r.slides_before === null ? "fine" : "no slide changes"}</Badge> : <><Badge tone="bad">problem</Badge> <span className="small">{r.problems[0]}</span></>}</td>
            <td><button className="link" onClick={() => show(g.key, g.sample[0].id, g.report)}>See the slides</button></td></tr>);
        })}</tbody>
      </table>}
      {impact.groups.length > 8 && <button className="link small" onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show all ${impact.groups.length}`}</button>}
      {!few && <div className="row small">Or look at any client's deck: <ClientSearch label="Try any client" value={any} report={impact.reports[0]?.slug === "new" ? undefined : impact.reports[0]?.slug} onPick={(c) => { setAny(c); void show("any", c.id, impact.reports[0].slug); }} placeholder="Find a client" /></div>}
      {open && <div className="sp-open">
        {!open.r && !open.err && <p className="muted">Making the deck…</p>}
        {open.err && <p className="error-text">{open.err}</p>}
        {open.r && <>
          <p><b>{open.r.client.name}</b>, going out on {day(open.r.on)}: {open.r.ok ? <Badge tone="good">came out right</Badge> : <Badge tone="bad">has problems</Badge>}</p>
          {open.r.problems.map((x) => <p key={x} className="error-text small">{x}</p>)}
          {note}
          {open.r.after && <BeforeAfter r={open.r} left={left} right={right} />}</>}
      </div>}
    </div>
  );
}

