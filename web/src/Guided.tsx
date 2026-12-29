/** Guided journeys (prototypes to review): three ways to walk a business user from a report to the data it
 *  needs and where that data comes from (the mapping file is the link), from either start:
 *  - "From a report": the deck open in the editor (usually the sample), and its data journey.
 *  - "For a client": the report inventory, ranked for a client by how much of each report their data fills.
 *  A · Checklist, B · Connection map, C · Assistant plan. Everything here reads public /api endpoints. */
import { useEffect, useMemo, useState } from "react";
import { getJson, Json } from "./api";
import { Badge } from "./components";
import { useGraph } from "./DagShared";
import { defaultChoice, fieldLabel, gapsAcross, Need, needsFromJourney, ownerOf, parseBrief, RecItem, slidesOf, SlideInfo, Source, sourceLabel, sourcesOf } from "./guidedModel";

import { ClientDetails, type Resolved, WhyList } from "./ReportShared";
import { type Client as ClientFacts, day, plural, suggestStart } from "./sharedModel";
import type { SharedStore } from "./useShared";
import { ClientPages } from "./ClientPages";
import { difference, pagesWithoutData, readyWithout, type Insert, type ReportPage } from "./pagesModel";
import { ReportClients } from "./ReportClients";
import { CompareStep } from "./Compare";
import type { OwnReport } from "./CustomReport";
import type { Compared } from "./compareModel";
import { postJson } from "./api";

type Go = (step: string, sub?: string) => void;
export type GuidedProps = { prefer?: { start: Start; report?: string; n: number } | null; manifest: Json; analysis: Json; bindings: string; dataWb: File | null; payload: Json; deckName?: string;
  loadSample: () => Promise<void>; openReport: (slug: string, clientName?: string, clientId?: string) => Promise<void>; openOwn: (key: string) => void; compared: Compared | null; setCompared: (c: Compared | null) => void; makeOwn: (r: OwnReport) => Promise<void>; go: Go; store: SharedStore;
  addWording: (c: ClientFacts, on: string, reports: string[]) => void };
type Client = { id: string; client: string; name: string; segment: string; new: boolean };
type Inventory = { reports: { slug: string; name: string; purpose: string; cadence: string; used_by: string[]; slides: string[]; pages: ReportPage[]; fields: number }[]; clients: Client[] };
type Proto = "A" | "B" | "C";
/** Where you start: "uses" one of our reports and who gets it, "sample" a deck a client sent, compared with our reports, "client" a client and what they could get, "report" the open deck and its data. */
export type Start = "uses" | "sample" | "client" | "report";

function useStored<T extends string>(key: string, initial: T): [T, (v: T) => void] {
  const [v, setV] = useState<T>(() => { try { return (localStorage.getItem(key) as T) || initial; } catch { return initial; } });
  return [v, (x: T) => { setV(x); try { localStorage.setItem(key, x); } catch { /* private mode */ } }];
}

function useInventory() {
  const [inv, setInv] = useState<Inventory | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { getJson("/api/demo/inventory").then(setInv).catch((e) => setErr(String(e.message ?? e))); }, []);
  return { inv, err };
}

function useRecommend(cid: string | null) {
  const [res, setRes] = useState<{ client: Client; items: RecItem[] } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!cid) return;
    let live = true; setBusy(true);
    getJson(`/api/demo/recommend/${cid}`).then((r) => { if (live) setRes(r); }).catch(() => { if (live) setRes(null); }).finally(() => { if (live) setBusy(false); });
    return () => { live = false; };
  }, [cid]);
  return { rec: res && res.client.id === cid ? res : null, busy };
}

/** The open deck's needs: its fields, the slides they are on, where each comes from, filled or not for a client. */
function useDeckNeeds(p: GuidedProps, cid: string) {
  const settings = useMemo<Record<string, string>>(() => (cid ? { portfolio_id: cid } : ({} as Record<string, string>)), [cid]);
  const { res, busy, err } = useGraph(p.manifest ?? { slots: [], tokens: [] }, p.bindings, p.dataWb, p.payload, settings);
  const slides = useMemo(() => slidesOf(p.analysis), [p.analysis]);
  const needs = useMemo<Need[]>(() => {
    if (!res || !p.manifest) return [];
    const fields = p.manifest.fields ?? {};
    return needsFromJourney(res.nodes ?? [], slides, (res.catalog?.tables ?? []).map((t: Json) => t.name), (f) => fields[f]?.description || undefined);
  }, [res, slides, p.manifest]);
  return { needs, slides, sources: useMemo(() => sourcesOf(needs), [needs]), busy, err };
}

const KIND_WORD: Record<string, string> = { scalar: "value", table: "table", chart: "chart", rich_text: "text", text: "text", image: "picture" };
function kindCounts(needs: Need[]): string {
  const c: Record<string, number> = {};
  for (const n of needs) { const k = KIND_WORD[n.kind ?? "scalar"] ?? "value"; c[k] = (c[k] ?? 0) + 1; }
  return Object.entries(c).map(([k, n]) => `${n} ${k}${n === 1 ? "" : "s"}`).join(", ");
}
function Meter({ pct, label }: { pct: number; label?: string }) {
  const tone = pct === 100 ? "good" : pct >= 60 ? "warn" : "bad";
  return <span className={`gj-meter gj-${tone}`} title={label ?? `${pct}% of the data is there`}><i><span style={{ width: `${pct}%` }} /></i><b>{pct}%</b></span>;
}
const VERDICT: Record<string, [string, "good" | "warn" | "bad"]> = { ready: ["Ready to send", "good"], gaps: ["A few gaps", "warn"], missing: ["Needs data", "bad"] };
function OwnerChip({ who }: { who: string }) {
  return <span className={`gj-owner gj-owner-${who.toLowerCase().replace(/\s+/g, "-")}`}>{who}</span>;
}

