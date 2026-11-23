// The deck's header & footer (Template settings): one definition (footer text, date, page numbers, header), shown on
// every slide that doesn't opt out, identical everywhere. Stored in the manifest and written into the template as
// PowerPoint's own footer / date / slide-number placeholders, so the .pptx shows exactly what's rendered.
// Decks that already have footers start from what the analyzer found ("use what's in the deck").
import { useEffect, useMemo, useState } from "react";
import { type Json, postJson } from "./api";
import { Badge } from "./components";
import type { EditExtra, EditOp } from "./SlideEditor";
import { NAME_RE } from "./placeholders";

const STYLES: [string, string][] = [["off", "none"], ["n", "3"], ["n_slash_m", "3 / 10"], ["n_of_m", "3 of 10"], ["page_n", "Page 3"], ["page_n_of_m", "Page 3 of 10"]];
type Spec = { footer?: string | null; date?: string | null; page_numbers: string; header?: string | null };
type Edit = (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>;

const shown = (t: string) => t.replace(/\{\{\s*([^}|]+?)\s*(\|[^}]*)?\}\}/g, "‹$1›");
const typedParts = (t: string) => [...new Set(t.replace(/\{\{[^}]*\}\}/g, "\u0000").split(/\u0000|\s*[·•|–—]\s*/).map((x) => x.trim()).filter((x) => /[A-Za-z].*[A-Za-z].*[A-Za-z]/.test(x)))];

