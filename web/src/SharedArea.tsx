/** Shared pages: the covers and disclosures every report draws on, and the one path for changing them:
 *  change it, see who it reaches, try it before it starts, approve it with a start date. */
import { useEffect, useState } from "react";
import { b64ToFile, getJson, Json, postForm, postJson, PPTX } from "./api";
import { Badge } from "./components";
import { useSlideImages } from "./slideRender";
import { BeforeAfter, ClientSearch, Path, Reach, TryIt } from "./SharedParts";
import { beforeIt, latest, Audience, audienceChosen, audienceText, Client, day, daysBetween, diffWords, draftOf, Impact, inForce, Page, plural, scheduled, standing, suggestStart, TryResult, Version } from "./sharedModel";
import type { SharedStore } from "./useShared";
import { forPortfolio } from "./portfolioModel";

type ReachMap = Record<string, { clients: number; reports: string[] }>;
const errText = (e: unknown) => String((e as Error).message ?? e).replace(/^\d+: /, "");

export function CoverThumb({ v, lines, width = 640 }: { v: Partial<Version>; lines?: Record<string, string>; width?: number }) {
  const [deck, setDeck] = useState<{ file: File; size: [number, number] } | null>(null);
  const key = JSON.stringify([v.design, v.color, v.footer, lines]);
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => postJson("/api/shared/page", { version: { design: v.design, color: v.color, footer: v.footer }, fields: lines })
      .then((r) => { if (live) setDeck({ file: b64ToFile(r.file_b64, "cover.pptx", PPTX), size: r.slide_size }); }).catch(() => {}), 200);
    return () => { live = false; clearTimeout(t); };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const { images } = useSlideImages(deck?.file, deck?.size, width);
  return <span className="sp-thumb">{images?.[0] ? <img src={images[0]} alt="The cover" /> : <span className="muted small">…</span>}</span>;
}