// ------------------------------------------------------------------------------------------------ the page
export function GuidedStep(p: GuidedProps) {
  const [proto, setProto] = useStored<Proto>("otpl.gj.proto", "A");
  const [startPref, setStart] = useStored<Start>("otpl.gj.start", "report");
  const [uses, setUses] = useStored<string>("otpl.gj.uses", "");
  useEffect(() => { if (p.prefer) { setStart(p.prefer.start); if (p.prefer.start === "uses") setUses(p.prefer.report ?? ""); } }, [p.prefer]); // eslint-disable-line react-hooks/exhaustive-deps
  const start: Start = startPref === "report" && !p.manifest ? "uses" : startPref;
  const [cid, setCid] = useStored<string>("otpl.gj.client", "");
  const [tryCid, setTryCid] = useStored<string>("otpl.gj.try", "GBP");
  const { inv, err } = useInventory();
  const { rec, busy } = useRecommend(start === "client" && cid ? cid : null);
  const tryOk = fromInventory(p) || !inv || inv.clients.some((x) => x.id === tryCid && !x.new);
  const deck = useDeckNeeds(p, tryOk ? tryCid : "GBP");
  const open = (slug: string, id: string) => { setTryCid(id); setStart("report"); void p.openReport(slug, clientName(inv, id), id); };
  /** From a report to setting it up for one more client: that report is ticked, the rest of the path is the client's. */
  const setUp = (slug: string, id: string, mine?: { off: number[]; inserts: Insert[] }) => {
    if (mine) p.store.setDetails(id, { off: { ...p.store.details[id]?.off, [slug]: mine.off }, inserts: { ...p.store.details[id]?.inserts, [slug]: mine.inserts } });
    try {
      const k = `otpl.gj.chosen.${id}`, had = (localStorage.getItem(k) ?? "").split(",").filter(Boolean);
      localStorage.setItem(k, [...new Set([...had, slug])].join(",")); localStorage.setItem("otpl.gj.confirmed", "");
    } catch { /* private mode: they tick it themselves */ }
    setProto("A"); setCid(id); setStart("client");
  };
  const ctx: Ctx = { p, inv, rec, busy, deck, cid, setCid, tryCid: tryOk ? tryCid : "GBP", setTryCid, start, open };

  return (
    <section className="card gj">
      <div className="card-head">
        <div>
          <h2>Guided journeys <Badge tone="info">prototypes to review</Badge></h2>
          <p className="muted small gj-lede">{start === "uses" ? <>Start from one of our reports: see <b>which clients get it</b>, look at any of their decks, or set it up for one more.</> : start === "sample" ? <>Start from what a client sent: compare it <b>page by page</b> with our reports, and build only what we don't have.</> : <>Three ways to walk from <b>a report</b> to <b>the data it needs</b> (the mapping file) to <b>where that data comes from</b>. Pick where you start, then compare the three.</>}</p>
        </div>
      </div>
      <div className="gj-bar">
        <div className="gj-start" role="radiogroup" aria-label="Where you start">
          <button role="radio" aria-checked={start === "uses"} className={start === "uses" ? "on" : ""} onClick={() => { if (start === "uses") setUses(""); setStart("uses"); }}>
            <b>From a report</b><small>see which clients get it</small></button>
          <button role="radio" aria-checked={start === "sample"} className={start === "sample" ? "on" : ""} onClick={() => setStart("sample")}>
            <b>From a client's sample</b><small>compare it with our reports</small></button>
          <button role="radio" aria-checked={start === "client"} className={start === "client" ? "on" : ""} onClick={() => setStart("client")}>
            <b>For a client</b><small>reports recommended from the inventory</small></button>
          <button role="radio" aria-checked={start === "report"} className={start === "report" ? "on" : ""} onClick={() => setStart("report")} disabled={!p.manifest}
            title={p.manifest ? undefined : "Open a report first (Load sample or Upload .pptx)"}>
            <b>The open report</b><small>{p.manifest ? <>{p.deckName ?? "the deck in the editor"}: its data</> : "open a deck first"}</small></button>
          {!p.manifest && start === "client" && <button className="secondary" onClick={p.loadSample}>Load the sample report</button>}
        </div>
        {start !== "uses" && start !== "sample" && <div className="tabs" role="tablist" aria-label="Prototype">
          {([["A", "A · Checklist"], ["B", "B · Connection map"], ["C", "C · Assistant plan"]] as const).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={proto === k} className={proto === k ? "tab on" : "tab"} onClick={() => setProto(k)}>{l}</button>
          ))}
        </div>}
      </div>
      {err && <p className="bad small">The report inventory is not available: {err}</p>}
      {start === "uses" ? <ReportClients store={p.store} picked={uses} pick={setUses} canSetUp={(inv?.clients ?? []).map((c) => ({ id: c.id, name: c.client }))} setUp={setUp}
        pages={(slug) => inv?.reports.find((r) => r.slug === slug)?.pages ?? []} open={(slug, c) => void p.openReport(slug, c?.name, c?.id)} openOwn={p.openOwn} />
        : start === "sample" ? <CompareStep value={p.compared} set={p.setCompared} clients={(inv?.clients ?? []).map((c) => ({ id: c.id, name: c.client }))} cid={cid} setCid={setCid} setUp={setUp}
          reportName={(slug) => inv?.reports.find((r) => r.slug === slug)?.name ?? slug} makeOwn={p.makeOwn} /> : <>
        {proto === "A" && <Checklist {...ctx} />}
        {proto === "B" && <ConnectionMap {...ctx} />}
        {proto === "C" && <AssistantPlan {...ctx} />}
        <ReviewNotes proto={proto} /></>}
    </section>
  );
}

type Ctx = { p: GuidedProps; inv: Inventory | null; rec: { client: Client; items: RecItem[] } | null; busy: boolean;
  deck: ReturnType<typeof useDeckNeeds>; cid: string; setCid: (v: string) => void; tryCid: string; setTryCid: (v: string) => void; start: Start; open: (slug: string, clientId: string) => void };

function ClientPick({ inv, value, onChange, label = "Client", existingOnly }: { inv: Inventory | null; value: string; onChange: (v: string) => void; label?: string; existingOnly?: boolean }) {
  const list = (inv?.clients ?? []).filter((c) => !existingOnly || !c.new);
  return (
    <label className="gj-client">{label}{" "}
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
        {!value && <option value="">Choose a client…</option>}
        {list.map((c) => <option key={c.id} value={c.id}>{c.client}{c.new ? " (new)" : ""}</option>)}
      </select>
    </label>
  );
}
/** A report opened from the inventory comes with the inventory's workbook (every client, new ones included). */
function fromInventory(p: GuidedProps) { return p.dataWb?.name === "inventory-data.xlsx"; }
function clientName(inv: Inventory | null, id: string) { return inv?.clients.find((c) => c.id === id)?.client ?? id; }

// ------------------------------------------------------------------------------------------------ A · Checklist
type Milestone = { stay?: boolean; // filling it in doesn't close it: the result shows inside
  key: string; title: string; what: string; done: boolean; summary: React.ReactNode; body: React.ReactNode };

