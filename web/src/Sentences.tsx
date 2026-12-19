// Natural-language settings, two ways:
//  A. AssistBox: describe a change in your own words; an AI model proposes it as a list of plain-language changes
//     you tick and apply (POST /api/assist, validated server-side). Needs an API key on the server.
//  B. Sentences: every setting is written as a sentence with the choices inline (rules-based, no AI): "If the rows
//     don't fit, [continue on new slides], keeping at least [3] rows on the last slide…". Developer view keeps the forms.
import { useState } from "react";
import { type Json, postJson } from "./api";
import { OPTIONAL_HELP } from "./components";

const Pick = ({ value, options, onChange, label }: { value: string; options: [string, string][]; onChange: (v: string) => void; label: string }) => (
  <select className="blank" value={value} aria-label={label} onChange={(e) => onChange(e.target.value)}>
    {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
  </select>
);
const Num = ({ value, onChange, label, min = 0, step = 1 }: { value: number | null | undefined; onChange: (v: number | null) => void; label: string; min?: number; step?: number }) => (
  <input className="blank num" type="number" min={min} step={step} value={value ?? ""} aria-label={label}
    onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
);
const Text = ({ value, onChange, label, placeholder, width = 140 }: { value: string; onChange: (v: string) => void; label: string; placeholder?: string; width?: number }) => (
  <input className="blank" value={value} placeholder={placeholder} aria-label={label} style={{ width }} onChange={(e) => onChange(e.target.value)} />
);

const csv = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

// ------------------------------------------------------------------ B. tables as sentences
export function TableSentences({ slot, update }: { slot: Json; update: (p: Json) => void }) {
  const o = slot.options ?? {};
  const setOpt = (p: Json) => update({ options: { ...o, ...p } });
  const kinds = Object.entries(slot.row_types ?? {}) as [string, Json][];
  const merge = slot.merge;
  const [newKind, setNewKind] = useState("");
  return (
    <div className="sentences">
      <p>
        This table is filled from <code>{slot.id}</code> with one row per data row, copying the example row of its kind:{" "}
        {kinds.map(([k, spec], i) => (
          <span key={k}><b>{k}</b> rows look like row <Num label={`Example row for ${k}`} value={spec.proto_row} min={0}
            onChange={(v) => update({ row_types: { ...slot.row_types, [k]: { proto_row: v ?? 1 } } })} />
            {kinds.length > 1 && <button className="link small" title={`Remove ${k}`} onClick={() => { const r = { ...slot.row_types }; delete r[k]; update({ row_types: r }); }}>×</button>}
            {i < kinds.length - 2 ? ", " : i === kinds.length - 2 ? " and " : ""}</span>
        ))}
        . <span className="muted small">Add a kind:</span> <Text label="New kind of row" value={newKind} placeholder="e.g. subtotal" width={110} onChange={setNewKind} />
        {newKind && <button className="link small" onClick={() => { update({ row_types: { ...slot.row_types, [newKind.trim().toLowerCase().replace(/\W+/g, "_")]: { proto_row: 1 } } }); setNewKind(""); }}>add</button>}
      </p>
      <p>
        <span className="help" title={OPTIONAL_HELP}>When there's no data for it</span>, the deck <Pick label="When the table has no data" value={slot.optional ? "skip" : "fail"} onChange={(v) => update({ optional: v === "skip" })}
          options={[["fail", "reports a problem (required)"], ["skip", "keeps just the header row (optional)"]]} />.
      </p>
      <p>
        If the rows don't fit on the slide,{" "}
        <Pick label="If the rows don't fit" value={o.overflow ?? "paginate"} onChange={(v) => setOpt({ overflow: v })} options={[
          ["paginate", "continue on new slides"], ["shrink", "shrink the text, then continue on new slides"],
          ["truncate", "cut the table short with “+ n more rows”"], ["error", "report a problem"], ["none", "do nothing"]]} />
        {o.overflow === "shrink" && <> (but not below <Num label="Smallest font" value={o.min_font_pt} min={4} step={0.5} onChange={(v) => setOpt({ min_font_pt: v ?? 8 })} /> pt)</>}
        {(o.overflow ?? "paginate") === "paginate" || o.overflow === "shrink" ? (<>
          , keeping at least <Num label="Rows on the last slide" value={o.min_rows_last_page} min={0} onChange={(v) => setOpt({ min_rows_last_page: v ?? 0 })} /> rows on the last slide
          {(o.keep_with_next ?? []).length > 0 || kinds.length > 1 ? (<>, never ending a slide on a{" "}
            <Text label="Rows that stay with the next row" value={(o.keep_with_next ?? []).join(", ")} placeholder="group0" width={120}
              onChange={(v) => setOpt({ keep_with_next: csv(v) })} /> row</>) : null}
          , <Pick label="Header row on continuation slides" value={o.repeat_header === false ? "no" : "yes"} onChange={(v) => setOpt({ repeat_header: v === "yes" })}
            options={[["yes", "repeating the header row"], ["no", "without repeating the header row"]]} />
          {" "}and “<Text label="Title suffix on continuation slides" value={o.continuation_title ?? ""} placeholder=" (continued)" width={130}
            onChange={(v) => setOpt({ continuation_title: v || null })} />” added to the title.
        </>) : "."}
      </p>
      <p>
        <Pick label="Repeated values" value={merge ? merge.mode ?? "merge" : "none"} options={[["none", "Don't merge"], ["merge", "Merge"], ["blank", "Blank out"]]}
          onChange={(v) => update({ merge: v === "none" ? null : { row_types: ["detail"], ...(merge ?? {}), columns: merge?.columns?.length ? merge.columns : [slot.columns[0]], mode: v } })} />
        {" "}repeated values{merge ? <> in <Text label="Merge columns" value={(merge.columns ?? []).join(", ")} width={140} onChange={(v) => update({ merge: { ...merge, columns: csv(v) } })} />
          {" "}(but only within each <Text label="Merge only within" value={(merge.within ?? []).join(", ")} placeholder="any column" width={120}
            onChange={(v) => update({ merge: { ...merge, within: csv(v) } })} />)</> : " down the columns"}.
        {merge && <span className="muted small"> Worked out from the data each time, so it follows any number of rows.</span>}
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ B. text boxes, charts
/** What a text box (or placeholder) does when the data has no value for it. */
export const MISSING_CHOICES: [string, string][] = [
  ["fail", "reports a problem (required)"], ["skip", "leaves it empty (optional)"], ["text", "shows this text instead:"]];
export const missingChoice = (slot: Json) => (!slot.optional ? "fail" : slot.missing_text != null ? "text" : "skip");

export function TextSentences({ slot, update }: { slot: Json; update: (p: Json) => void }) {
  const o = slot.options ?? {};
  return (
    <div className="sentences">
      <p>
        This box shows <code>{slot.id}</code> as <Pick label="Kind of text" value={slot.type} onChange={(v) => update({ type: v })}
          options={[["rich_text", "formatted text (bold, bullets, links)"], ["text", "plain text"]]} />. If it's too long,{" "}
        <Pick label="If the text is too long" value={o.overflow ?? "shrink"} onChange={(v) => update({ options: { ...o, overflow: v } })}
          options={[["shrink", "shrink the text"], ["truncate", "cut it off with “…”"], ["none", "leave it"]]} />
        {(o.overflow ?? "shrink") === "shrink" && <>, but not below <Num label="Smallest font" value={o.min_font_pt} min={4} step={0.5} onChange={(v) => update({ options: { ...o, min_font_pt: v ?? 9 } })} /> pt</>}.
        {" "}<span className="help" title={OPTIONAL_HELP}>When there's no text</span>, the deck <Pick label="When there's no text" value={missingChoice(slot)}
          onChange={(v) => update(v === "fail" ? { optional: false, missing_text: null } : v === "skip" ? { optional: true, missing_text: null } : { optional: true, missing_text: slot.missing_text ?? "n/a" })}
          options={MISSING_CHOICES} />
        {missingChoice(slot) === "text" && <> <input className="inline-input" aria-label="Text shown when there's no text" value={slot.missing_text ?? ""}
          onChange={(e) => update({ missing_text: e.target.value })} style={{ width: 180 }} /></>}.
        {slot.type === "rich_text" && <>
          {" "}Styling in the data (bold, colours, sizes, alignment) is <Pick label="How styling in the data is read" value={o.markup ?? "auto"} onChange={(v) => update({ options: { ...o, markup: v } })}
            options={[["auto", "read automatically (HTML or Markdown)"], ["html", "read as HTML"], ["markdown", "read as Markdown (**bold**, _italic_)"], ["plain", "ignored: text shown as typed"]]} />.
        </>}
      </p>
    </div>
  );
}

// ------------------------------------------------------------------ B. slides
export function SlideSentences({ slides, update, slots = [] }: { slides: Json[]; update: (slideId: number, p: Json) => void; slots?: Json[] }) {
  // "appears only when there's data in ...": start from a table or chart on that slide (a list in the data)
  const firstData = (slideId: number) => slots.find((x) => x.locator?.slide_id === slideId && (x.type === "table" || x.type === "chart"))?.id ?? "";
  return (
    <div className="sentences">
      {slides.map((s: Json, i: number) => (
        <p key={s.slide_id}>
          <b>Slide {i + 1}</b>{" "}
          <Pick label={`Slide ${i + 1} in the contents`} value={s.section ? "listed" : "not"} onChange={(v) => update(s.slide_id, { section: v === "listed" ? `Slide ${i + 1}` : null })}
            options={[["not", "isn't listed in the contents"], ["listed", "is listed in the contents as"]]} />
          {s.section != null && <> “<Text label={`Slide ${i + 1} section`} value={s.section} width={170} onChange={(v) => update(s.slide_id, { section: v || null })} />”</>}
          , appears{" "}
          <Pick label={`Slide ${i + 1} appears`} value={s.include_if ? "if" : "always"} onChange={(v) => update(s.slide_id, { include_if: v === "if" ? (firstData(s.slide_id) || "a_table") : null })}
            options={[["always", "always"], ["if", "only when there's data in"]]} />
          {s.include_if != null && <> <Text label={`Slide ${i + 1} include if`} value={s.include_if} width={150} onChange={(v) => update(s.slide_id, { include_if: v || null })} /></>}
          {" "}and is{" "}
          <Pick label={`Slide ${i + 1} repeat`} value={s.repeat ? "each" : "once"} onChange={(v) => update(s.slide_id, { repeat: v === "each" ? "items" : null })}
            options={[["once", "shown once"], ["each", "repeated for each item in"]]} />
          {s.repeat != null && <> <Text label={`Slide ${i + 1} repeat list`} value={s.repeat} width={120} onChange={(v) => update(s.slide_id, { repeat: v || null })} /></>}.
        </p>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ A. describe a change (AI)
export function AssistBox({ manifest, slotId, payload, assistant, applyManifest, applyTemplate }: {
  manifest: Json; slotId?: string | null; payload: Json; assistant: boolean;
  applyManifest: (m: Json, label: string) => void;
  applyTemplate: (label: string, ops: Json[], manifest?: Json) => Promise<boolean>;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [answer, setAnswer] = useState<Json>(null);
  const [skip, setSkip] = useState<Record<number, boolean>>({});
  const slot = slotId ? manifest.slots.find((s: Json) => s.id === slotId) : null;
  const examples = slot?.type === "table" ? ["show negative amounts in red", "bold the total row and give it a light grey fill", "highlight the 3 largest holdings", "keep at least 5 rows on the last slide"]
    : slot?.type === "chart" ? ["show the values as percentages with one decimal"]
    : slot ? ["shrink long text but never below 10pt"] : ["list slide 4 in the contents as Trades", "use British number formats"];

  async function ask() {
    setBusy(true); setErr(null); setAnswer(null); setSkip({});
    try { setAnswer(await postJson("/api/assist", { manifest, request: text, slot: slotId ?? null, payload })); }
    catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(false); }
  }
  async function apply() {
    const chosen = (answer.changes as Json[]).filter((c, i) => c.ok && !skip[i]);
    const mOps = chosen.filter((c) => c.kind === "manifest").map((c) => c.op);
    const tOps = chosen.filter((c) => c.kind === "template").map((c) => {
      const s = manifest.slots.find((x: Json) => x.id === c.op.slot);
      return { op: "set_format", path: c.op.path, format: c.op.format, ...(s ? { shapes: [[s.locator.slide_id, s.locator.shape_id]] } : {}) };
    });
    setBusy(true); setErr(null);
    try {
      // manifest changes first; template changes then carry that manifest so neither overwrites the other
      const next = mOps.length ? (await postJson("/api/manifest/ops", { manifest, ops: mOps })).manifest : null;
      if (tOps.length) { if (!(await applyTemplate(`Applied: ${text}`, tOps, next ?? undefined))) return; }
      else if (next) applyManifest(next, `Applied: ${text}`);
      setAnswer(null); setText("");
    } catch (e) { setErr(String((e as Error).message ?? e)); } finally { setBusy(false); }
  }

  return (
    <div className="assist">
      <div className="row">
        <span className="assist-badge">AI</span>
        <input className="assist-input" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && text.trim() && assistant) ask(); }}
          placeholder={`Describe a change, e.g. “${examples[0]}”`} aria-label="Describe a change" disabled={!assistant} />
        <button disabled={!text.trim() || busy || !assistant} onClick={ask}>{busy && !answer ? "Thinking…" : "Suggest"}</button>
      </div>
      {!assistant && <p className="muted small">The AI assistant isn't set up on this server (it needs an Anthropic API key: <code>ANTHROPIC_API_KEY</code> in the Vercel project's environment variables). The sentences below do the same without AI.</p>}
      {assistant && !answer && <p className="muted small">Try: {examples.map((x, i) => <button key={i} className="link small" onClick={() => setText(x)}>“{x}”</button>)}. Nothing changes until you apply.</p>}
      {err && <p className="error-text small">{err}</p>}
      {answer && (
        <div className="assist-answer">
          <p className="small"><b>Proposed:</b> {answer.summary}</p>
          {answer.changes.length > 0 && (
            <ul>{answer.changes.map((c: Json, i: number) => (
              <li key={i} className={c.ok ? "" : "bad"}>
                <label className="inline small"><input type="checkbox" disabled={!c.ok} checked={c.ok && !skip[i]} onChange={(e) => setSkip({ ...skip, [i]: !e.target.checked })} />
                  {c.explain}{c.kind === "template" ? " (changes the template)" : ""}</label>
                {!c.ok && <div className="error-text small">Can't apply: {c.error}</div>}
              </li>))}</ul>
          )}
          {answer.questions?.length > 0 && <p className="small">The assistant asks: {answer.questions.join(" ")}</p>}
          <div className="row">
            <button disabled={busy || !answer.changes.some((c: Json, i: number) => c.ok && !skip[i])} onClick={apply}>Apply {answer.changes.filter((c: Json, i: number) => c.ok && !skip[i]).length} change(s)</button>
            <button className="link" onClick={() => setAnswer(null)}>discard</button>
          </div>
        </div>
      )}
    </div>
  );
}