/** Names for the client ids used in audiences ("only named clients"). */
export function useClientNames(ids: string[]): Record<string, string> {
  const [names, setNames] = useState<Record<string, string>>({});
  const key = ids.join(",");
  useEffect(() => {
    let live = true;
    Promise.all(ids.map((i) => getJson(`/api/clients/${encodeURIComponent(i)}`).then((c: Client) => [i, c.name] as const).catch(() => [i, i] as const)))
      .then((x) => { if (live) setNames(Object.fromEntries(x)); });
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return names;
}

export function SharedArea({ store, open, setOpen }: { store: SharedStore; open: { page: string; change?: boolean } | null; setOpen: (o: { page: string; change?: boolean } | null) => void }) {
  const [reach, setReach] = useState<ReachMap>({});
  const [starting, setStarting] = useState(false);
  const { doc, today } = store;
  useEffect(() => {
    if (!store.ready) return;
    postJson("/api/shared/reach", { on: today, doc: store.sent, details: store.details }).then((r) => setReach(r.pages)).catch(() => {});
  }, [doc, today, store.details]); // eslint-disable-line react-hooks/exhaustive-deps
  const names = useClientNames([...new Set(doc.pages.flatMap((p) => p.versions.flatMap((v) => v.audience?.clients ?? [])))]);
  if (store.error) return <section className="card"><h2>Shared pages</h2><p className="error-text">Can't load the shared pages: {store.error}</p></section>;
  if (!store.ready) return <section className="card"><h2>Shared pages</h2><p className="muted">Loading…</p></section>;
  if (!doc.pages.length && !starting) return (<section className="card"><h2>Shared pages</h2><p className="gj-lede">Covers and disclosures that many reports use, changed once for all of them. There are none here yet, and a report works fine with its own.</p>
    <div className="row"><button onClick={() => void getJson("/api/shared/starter").then((r) => store.replace(r.doc))}>Add a starter set</button><button className="secondary" onClick={() => setStarting(true)}>Start from nothing</button></div>
    <p className="muted small">The starter set has three covers and the usual disclosures, all made up. Change or withdraw any of them.</p></section>);
  const page = open && doc.pages.find((p) => p.id === open.page);
  if (page) return <PageDetail key={page.id} page={page} store={store} reach={reach} names={names} back={() => setOpen(null)} startChange={!!open?.change} />;
  return <SharedList store={store} reach={reach} names={names} open={(p, change) => setOpen({ page: p, change })} />;
}

function SharedList({ store, reach, names, open }: { store: SharedStore; reach: ReachMap; names: Record<string, string>; open: (id: string, change?: boolean) => void }) {
  const { doc, today, fields } = store;
  const [adding, setAdding] = useState<"cover" | "disclosure" | null>(null);
  const covers = doc.pages.filter((p) => p.kind === "cover").sort((a, b) => a.order - b.order);
  const discs = doc.pages.filter((p) => p.kind === "disclosure").sort((a, b) => a.order - b.order);
  const coming = doc.pages.flatMap((p) => [...scheduled(p, today), ...p.versions.filter((v) => v.status === "draft")].map((v) => ({ p, v })))
    .sort((a, b) => (a.v.effective < b.v.effective ? -1 : 1));
  const next = (p: Page) => draftOf(p) ? <Badge tone="warn">draft</Badge> : scheduled(p, today)[0] ? <Badge tone="info">changes {day(scheduled(p, today)[0].effective)}</Badge> : null;
  return (<>
    <section className="card">
      <div className="card-head"><h2>Shared pages</h2><span className="muted small">{store.saved ? "Saved for everyone on this server" : "Prototype: kept in this browser"}</span></div>
      <p className="gj-lede">Covers and disclosures are changed <b>here, once</b>. Every report that uses them picks up the change on the day it starts. Everything else in a report belongs to that report.</p>
      {coming.length > 0 && <div className="sp-coming"><h3>Coming up</h3>
        <ul>{coming.map(({ p, v }) => (
          <li key={p.id + v.v}><span className="sp-when">{v.status === "draft" ? <Badge tone="warn">draft</Badge> : <b>{day(v.effective)}</b>}</span>
            <button className="link" onClick={() => open(p.id, v.status === "draft")}>{p.name}</button>
            <span className="muted small">{v.note || (v.withdrawn ? "withdrawn" : "new version")}{v.status === "draft" ? `, planned for ${day(v.effective)}` : `, in ${plural(daysBetween(today, v.effective), "day")}`}{reach[p.id]?.clients ? ` · ${plural(reach[p.id].clients, "client")}` : ""}</span></li>
        ))}</ul></div>}
    </section>
    <section className="card">
      <div className="card-head"><h2>Covers</h2><button className="secondary" onClick={() => setAdding(adding === "cover" ? null : "cover")}>Add a cover</button></div>
      {adding === "cover" && <NewPage kind="cover" store={store} done={(id) => { setAdding(null); if (id) open(id, true); }} />}
      <div className="sp-covers">{covers.map((p) => { const v = inForce(p, today) ?? p.versions[0]; return (
        <button key={p.id} className="sp-cover" onClick={() => open(p.id)}><CoverThumb v={v} width={520} /><b>{p.name} {next(p)}</b>
          <small>{reach[p.id] ? plural(reach[p.id].clients, "client") : ""}{p.about ? ` · ${p.about}` : ""}</small></button>); })}</div>
    </section>
    <section className="card">
      <div className="card-head"><h2>Disclosures</h2><button className="secondary" onClick={() => setAdding(adding === "disclosure" ? null : "disclosure")}>Add a disclosure</button></div>
      {adding === "disclosure" && <NewPage kind="disclosure" store={store} done={(id) => { setAdding(null); if (id) open(id, true); }} />}
      <div className="sp-scroll"><table className="grid sp-list"><thead><tr><th>Disclosure</th><th>Who gets it</th><th>Clients today</th><th>In use since</th><th /></tr></thead>
        <tbody>{discs.map((p) => { const v = inForce(p, today); return (
          <tr key={p.id}><td><button className="link" onClick={() => open(p.id)}><b>{p.name}</b></button><div className="muted small sp-clip">{(v ?? p.versions[0])?.text}</div></td>
            <td className="small">{audienceText((v ?? p.versions[0])?.audience, fields, names)}</td><td>{(reach[p.id]?.clients ?? 0).toLocaleString("en-US")}</td>
            <td className="small">{v ? day(v.effective) : "not yet"}</td><td>{next(p)}</td></tr>); })}</tbody></table></div>
    </section>
  </>);
}

function NewPage({ kind, store, done }: { kind: "cover" | "disclosure"; store: SharedStore; done: (id: string | null) => void }) {
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <form className="sp-new row" onSubmit={async (e) => {
      e.preventDefault();
      const start = suggestStart(store.today);
      try {
        const before = new Set(store.doc.pages.map((p) => p.id));
        const d = await store.change({ op: "new_page", kind, name, effective: start, note: "New", ...(kind === "cover" ? { design: "band", color: "#1B2A41", footer: "" } : { text: "", audience: {} }) });
        done(d.pages.find((p) => !before.has(p.id))?.id ?? null);
      } catch (x) { setErr(errText(x)); }
    }}>
      <label className="inline">{kind === "cover" ? "Name of the cover" : "Heading clients will see"} <input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder={kind === "cover" ? "e.g. Institutional cover" : "e.g. Private markets"} /></label>
      <button disabled={!name.trim()}>Start a draft</button><button type="button" className="link" onClick={() => done(null)}>Cancel</button>
      {err && <span className="error-text small">{err}</span>}
    </form>
  );
}

function PageDetail({ page, store, reach, names, back, startChange }: { page: Page; store: SharedStore; reach: ReachMap; names: Record<string, string>; back: () => void; startChange: boolean }) {
  const { today, fields } = store;
  const saved = draftOf(page);
  const live = inForce(page, today);
  // looking at "Change it" costs nothing: a draft is only kept once something is different
  const base = latest(page) ?? live ?? page.versions[page.versions.length - 1];
  const draft: Version = saved ?? { ...base, v: Math.max(...page.versions.map((v) => v.v)) + 1, effective: suggestStart(today), status: "draft", note: "", withdrawn: false, tested: undefined };
  const [changing, setChanging] = useState(startChange && !!saved);
  const [err, setErr] = useState<string | null>(null);
  const [view, setView] = useState<number | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const act = async (op: Json) => { setErr(null); try { return await store.change({ page: page.id, ...op }); } catch (e) { setErr(errText(e)); return null; } };
  const sorted = [...page.versions].sort((a, b) => (a.effective === b.effective ? b.v - a.v : a.effective < b.effective ? 1 : -1));
  const shown = page.versions.find((v) => v.v === view) ?? live ?? sorted[0];
  const prior = shown ? beforeIt(page, shown) : null;
  const n = reach[page.id]?.clients ?? 0;
  return (
    <section className="card">
      <button className="link sp-back" onClick={back}>‹ Shared pages</button>
      <div className="card-head"><div><h2>{page.name} {page.kind === "cover" ? <Badge>cover</Badge> : <Badge>disclosure</Badge>}</h2>
        <p className="muted small">Looked after by <b>{page.owner}</b>{live ? <> · {plural(n, "client")} {n === 1 ? "gets" : "get"} it today{reach[page.id]?.reports.length ? `, in ${reach[page.id].reports.join(", ")}` : ""}</> : " · not in use yet"}</p></div>
        {!changing && <button onClick={() => setChanging(true)}>{saved ? "Continue the draft" : "Change it"}</button>}
      </div>
      {err && <p className="error-text">{err}</p>}
      {done && !changing && <div className="banner good">{done}</div>}
      {changing ? <ChangePage page={page} draft={draft} kept={!!saved} store={store} names={names} act={act} err={err} close={() => { setChanging(false); setErr(null); }} approved={(v, msg) => { setChanging(false); setView(v); setDone(msg); }} />
        : <div className="sp-detail">
          <ol className="sp-time" aria-label="Versions">{sorted.map((v) => { const s = standing(page, v, today); return (
            <li key={v.v} className={`${s.replace(" ", "-")} ${shown?.v === v.v ? "on" : ""}`}><button onClick={() => setView(v.v)}>
              <b>{s === "draft" ? "Draft" : s === "scheduled" ? `Starts ${day(v.effective)}` : s === "in use" ? "In use now" : "Ended"}</b>
              <small>{s === "in use" ? `since ${day(v.effective)}` : s === "ended" ? `from ${day(v.effective)}` : s === "draft" ? `planned for ${day(v.effective)}` : `approved by ${v.approved_by}`}</small>
              {v.note && <small>{v.note}</small>}</button></li>); })}</ol>
          {shown && <div>
            {page.kind === "cover" ? <div className="sp-one"><CoverThumb v={shown} width={1100} /></div> : shown.withdrawn ? <p>Withdrawn: clients no longer get this from {day(shown.effective)}.</p>
              : <blockquote className="sp-text">{prior && (!live || shown.effective > live.effective) ? <Words a={prior.text ?? ""} b={shown.text ?? ""} /> : shown.text}</blockquote>}
            {page.kind === "disclosure" && <p className="small"><b>Who gets it:</b> {audienceText(shown.audience, fields, names)}</p>}
            <p className="muted small">{shown.approved_by ? `Approved by ${shown.approved_by} on ${day(shown.approved_on)}` : "Not approved yet"}{shown.tested ? ` · tried on ${plural(shown.tested.decks, "deck")}, ${day(shown.tested.on)}` : ""}</p>
            <Peek key={shown.v} page={page} v={shown} store={store} />
            {standing(page, shown, today) === "scheduled" && <div className="row"><button className="secondary" onClick={() => act({ op: "unapprove", v: shown.v })}>Take it back to a draft</button><span className="muted small">Possible until it starts.</span></div>}
          </div>}
        </div>}
    </section>
  );
}

export function Words({ a, b }: { a: string; b: string }) {
  return <>{diffWords(a, b).map((d, i) => d.k === "same" ? <span key={i}>{d.t}</span> : d.k === "in" ? <ins key={i}>{d.t}</ins> : <del key={i}>{d.t}</del>)}</>;
}

function ChangePage({ page, draft, kept, store, names, act, err, close, approved }: { page: Page; draft: Version; kept: boolean; store: SharedStore; names: Record<string, string>;
  act: (op: Json) => Promise<unknown>; err: string | null; close: () => void; approved: (v: number, msg: string) => void }) {
  const { today } = store;
  const [form, setForm] = useState({ text: draft.text ?? "", audience: draft.audience ?? {}, design: draft.design ?? "band", color: draft.color ?? "#1B2A41", footer: draft.footer ?? "", effective: draft.effective, note: draft.note ?? "", withdrawn: !!draft.withdrawn });
  const live = beforeIt(page, { v: draft.v, effective: form.effective || today }); // what clients have until then
  const until = live && live.effective > today ? `From ${day(live.effective)}` : "Today";
  const [at, setAt] = useState("change");
  const [impact, setImpact] = useState<Impact | null>(null);
  const [by, setBy] = useState("");
  const [fail, setFail] = useState<string | null>(null);
  const set = (p: Partial<typeof form>) => setForm({ ...form, ...p });
  const content = page.kind === "cover" ? { design: form.design, color: form.color, footer: form.footer } : { text: form.text, audience: form.audience };
  const op = { op: "draft", ...content, effective: form.effective, note: form.note, withdrawn: form.withdrawn };
  const dirty = JSON.stringify(op) !== JSON.stringify({ op: "draft", ...(page.kind === "cover" ? { design: draft.design ?? "band", color: draft.color ?? "#1B2A41", footer: draft.footer ?? "" } : { text: draft.text ?? "", audience: draft.audience ?? {} }), effective: draft.effective, note: draft.note ?? "", withdrawn: !!draft.withdrawn });
  const tested = !dirty && !!draft.tested?.ok;
  const differs = !live || form.withdrawn || (page.kind === "cover" ? form.design !== (live.design ?? "band") || form.color !== live.color || form.footer !== (live.footer ?? "") : form.text !== live.text || JSON.stringify(form.audience) !== JSON.stringify(live.audience ?? {}));
  const complete = differs && !!form.effective && form.effective >= today && (page.kind === "cover" || form.withdrawn || (!!form.text.trim() && audienceChosen(form.audience)));
  const go = async (k: string) => {
    if ((dirty || !kept) && k !== "change") { if (!await act(op)) return; setImpact(null); }
    setAt(k);
  };
  useEffect(() => setImpact(null), [store.details]);
  useEffect(() => {
    if (at === "change" || impact || fail) return;
    postJson("/api/shared/impact", { trial: { [page.id]: draft.v }, doc: store.sent, details: store.details }).then((r) => { setImpact(r); setFail(null); }).catch((e) => setFail(errText(e)));
  }, [at, impact, fail, page, draft]); // eslint-disable-line react-hooks/exhaustive-deps
  // wording for a named client or two: nothing to count, so go straight to their deck
  const few = [form.audience, live?.audience].every((a) => !a || (a.clients && a.clients.length <= 5)) && !!form.audience.clients;
  const steps = [
    { key: "change", title: live ? "Change it" : "Write it", done: complete, note: complete ? `starts ${day(form.effective)}` : "" },
    ...(few ? [] : [{ key: "reach", title: "Who it reaches", done: !!impact && !dirty, note: impact ? plural(impact.clients, "client") : "" }]),
    { key: "try", title: few ? "See their deck" : "Try it early", done: tested, note: tested ? `${plural(draft.tested!.decks, "deck")} right` : "" },
    { key: "approve", title: "Approve", done: false },
  ];
  const when = day(form.effective);
  return (
    <div className="sp-change">
      <Path steps={steps} at={at} go={go} />
      {at === "change" && <div className="sp-step">
        {page.kind === "cover" ? <CoverForm form={form} set={set} store={store} live={live} until={until} />
          : <DisclosureForm form={form} set={set} store={store} live={live} names={names} />}
        <StartDate value={form.effective} set={(effective) => set({ effective })} page={page} today={today} withdrawn={form.withdrawn} />
        <label className="sp-field">Why it's changing <input value={form.note} onChange={(e) => set({ note: e.target.value })} placeholder="e.g. New wording from the regulator" /></label>
        <div className="row"><button disabled={!complete} onClick={() => go(few ? "try" : "reach")}>{few ? "See it on their deck" : "See who it reaches"}</button>
          {(differs || kept) && <button className="secondary" onClick={async () => { if (dirty && !await act(op)) return; close(); }}>Save the draft and close</button>}
          <button className="link" onClick={async () => { if (kept && !await act({ op: "discard", v: draft.v })) return; close(); }}>{kept ? "Discard the draft" : "Cancel"}</button>
          {!differs && <span className="muted small">Nothing is changed yet.</span>}</div>
      </div>}
      {fail && at !== "change" && <p className="error-text">Couldn't check the clients: {fail} <button className="link" onClick={() => { setFail(null); }}>Try again</button></p>}
      {at === "reach" && <div className="sp-step">{impact ? <Reach impact={impact} what={form.withdrawn ? `stop${impact.clients === 1 ? "s" : ""} getting it` : impact.clients === 1 ? "gets this change" : "get this change"} store={store} /> : <p className="muted">Checking all clients…</p>}
        <div className="row"><button disabled={!impact} onClick={() => go("try")}>Try it early</button></div></div>}
      {at === "try" && <div className="sp-step">{impact ? impact.groups.length === 0 ? <p>No client's deck changes on {when}: whoever you chose receives no report with {page.kind === "cover" ? "this cover" : "disclosures"} by then. <button className="link" onClick={() => setAt("change")}>Change who gets it</button></p>
        : <TryIt impact={impact} passed={tested} left="Without the change" right={`From ${when}`} note={page.kind === "disclosure" && !form.withdrawn && live && live.text !== form.text ? <p className="sp-text small"><Words a={live.text ?? ""} b={form.text} /></p> : null} tryOne={(c, r, files) => tryPage(store, page, draft, impact.on, c, r, files)}
          onDone={(r) => act({ op: "tested", v: draft.v, decks: r.decks, clients: r.clients, ok: r.ok })} /> : <p className="muted">Checking…</p>}
        <div className="row"><button disabled={!tested} onClick={() => go("approve")}>Looks right: go to approval</button>
          {!tested && <span className="muted small">Approval opens once the test decks come out right.</span>}</div></div>}
      {at === "approve" && impact && <div className="sp-step">
        <p className="sp-big">From <b>{when}</b>, {impact.clients === 1 ? <b>{impact.groups[0]?.sample[0]?.name}</b> : <b>{plural(impact.clients, "client")}</b>} {impact.clients === 1 ? "gets" : "get"} {form.withdrawn ? "reports without" : "the new"} “{page.name}”.</p>
        <ul className="sp-facts"><li>Reports that go out before {when} keep the version before it.</li><li>Tried on {plural(draft.tested?.decks ?? 0, "deck")}{(draft.tested?.decks ?? 0) > 1 ? `, covering all ${plural(impact.clients, "client")}` : ""}.</li><li>You can take it back until {when}.</li>
          {impact.cannot_tell.count > 0 && <li>{plural(impact.cannot_tell.count, "client")} with missing details {impact.cannot_tell.count === 1 ? "is" : "are"} held back until someone fills them in.</li>}</ul>
        <label className="sp-field">Approved by <input value={by} onChange={(e) => setBy(e.target.value)} placeholder="Your name" /></label>
        <div className="row"><button className="good" disabled={!by.trim()} onClick={async () => { if (await act({ op: "approve", v: draft.v, by })) approved(draft.v, `Approved. ${impact.clients === 1 ? `${impact.groups[0]?.sample[0]?.name} gets` : `${plural(impact.clients, "client")} get`} ${form.withdrawn ? "reports without it" : "it"} from ${when}; until then nothing changes.`); }}>Approve: starts {when}</button></div>
        {err && <p className="error-text small">{err}</p>}
      </div>}
    </div>
  );
}

/** Any version on a real client's deck, dated the day it applies. */
function Peek({ page, v, store }: { page: Page; v: Version; store: SharedStore }) {
  const [r, setR] = useState<TryResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [c, setC] = useState<Client | null>(null);
  const on = v.effective > store.today ? v.effective : store.today;
  const uses = async (x: Client) => { const e = await getJson("/api/estate"); return x.reports.find((s) => page.kind === "disclosure" || e.reports.find((q: Json) => q.slug === s)?.shared?.cover?.page === page.id); };
  const show = async (x: Client) => {
    setC(x); setR(null); setErr(null); setBusy(true);
    try {
      const report = await uses(x);
      if (!report) setErr(`${x.name} gets no report with this page.`); else setR(await tryPage(store, page, v, on, x.id, report, true));
    } catch (e) { setErr(errText(e)); } finally { setBusy(false); }
  };
  return (<div className="sp-peek"><div className="row small">See it on a real deck: <ClientSearch label="See it for a client" value={c} onPick={show} placeholder="Find a client" /> {v.effective > store.today && <span className="muted">dated {day(on)}</span>}{busy && <span className="muted">Making the deck…</span>}</div>
    {err && <p className="error-text small">{err}</p>}
    {r && (r.after ? <BeforeAfter r={r} left="Without this version" right={v.effective > store.today ? `From ${day(on)}` : "With it"} /> : <p className="error-text small">{r.problems[0]}</p>)}</div>);
}

export async function tryPage(store: SharedStore, page: Page, v: Version, on: string, clientId: string, report: string, files: boolean): Promise<TryResult> {
  return postForm(`/api/shared/try?files=${files}`, { client: await clientArg(store, clientId), report, on, trial: JSON.stringify({ [page.id]: v.v }), doc: store.sent ? JSON.stringify(store.sent) : undefined });
}
/** A client id, or their details when some were filled in here. */
export async function clientArg(store: SharedStore, id: string): Promise<string> {
  if (!Object.keys(store.details).length) return id;
  const c = await getJson(`/api/clients/${encodeURIComponent(id)}`), d = store.details[c.id]; // the id may be one of their portfolios'
  return d ? JSON.stringify(forPortfolio({ ...c, ...d }, c.portfolio?.id)) : id;
}

function StartDate({ value, set, page, today, withdrawn }: { withdrawn: boolean; value: string; set: (v: string) => void; page: Page; today: string }) {
  const n = value ? daysBetween(today, value) : -1;
  const others = scheduled(page, today);
  const earlier = others.filter((v) => v.effective < value).pop(), later = others.find((v) => v.effective > value);
  return (
    <div className="sp-field"><label>Starts on <input type="date" min={today} value={value} onChange={(e) => set(e.target.value)} /></label>
      <small className={n < 0 ? "error-text" : "muted"}>{n < 0 ? "Choose today or a later day." : n === 0 ? "Starts today: decks that go out from today use it." : withdrawn ? `Decks that go out on or after ${day(value)} leave it out.` : `Decks that go out on or after ${day(value)} use it, whatever period they cover.`}
        {earlier && ` It builds on “${earlier.note || "the change"}”, which starts ${day(earlier.effective)}.`}
      </small>{later && <small className="sp-amber">It only lasts until {day(later.effective)}, when “{later.note || "another change"}” takes over. To keep it after that, start it later or change that one too.</small>}</div>
  );
}

type Form = { text: string; audience: Audience; design: string; color: string; footer: string; withdrawn: boolean };
function CoverForm({ form, set, store, live, until }: { until: string; form: Form; set: (p: Partial<Form>) => void; store: SharedStore; live: Version | null }) {
  return (
    <div className="sp-coverform">
      <div>
        <fieldset><legend>Layout</legend>{Object.entries(store.designs).map(([k, l]) => <label key={k} className="inline"><input type="radio" name="design" checked={form.design === k} onChange={() => set({ design: k })} /> {l}</label>)}</fieldset>
        <label className="sp-field">Colour <input type="color" value={form.color} onChange={(e) => set({ color: e.target.value })} /></label>
        <label className="sp-field">Line at the bottom <input value={form.footer} onChange={(e) => set({ footer: e.target.value })} placeholder="none" /></label>
        <p className="muted small">The report's name, title, client and date come from each report.</p>
      </div>
      <div className="sp-cols">{live && <div><h4>{until}</h4><CoverThumb v={live} /></div>}<div><h4>New</h4><CoverThumb v={form} /></div></div>
    </div>
  );
}

function DisclosureForm({ form, set, store, live, names }: { form: Form; set: (p: Partial<Form>) => void; store: SharedStore; live: Version | null; names: Record<string, string> }) {
  return (<>
    {live && <label className="inline"><input type="checkbox" checked={form.withdrawn} onChange={(e) => set({ withdrawn: e.target.checked })} /> Stop using this disclosure from the start date</label>}
    {!form.withdrawn && <>
      <label className="sp-field">Wording <textarea rows={5} value={form.text} onChange={(e) => set({ text: e.target.value })} placeholder="The text clients will read" /></label>
      {live && form.text !== live.text && <p className="sp-text small"><Words a={live.text ?? ""} b={form.text} /></p>}
      <AudiencePick value={form.audience} set={(audience) => set({ audience })} store={store} names={names} />
    </>}
  </>);
}

export function AudiencePick({ value, set, store, names, title = "Who gets it", clientOnly = false }: { value: Audience; set: (a: Audience) => void; store: SharedStore; names: Record<string, string>; title?: string; clientOnly?: boolean }) {
  const mode = value.clients ? "named" : value.rules ? "rules" : "all";
  const [count, setCount] = useState<{ clients: number; unknown: number } | null>(null);
  const [picked, setPicked] = useState<Record<string, string>>({});
  const key = JSON.stringify(value);
  useEffect(() => {
    let live = true;
    postJson("/api/shared/count", { audience: value, details: store.details }).then((r) => { if (live) setCount(r); }).catch(() => {});
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const rule = (f: string) => value.rules?.find((r) => r.field === f)?.in ?? [];
  const toggle = (f: string, v: string) => {
    const cur = rule(f), n = cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v];
    set({ rules: [...(value.rules ?? []).filter((r) => r.field !== f), ...(n.length ? [{ field: f, in: n }] : [])] });
  };
  const all = { ...names, ...picked };
  return (
    <fieldset className="sp-aud"><legend>{title}</legend>
      <div className="row">
        {([["all", "Every client"], ["rules", "Clients that match"], ["named", "Only named clients"]] as const).map(([k, l]) => (
          <label key={k} className="inline"><input type="radio" name={`aud-${title}`} checked={mode === k} onChange={() => set(k === "all" ? {} : k === "rules" ? { rules: [] } : { clients: [] })} /> {l}</label>))}
      </div>
      {mode === "rules" && <div className="sp-rules">{Object.entries(store.fields).filter(([, f]) => !clientOnly || f.about === "client").map(([k, f]) => (
        <div key={k}><span>{f.label}</span><span className="chips">{f.values.map((v) => <button key={v} type="button" className={`chip ${rule(k).includes(v) ? "on" : ""}`} aria-pressed={rule(k).includes(v)} onClick={() => toggle(k, v)}>{v}</button>)}</span></div>
      ))}</div>}
      {mode === "named" && <div className="row">{(value.clients ?? []).map((id) => <span key={id} className="chip on">{all[id] ?? id} <button type="button" className="link" aria-label={`Remove ${all[id] ?? id}`} onClick={() => set({ clients: value.clients!.filter((x) => x !== id) })}>×</button></span>)}
        <ClientSearch label="Add a client" value={null} placeholder="Add a client" onPick={(c) => { setPicked({ ...picked, [c.id]: c.name }); if (!value.clients!.includes(c.id)) set({ clients: [...value.clients!, c.id] }); }} /></div>}
      {count && audienceChosen(value) && <p className="small"><b>{audienceText(value, store.fields, all)}</b>: {plural(count.clients, "client")}{count.unknown > 0 && <span className="muted">, and {count.unknown} whose details aren't filled in</span>}</p>}
    </fieldset>
  );
}