export function HeaderFooter({ analysis, manifest, bindings, editTemplate }: { analysis: Json; manifest: Json; bindings: string; editTemplate: Edit }) {
  const hf = analysis?.header_footer;
  const spec: Spec | null = manifest?.header_footer ?? null;
  const slides: Json[] = manifest?.slides ?? [];
  // what the deck already has: the footer on most slides, its date, its page numbers
  const found = useMemo(() => {
    const items: Json[] = hf?.items ?? [];
    const onSlides = (it: Json) => it.slides?.length ?? 0;
    const footer = items.filter((it) => (it.kind === "footer" || it.kind === "text") && onSlides(it) > 0).sort((a, b) => onSlides(b) - onSlides(a))[0];
    const date = items.find((it) => it.kind === "date" && onSlides(it) > 0);
    const pages = items.find((it) => it.kind === "page_number");
    return { footer, date, pages, master: items.filter((it) => !it.slides?.length && it.kind !== "page_number") };
  }, [hf]);
  const [draft, setDraft] = useState<Spec>(() => spec ?? { footer: "", date: "", page_numbers: "n_of_m", header: "" });
  const [include, setInclude] = useState<Record<number, boolean>>(() => Object.fromEntries(slides.map((s: Json, i: number) => [s.slide_id, spec ? s.header_footer !== false : i > 0])));
  useEffect(() => { if (spec) setDraft(spec); }, [JSON.stringify(spec)]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setInclude(Object.fromEntries(slides.map((s: Json, i: number) => [s.slide_id, spec ? s.header_footer !== false : include[s.slide_id] ?? i > 0]))); }, [JSON.stringify(slides.map((s: Json) => [s.slide_id, s.header_footer]))]); // eslint-disable-line react-hooks/exhaustive-deps
  const [busy, setBusy] = useState(false);
  const [ref, setRef] = useState<{ part: string; field: "footer" | "header" } | null>(null);

  const clean = (d: Spec): Spec => ({ footer: d.footer?.trim() || null, date: d.date?.trim() || null, header: d.header?.trim() || null, page_numbers: d.page_numbers || "off" });
  async function apply(label: string, d: Spec | null, adopt?: Json, inc = include, extra: EditExtra = {}) {
    setBusy(true);
    try { await editTemplate(label, [{ op: "header_footer", spec: d ? clean(d) : null, include: inc, ...(adopt ? { adopt } : {}) }], extra); } finally { setBusy(false); }
  }
  function useDeck() {
    const f = found.footer, d = found.date, p = found.pages;
    const s: Spec = { footer: f?.text ?? "", date: d?.text ?? "", page_numbers: hf?.page_numbers?.style ?? "n_of_m", header: "" };
    const on = new Set<number>([...(f?.slides ?? []), ...(p?.slides ?? [])]);
    const inc = Object.fromEntries(slides.map((sl: Json, i: number) => [sl.slide_id, on.size ? on.has(i + 1) : i > 0]));
    setDraft(s); setInclude(inc);
    apply("Header & footer from the deck", s, { footer: f?.places ?? [], date: d?.places ?? [], page_number: p?.places ?? [] }, inc);
  }

  if (!spec) {
    return (
      <div className="hf">
        <p className="small">One header &amp; footer for the whole deck: the same footer text, date, page number and header on every slide that shows it, in the same place and style. Each slide can opt out (the cover, say).</p>
        {(found.footer || found.pages || found.date) ? (
          <div className="hf-found small">
            <b>Found in this deck:</b>
            <ul>
              {found.footer && <li>footer “{shown(found.footer.text)}” on {found.footer.summary}</li>}
              {found.date && <li>date “{found.date.text}” on {found.date.summary}</li>}
              {found.pages && <li>page numbers on slides {found.pages.slides.join(", ")}{hf.page_numbers?.native ? " (PowerPoint's slide-number field)" : ""}</li>}
            </ul>
            <div className="row"><button disabled={busy} onClick={useDeck}>Use these as the deck's header &amp; footer</button>
              <span className="muted">Slides that don't have them now are opted out; you can change both below afterwards.</span></div>
          </div>
        ) : <p className="muted small">No footer found in this deck.</p>}
        <button className="secondary small" disabled={busy} onClick={() => apply("Added a header & footer", { footer: "", date: "", page_numbers: "n_of_m", header: "" })}>Start with page numbers only</button>
        <MasterItems items={found.master} bindings={bindings} editTemplate={editTemplate} />
      </div>
    );
  }

  const checkList: Json[] = hf?.check ?? [];
  const dirty = JSON.stringify(clean(draft)) !== JSON.stringify(clean(spec)) || slides.some((s: Json) => (s.header_footer !== false) !== (include[s.slide_id] !== false));
  return (
    <div className="hf">
      <div className="sentences hf-spec">
        <p><b>Footer</b> <input className="blank wide" value={draft.footer ?? ""} placeholder="e.g. {{client.name}} · Confidential" aria-label="Footer text" onChange={(e) => setDraft({ ...draft, footer: e.target.value })} /></p>
        <p><b>Date</b> <input className="blank wide" value={draft.date ?? ""} placeholder="e.g. {{report.date|date:%B %Y}} (empty: none)" aria-label="Date text" onChange={(e) => setDraft({ ...draft, date: e.target.value })} /></p>
        <p><b>Page numbers</b> <select className="blank" value={draft.page_numbers} onChange={(e) => setDraft({ ...draft, page_numbers: e.target.value })} aria-label="Page numbers">
          {STYLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></p>
        <p><b>Header</b> <input className="blank wide" value={draft.header ?? ""} placeholder="(none) e.g. Confidential" aria-label="Header text" onChange={(e) => setDraft({ ...draft, header: e.target.value })} /></p>
        {(["footer", "header"] as const).flatMap((f) => typedParts(draft[f] ?? "").map((part) => (
          ref?.part === part && ref.field === f
            ? <MakeReference key={f + part} text={part} bindings={bindings} close={() => setRef(null)}
              done={(token, extra) => { const next = { ...draft, [f]: (draft[f] ?? "").replace(part, token) }; setDraft(next); setRef(null); apply(`Made “${part}” a reference`, next, undefined, include, extra); }} />
            : <button key={f + part} className="link small" onClick={() => setRef({ part, field: f })}>Make “{part.slice(0, 30)}” a reference (one value, changed in one place)</button>
        )))}
      </div>
      <div className="small">
        <span className="label">Shown on</span>
        <div className="hf-slides">
          {slides.map((s: Json, i: number) => (
            <label key={s.slide_id} className={`hf-slide ${include[s.slide_id] !== false ? "on" : ""}`} title={include[s.slide_id] !== false ? "Shows the header & footer: click to opt out" : "Opted out: click to show it"}>
              <input type="checkbox" checked={include[s.slide_id] !== false} onChange={(e) => setInclude({ ...include, [s.slide_id]: e.target.checked })} aria-label={`Slide ${i + 1} shows the header and footer`} />
              {i + 1}
            </label>
          ))}
        </div>
        <span className="muted">Untick a slide to opt it out. New slides get the header &amp; footer automatically; continuation and repeated slides follow their slide.</span>
      </div>
      <div className="row">
        <button disabled={busy || !dirty} onClick={() => apply("Updated the header & footer", draft)}>{busy ? "Applying…" : "Apply to the deck"}</button>
        {dirty && <button className="link" onClick={() => { setDraft(spec); setInclude(Object.fromEntries(slides.map((s: Json) => [s.slide_id, s.header_footer !== false]))); }}>discard changes</button>}
        <button className="link small" disabled={busy} onClick={() => apply("Removed the header & footer", null)}>remove from all slides</button>
      </div>
      {checkList.length > 0 && (
        <div className="banner warn small">
          {checkList.length} slide{checkList.length > 1 ? "s" : ""} differ from the header &amp; footer (edited in PowerPoint?): {checkList.slice(0, 4).map((c: Json) => `slide ${c.slide}: ${c.issues.join(", ")}`).join("; ")}{checkList.length > 4 ? "…" : ""}.
          {" "}<button className="link" onClick={() => apply("Re-applied the header & footer", spec)}>Make them all match again</button>
        </div>
      )}
      <p className="muted small">Written into the PowerPoint file as its own footer, date and slide-number placeholders, copied from one slide so position and style match. Page numbers use PowerPoint's slide-number field; “of N” counts the final deck.</p>
      <MasterItems items={found.master} bindings={bindings} editTemplate={editTemplate} />
    </div>
  );
}

