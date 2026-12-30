/** One client's settings beside the pages of their reports: which page each one decides, and what another choice changes.
 *  Choosing only tries; nothing is kept until you say so. The same steps as the data journey, seen from the client. */
import { useEffect, useMemo, useRef, useState } from "react";
import { postForm, postJson } from "./api";
import { Badge } from "./components";
import { BeforeAfter } from "./SharedParts";
import { type Client, plural, suggestStart, type TryResult } from "./sharedModel";
import type { SharedStore } from "./useShared";
import { type Board, type BoardReport, changedPages, choose, type Choice, reachText, sameChoice, type SettingRow, usedOn } from "./clientModel";

type Props = { c: Client; store: SharedStore; reports: string[]; keep: (s: Choice) => void; seeJourney: (slug: string) => void;
  /** the facts that decide which disclosures they get, and which those are */ facts: React.ReactNode; on?: string };

export function ClientSettings({ c, store, reports, keep, seeJourney, facts, on }: Props) {
  const kept = c.settings ?? {}, who = c.portfolio?.name ?? c.name, id = c.portfolio?.id ?? c.id;
  const [draft, setDraft] = useState<Choice>(kept);
  useEffect(() => { setDraft(c.settings ?? {}); }, [id, JSON.stringify(c.settings)]); // eslint-disable-line react-hooks/exhaustive-deps
  const [board, setBoard] = useState<{ key: string; b: Board } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const [slides, setSlides] = useState<{ slug: string; r: TryResult | null; err?: string } | null>(null);
  const shown = useRef<HTMLDivElement>(null);
  useEffect(() => { if (slides) shown.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [slides]);
  const trying = !sameChoice(kept, draft);
  const body = JSON.stringify({ reports, settings: draft, before: kept });
  useEffect(() => {
    if (!reports.length) { setBoard(null); return; }
    let live = true;
    postJson(`/api/clients/${encodeURIComponent(id)}/settings`, JSON.parse(body)).then((b) => { if (live) { setBoard({ key: body, b }); setErr(null); } }).catch((e) => { if (live) setErr(String(e.message ?? e)); });
    return () => { live = false; };
  }, [id, body]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setSlides(null), [id, body]);
  const b = board?.b, busy = board?.key !== body;
  const names = useMemo(() => new Map((b ? [...b.settings, ...b.reports.flatMap((r) => r.settings)] : []).map((s) => [s.key, s])), [b]);
  if (!reports.length) return <p className="muted small">{c.portfolio ? `${who} gets no report yet` : "Choose at least one report first"}: its pages say which settings matter.</p>;
  if (err) return <p className="error-text small">Their settings can't be read right now: {err}</p>;
  if (!b) return <p className="muted small">Reading their settings…</p>;

  const focus = names.get(hover ?? pinned ?? "") ?? null;
  const onFacts = (hover ?? pinned) === "facts";
  const lit = (r: BoardReport, p: BoardReport["pages"][number]) => (onFacts ? p.fixed === "disclosures" : !focus || (p.uses.includes(focus.name) && (focus.by !== "report" || focus.key === `${r.slug}:${focus.name}`)));
  const set = (s: SettingRow, v: string) => { setDraft((d) => choose(d, s.key, v, s.record)); setPinned(s.key); };
  const point = (key: string) => ({ onMouseEnter: () => setHover(key), onMouseLeave: () => setHover(null), onFocus: () => setHover(key), onBlur: () => setHover(null) });
  const changed = changedPages(b);
  const what = () => { const x = [...names.values()].filter((s) => (draft[s.key] ?? "") !== (kept[s.key] ?? "")); return x.length === 1 ? x[0].shown : "these settings"; };
  async function look(slug: string) {
    setSlides({ slug, r: null });
    try {
      const r = await postForm("/api/shared/try?files=true", { client: JSON.stringify({ ...c, settings: draft }), before_client: JSON.stringify(c), report: slug, on: on ?? suggestStart(store.today), doc: store.sent ? JSON.stringify(store.sent) : undefined });
      setSlides((s) => (s?.slug === slug ? { slug, r } : s));
    } catch (e) { setSlides((s) => (s?.slug === slug ? { slug, r: null, err: String((e as Error).message ?? e) } : s)); }
  }

  const at = (s: SettingRow) => draft[s.key] ?? s.record ?? ""; // at once; what follows from it takes a moment
  const pick = (s: SettingRow) => (
    <select aria-label={s.by === "report" ? `${s.label}: ${b.reports.find((r) => s.key.startsWith(`${r.slug}:`))?.name}` : s.label} className={at(s) ? "" : "missing"} value={at(s)} onChange={(e) => set(s, e.target.value)}>
      {!at(s) && <option value="">Not set up</option>}
      {s.options.map((o) => <option key={o.value} value={o.value}>{o.label}{o.value === s.record ? " (on record)" : ""}</option>)}</select>);
  const card = (s: SettingRow) => {
    const on = usedOn(b, s), all = b.reports.reduce((k, r) => k + r.pages.length, 0);
    return (<div key={s.key} className={`cs-set ${(hover ?? pinned) === s.key ? "on" : ""}`} {...point(s.key)}>
      <div className="cs-set-h"><b>{s.label}</b>{s.options.length ? pick(s) : <span>{s.shown}</span>}</div>
      <small className="muted">{s.by === "run" ? "Set by the schedule, the same for everyone. " : s.value && s.value !== s.record && s.record ? <>Chosen for them; {s.record_shown} is on record. </> : s.value && !s.record ? "Chosen for them; nothing is on record. " : !s.value ? <span className="sp-amber">Nothing on record. Choose one. </span> : "From the client record. "}
        {s.leads_to.map((x) => `${x.label} ${x.value}. `)}</small>
      <small><button className="link" aria-pressed={pinned === s.key} onClick={() => setPinned(pinned === s.key ? null : s.key)}>{on.length === all ? "Used on every page" : `Used on ${plural(on.length, "page")}`}</button>{on.length <= 2 && on.length > 0 && <>: {on.map((x) => x.title).join(", ")}</>}</small>
    </div>);
  };

  return (
    <div className={`cs ${busy ? "busy" : ""}`}>
      <div className="cs-cols">
        <section aria-label="Their settings"><h4>Their settings <small className="muted">{c.portfolio ? `${who}, in all its reports` : "the same in all their reports"}</small></h4>
          {b.settings.map(card)}
          <div className={`cs-set ${onFacts ? "on" : ""}`} {...point("facts")}><div className="cs-set-h"><b>Who they are</b></div>{facts}</div>
        </section>
        <section aria-label="What they decide"><h4>What they decide <small className="muted">{focus ? <>pages that use {focus.label.toLowerCase()}</> : onFacts ? "the disclosures page" : "point at a setting to see its pages"}</small></h4>
          {b.reports.map((r) => (
            <div key={r.slug} className="cs-rep"><div className="cs-rep-h"><b>{r.name}</b>
              {r.settings.map((s) => <label key={s.key} className="small" {...point(s.key)}>{s.label} {pick(s)}{s.leads_to.map((x) => <span key={x.label} className="muted"> {x.label.toLowerCase()} {x.value}</span>)}</label>)}
              <button className="link small" onClick={() => seeJourney(r.slug)} aria-label={`See every step of ${r.name}`}>See every step</button></div>
              <ul className="cs-pages">{r.pages.map((p) => {
                const n = p.changes.length, gap = p.missing.length;
                return <li key={p.id} className={`${n ? "changed" : ""} ${gap ? "gap" : ""} ${lit(r, p) ? "" : "dim"}`}><span>{p.title}</span>
                  {n > 0 && <small>{p.changes.map((x) => `${x.part}: ${x.how}`).join(" · ")}</small>}
                  {gap > 0 && !p.changes.some((x) => x.how === "no data") && <small className="sp-amber">no data for {p.missing.join(", ")}</small>}
                  {p.stays.length > 0 && <small className="sp-amber">still shows figures of the {p.stays.join(" and ").toLowerCase()} on record: we have no others</small>}</li>; })}</ul>
            </div>))}
        </section>
      </div>
      {trying && <div className="cs-try" role="status"><div><b>Trying {what()}.</b> {busy ? "Working out what changes…" : reachText(b)} <span className="muted">Nothing is kept yet.</span></div>
        <div className="row">{[...new Set(changed.map((x) => x.report))].map((r) => <button key={r.slug} className="secondary" disabled={busy} onClick={() => void look(r.slug)}>See {b.reports.length > 1 ? `${r.name}` : "the slides"} before and after</button>)}
          <button className="secondary" onClick={() => { setDraft(kept); setPinned(null); }}>Put it back</button>
          <button disabled={busy} onClick={() => { keep(draft); setPinned(null); }}>Keep for {who}</button></div></div>}
      {slides && <div className="sp-open" ref={shown}>{slides.err ? <p className="error-text">{slides.err}</p> : !slides.r ? <p className="muted">Making the two decks…</p>
        : <><p><b>{b.reports.find((r) => r.slug === slides.slug)?.name}</b> for {who} {!slides.r.ok && <Badge tone="bad">has problems</Badge>}</p>{slides.r.problems.map((x) => <p key={x} className="error-text small">{x}</p>)}<BeforeAfter r={slides.r} left="As it is today" right={`With ${what()}`} /></>}</div>}
      {!trying && Object.keys(kept).length > 0 && <p className="small muted">Kept for {who}, and used the next time {c.portfolio ? "its" : "their"} reports run.</p>}
    </div>
  );
}
