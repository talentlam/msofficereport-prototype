/** Shared pages as seen from one report: the bar that says who gets it, the card on the Template step, the strip on Data. */
import { useEffect, useState } from "react";
import { getJson, Json, postForm, postJson } from "./api";
import { Badge } from "./components";
import { ClientSearch } from "./SharedParts";
import { CoverThumb } from "./SharedArea";
import { type CoverLine, OwnThumb, UploadCover } from "./OwnCover";
import { portfoliosOf } from "./portfolioModel";
import { Client, day, inForce, Origin, plural, Release, scheduled, suggestStart } from "./sharedModel";
import type { SharedStore, Viewer } from "./useShared";
import { ClientPages } from "./ClientPages";
import { difference, standardOf, type ReportPage } from "./pagesModel";

export type Resolved = { on: string; cover: { id: string; name: string; owner?: string; v?: number; effective?: string; missing?: boolean } | null;
  disclosures: { id: string; name: string; owner: string; why: string; text: string; effective: string }[]; left_out: { id: string; name: string; why: string }[]; unknown: { id: string; name: string; why: string }[] };

export function useResolved(manifest: Json, store: SharedStore, viewer: Viewer, report?: string): Resolved | null {
  const [r, setR] = useState<Resolved | null>(null);
  const key = JSON.stringify([manifest?.shared, manifest?.slots?.length, viewer.client, viewer.on, report]);
  useEffect(() => {
    if (!manifest?.shared || !store.ready) { setR(null); return; }
    let live = true;
    postJson("/api/shared/resolve", { manifest, report, client: viewer.client, on: viewer.on, doc: store.sent }).then((x) => { if (live) setR(x); }).catch(() => { if (live) setR(null); });
    return () => { live = false; };
  }, [key, store.doc, store.ready]); // eslint-disable-line react-hooks/exhaustive-deps
  return r;
}