/** Text on the slide master / layouts (shown on every slide that uses them): offer to make it a reference. */
function MasterItems({ items, bindings, editTemplate }: { items: Json[]; bindings: string; editTemplate: Edit }) {
  const [open, setOpen] = useState<string | null>(null);
  if (!items.length) return null;
  return (
    <div className="small">
      <span className="label">Text on the slide master and layouts</span>
      <table className="grid compact">
        <tbody>{items.map((it, i) => (
          <tr key={i}>
            <td><Badge tone="neutral">{it.summary}</Badge></td>
            <td>{shown(it.text)}</td>
            <td>{(it.suggestions ?? []).map((sg: Json) => open === `${i}:${sg.text}`
              ? <MakeReference key={sg.text} text={sg.text} suggestion={sg} bindings={bindings} close={() => setOpen(null)}
                done={(token, extra) => { setOpen(null); editTemplate(`Made “${sg.text}” a reference`, [{ op: "reference_text", text: sg.text, token, places: it.places }], extra); }} />
              : <div key={sg.text}><button className="link small" onClick={() => setOpen(`${i}:${sg.text}`)}>Make “{sg.text.slice(0, 30)}” a reference</button></div>)}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** Name a placeholder for typed text, with a fixed-value rule (same words in every report, changed in one place). */
function MakeReference({ text, suggestion, bindings, close, done }: {
  text: string; suggestion?: Json; bindings: string; close: () => void; done: (token: string, extra: EditExtra) => void;
}) {
  const guess = suggestion?.name ?? `footer.${text.toLowerCase().match(/[a-z0-9]+/g)?.slice(0, 3).join("_") ?? "text"}`;
  const [name, setName] = useState<string>(guess);
  const [fixed, setFixed] = useState(true);
  const [busy, setBusy] = useState(false);
  const value = suggestion?.value ?? text;
  const fmt = suggestion?.format ?? "";
  async function go() {
    setBusy(true);
    try {
      const b = fixed ? (await postJson("/api/bindings/field", { bindings, path: name, set: { value } })).bindings : undefined;
      done(`{{${name}${fmt ? `|${fmt}` : ""}}}`, { seed: { [name]: value }, bindings: b, focus: name });
    } finally { setBusy(false); }
  }
  return (
    <div className="hf-ref">
      <label className="small">Placeholder name<input value={name} onChange={(e) => setName(e.target.value.replace(/[^A-Za-z0-9_.]/g, ""))} aria-label="Reference name" /></label>
      <label className="inline small"><input type="checkbox" checked={fixed} onChange={(e) => setFixed(e.target.checked)} /> same in every report (fixed value “{String(value).slice(0, 40)}”)</label>
      <div className="row small"><button disabled={!NAME_RE.test(name) || busy} onClick={go}>Make it a reference</button><button className="link" onClick={close}>cancel</button></div>
    </div>
  );
}
