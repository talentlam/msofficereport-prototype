/** Release: the same path for a new report and for a change to one that clients already get:
 *  who gets it, try it on their decks, choose the day it starts. One client or five thousand. */
import { useEffect, useState } from "react";
import { getJson, Json, postForm, postJson } from "./api";
import { ClientSearch, Path, Reach, TryIt } from "./SharedParts";
import { unfilled } from "./connectModel";
import { useBindingIndex } from "./lookups";
import { AudiencePick, clientArg } from "./SharedArea";
import { Audience, audienceChosen, type Client, day, daysBetween, Impact, Origin, plural, Release, suggestStart } from "./sharedModel";
import { keepVersion, SharedStore } from "./useShared";
import { portfoliosOf } from "./portfolioModel";
import { names as listed, offTitles, pagesOf, standardOf } from "./pagesModel";

export function ReleaseStep({ origin, edited, template, manifest, payload, bindings, dataWb, store, versions, onReleased, takeBack, go, baseline, just }: { origin: Origin; edited: boolean; template: File; manifest: Json; payload: Json; bindings: string; dataWb: File | null;
  store: SharedStore; versions: Release[]; onReleased: (r: Release, o: Origin) => void; takeBack: (v: number) => void; baseline: { template: File | null; manifest: string; bindings: string } | null; just: Release | null; go: (step: string) => void }) {
  const isNew = origin.kind === "new";
  const pages = pagesOf(manifest), base = standardOf(origin);
  const had = new Set(pagesOf(baseline ? JSON.parse(baseline.manifest) : manifest).map((p) => p.id));
  const added = isNew ? [] : pages.filter((p) => !p.fixed && !had.has(p.id));
  const { today } = store;
  const [aud, setAud] = useState<Audience>(origin.aud ?? { clients: [] });
  const [start, setStart] = useState(suggestStart(today));
  const [at, setAt] = useState("who");
  const [impact, setImpact] = useState<Impact | null>(null);
  const [tested, setTested] = useState<{ key: string; ok: boolean; decks: number; who: string[] } | null>(null);
  const [by, setBy] = useState("");
  const [note, setNote] = useState("");
  const [pilot, setPilot] = useState(false);
  const [rest, setRest] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [names, setNames] = useState<Record<string, string>>(origin.names ?? {});
  const [some, setSome] = useState(false); // a standard report changed for a few of its clients: they get a report of their own
  const fork = some && origin.kind === "standard";
  const picking = isNew || fork;
  const key = JSON.stringify([aud, some, start, manifest, bindings, template.name, template.size, template.lastModified]);
  const chosen = !picking || audienceChosen(aud);
  useEffect(() => {
    if (!chosen || !store.ready || !start) { setImpact(null); return; }
    let live = true;
    const t = setTimeout(() => postJson("/api/shared/impact", { on: start, doc: store.sent, details: store.details, manifest, ...(isNew ? { audience: aud } : origin.slug ? { report: origin.slug, ...(fork ? { audience: aud } : {}) } : { audience: origin.aud, base }) })
      .then((r) => { if (live) { setImpact(r); setErr(null); } }).catch((e) => { if (live) setErr(String(e.message ?? e)); }), 200);
    return () => { live = false; clearTimeout(t); };
  }, [key, store.ready, store.doc, store.details]); // eslint-disable-line react-hooks/exhaustive-deps
  // a cover with one client's name typed on it, about to go to others
  const [typedCover, setTypedCover] = useState<string | null>(null);
  useEffect(() => {
    if (manifest.shared?.cover) { setTypedCover(null); return; }
    let live = true;
    postForm("/api/shared/detect", { template, manifest: JSON.stringify(manifest), doc: store.sent ? JSON.stringify(store.sent) : undefined })
      .then((r) => { if (live) { const c = r.cover?.fields?.client; setTypedCover(c && !c.includes("{{") ? c : null); } }).catch(() => {});
    return () => { live = false; };
  }, [template, manifest.shared?.cover]); // eslint-disable-line react-hooks/exhaustive-deps
  // nothing connected: the numbers on the slides are the ones typed in the deck, fine for one client but never for many
  const index = useBindingIndex(bindings);
  const examples = isNew ? unfilled(manifest, index).length : 0;
  const sameForAll = examples > 0 && !!impact && impact.clients > 1;
  const passed = !!tested && tested.key === key && tested.ok;
  const vno = fork ? 1 : Math.max(1, ...versions.map((v) => v.v)) + (isNew && !versions.length ? 0 : 1);
  const many = !!impact && impact.clients > 50;
  const steps = [
    { key: "who", title: "Who gets it", done: !!impact && impact.clients > 0 && (isNew || edited) && chosen && !sameForAll, note: impact ? `${plural(impact.clients, "client")}${impact.decks > impact.clients ? `, ${plural(impact.decks, "deck")}` : ""}` : "" },
    { key: "try", title: "Try it early", done: passed, note: passed ? `${plural(tested!.decks, "deck")} right` : "" },
    { key: "start", title: isNew ? "Start sending" : "Release", done: false, note: passed ? day(start) : "" },
  ];
  async function release() {
    const names = [...new Set(impact!.groups.flatMap((g) => g.sample.map((x) => x.client ?? x.name)))];
    const r: Release = { v: vno, effective: start, by: by.trim(), on: today, note, clients: impact!.clients, ...(many && pilot ? { pilot: { clients: tested!.who, until: rest } } : {}) };
    const own = fork || isNew;
    const name = fork ? `${origin.name} for ${impact!.clients === 1 ? names[0] : plural(impact!.clients, "client")}` : origin.name;
    const o: Origin = own ? { slug: null, name, kind: impact!.clients > 5 ? "standard" : "custom", clients: impact!.clients, who: names, aud,
      key: fork ? `${origin.slug}:${(aud.clients ?? []).join("+") || JSON.stringify(aud.rules)}` : origin.key } : origin;
    try { await keepVersion(`${o.key ?? o.slug ?? manifest.template}:${vno}`, { template, manifest, payload, bindings, data: dataWb }); } catch { /* private mode: the record is kept, the file is not */ }
    setAt("who"); setNote(""); setPilot(false); setSome(false);
    onReleased(r, o);
  }
  const list = versions.length > 0 && <div className="sp-coming"><h3>Versions</h3><ul>{[...versions].sort((a, b) => b.v - a.v).map((v) => <li key={v.v}><span className="sp-when"><b>{v.effective > today ? `Starts ${day(v.effective)}` : `Since ${day(v.effective)}`}</b></span>Version {v.v}
    <span className="muted small">{v.note ? `${v.note} · ` : ""}{plural(v.clients, "client")} · released by {v.by}{v.pilot ? ` · ${v.pilot.clients.length} first, the rest on ${day(v.pilot.until)}` : ""}</span>
    {v.effective > today && <button className="link small" onClick={() => takeBack(v.v)}>Take it back</button>}</li>)}</ul></div>;
  if (just && !edited) {
    const who = just.clients === 1 ? origin.who?.[0] ?? "1 client" : plural(just.clients, "client");
    return (<section className="card"><h2>Scheduled</h2>
      <p className="sp-big"><b>{just.pilot ? plural(just.pilot.clients.length, "client") : who}</b> {just.clients === 1 ? "gets" : "get"} {just.v === 1 ? <>“{origin.name}”</> : <>version {just.v} of “{origin.name}”</>} from <b>{day(just.effective)}</b>{just.pilot && <>, and everyone else from <b>{day(just.pilot.until)}</b></>}.</p>
      <ul className="sp-facts"><li>{base ? "Until then they keep the standard report." : just.v === 1 ? "Nothing goes out before then." : "Until then everyone keeps today's version."} You can take it back until that day.</li>
        {just.pilot && <li>First: {just.pilot.clients.slice(0, 4).join(", ")}{just.pilot.clients.length > 4 ? ` and ${just.pilot.clients.length - 4} more` : ""}.</li>}
        <li>Cover and disclosures keep themselves up to date. Any other change you make here goes out as version {just.v + 1}.</li></ul>
      {list}
      <p className="muted small">Prototype: releases are recorded in this browser and nothing is sent to clients.</p></section>);
  }
  return (
    <section className="card">
      <div className="card-head"><h2>{isNew ? "Start sending this report" : "Release the changes"}</h2></div>
      <div className="sp-change">
        <Path steps={steps} at={at} go={setAt} />
        {err && <p className="error-text">{err}</p>}
        {at === "who" && <div className="sp-step">
          {isNew ? <><p>Pick a few clients for a custom report, or describe who gets a standard one.</p><AudiencePick value={aud} set={setAud} store={store} names={names} title="Who receives it" clientOnly /><WhichPortfolios aud={aud} set={setAud} />{impact && impact.cannot_tell.count > 0 && <Reach impact={impact} what={impact.clients === 1 ? "receives this report" : "receive this report"} store={store} />}</>
            : <>
            {origin.kind === "standard" && edited && <fieldset className="sp-aud"><legend>Who should get your changes?</legend>
              <label className="inline"><input type="radio" name="scope" checked={!some} onChange={() => setSome(false)} /> Everyone who receives this report ({plural(origin.clients, "client")})</label>
              <label className="inline"><input type="radio" name="scope" checked={some} onChange={() => { setSome(true); setAud({ clients: [] }); }} /> Only some clients</label>
              {some && <><div className="row">{(aud.clients ?? []).map((id) => <span key={id} className="chip on">{names[id] ?? id} <button type="button" className="link" aria-label={`Remove ${names[id] ?? id}`} onClick={() => setAud({ clients: aud.clients!.filter((x) => x !== id) })}>×</button></span>)}
                <ClientSearch label="Add a client" value={null} report={origin.slug ?? undefined} placeholder="Add a client" onPick={(c) => { setNames({ ...names, [c.id]: c.name }); if (!aud.clients?.includes(c.id)) setAud({ clients: [...(aud.clients ?? []), c.id] }); }} /></div>
                <p className="small muted">They move to a custom report of their own. Later changes to the standard report won't reach them; covers and disclosures still will.</p></>}</fieldset>}
            {fork && !chosen ? null : impact ? <Reach impact={impact} what={edited ? (impact.clients === 1 ? "gets the new version" : "get the new version") : impact.clients === 1 ? "receives this report" : "receive this report"} store={store} /> : <p className="muted">Checking…</p>}</>}
          {!!impact?.off?.clients && <div className="sp-off"><b>{impact.clients === 1 ? "They have" : `${impact.off.clients.toLocaleString("en-US")} of these clients ${impact.off.clients === 1 ? "has" : "have"}`} pages switched off:</b> {listed(pages.filter((p) => impact.off!.pages[p.id]).map((p) => (impact.clients === 1 ? p.title : `${p.title} (${impact.off!.pages[p.id]})`)))}. Those pages stay off, so changes to them won't reach {impact.off.clients === 1 ? "that client" : "those clients"}; everything else will{added.length ? <>, including the new {added.length === 1 ? "page" : "pages"} <b>{listed(added.map((p) => p.title))}</b></> : ""}.</div>}
          {!!impact?.inserts?.length && <div className="sp-off"><b>{plural(impact.inserts.length, "client")} {impact.inserts.length === 1 ? "has" : "have"} pages of their own in this report.</b> They get your changes, and their pages stay as they are.
            <ul>{impact.inserts.slice(0, 20).map((x) => <li key={x.id}><b>{x.name}</b>: {listed(x.pages)}{x.lost.length > 0 && <>. <b>Look at {listed(x.lost)}</b>: the page {x.lost.length === 1 ? "it" : "they"} came after is gone, so {x.lost.length === 1 ? "it comes" : "they come"} last</>}{x.waiting.length > 0 && <>. Held back: {listed(x.waiting)} still {x.waiting.length === 1 ? "shows" : "show"} typed values</>}</li>)}</ul>{impact.inserts.length > 20 && <p className="small">and {impact.inserts.length - 20} more</p>}</div>}
          {sameForAll && <div className="sp-warn"><b>Every client would get the same numbers.</b> {plural(examples, "part")} of this report still {examples === 1 ? "shows" : "show"} the values typed in the deck. <button className="link" onClick={() => go("template")}>Connect the data first</button></div>}
          {typedCover && impact && impact.clients > 1 && <div className="sp-warn"><b>Every one of these clients would see “{typedCover}” on the cover.</b> It's typed on this deck's own cover. <button className="link" onClick={() => go("template")}>Use a shared cover instead</button></div>}
          <div className="sp-field"><label>{isNew ? "First deck goes out on" : "The new version starts on"} <input type="date" min={today} value={start} onChange={(e) => setStart(e.target.value)} /></label>
            <small className="muted">{start && daysBetween(today, start) >= 0 ? isNew ? "The shared pages in force on that day are used." : `Until ${day(start)} everyone keeps today's version.` : "Choose today or a later day."}</small></div>
          <div className="row">{!isNew && !edited ? <><button onClick={() => go("template")}>Change the report</button><span className="muted small">There are no changes to release yet.</span></>
            : <button disabled={!impact || !impact.clients || sameForAll} onClick={() => setAt("try")}>{impact?.clients === 1 ? "Try it on their deck" : "Try it early"}</button>}</div>
        </div>}
        {at === "try" && impact && <div className="sp-step">
          <TryIt key={key} impact={impact} without={(off) => `without ${listed(offTitles(pages, off))}`} passed={passed} left="Today's version" right={isNew ? `First deck, ${day(start)}` : `From ${day(start)}`}
            tryOne={async (c, _r, files) => postForm(`/api/shared/try?files=${files}`, { client: await clientArg(store, c), on: start, base, ...(!isNew && baseline?.template ? { before_template: baseline.template, before_manifest: baseline.manifest, before_bindings: baseline.bindings || undefined } : {}), doc: store.sent ? JSON.stringify(store.sent) : undefined,
              template, manifest: JSON.stringify(manifest), payload: JSON.stringify(payload ?? {}), bindings: bindings || undefined, data: dataWb ?? undefined })}
            onDone={(r) => { setTested({ key, ok: r.ok, decks: r.decks, who: r.tested }); setRest(suggestStart(start)); }} />
          <div className="row"><button disabled={!passed} onClick={() => setAt("start")}>Looks right: choose the start</button>{!passed && <span className="muted small">This opens once the test decks come out right.</span>}</div>
        </div>}
        {at === "start" && impact && <div className="sp-step">
          <p className="sp-big">From <b>{day(start)}</b>, <b>{impact.clients === 1 ? impact.groups[0].sample[0].client ?? impact.groups[0].sample[0].name : plural(impact.clients, "client")}</b> {impact.clients === 1 ? "gets" : "get"} {isNew ? <>“{origin.name}”</> : fork ? <>their own “{origin.name}”</> : <>version {vno} of “{origin.name}”</>}.</p>
          {many && <fieldset className="sp-aud"><legend>How it starts</legend>
            <label className="inline"><input type="radio" name="pilot" checked={!pilot} onChange={() => setPilot(false)} /> Everyone on {day(start)}</label>
            <label className="inline"><input type="radio" name="pilot" checked={pilot} onChange={() => setPilot(true)} /> The {plural(tested?.who.length ?? 0, "client")} you tested first, everyone else on <input type="date" min={start} value={rest} onChange={(e) => { setRest(e.target.value); setPilot(true); }} /></label></fieldset>}
          <label className="sp-field">What changed <input value={note} onChange={(e) => setNote(e.target.value)} placeholder={isNew ? "optional" : "e.g. New performance chart"} /></label>
          <label className="sp-field">{isNew ? "Started by" : "Released by"} <input value={by} onChange={(e) => setBy(e.target.value)} placeholder="Your name" /></label>
          <div className="row"><button className="good" disabled={!by.trim()} onClick={release}>{isNew ? "Start sending" : "Release"} on {day(start)}</button></div>
        </div>}
      </div>
      {list}
      <p className="muted small">Prototype: releases are recorded in this browser and nothing is sent to clients.</p>
    </section>
  );
}

/** For a named client with several portfolios: which of them get this report. All, unless someone says otherwise. */
function WhichPortfolios({ aud, set }: { aud: Audience; set: (a: Audience) => void }) {
  const [known, setKnown] = useState<Record<string, Client>>({});
  const ids = (aud.clients ?? []).slice(0, 20), key = ids.join();
  useEffect(() => {
    let live = true;
    for (const id of ids) if (!known[id]) getJson(`/api/clients/${encodeURIComponent(id)}`).then((c) => { if (live) setKnown((k) => ({ ...k, [id]: c })); }).catch(() => {});
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return <>{ids.map((id) => known[id]).filter((c) => portfoliosOf(c).length).map((c) => {
    const all = portfoliosOf(c).map((p) => p.id), on = aud.portfolios?.[c.id] ?? all;
    const put = (x: string[]) => set({ ...aud, portfolios: { ...aud.portfolios, [c.id]: x } });
    return (<fieldset key={c.id} className="sp-aud mp-which"><legend>Which of {c.name}'s portfolios</legend>
      <div className="row small"><span>{on.length} of {all.length}, one deck for each</span><button type="button" className="link" onClick={() => put(on.length === all.length ? [] : all)}>{on.length === all.length ? "Clear" : "All of them"}</button></div>
      <div className="mp-checks">{portfoliosOf(c).map((p) => <label key={p.id}><input type="checkbox" checked={on.includes(p.id)} onChange={() => put(on.includes(p.id) ? on.filter((x) => x !== p.id) : [...on, p.id])} /> {p.name} <span className="muted small">{p.kind}</span></label>)}</div></fieldset>); })}</>;
}