/** Always in view while working on a report: what it is, who gets it, and whose deck (on which day) the previews show. */
export function ReportBar({ origin, edited, store, viewer, setClient, setOn, release, versions, goRelease, openVersion, leave, seeClients, toClient, pages, setMine }: { toClient: (id: string) => void; origin: Origin; edited: boolean; store: SharedStore; viewer: Viewer;
  setClient: (c: Client) => void; setOn: (d: string) => void; release: boolean; versions: Release[]; goRelease: () => void; openVersion: (v: number) => void; leave: () => void; seeClients: (key: string) => void; pages: ReportPage[]; setMine: (d: Partial<Client>) => void }) {
  const [picking, setPicking] = useState(false);
  const std = standardOf(origin), c = viewer.client, whole = viewer.whole ?? c, all = portfoliosOf(whole);
  const off = (std && c?.off?.[std]) || [], inserts = (std && c?.inserts?.[std]) || [], diff = difference(pages, off, inserts);
  const here = all.filter((p) => std && (whole?.each?.[p.id]?.reports ?? whole?.reports ?? []).includes(std)); // the portfolios that get it, first
  const next = versions.filter((v) => v.effective > store.today).sort((a, b) => (a.effective < b.effective ? -1 : 1))[0];
  const own = origin.kind === "new" && origin.aud?.clients?.length === 1 ? origin.names?.[origin.aud.clients[0]] : undefined; // put together for one client
  const kind = own ? "Custom report" : origin.kind === "new" ? "New report" : origin.kind === "custom" ? "Custom report" : "Standard report";
  const who = origin.kind === "new" ? (own ? `for ${own}, who doesn't receive it yet` : "nobody receives it yet") : origin.clients === 1 ? `only ${origin.who?.[0] ?? "1 client"} receives it` : `${plural(origin.clients, "client")} receive it`;
  return (
    <section className="card sp-bar" aria-label="This report">
      <div><b>{origin.name}</b> <Badge tone={origin.kind === "standard" ? "info" : "neutral"}>{kind}</Badge> {origin.slug && origin.clients > 0 ? <button className="link" title="See who they are" onClick={() => seeClients(origin.slug!)}>{who}</button> : <span>{who}</span>}
        {edited && origin.kind !== "new" && <span className="muted small"> · your changes are a draft; clients keep today's version until you release them</span>}
        {next && <span className="small"> · version {next.v} starts {day(next.effective)} <button className="link" onClick={() => openVersion(next.v)}>open it</button></span>} <button className="link small" onClick={leave}>Switch report</button></div>
      {!release && <div className="row small">
        <span>Preview for</span><ClientSearch label="Preview for" value={viewer.client} onPick={setClient} report={origin.slug ?? undefined} />
        {all.length > 0 && <select aria-label="Portfolio" value={c?.portfolio?.id} onChange={(e) => setClient({ ...whole!, portfolio: all.find((p) => p.id === e.target.value) })}>
          {here.length > 0 && here.length < all.length ? <><optgroup label="Get this report">{here.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup><optgroup label="Their other portfolios">{all.filter((p) => !here.includes(p)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup></>
            : all.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}
        <label className="inline">going out on <input type="date" aria-label="Going out on" value={viewer.on} onChange={(e) => e.target.value && setOn(e.target.value)} /></label>
        <button className={edited || origin.kind === "new" ? "" : "secondary"} onClick={goRelease}>{own ? "Start sending it" : origin.kind === "new" ? "Choose who receives it" : edited ? "Release the changes" : "Who gets it"}</button>
        {std && c && <span>{diff ? <b>{diff.replace(/^./, (x) => x.toUpperCase())}</b> : "All pages"} <button className="link small" aria-expanded={picking} onClick={() => setPicking(!picking)}>{picking ? "Done" : "Change pages"}</button> <button className="link small" onClick={() => toClient(c.id)}>Their settings</button></span>}
      </div>}
      {!release && picking && std && c && whole && <>{all.length > 0 && <p className="small">These pages are for all of {c.name}'s portfolios.</p>}
        <ClientPages client={c.portfolio?.id ?? c.id} report={std} pages={pages} off={whole.off?.[std] ?? []} inserts={whole.inserts?.[std] ?? []} who={c.name} many={here.length} set={(d) => setMine({ ...(d.off && { off: { ...whole.off, [std]: d.off } }), ...(d.inserts && { inserts: { ...whole.inserts, [std]: d.inserts } }) })} /></>}
    </section>
  );
}

type Found = { cover: { uploaded?: boolean; slide: number; slide_id: number; fields: Record<string, string>; not_carried: string[] } | null; contents: { slide: number; slide_id: number; automatic: boolean } | null;
  disclosures: Legal | null; notices: Legal[]; shows: string[] };
/** A page of legal wording: at the front, at the back or anywhere between. */
type Legal = { slide: number; slide_id: number; slot: string | null; shape_id: number | null; title: string; own: { text: string; match: string | null; score: number }[] };

const hasToken = (x?: string) => !!x && x.includes("{{");
/** A cover's typed client name and date would be the same for everybody: they become placeholders that fill in per client. */
function fillIn(f: Record<string, string>): Record<string, string> {
  const out = { ...f };
  if (!hasToken(f.client)) out.client = `${f.client?.match(/^(prepared for|presented to|for)\b/i)?.[0] ?? "Prepared for"} {{client.name}}`;
  if (!hasToken(f.date)) out.date = `${f.date?.match(/^(for the period ending|period ending|quarter ended|as of)\b/i)?.[0] ?? "Period ending"} {{period.end|date:%B %d, %Y}}`;
  return out;
}
const COVER_DATA = ["client.name", "period.end"];

/** On the Template step: which slides come from the shared pages, and an offer to use them for a deck that has its own. */
export function SharedCard({ manifest, setManifest, file, store, viewer, resolved, openPage, editTemplate, payload, size }: { size?: [number, number]; payload: Json; manifest: Json; setManifest: (m: Json) => void; file: File | null; store: SharedStore; viewer: Viewer;
  resolved: Resolved | null; openPage: (id: string) => void; editTemplate: (label: string, ops: Json[], extra?: Json) => Promise<boolean> }) {
  const [found, setFound] = useState<Found | null>(null);
  const [picking, setPicking] = useState(false);
  const [why, setWhy] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    if (!file || !store.ready) return;
    let live = true;
    postForm("/api/shared/detect", { template: file, manifest: JSON.stringify(manifest), doc: store.sent ? JSON.stringify(store.sent) : undefined }).then((r) => { if (live) setFound(r); }).catch(() => {});
    return () => { live = false; };
  }, [file, store.ready]); // eslint-disable-line react-hooks/exhaustive-deps
  const sp = manifest.shared ?? {};
  const covers = store.doc.pages.filter((p) => p.kind === "cover" && inForce(p, viewer.on));
  const typed = found?.cover?.fields ?? {};
  // a shared cover needs the client's name and the period: they join the data the report asks for, with a value to preview
  const withCover = (m: Json, id: string) => ({ ...m, tokens: [...new Set([...(m.tokens ?? []), ...COVER_DATA])].sort(),
    shared: { ...(m.shared ?? {}), cover: m.shared?.cover ? { ...m.shared.cover, page: id } : { page: id, slide_id: found!.cover!.slide_id, fields: { title: titleOf(m.template), ...fillIn(typed) } } } });
  const seed = () => ({ ...(payload?.client?.name ? {} : { "client.name": viewer.client?.name ?? (hasToken(typed.client) ? "" : typed.client?.replace(/^(prepared for|presented to|for)[:\s]+/i, "")) ?? "" }), ...(payload?.period?.end ? {} : { "period.end": "2026-09-30" }) });
  const put = (patch: Json) => { const x = { ...sp, ...patch }; setManifest({ ...manifest, shared: x.cover || x.disclosures ? x : null }); };
  const takeCover = async (id: string) => { setManifest(withCover(manifest, id)); await editTemplate("The cover is now a shared page", [], { seed: seed() }); };
  const useOwn = async (cover: File, lines: { line: CoverLine; pick: { start: number; end: number; text: string } }[]) => {
    const at = sp.cover?.slide_id ?? found?.cover?.slide_id, all = lines.map((x) => x.pick.text).join(" ");
    const want: [string, string][] = [["client.name", viewer.client?.name ?? "Client name"], ["portfolio.name", "Global Balanced Portfolio"], ["period.end", "2026-09-30"]];
    const ok = await editTemplate("This report has its own cover", [{ op: "own_cover" }, ...lines.map(({ line, pick }) => ({ op: "replace_range", slide_id: at, shape_id: line.shape_id, frame: line.frame, para: line.para, ...pick }))],
      { cover, seed: Object.fromEntries(want.filter(([k]) => all.includes(`{{${k}`) && k.split(".").reduce((v: Json, x) => v?.[x], payload) == null)) });
    if (ok) setPicking(false);
    return ok;
  };
  const useShared = async (what: { cover?: string; disclosures?: Legal | null }) => {
    const d = what.disclosures;
    let m = what.cover && found?.cover ? withCover(manifest, what.cover) : manifest;
    if (!d) { if (what.cover) await takeCover(what.cover); return; }
    m = { ...m, shared: { ...(m.shared ?? {}), disclosures: { slot: d.slot ?? "disclosures" } } };
    const label = what.cover && found?.cover ? "The cover and disclosures are now shared pages" : "The disclosures are now shared pages";
    if (d.slot) { setManifest(m); await editTemplate(label, [], what.cover ? { seed: seed() } : {}); return; }
    await editTemplate(label, [{ op: "make_component", slide_id: d.slide_id, shape_id: d.shape_id, slot_id: "disclosures" }], { manifest: m, ...(what.cover ? { seed: seed() } : {}) });
  };
  const draftFor = (text: string) => store.doc.pages.find((p) => p.versions.some((v) => v.text === text));
  const propose = async (text: string) => store.change({ op: "new_page", kind: "disclosure", name: "Additional information", text, effective: suggestStart(store.today), note: `From “${manifest.template}”`, audience: { clients: viewer.client ? [viewer.client.id] : [] } });
  const offer = !dismissed && found && ((found.cover && !found.cover.uploaded && !sp.cover) || (found.disclosures && !sp.disclosures));
  const ownCover = found?.cover && !found.cover.uploaded; // one that came with the deck; an uploaded one was chosen on purpose
  const extra = found?.disclosures?.own.filter((o) => !o.match) ?? [];
  const cover = sp.cover && store.doc.pages.find((p) => p.id === sp.cover.page);
  const slideNo = (id: number) => (manifest.slides ?? []).findIndex((s: Json) => s.slide_id === id) + 1;
  const discSlide = sp.disclosures && manifest.slots.find((s: Json) => s.id === sp.disclosures.slot)?.locator.slide_id;
  const pageCount = (manifest.slides ?? []).length, discAt = discSlide ? slideNo(discSlide) : 0;
  const move = (id: number, to: number) => editTemplate(`The disclosures are now ${to === 1 ? "at the front, after the cover" : "at the back"}`, [{ op: "move_slide", slide_id: id, to }]);
  if (!manifest.shared && (!found || !store.doc.pages.length)) return null; // no shared pages here yet: nothing to choose between
  return (
    <section className="card sp-card">
      <div className="card-head"><h2>Shared pages</h2><span className="muted small"><Badge tone="info">Shared</Badge> pages are kept once for every report. Everything else is only in this report.</span></div>
      {offer && <div className="sp-offer">
        <p><b>This deck has its own {[ownCover && !sp.cover && "cover", found!.disclosures && !sp.disclosures && "disclosures"].filter(Boolean).join(" and ")}.</b> Use the shared ones and they stay up to date by themselves, for every client.</p>
        {ownCover && !sp.cover && typed.client && !hasToken(typed.client) && <p className="small">“{typed.client}” is typed on this cover. On the shared one, each client sees their own name and period.</p>}
        <div className="row"><button onClick={() => void useShared({ cover: ownCover && !sp.cover ? covers[0]?.id : undefined, disclosures: sp.disclosures ? null : found!.disclosures })}>Use the shared ones</button>
          <button className="secondary" onClick={() => setDismissed(true)}>Keep this deck's own</button></div>
      </div>}
      {extra.length > 0 && found?.disclosures && !dismissed && <div className="sp-warn sp-extra"><b>{plural(extra.length, "paragraph")} in this deck {extra.length === 1 ? "isn't" : "aren't"} in the shared disclosures.</b> With the shared ones {extra.length === 1 ? "it is" : "they are"} left out, unless you keep {extra.length === 1 ? "it" : "them"} as a disclosure for {viewer.client?.name ?? "the clients you choose"}.
        <ul>{extra.map((x) => { const d = draftFor(x.text); return <li key={x.text}><span>“{x.text}”</span>{d ? <span>Kept as a draft. <button className="link" onClick={() => openPage(d.id)}>Choose who gets it and approve it</button></span> : <button className="secondary small" onClick={() => void propose(x.text)}>Keep it</button>}</li>; })}</ul></div>}
      <table className="sp-rows"><tbody>
        <tr><th>Cover</th><td>{cover ? <><b>{cover.name}</b> <Badge tone="info">Shared</Badge> <span className="muted small">{cover.owner} keeps it up to date</span>{scheduled(cover, viewer.on)[0] && <span className="small muted"> changes {day(scheduled(cover, viewer.on)[0].effective)}</span>}</> : found?.cover ? <><b>This report's own cover</b> <Badge>Only in this report</Badge></> : "None found"}</td>
          <td className="small muted">{cover ? `slide ${slideNo(sp.cover.slide_id)}` : found?.cover ? `slide ${found.cover.slide}` : ""}</td>
          <td>{(cover || found?.cover) && <button className="link" onClick={() => setPicking(!picking)}>{picking ? "Close" : "Change"}</button>}</td></tr>
        {picking && <tr><td colSpan={4}>
          <section className="sp-choice" aria-label="Shared covers"><h3>Shared covers <Badge tone="info">Used by many reports</Badge></h3><p className="muted small">Brand keeps these up to date. A change to one reaches every report that uses it.</p>
            <div className="sp-covers">{covers.map((p) => <button key={p.id} className={`sp-cover ${sp.cover?.page === p.id ? "on" : ""}`} aria-pressed={sp.cover?.page === p.id} onClick={() => { void takeCover(p.id); setPicking(false); }}><CoverThumb v={inForce(p, viewer.on)!} width={520} lines={sample(sp.cover?.fields ?? (found?.cover ? fillIn(typed) : undefined), viewer.client)} /><b>{p.name}{sp.cover?.page === p.id && <span className="sp-now"> In use</span>}</b><small>{p.about}</small></button>)}</div></section>
          <section className="sp-choice" aria-label="This report's own cover"><h3>This report's own cover <Badge>Only in this report</Badge></h3><p className="muted small">You keep it up to date. Changes to the shared covers don't reach it.</p>
            <div className="sp-ownrow">
              {found?.cover && <button className={`sp-cover ${sp.cover ? "" : "on"}`} aria-pressed={!sp.cover} onClick={() => { put({ cover: null }); setPicking(false); }}><OwnThumb file={file} values={{ client: { ...payload?.client, name: viewer.client?.name ?? payload?.client?.name ?? "Client name" }, portfolio: payload?.portfolio ?? { name: "Portfolio name" }, period: payload?.period ?? { end: "2026-12-31" } }} /><b>{found.cover.uploaded ? "The cover you uploaded" : "The cover in this deck"}{!sp.cover && <span className="sp-now"> In use</span>}</b><small>Edit it on slide {slideNo(sp.cover?.slide_id ?? found.cover.slide_id)}, like any other slide</small></button>}
              <UploadCover size={size} again={!!found?.cover?.uploaded} client={viewer.client?.name ?? "Each client"} show={(t) => sample({ t }, viewer.client)!.t} use={useOwn} /></div></section></td></tr>}
        {!cover && found?.cover && !picking && <tr className="sp-sub"><td /><td colSpan={3} className="small">Edit it on slide {found.cover.slide} below, or choose <b>Change</b> to upload a slide from PowerPoint or use a shared cover.</td></tr>}
        {cover && !picking && <tr className="sp-sub"><td /><td colSpan={3} className="small">The client's name and the period fill in by themselves. Title: <select aria-label="Title on the cover" value={hasToken(sp.cover.fields?.title) ? "each" : "same"} onChange={(e) => {
          const title = e.target.value === "each" ? "{{portfolio.name}}" : hasToken(typed.title) ? titleOf(manifest.template) : typed.title || titleOf(manifest.template);
          setManifest({ ...manifest, tokens: [...new Set([...(manifest.tokens ?? []), ...(e.target.value === "each" ? ["portfolio.name"] : [])])].sort(), shared: { ...sp, cover: { ...sp.cover, fields: { ...sp.cover.fields, title } } } });
          if (e.target.value === "each" && !payload?.portfolio?.name) void editTemplate("Each client's portfolio name is the title", [], { seed: { "portfolio.name": "Global Balanced Portfolio" } });
        }}><option value="each">each client's portfolio name</option><option value="same">“{hasToken(sp.cover.fields?.title) ? (hasToken(typed.title) || !typed.title ? titleOf(manifest.template) : typed.title) : sp.cover.fields?.title}” for everyone</option></select></td></tr>}
        <tr><th>Contents</th><td>{found?.contents ? found.contents.automatic ? <>Made from this report's sections <Badge>Automatic</Badge></> : "Typed by hand in this deck" : "None"}</td><td className="small muted">{found?.contents ? `slide ${found.contents.slide}` : ""}</td><td /></tr>
        <tr><th>Disclosures</th><td>{sp.disclosures ? <>{resolved ? <b>{plural(resolved.disclosures.length, "statement")} for {viewer.client?.name ?? "any client"}</b> : "…"} <Badge tone="info">Shared</Badge> <span className="muted small">Compliance keeps them up to date</span>
          {resolved && resolved.unknown.length > 0 && <span className="small sp-amber"> {`${resolved.unknown.length} more`} may apply: {viewer.client ? resolved.unknown[0].why : "choose a client above"}</span>}</> : found?.disclosures ? <><b>This report's own</b> <Badge>Only in this report</Badge></> : "None found"}</td>
          <td className="small muted">{sp.disclosures ? `slide ${slideNo(discSlide)}` : found?.disclosures ? `slide ${found.disclosures.slide}` : ""}</td>
          <td>{sp.disclosures ? <><button className="link" onClick={() => setWhy(!why)}>{why ? "Close" : "See which and why"}</button> <button className="link" onClick={() => put({ disclosures: null })}>Use this report's own</button></>
            : found?.disclosures ? <button className="link" onClick={() => void useShared({ disclosures: found.disclosures })}>Use the shared disclosures</button> : null}</td></tr>
        {sp.disclosures && !why && <tr className="sp-sub"><td /><td colSpan={3} className="small">Where: <select aria-label="Where the disclosures go" value={discAt === 2 ? "front" : discAt === pageCount ? "back" : ""} onChange={(e) => void move(discSlide, e.target.value === "front" ? 1 : pageCount)}>
          {discAt !== 2 && discAt !== pageCount && <option value="">on slide {discAt}</option>}<option value="front">at the front, after the cover</option><option value="back">at the back, last</option></select></td></tr>}
        {(found?.notices ?? []).map((n) => <tr key={n.slide_id}><th className="sp-also">{n.slide <= 3 ? "Also at the front" : "Also legal wording"}</th>
          <td><b>{n.title.length > 44 ? `${n.title.slice(0, 42)}…` : n.title}</b> <Badge>Only in this report</Badge><div className="muted small">Stays as typed, the same for every client.</div></td><td className="small muted">slide {n.slide}</td>
          <td>{!sp.disclosures && <button className="link" onClick={() => void useShared({ disclosures: n })}>Use the shared ones here</button>} <button className="link" aria-label={`Take out slide ${n.slide}, ${n.title}`} onClick={() => void editTemplate(`Took out slide ${n.slide}, “${n.title}”. Ctrl+Z brings it back`, [{ op: "remove_slide", slide_id: n.slide_id }])}>Take this page out</button></td></tr>)}
        {why && resolved && sp.disclosures && <tr><td colSpan={4}><WhyList r={resolved} openPage={openPage} /></td></tr>}
      </tbody></table>
    </section>
  );
}

const titleOf = (x: string) => { const t = x.replace(/[-_]+/g, " ").trim(); return t.charAt(0).toUpperCase() + t.slice(1); };

function sample(f: Record<string, string> | undefined, c: Client | null): Record<string, string> | undefined {
  if (!f) return undefined;
  const words = (s: string) => s.replace(/\{\{\s*client\.name[^}]*\}\}/g, c?.name ?? "Client name").replace(/\{\{\s*portfolio\.name[^}]*\}\}/g, "Portfolio name")
    .replace(/\{\{[^}|]*\|date[^}]*\}\}/g, "31 December 2026").replace(/\{\{\s*([\w.]+)[^}]*\}\}/g, (_, p: string) => p.split(".").join(" "));
  return Object.fromEntries(Object.entries(f).map(([k, v]) => [k, words(v)]));
}

export function WhyList({ r, openPage }: { r: Resolved; openPage?: (id: string) => void }) {
  const name = (d: { id: string; name: string }) => openPage ? <button className="link" onClick={() => openPage(d.id)}>{d.name}</button> : <b>{d.name}</b>;
  return (
    <div className="sp-why">
      <ul>{r.disclosures.map((d) => <li key={d.id}><i className="yes">✓</i>{name(d)}<span className="muted small">{d.why}</span></li>)}
        {r.unknown.map((d) => <li key={d.id}><i className="maybe">?</i>{name(d)}<span className="sp-amber small">{d.why}</span></li>)}</ul>
      {r.left_out.length > 0 && <details className="small"><summary>{plural(r.left_out.length, "statement")} left out</summary><ul>{r.left_out.map((d) => <li key={d.id}><i>–</i>{name(d)}<span className="muted small">{d.why}</span></li>)}</ul></details>}
    </div>
  );
}

/** On the Data step: what needs no data because the shared pages fill it, and which client details the rules need. */
export function SharedStrip({ manifest, viewer, resolved, store, setDetail }: { manifest: Json; viewer: Viewer; resolved: Resolved | null; store: SharedStore; setDetail: (d: Partial<Client>) => void }) {
  if (!manifest.shared) return null;
  const toc = manifest.slots.some((s: Json) => s.type === "toc");
  const parts = [manifest.shared.cover && "cover", toc && "contents", manifest.shared.disclosures && "disclosures"].filter(Boolean) as string[];
  const c = viewer.client;
  return (
    <section className="card sp-strip">
      <p><b>Nothing to send for the {parts.join(", ").replace(/, ([^,]*)$/, " and $1")}.</b> The shared pages fill them{manifest.shared.disclosures && <>; which disclosures apply depends on the client's details</>}.</p>
      {manifest.shared.disclosures && (c ? <ClientDetails c={c} store={store} set={setDetail} note={resolved ? `${plural(resolved.disclosures.length, "disclosure")} apply` + (resolved.unknown.length ? `, ${resolved.unknown.length} can't be decided yet` : "") : ""} />
        : <p className="small muted">Choose a client at the top to see which apply.</p>)}
    </section>
  );
}

/** The three facts about a client that decide their disclosures. */
export function ClientDetails({ c, store, set, note }: { c: Client; store: SharedStore; set: (d: Partial<Client>) => void; note?: string }) {
  const f = store.fields;
  if (!f.region) return null;
  return (
    <div className="sp-details">
      <label>Region <select value={c.region ?? ""} className={c.region ? "" : "missing"} onChange={(e) => set({ region: e.target.value || null })}><option value="">Not filled in</option>{f.region.values.map((v) => <option key={v}>{v}</option>)}</select></label>
      <label>Client type <select value={c.type ?? ""} className={c.type ? "" : "missing"} onChange={(e) => set({ type: e.target.value || null })}><option value="">Not filled in</option>{f.type.values.map((v) => <option key={v}>{v}</option>)}</select></label>
      <fieldset><legend>Invests in</legend><span className="chips">{f.holds.values.map((v) => <button key={v} type="button" className={`chip ${c.holds?.includes(v) ? "on" : ""}`} aria-pressed={!!c.holds?.includes(v)}
        onClick={() => set({ holds: c.holds?.includes(v) ? c.holds.filter((x) => x !== v) : [...(c.holds ?? []), v] })}>{v}</button>)}</span></fieldset>
      {note && <span className="muted small">{note}</span>}
    </div>
  );
}