function Checklist(c: Ctx) {
  return c.start === "report" ? <MilestoneList key="report" items={reportMilestones(c)} /> : <ClientChecklist {...c} />;
}
function ClientChecklist(c: Ctx) {
  return <MilestoneList key="client" items={clientMilestones(c)} />;
}
function MilestoneList({ items }: { items: Milestone[] }) {
  const firstOpen = items.findIndex((m) => !m.done);
  const [open, setOpen] = useState<string | null>(null);
  const openKey = open ?? items[firstOpen === -1 ? items.length - 1 : firstOpen]?.key;
  const done = items.filter((m) => m.done).length;
  return (
    <div className="gj-check">
      <div className="gj-progress" aria-label={`${done} of ${items.length} done`}>
        {items.map((m, i) => <span key={m.key} className={m.done ? "done" : i === firstOpen ? "next" : ""} />)}
        <span className="muted small">{done} of {items.length} done</span>
      </div>
      <ol className="gj-steps">
        {items.map((m, i) => (
          <li key={m.key} className={`${m.done ? "done" : ""} ${openKey === m.key ? "open" : ""}`}>
            <button className="gj-step-head" onClick={() => setOpen(openKey === m.key ? "-" : m.key)} aria-expanded={openKey === m.key}>
              <span className="gj-num" aria-hidden>{m.done ? "✓" : i + 1}</span>
              <span className="gj-step-title"><b>{m.title}</b><small>{m.what}</small></span>
              <span className="gj-step-sum">{m.summary}</span>
            </button>
            {openKey === m.key && <div className="gj-step-body" onChange={m.stay ? () => setOpen(m.key) : undefined} onClick={m.stay ? () => setOpen(m.key) : undefined}>{m.body}
              {m.stay && m.done && firstOpen > i && <div className="row"><button onClick={(e) => { e.stopPropagation(); setOpen(null); }}>Next: {items[firstOpen].title.toLowerCase()}</button></div>}</div>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function reportMilestones(c: Ctx): Milestone[] {
  const { p, deck } = c;
  const needs = deck.needs;
  const fromTables = needs.filter((n) => !["client settings", "typed in"].includes(n.sources[0]));
  const typed = needs.filter((n) => n.sources[0] === "typed in");
  const settings = needs.filter((n) => n.sources[0] === "client settings");
  const gaps = needs.filter((n) => !n.ok);
  const unplaced = needs.filter((n) => (n.slides ?? []).length === 0);
  const who = clientName(c.inv, c.tryCid);
  return [
    { key: "report", title: "What's in the report", what: "The slides and the parts that change each period.", done: !!p.manifest,
      summary: <span className="muted small">{deck.slides.length} slides · {needs.length} parts change</span>,
      body: <>
        <div className="gj-thumbs">{deck.slides.map((s) => <SlideChip key={s.index} s={s} />)}</div>
        <p className="small">The engine found <b>{kindCounts(needs)}</b> that change each period. Everything else stays as designed.</p>
        <div className="row"><button onClick={() => p.go("template")}>Review the slides</button></div>
      </> },
    { key: "contract", title: "What data it needs", what: "The mapping file: the list you hand to whoever supplies the data.", done: needs.length > 0,
      summary: <span className="muted small">{needs.length} fields</span>,
      body: <>
        <p className="small">Each part of the report becomes one field in the <b>mapping file</b> (the data contract). A single value, or rows & columns for tables and charts.</p>
        <FieldTable needs={needs} slides={deck.slides} showStatus={false} />
        <div className="row"><button onClick={() => p.go("data", "contract")}>Open the mapping file</button>
          <span className="muted small">Share it as a spreadsheet or JSON; it's what a data team builds to.</span></div>
      </> },
    { key: "source", title: "Where each field comes from", what: "Connect every field to a table, a client setting, or a value you type.", done: needs.length > 0 && typed.length === 0,
      summary: <span className="muted small">{fromTables.length} from tables · {settings.length} settings · {typed.length} typed</span>,
      body: <>
        <div className="gj-sources">{deck.sources.map((s) => <SourceChip key={s.id} s={s} />)}</div>
        {typed.length > 0
          ? <p className="small"><b>{typed.length} fields are typed in by hand</b> each run ({typed.map((n) => n.label).join(", ")}). Connect them to a table so the run fills them.</p>
          : <p className="small good">Every field is connected. A run for any client fills the whole report.</p>}
        {unplaced.length > 0 && <p className="muted small">Not on any slide (used by the cover, contents or a rule): {unplaced.map((n) => n.label).join(", ")}.</p>}
        <div className="row"><button onClick={() => p.go("data", "journey")}>See the data journey</button><button className="secondary" onClick={() => p.go("data", "map")}>Connect field by field</button></div>
      </> },
    { key: "try", title: "Try it for a client", what: "Run the connections for one client and see what comes back.", done: needs.length > 0 && gaps.length === 0,
      summary: <>{deck.busy ? <span className="muted small">checking…</span> : <Meter pct={needs.length ? Math.round(100 * (needs.length - gaps.length) / needs.length) : 0} />}</>,
      body: <>
        <div className="row"><ClientPick inv={c.inv} value={c.tryCid} onChange={c.setTryCid} label="Try it for" existingOnly={!fromInventory(p)} />
          {!fromInventory(p) && <span className="muted small">This deck's data workbook has the existing clients. New clients' data comes with a report opened <button className="link" onClick={() => c.p.go("guided-client")}>for a client</button>.</span>}</div>
        {gaps.length === 0
          ? <p className="small good">Everything comes back filled for {who}.</p>
          : <GapList gaps={gaps} who={who} />}
        <div className="row"><button onClick={() => p.go("render")}>Preview the deck</button></div>
      </> },
    { key: "save", title: "Save and assign", what: "Save it to the library and say which clients receive it.", done: false,
      summary: <span className="muted small">library</span>,
      body: <>
        <p className="small">Saving keeps a version you can test changes against. Pin the clients that receive it so the next new client gets it recommended.</p>
        <div className="row"><button onClick={() => p.go("library")}>Open the library</button></div>
      </> },
  ];
}

function clientMilestones(c: Ctx): Milestone[] {
  const { rec, inv } = c;
  const items = rec?.items ?? [];
  const [chosen, setChosen] = useChosen(rec);
  const [confirmedFor, setConfirmedFor] = useStored<string>("otpl.gj.confirmed", "");
  const confirmed = !!rec && confirmedFor === rec.client.id;
  const setConfirmed = (v: boolean) => setConfirmedFor(v && rec ? rec.client.id : "");
  const pagesFor = (slug: string) => inv?.reports.find((r) => r.slug === slug)?.pages ?? [];
  const offOf = c.p.store.details[rec?.client.id ?? ""]?.off ?? {};
  const insOf = c.p.store.details[rec?.client.id ?? ""]?.inserts ?? {};
  const diff = (slug: string) => difference(pagesFor(slug), offOf[slug], insOf[slug]);
  const sel = items.filter((i) => chosen.has(i.slug)).map((i) => readyWithout(i, pagesFor(i.slug), offOf[i.slug]));
  const gaps = gapsAcross(sel);
  const waiting = sel.flatMap((i) => (insOf[i.slug] ?? []).filter((x) => !x.ready).map((x) => `${x.title} (${i.name})`));
  const [assigned, setAssigned] = useState(false);
  const [first, setFirst] = useState(suggestStart(c.p.store.today)); // the first decks: shared pages are the ones in force that day
  const cl = rec?.client;
  const facts = useFacts(c.p.store, cl?.id ?? "", sel.map((i) => i.slug), first);
  const missing = facts.c ? [!facts.c.region && "region", !facts.c.type && "client type", !facts.c.holds?.length && "what they invest in"].filter(Boolean) as string[] : [];
  const like = cl && !cl.new ? null : inv?.clients.find((x) => rec?.items.some((i) => i.peers_same.includes(x.client)));
  return [
    { key: "client", title: "Pick the client", what: "Who the reports are for.", done: !!cl,
      summary: cl ? <span className="small"><b>{cl.client}</b> · {cl.segment}</span> : null,
      body: <>
        <div className="row"><ClientPick inv={inv} value={c.cid} onChange={c.setCid} /></div>
        {cl && <p className="small">{cl.name} · {cl.segment}{cl.new ? <> · <Badge tone="info">new client</Badge></> : null}{like ? <> · similar clients: <b>{like.client}</b></> : null}</p>}
      </> },
    { key: "reports", title: "Choose reports", what: "Recommended from the inventory. Switch off a page this client doesn't want, or insert one of their own.", done: confirmed && sel.length > 0,
      summary: c.busy ? <span className="muted small">checking the data…</span> : <span className="muted small">{sel.length} of {items.length} chosen</span>,
      body: <>
        <RecList client={cl?.id ?? ""} who={cl?.client ?? ""} pagesFor={pagesFor} off={offOf} inserts={insOf} set={(slug, d) => { if (cl) c.p.store.setDetails(cl.id, { ...(d.off && { off: { ...offOf, [slug]: d.off } }), ...(d.inserts && { inserts: { ...insOf, [slug]: d.inserts } }) }); }} items={items} chosen={chosen} setChosen={(x) => { setChosen(x); setConfirmed(false); }} />
        <div className="row"><button disabled={!sel.length} onClick={() => setConfirmed(true)}>{confirmed ? "Chosen ✓" : `Use these ${sel.length} report${sel.length === 1 ? "" : "s"}`}</button>
          <span className="muted small">Ticked to start: every report that's ready, and ones similar clients get that are mostly there.</span></div>
      </>,
    },
    { key: "details", stay: true, title: "Confirm the client's details", what: "Three facts decide which disclosures they get. Nothing to pick by hand.", done: confirmed && !!facts.c && missing.length === 0,
      summary: !facts.c ? null : missing.length ? <Badge tone="warn">{missing.join(", ")} missing</Badge> : <span className="muted small">{plural(facts.pages.length, "disclosure")}</span>,
      body: facts.c ? <>
        <ClientDetails c={facts.c} store={c.p.store} set={(d) => c.p.store.setDetails(facts.c!.id, d)} />
        <div className="sp-field"><label>First decks go out on <input type="date" min={c.p.store.today} value={first} onChange={(e) => e.target.value && setFirst(e.target.value)} /></label></div>
        {facts.r && <><p className="small"><b>{cl?.client} will get {plural(facts.r.disclosures.length, "disclosure")}</b>{facts.r.unknown.length > 0 && <>; {facts.r.unknown.length} can't be decided until the details are filled in</>}. The cover and contents fill themselves.</p><WhyList r={facts.r} /></>}
        <p className="muted small">They need extra wording? <button className="link" onClick={() => c.p.addWording(facts.c!, first, sel.map((i) => i.slug))}>Add a disclosure for {cl?.client} only</button></p>
      </> : <p className="muted small">Pick a client first.</p> },
    { key: "gaps", title: "Close the data gaps", what: "Fix each missing source once; every report that uses it fills.", done: confirmed && sel.length > 0 && gaps.length === 0 && waiting.length === 0,
      summary: <span className="muted small">{gaps.length || waiting.length ? `${gaps.length + waiting.length} to fix` : sel.length ? "none" : ""}</span>,
      body: <>{waiting.length > 0 && <p className="sp-warn"><b>{plural(waiting.length, "insert")} still {waiting.length === 1 ? "shows" : "show"} what was typed in the client's file:</b> {waiting.join(", ")}. Decks with {waiting.length === 1 ? "it" : "them"} are held back. Say what fills {waiting.length === 1 ? "it" : "them"} under Choose reports, Change pages.</p>}{gaps.length === 0 ? (waiting.length ? null : <p className="small good">Nothing missing: the chosen reports fill completely for {cl?.client}.</p>) : <SourceGaps gaps={gaps} who={cl?.client ?? ""} />}</>,
    },
    { key: "preview", title: "Preview the first deck", what: "Open a report with this client's data and check it.", done: false,
      summary: null,
      body: <>
        <ul className="gj-plain">{sel.map((i) => (
          <li key={i.slug}><b>{i.name}</b>{diff(i.slug) && <span className="small"> {diff(i.slug)}</span>} <Meter pct={i.readiness.percent} />{" "}
            <button className="link" onClick={() => c.open(i.slug, c.cid)}>Open in the editor</button></li>
        ))}</ul>
        {sel.length === 0 && <p className="muted small">Choose at least one report first.</p>}
      </> },
    { key: "assign", title: "Assign and schedule", what: "Each period the reports run for this client automatically.", done: assigned,
      summary: assigned ? <Badge tone="good">{`from ${day(first)}`}</Badge> : null,
      body: <>
        <p className="small">{sel.length ? <>Assign <b>{sel.map((i) => `${i.name}${diff(i.slug) ? ` ${diff(i.slug)}` : ""} (${i.cadence.toLowerCase()})`).join(", ")}</b> to {cl?.client}.</> : "Choose reports first."}
          {gaps.length > 0 && <> Reports with gaps still run: missing parts show their set text until the data arrives.</>}
          {sel.length > 0 && <> First decks go out on <b>{day(first)}</b>, then every period.</>}</p>
        {missing.length > 0 && <p className="sp-warn">Fill in {missing.join(" and ")} first: without it nobody can say which disclosures {cl?.client} needs, so the decks would be held back.</p>}
        <div className="row"><button disabled={!sel.length || assigned || missing.length > 0} onClick={() => { setAssigned(true); if (facts.c) c.p.store.setDetails(facts.c.id, { reports: [...new Set([...(facts.c.reports ?? []), ...sel.map((i) => i.slug)])] }); }}>{assigned ? "Assigned (prototype)" : `Assign ${sel.length} report${sel.length === 1 ? "" : "s"}`}</button>
          <span className="muted small">Prototype: nothing is saved.</span></div>
      </> },
  ];
}

/** The client's details (with what was filled in here) and the shared pages their chosen reports would carry. */
function useFacts(store: SharedStore, id: string, reports: string[], on: string) {
  const [base, setBase] = useState<ClientFacts | null>(null);
  const [r, setR] = useState<Resolved | null>(null);
  useEffect(() => { let live = true; setBase(null); if (id) getJson(`/api/clients/${id}`).then((x) => { if (live) setBase(x); }).catch(() => {}); return () => { live = false; }; }, [id]);
  const c = useMemo(() => (base ? { ...base, ...store.details[base.id] } : null), [base, store.details]);
  const key = JSON.stringify([c, reports, on]);
  useEffect(() => {
    if (!c || !reports.length) { setR(null); return; }
    let live = true;
    Promise.all(reports.map((report) => postJson("/api/shared/resolve", { report, client: c, on, doc: store.sent }) as Promise<Resolved>)).then((all) => {
      if (!live) return;
      const by = <T extends { id: string }>(pick: (x: Resolved) => T[]) => [...new Map(all.flatMap(pick).map((d) => [d.id, d])).values()];
      const yes = by((x) => x.disclosures), maybe = by((x) => x.unknown).filter((d) => !yes.some((y) => y.id === d.id));
      setR({ ...all[0], disclosures: yes, unknown: maybe, left_out: by((x) => x.left_out).filter((d) => ![...yes, ...maybe].some((y) => y.id === d.id)) });
    }).catch(() => {});
    return () => { live = false; };
  }, [key, store.doc]); // eslint-disable-line react-hooks/exhaustive-deps
  return { c, r, pages: r?.disclosures ?? [] };
}

/** The chosen reports for a client (remembered per browser): the recommended ones to start with. */
function useChosen(rec: { client: Client; items: RecItem[] } | null): [Set<string>, (s: Set<string>) => void] {
  const [chosen, setChosenState] = useState<Set<string>>(new Set());
  const key = rec?.client.id ?? "";
  useEffect(() => {
    let saved: string | null = null;
    try { saved = localStorage.getItem(`otpl.gj.chosen.${key}`); } catch { /* private mode */ }
    setChosenState(new Set(saved !== null ? saved.split(",").filter(Boolean) : defaultChoice(rec?.items ?? [])));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const setChosen = (x: Set<string>) => { setChosenState(x); try { localStorage.setItem(`otpl.gj.chosen.${key}`, [...x].join(",")); } catch { /* private mode */ } };
  return [chosen, setChosen];
}

function RecList({ client, items: all, chosen, setChosen, who, pagesFor, off, inserts, set }: { client: string; who: string; pagesFor: (slug: string) => ReportPage[]; off: Record<string, number[]>; inserts: Record<string, Insert[]>; set: (slug: string, d: { off?: number[]; inserts?: Insert[] }) => void; items: RecItem[]; chosen: Set<string>; setChosen: (s: Set<string>) => void }) {
  const toggle = (slug: string) => { const n = new Set(chosen); if (n.has(slug)) n.delete(slug); else n.add(slug); setChosen(n); };
  const [more, setMore] = useState(false);
  const [picking, setPicking] = useState("");
  const items = all.map((i) => readyWithout(i, pagesFor(i.slug), off[i.slug]));
  const rec = new Set(defaultChoice(all));
  const top = items.filter((i) => rec.has(i.slug) || chosen.has(i.slug));
  const rest = items.filter((i) => !top.includes(i));
  return (<>
    <ul className="gj-recs">
      {[...top, ...(more ? rest : [])].map((i) => {
        const [word, tone] = VERDICT[i.verdict];
        return (
          <li key={i.slug} className={chosen.has(i.slug) ? "on" : ""}>
            <label>
              <input type="checkbox" checked={chosen.has(i.slug)} onChange={() => toggle(i.slug)} />
              <span className="gj-rec-main"><b>{i.name}</b> <span className="muted small">{i.cadence}</span>{i.current && <> <Badge tone="info">already receives</Badge></>}<small>{i.purpose}</small>
                <small className="gj-why">{i.reasons.join(" · ")}</small></span>
              <span className="gj-rec-side"><Badge tone={tone}>{word}</Badge><Meter pct={i.readiness.percent} label={`${i.readiness.ready} of ${i.readiness.total} fields have data`} /></span>
            </label>
            {chosen.has(i.slug) && <div className="gj-pages small">{difference(pagesFor(i.slug), off[i.slug], inserts[i.slug]) ? <b>{difference(pagesFor(i.slug), off[i.slug], inserts[i.slug]).replace(/^./, (x) => x.toUpperCase())}</b> : "All pages"}{" "}
              <button className="link small" aria-expanded={picking === i.slug} aria-label={`Change the pages of ${i.name}`} onClick={() => setPicking(picking === i.slug ? "" : i.slug)}>{picking === i.slug ? "Done" : "Change pages"}</button>
              {picking === i.slug && <ClientPages client={client} report={i.slug} pages={pagesFor(i.slug)} off={off[i.slug] ?? []} inserts={inserts[i.slug] ?? []} set={(d) => set(i.slug, d)} who={who} noData={pagesWithoutData(all.find((x) => x.slug === i.slug)!, pagesFor(i.slug))} />}</div>}
          </li>
        );
      })}
    </ul>
    {rest.length > 0 && <button className="link small" onClick={() => setMore(!more)}>{more ? "Show only the recommended" : `Show ${rest.length} more report${rest.length === 1 ? "" : "s"} from the inventory (${rest.map((i) => `${i.name} ${i.readiness.percent}%`).join(", ")})`}</button>}
  </>);
}

function SourceGaps({ gaps, who }: { gaps: ReturnType<typeof gapsAcross>; who: string }) {
  const [copied, setCopied] = useState<string | null>(null);
  const request = (g: ReturnType<typeof gapsAcross>[number]) =>
    g.source === "client settings"
      ? `Set up ${who}'s client settings: ${g.fields.join(", ")}.`
      : `Please load ${who}'s rows into the ${g.source} table. It fills ${g.fields.join(", ")} in ${g.reports.join(", ")}.`;
  return (
    <table className="gj-table">
      <thead><tr><th>What's missing</th><th>Who fixes it</th><th>Needed by</th><th /></tr></thead>
      <tbody>{gaps.map((g) => (
        <tr key={g.source}>
          <td><b>{sourceLabel(g.source)}</b><div className="muted small">{g.source === "client settings" ? "not set up yet" : `no rows for ${who}`}: {g.fields.join(", ")}</div></td>
          <td><OwnerChip who={g.owner} /></td>
          <td className="small">{g.reports.join(", ")}{g.unblocks.length > 0 && <div className="good small">Fixing this alone completes {g.unblocks.join(", ")}</div>}</td>
          <td><button className="secondary small" onClick={() => { void navigator.clipboard?.writeText(request(g)).catch(() => undefined); setCopied(g.source); }}>
            {copied === g.source ? "Copied" : g.owner === "You" ? "Copy to-do" : "Copy request"}</button></td>
        </tr>
      ))}</tbody>
    </table>
  );
}

function GapList({ gaps, who }: { gaps: Need[]; who: string }) {
  return (
    <ul className="gj-gaps">{gaps.map((g) => (
      <li key={g.field}><span className="gj-dot bad" aria-hidden /> <b>{g.label}</b> <span className="muted small">— {plainWhy(g.why, who)}</span> <OwnerChip who={ownerOf((g.fix ?? g.sources)[0])} /></li>
    ))}</ul>
  );
}
function plainWhy(why: string | undefined, who: string): string {
  if (!why) return "comes back empty";
  if (/benchmark/i.test(why)) return `no benchmark is set up for ${who}`;
  if (why.startsWith("no rows in")) return `${why.replace("no rows in", "no rows for " + who + " in")}`;
  return why.length > 120 ? why.slice(0, 118) + "…" : why;
}

function SlideChip({ s }: { s: SlideInfo }) {
  return <span className="gj-slide" title={s.fields.join(", ") || "no changing parts"}><b>{s.index + 1}</b> {s.title}<small>{s.fields.length ? `${s.fields.length} part${s.fields.length === 1 ? "" : "s"}` : "fixed"}</small></span>;
}
function SourceChip({ s }: { s: Source }) {
  return <span className={`gj-src gj-src-${s.kind}`}><b>{s.label}</b><small>{s.fields.length} field{s.fields.length === 1 ? "" : "s"}</small></span>;
}

function FieldTable({ needs, slides, showStatus }: { needs: Need[]; slides: SlideInfo[]; showStatus: boolean }) {
  const title = (i: number) => slides.find((s) => s.index === i)?.title ?? `Slide ${i + 1}`;
  return (
    <div className="gj-scroll">
      <table className="gj-table">
        <thead><tr><th>Field</th><th>Kind</th><th>On slide</th><th>Comes from</th>{showStatus && <th>Status</th>}</tr></thead>
        <tbody>{needs.map((n) => (
          <tr key={n.field}>
            <td><b>{n.label}</b>{n.label !== fieldLabel(n.field) && <div className="muted small"><code>{n.field}</code></div>}</td>
            <td className="small">{KIND_WORD[n.kind ?? "scalar"] ?? "value"}</td>
            <td className="small">{(n.slides ?? []).map((i) => `${i + 1} ${title(i)}`).join(", ") || <span className="muted">—</span>}</td>
            <td className="small">{n.sources.join(", ")}</td>
            {showStatus && <td>{n.ok ? <Badge tone="good">filled</Badge> : <Badge tone="bad">missing</Badge>}</td>}
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ B · Connection map
type MapNode = { id: string; label: string; sub?: string; tone?: "good" | "bad" | "warn" | "none"; refs: string[] };
const ROW = 32, GAP = 6, PAD = 34;

function ConnectionMap(c: Ctx) {
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const focus = hover ?? pinned;
  const [onlyMissing, setOnlyMissing] = useState(true);
  const full = c.start === "report" ? reportMap(c) : clientMap(c);
  const model = full && onlyMissing && full.mid.some((m) => m.tone === "bad") ? missingOnly(full) : full;
  if (c.start === "client" && !c.cid) return <div className="row"><ClientPick inv={c.inv} value={c.cid} onChange={c.setCid} /><span className="muted small">Pick a client to see which reports fit and what data is missing.</span></div>;
  if (!model) return <p className="muted">{c.busy || c.deck.busy ? "Checking the data…" : "Nothing to show yet."}</p>;
  const { left, mid, right, leftTitle, header } = model;
  // which nodes light up: the focus and everything joined to it, both ways
  const lit = new Set<string>();
  if (focus) {
    lit.add(focus);
    const all = [...left, ...mid, ...right];
    const byId = new Map(all.map((n) => [n.id, n]));
    const f = byId.get(focus);
    if (f) {
      if (left.includes(f)) { for (const m of f.refs) { lit.add(m); for (const r of byId.get(m)?.refs ?? []) lit.add(r); } }
      if (mid.includes(f)) { f.refs.forEach((r) => lit.add(r)); left.filter((l) => l.refs.includes(f.id)).forEach((l) => lit.add(l.id)); }
      if (right.includes(f)) { mid.filter((m) => m.refs.includes(f.id)).forEach((m) => { lit.add(m.id); left.filter((l) => l.refs.includes(m.id)).forEach((l) => lit.add(l.id)); }); }
    }
  }
  const h = Math.max(left.length, mid.length, right.length) * (ROW + GAP) + PAD;
  const y = (i: number, _n: number) => PAD + i * (ROW + GAP) + ROW / 2; // eslint-disable-line @typescript-eslint/no-unused-vars
  const links = (from: MapNode[], to: MapNode[]) => from.flatMap((a, i) => a.refs.map((r) => {
    const j = to.findIndex((t) => t.id === r);
    if (j < 0) return null;
    const bad = a.tone === "bad" && to[j].tone === "bad"; // red where the gap is to be fixed
    const on = !focus || (lit.has(a.id) && lit.has(r));
    return { y1: y(i, from.length), y2: y(j, to.length), bad, on, key: `${a.id}>${r}` };
  }).filter(Boolean)) as { y1: number; y2: number; bad: boolean; on: boolean; key: string }[];
  const col = (title: string, nodes: MapNode[], hint: string) => (
    <div className="gj-col" style={{ height: h }}>
      <div className="gj-col-title"><b>{title}</b><small>{hint}</small></div>
      {nodes.map((n, i) => (
        <button key={n.id} className={`gj-node gj-tone-${n.tone ?? "none"} ${focus && !lit.has(n.id) ? "dim" : ""} ${focus === n.id ? "focus" : ""}`}
          style={{ top: y(i, nodes.length) - ROW / 2, height: ROW }} onClick={() => setPinned(pinned === n.id ? null : n.id)} aria-pressed={pinned === n.id}
          onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(n.id)} onBlur={() => setHover(null)} title={n.sub}>
          <span className="gj-node-label">{n.label}</span>{n.sub && <small>{n.sub}</small>}
        </button>
      ))}
    </div>
  );
  const wire = (ls: ReturnType<typeof links>) => (
    <svg className="gj-wires" width="100%" height={h} viewBox={`0 0 100 ${h}`} preserveAspectRatio="none" aria-hidden>
      {ls.map((l) => <path key={l.key} d={`M0 ${l.y1} C 50 ${l.y1}, 50 ${l.y2}, 100 ${l.y2}`} className={`${l.bad ? "bad" : "ok"} ${l.on ? "" : "off"}`} vectorEffect="non-scaling-stroke" />)}
    </svg>
  );
  const fnode = focus ? [...left, ...mid, ...right].find((n) => n.id === focus) : null;
  return (
    <div className="gj-map-wrap">
      <div className="row gj-map-head">{header}
        {full && full.mid.some((m) => m.tone === "bad") && <label className="inline small"><input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} /> Only what's missing ({full.mid.filter((m) => m.tone === "bad").length} of {full.mid.length} fields)</label>}
        <span className="gj-legend small"><span className="gj-dot good" /> filled <span className="gj-dot bad" /> missing for this client · point at a box to trace it, click to keep it</span></div>
      <div className="gj-map">
        {col(leftTitle, left, c.start === "report" ? "what the reader sees" : "recommended")}
        {wire(links(left, mid))}
        {col("The mapping file", mid, "the data each part needs")}
        {wire(links(mid, right))}
        {col("Data sources", right, "where it comes from")}
      </div>
      <div className="gj-map-detail">
        {fnode ? <MapDetail node={fnode} model={model} c={c} pin={() => setPinned(pinned === fnode.id ? null : fnode.id)} pinned={pinned === fnode.id} />
          : <>
            <p className="muted small">The middle column is the mapping file: every report part on the left becomes a field, and every field is filled from a source on the right. Red lines show where this client's data is missing.</p>
            {model.fixes && model.fixes.length > 0 && <><h3>To fix, in order of impact</h3><SourceGaps gaps={model.fixes} who={model.who} /></>}
          </>}
      </div>
    </div>
  );
}

/** The map cut down to the missing fields, the parts that show them and the sources that should fill them. */
function missingOnly(m: MapModel): MapModel {
  const mid = m.mid.filter((n) => n.tone === "bad");
  const ids = new Set(mid.map((n) => n.id));
  const left = m.left.filter((l) => l.refs.some((r) => ids.has(r))).map((l) => ({ ...l, refs: l.refs.filter((r) => ids.has(r)) }));
  const srcs = new Set(mid.flatMap((n) => n.refs));
  return { ...m, left, mid, right: m.right.filter((r) => srcs.has(r.id)) };
}

type MapModel = { left: MapNode[]; mid: MapNode[]; right: MapNode[]; leftTitle: string; header: React.ReactNode; who: string; needs: Need[]; fixes?: ReturnType<typeof gapsAcross> };

function orderBy<T extends { refs: string[]; id: string }>(nodes: T[], prior: { id: string }[], refsOf: (n: T) => string[]): T[] {
  const pos = new Map(prior.map((p, i) => [p.id, i]));
  const bary = (n: T) => { const r = refsOf(n).map((x) => pos.get(x) ?? 0); return r.length ? r.reduce((a, b) => a + b, 0) / r.length : 1e9; };
  return [...nodes].sort((a, b) => bary(a) - bary(b));
}

function reportMap(c: Ctx): MapModel | null {
  const { needs, slides, sources } = c.deck;
  if (!needs.length) return null;
  const who = clientName(c.inv, c.tryCid);
  const left: MapNode[] = slides.filter((s) => s.fields.length).map((s) => ({ id: `s${s.index}`, label: `${s.index + 1} · ${s.title}`,
    refs: needs.filter((n) => (n.slides ?? []).includes(s.index)).map((n) => `f:${n.field}`),
    tone: needs.some((n) => (n.slides ?? []).includes(s.index) && !n.ok) ? "bad" : "good" }));
  let mid: MapNode[] = needs.map((n) => ({ id: `f:${n.field}`, label: n.label, sub: KIND_WORD[n.kind ?? "scalar"], tone: n.ok ? "good" : "bad", refs: [...new Set([...n.sources, ...(n.ok ? [] : n.fix ?? [])])].map((s) => `src:${s}`) }));
  mid = orderBy(mid, left, (m) => left.filter((l) => l.refs.includes(m.id)).map((l) => l.id));
  let right: MapNode[] = sources.map((s) => ({ id: `src:${s.id}`, label: s.label, sub: s.missing ? `${s.missing} missing` : `${s.fields.length} field${s.fields.length === 1 ? "" : "s"}`, tone: s.missing ? "bad" : "good", refs: [] }));
  right = orderBy(right, mid, (r) => mid.filter((m) => m.refs.includes(r.id)).map((m) => m.id));
  return { left, mid, right, leftTitle: "Report slides", who, needs,
    header: <ClientPick inv={c.inv} value={c.tryCid} onChange={c.setTryCid} label="Check against" existingOnly={!fromInventory(c.p)} /> };
}

function clientMap(c: Ctx): MapModel | null {
  const items = c.rec?.items ?? [];
  if (!items.length) return null;
  const who = c.rec?.client.client ?? "";
  const pick = new Set(defaultChoice(items));
  const top = items.filter((i) => pick.has(i.slug));
  const shown = top.length ? top : items.slice(0, 3);
  const others = items.filter((i) => !shown.includes(i));
  const byField = new Map<string, Need & { reports: string[] }>();
  for (const it of shown) for (const n of it.readiness.needs) {
    const e = byField.get(n.field) ?? { ...n, reports: [] as string[] };
    e.reports.push(it.slug); byField.set(n.field, e);
  }
  const needs = [...byField.values()];
  const left: MapNode[] = shown.map((i) => ({ id: `r:${i.slug}`, label: i.name, sub: `${i.readiness.percent}% ready`, tone: i.verdict === "ready" ? "good" : "bad",
    refs: i.readiness.needs.map((n) => `f:${n.field}`) }));
  // fields shared by every report collapse into one line each; the map stays readable
  let mid: MapNode[] = needs.map((n) => ({ id: `f:${n.field}`, label: fieldLabel(n.field), sub: n.reports.length > 1 ? `in ${n.reports.length} reports` : undefined, tone: n.ok ? "good" : "bad", refs: [...new Set([...n.sources, ...(n.ok ? [] : n.fix ?? [])])].map((s) => `src:${s}`) }));
  mid = orderBy(mid, left, (m) => left.filter((l) => l.refs.includes(m.id)).map((l) => l.id));
  let right: MapNode[] = sourcesOf(needs).map((s) => ({ id: `src:${s.id}`, label: s.label, sub: s.missing ? `missing for ${who.split(" ")[0]}` : "has data", tone: s.missing ? "bad" : "good", refs: [] }));
  right = orderBy(right, mid, (r) => mid.filter((m) => m.refs.includes(r.id)).map((m) => m.id));
  return { left, mid, right, leftTitle: "Reports for this client", who, needs,
    header: <><ClientPick inv={c.inv} value={c.cid} onChange={c.setCid} /><span className="muted small">{shown.length} recommended reports ({shown.filter((i) => i.verdict === "ready").map((i) => i.name).join(", ") || "none"} ready to send){others.length ? <>; not recommended yet: {others.map((i) => `${i.name} ${i.readiness.percent}%`).join(", ")}</> : null}</span></>,
    fixes: gapsAcross(shown) };
}

function MapDetail({ node, model, c, pin, pinned }: { node: MapNode; model: MapModel; c: Ctx; pin: () => void; pinned: boolean }) {
  const id = node.id;
  const users = (srcId: string) => model.mid.filter((m) => m.refs.includes(srcId));
  const reportsOf = (fieldIds: string[]) => model.left.filter((l) => l.refs.some((r) => fieldIds.includes(r)));
  let text: React.ReactNode;
  if (id.startsWith("src:")) {
    const fs = users(id); const rs = reportsOf(fs.map((f) => f.id));
    const missing = fs.filter((f) => f.tone === "bad");
    text = <>{node.label} fills <b>{fs.length} field{fs.length === 1 ? "" : "s"}</b> on <b>{rs.map((r) => r.label).join(", ")}</b>.
      {missing.length > 0 ? <> For {model.who} it has no data yet: <b>fix it once</b> and {missing.map((m) => m.label).join(", ")} fill{missing.length === 1 ? "s" : ""} everywhere. <OwnerChip who={ownerOf(id.slice(4))} /></> : <> It has data for {model.who}.</>}</>;
  } else if (id.startsWith("f:")) {
    const rs = reportsOf([id]);
    const n = model.needs.find((x) => `f:${x.field}` === id);
    text = <>The field <b>{node.label}</b> ({node.sub ?? "value"}) is shown on {rs.map((r) => r.label).join(", ") || "no slide"} and comes from <b>{n?.sources.join(", ")}</b>.
      {n && !n.ok ? <> Missing for {model.who}: {plainWhy(n.why ?? (n.sources[0] !== "client settings" ? `no rows in ${n.sources.join(", ")}` : "benchmark"), model.who)}.</> : null}
      {c.start === "report" && <> <button className="link" onClick={() => c.p.go("data", "map")}>Change where it comes from</button></>}</>;
  } else {
    const fs = model.mid.filter((m) => node.refs.includes(m.id));
    const bad = fs.filter((f) => f.tone === "bad");
    text = <><b>{node.label}</b> needs {fs.length} field{fs.length === 1 ? "" : "s"}{bad.length ? <>; {bad.length} missing for {model.who}: {bad.map((b) => b.label).join(", ")}</> : <>, all there for {model.who}</>}.
      {c.start === "client" && <> <button className="link" onClick={() => c.open(id.slice(2), c.cid)}>Open in the editor</button></>}
      {c.start === "report" && <> <button className="link" onClick={() => c.p.go("template")}>Open this slide</button></>}</>;
  }
  return <p className="small">{text} <button className="link" onClick={pin}>{pinned ? "Unpin" : "Pin"}</button></p>;
}

// ------------------------------------------------------------------------------------------------ C · Assistant plan
type Task = { id: string; who: "Assistant" | "You" | "Data team"; title: string; detail: React.ReactNode; action?: { label: string; run: () => void }; needsApproval?: boolean };

function AssistantPlan(c: Ctx) {
  const examples = useMemo(() => {
    const ex = ["Set up quarterly reporting for Fabrikam Charitable Trust", "Why isn't Contoso Pension Fund's performance review ready?"];
    if (c.p.manifest) ex.unshift("What does this report need, and where does it come from?");
    return ex;
  }, [c.p.manifest]);
  const [brief, setBrief] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const parsed = useMemo(() => (asked ? parseBrief(asked, c.inv?.clients ?? []) : null), [asked, c.inv]);
  const [log, setLog] = useState<string[]>([]);
  const [approved, setApproved] = useState<Set<string>>(new Set());
  const target = parsed?.clientId ?? null;
  const { rec, busy } = useRecommend(target);
  useEffect(() => { setApproved(new Set()); }, [asked]);
  const ask = (t: string) => { setBrief(t); setAsked(t); setLog((l) => [`You asked: “${t}”`, ...l]); };
  const approve = (t: Task) => { setApproved(new Set([...approved, t.id])); setLog((l) => [`Approved: ${t.title}`, ...l]); t.action?.run(); };

  const [dropped, setDropped] = useState<Set<string>>(new Set());
  useEffect(() => { setDropped(new Set()); }, [asked]);
  let understood: React.ReactNode = null;
  let answer: React.ReactNode = null;
  const tasks: Task[] = [];
  if (parsed && parsed.clientId && rec) {
    const cl = rec.client;
    let proposed = rec.items;
    if (parsed.intent === "explain" || parsed.intent === "fix") {
      const named = proposed.filter((i) => asked!.toLowerCase().includes(i.name.toLowerCase().replace(/ letter| statement/, "")));
      proposed = named.length ? named : proposed.filter((i) => i.verdict !== "ready").slice(0, 2);
    } else {
      const pick = new Set(defaultChoice(proposed));
      proposed = proposed.filter((i) => pick.has(i.slug)).sort((a, b) => Number(b.cadence === parsed.cadence) - Number(a.cadence === parsed.cadence));
    }
    const items = proposed.filter((i) => !dropped.has(i.slug));
    const gaps = gapsAcross(items);
    understood = <>For <b>{cl.client}</b> ({cl.segment.toLowerCase()}{cl.new ? ", new client" : ""}){parsed.cadence ? <>, <b>{parsed.cadence.toLowerCase()}</b> reports</> : null}: {parsed.intent === "setup" ? "set up reporting" : "explain what's missing"}.</>;
    if (parsed.intent !== "setup") {
      answer = <>{items.map((i) => (
        <p key={i.slug} className="small"><b>{i.name}</b> is {i.readiness.percent}% ready for {cl.client}: {i.readiness.ready} of {i.readiness.total} fields have data.
          {i.readiness.gaps.length ? <> Missing: {i.readiness.gaps.map((g) => `${fieldLabel(g.field)} (${plainWhy(g.why, cl.client)})`).join("; ")}.</> : null}</p>
      ))}</>;
    } else {
      tasks.push({ id: "pick", who: "Assistant", title: `Recommend ${items.length} report${items.length === 1 ? "" : "s"}`,
        detail: <ul className="gj-plain">{proposed.map((i) => (
          <li key={i.slug} className={dropped.has(i.slug) ? "gj-dropped" : ""}><b>{i.name}</b> <span className="muted small">{i.cadence}</span> <Meter pct={i.readiness.percent} /> <span className="muted small">{i.reasons.join(" · ")}</span>{" "}
            <button className="link small" onClick={() => { const d = new Set(dropped); if (d.has(i.slug)) d.delete(i.slug); else d.add(i.slug); setDropped(d); }}>{dropped.has(i.slug) ? "add back" : "leave out"}</button></li>
        ))}</ul> });
    }
    const data = gaps.filter((g) => g.owner === "Data team");
    const mine = gaps.filter((g) => g.owner !== "Data team");
    for (const g of mine) {
      tasks.push({ id: `you:${g.source}`, who: "You", title: `Set up ${cl.client}'s client settings`,
        detail: <span className="small">Fills {g.fields.join(", ")} in {g.reports.join(", ")}.</span>, action: { label: "Show me where", run: () => c.p.go("data", "params") } });
      tasks.push({ id: `hide:${g.source}`, who: "Assistant", title: "Until then, show a set text where it's missing",
        detail: <span className="small">The deck still goes out; {g.fields.join(", ")} read{g.fields.length === 1 ? "s" : ""} “not set” instead of stopping the run.</span>, action: { label: "Show “not set”", run: () => undefined }, needsApproval: true });
    }
    if (data.length) {
      const text = `Hello, for ${cl.client} (${cl.name}) we need rows in ${data.length === 1 ? "the " + data[0].source + " table" : "these tables: " + data.map((g) => g.source).join(", ")}. `
        + data.map((g) => `${sourceLabel(g.source)} fills ${g.fields.join(", ")} (${g.reports.join(", ")})`).join("; ") + ". Thank you.";
      tasks.push({ id: "data", who: "Data team", title: `Ask the data team for ${data.length} table${data.length === 1 ? "" : "s"}: ${data.map((g) => g.source).join(", ")}`,
        detail: <>{approved.has("data") ? <blockquote className="gj-draft small">{text}</blockquote>
          : <ul className="gj-plain small">{data.map((g) => <li key={g.source}><b>{sourceLabel(g.source)}</b>: fills {g.fields.join(", ")} in {g.reports.join(", ")}{g.unblocks.length ? <span className="good"> · completes {g.unblocks.join(", ")}</span> : null}</li>)}</ul>}</>,
        action: { label: "Draft one request", run: () => { void navigator.clipboard?.writeText(text).catch(() => undefined); } }, needsApproval: true });
    }
    if (parsed.intent === "setup") {
      if (items[0]) tasks.push({ id: "preview", who: "You", title: `Check the first deck: ${items[0].name}`, detail: <span className="small">With {cl.client}'s data; missing parts are marked.</span>,
        action: { label: "Open it", run: () => c.open(items[0].slug, cl.id) } });
      tasks.push({ id: "assign", who: "Assistant", title: `Assign and schedule ${items.length} report${items.length === 1 ? "" : "s"}`, detail: <span className="small">Runs each period; you get the decks to review before they're sent.</span>, needsApproval: true, action: { label: "Assign", run: () => undefined } });
    }
  } else if (parsed && !parsed.clientId && c.p.manifest) {
    const { needs, sources } = c.deck;
    const typed = needs.filter((n) => n.sources[0] === "typed in");
    understood = <>Explain <b>{c.p.deckName ?? "the open report"}</b>: what it needs and where each part comes from.</>;
    answer = <>
      <p className="small">It has {c.deck.slides.length} slides and needs <b>{needs.length} fields</b> ({kindCounts(needs)}). That list is the <b>mapping file</b> <button className="link" onClick={() => c.p.go("data", "contract")}>open it</button>. They come from {sources.length} places:</p>
      <table className="gj-table"><tbody>{sources.map((s) => (
        <tr key={s.id}><td><b>{s.label}</b></td><td className="small">{s.fields.map((f) => needs.find((n) => n.field === f)?.label ?? f).join(", ")}</td></tr>
      ))}</tbody></table>
    </>;
    if (typed.length) tasks.push({ id: "typed", who: "You", title: `Connect ${typed.length} typed-in field${typed.length === 1 ? "" : "s"}`, detail: <span className="small">{typed.map((t) => t.label).join(", ")}</span>,
      action: { label: "Show me", run: () => c.p.go("data", "map") } });
  }
  const cantRead = parsed && !parsed.clientId && !c.p.manifest;

  return (
    <div className="gj-asst">
      <div className="gj-brief">
        <label htmlFor="gj-brief"><b>What do you need?</b> <span className="muted small">Plain words. Today simple rules read this; later an AI assistant does.</span></label>
        <div className="row">
          <input id="gj-brief" value={brief} onChange={(e) => setBrief(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && brief.trim()) ask(brief.trim()); }}
            placeholder="e.g. Set up quarterly reporting for Fabrikam Charitable Trust" />
          <button onClick={() => brief.trim() && ask(brief.trim())} disabled={!brief.trim()}>Make a plan</button>
        </div>
        <div className="gj-chips">{examples.map((e) => <button key={e} className="chip" onClick={() => ask(e)}>{e}</button>)}</div>
      </div>
      {cantRead && <p className="small">I couldn't tell which client this is for. Name one: {(c.inv?.clients ?? []).map((x) => x.client).join(", ")}.</p>}
      {busy && <p className="muted small">Checking {clientName(c.inv, target ?? "")}'s data against the inventory…</p>}
      {understood && (
        <div className="gj-plan">
          <p className="small"><span className="gj-owner gj-owner-assistant">{tasks.length ? "Plan" : "Answer"}</span> {understood} {tasks.length > 0 && <span className="muted">Nothing changes until you approve a step.</span>}</p>
          {answer}
          {rec && target && <p className="muted small gj-how">How I got this: checked {rec.items.length} reports in the inventory against {rec.client.client}'s data (which fields come back filled), and which reports similar clients receive. No figures are made up.</p>}
          {tasks.length > 0 && answer && <h3>Next steps</h3>}
          <ol className="gj-tasks">{tasks.map((t) => (
            <li key={t.id} className={approved.has(t.id) ? "done" : ""}>
              <div className="gj-task-head"><OwnerChip who={t.who} /> <b>{t.title}</b></div>
              <div className="gj-task-body">{t.detail}</div>
              {t.action && (
                <div className="row">
                  {approved.has(t.id) ? <Badge tone="good">{t.id === "data" ? "Drafted and copied (prototype: not sent)" : "Done (prototype)"}</Badge>
                    : <button className="secondary" onClick={() => (t.needsApproval ? approve(t) : t.action!.run())}>{t.needsApproval ? `Approve · ${t.action.label.toLowerCase()}` : t.action.label}</button>}
                </div>
              )}
            </li>
          ))}</ol>
          {tasks.filter((t) => t.needsApproval && !approved.has(t.id)).length > 1 && (
            <div className="row"><button onClick={() => { const todo = tasks.filter((t) => t.needsApproval && !approved.has(t.id)); setApproved(new Set([...approved, ...todo.map((t) => t.id)])); setLog((l) => [...todo.map((t) => `Approved: ${t.title}`).reverse(), ...l]); todo.forEach((t) => t.action?.run()); }}>
              Approve all {tasks.filter((t) => t.needsApproval && !approved.has(t.id)).length} steps</button><span className="muted small">or approve one at a time above.</span></div>
          )}
        </div>
      )}
      <div className="gj-two">
        <div>
          <h3>Activity</h3>
          {log.length ? <ul className="gj-log small">{log.map((l, i) => <li key={i}>{l}</li>)}</ul> : <p className="muted small">Your requests and approvals appear here, so anyone can see who changed what.</p>}
        </div>
        <div className="gj-later">
          <h3>When the AI assistant arrives</h3>
          <ul className="small">
            <li>Reads any brief, not just these patterns, and asks when it's unsure.</li>
            <li>Matches a client's columns to the mapping file by meaning, and proposes the connection.</li>
            <li>Drafts the data request and the commentary text for review.</li>
            <li>Explains a failed run in plain words, and watches for the data to land.</li>
          </ul>
          <p className="muted small">Guardrails: it proposes, you approve; it uses the same public API as this page; it never invents figures. Numbers come from the data.</p>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ review notes
const NOTES: Record<Proto, { good: string[]; risk: string[]; best: string }> = {
  A: { good: ["Linear and familiar: always clear what's next.", "Each step deep-links to the screen that does the work.", "Works the same from a report or for a client."],
    risk: ["Hides how fields connect; the mapping file is a list, not a picture.", "Experts skip it once they know the tool."],
    best: "First-time and occasional users; onboarding a new client." },
  B: { good: ["Shows the mapping file as what it is: the bridge between slides and data.", "\"Fix once\" is visible: one missing table lights up every report it blocks.", "Same picture answers the business question (what's missing) and the data question (from where)."],
    risk: ["Gets dense past ~40 fields; needs grouping or a filter at scale.", "A map explains; it doesn't tell you what to do next."],
    best: "Explaining a report to a data team; impact checks before a change." },
  C: { good: ["Starts from intent (a client, a cadence), not from the tool's structure.", "Every change is a proposal with an owner and an approval: ready for an AI assistant.", "Turns gaps into requests people can send."],
    risk: ["Rules only understand a few phrasings until the AI arrives.", "A plan can feel like a black box without the map behind it."],
    best: "Frequent users setting up many clients; the eventual AI-assisted flow." },
};
function ReviewNotes({ proto }: { proto: Proto }) {
  const n = NOTES[proto];
  return (
    <details className="gj-notes">
      <summary className="small">Review notes for prototype {proto}</summary>
      <div className="gj-two small">
        <div><b>Works well</b><ul>{n.good.map((g) => <li key={g}>{g}</li>)}</ul></div>
        <div><b>Watch out</b><ul>{n.risk.map((g) => <li key={g}>{g}</li>)}</ul><p><b>Best for:</b> {n.best}</p></div>
      </div>
    </details>
  );
}
