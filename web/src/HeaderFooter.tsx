// Headers, footers and page numbers (Template settings): what the analyzer found on slides, layouts and the slide
// master; turn hard-coded text into a reference (a placeholder with a fixed value, changed in one place); set page
// numbers once for the whole deck (PowerPoint's own slide-number field, "of N" filled after pagination).
import { useState } from "react";
import { type Json, postJson } from "./api";
import { Badge } from "./components";
import type { EditExtra, EditOp } from "./SlideEditor";
import { FORMATS, NAME_RE } from "./placeholders";

const KIND: Record<string, string> = { footer: "Footer", date: "Date", header: "Header", page_number: "Page number", text: "Repeated text" };
const STYLES: [string, string][] = [["off", "off"], ["n", "3"], ["n_slash_m", "3 / 10"], ["n_of_m", "3 of 10"], ["page_n", "Page 3"], ["page_n_of_m", "Page 3 of 10"]];

const shown = (t: string) => t.replace(/\{\{\s*([^}|]+?)\s*(\|[^}]*)?\}\}/g, "‹$1›");

export function HeaderFooter({ analysis, bindings, editTemplate }: {
  analysis: Json; bindings: string; editTemplate: (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>;
}) {
  const hf = analysis?.header_footer;
  const pn = hf?.page_numbers ?? {};
  const [style, setStyle] = useState<string>(pn.style ?? "n_of_m");
  const [skipFirst, setSkipFirst] = useState<boolean>(pn.slides ? !pn.slides.includes(1) : true);
  const [open, setOpen] = useState<string | null>(null);
  if (!hf) return null;
  const items: Json[] = (hf.items ?? []).filter((it: Json) => it.kind !== "page_number");
  const range = (xs: number[]) => xs.length ? (xs.length > 2 && xs[xs.length - 1] - xs[0] === xs.length - 1 ? `${xs[0]}–${xs[xs.length - 1]}` : xs.join(", ")) : "none";

  return (
    <div className="hf">
      <div className="hf-pages sentences">
        <p>
          <b>Page numbers</b>: show as <select className="blank" value={style} onChange={(e) => setStyle(e.target.value)} aria-label="Page number style">
            {STYLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          {style !== "off" && <> on <select className="blank" value={skipFirst ? "skip" : "all"} onChange={(e) => setSkipFirst(e.target.value === "skip")} aria-label="Which slides">
            <option value="skip">every slide except the first</option><option value="all">every slide</option></select></>}
          {" "}<button className="secondary small" onClick={() => editTemplate(`Page numbers: ${STYLES.find((s) => s[0] === style)?.[1]}`, [{ op: "page_numbers", style, skip_first: skipFirst }])}>Apply to the deck</button>
        </p>
        <p className="muted small">Now: {pn.slides?.length ? <>slides {range(pn.slides)} of {pn.of}{pn.native ? ", using PowerPoint's slide-number field" : ", typed as {{slide.number}} placeholders"}</> : "no page numbers"}.
          Applying puts PowerPoint's own slide-number field in each slide's page-number spot (or the layout's, or bottom right), so numbers stay right
          when tables continue onto extra slides and when someone adds slides later; “of N” is filled after pagination.</p>
      </div>

      {items.length ? (
        <table className="grid compact hf-items">
          <thead><tr><th>Where</th><th>Text</th><th /></tr></thead>
          <tbody>
            {items.map((it: Json, i: number) => (
              <tr key={i}>
                <td className="small"><Badge tone="neutral">{it.kind === "text" && !it.slides?.length ? "Master / layout text" : KIND[it.kind] ?? it.kind}</Badge><div className="muted">{it.summary}</div></td>
                <td className="small">{shown(it.text)}</td>
                <td className="small">
                  {it.suggestions?.length ? it.suggestions.map((sg: Json) => {
                    const key = `${i}:${sg.text}`;
                    return open === key
                      ? <MakeReference key={key} item={it} sg={sg} bindings={bindings} editTemplate={editTemplate} close={() => setOpen(null)} />
                      : <div key={key}><button className="link small" onClick={() => setOpen(key)}>Make “{sg.text.slice(0, 32)}” a reference</button></div>;
                  }) : <span className="muted">{it.tokens?.length ? "already placeholders" : ""}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="muted small">No footers, headers or master text found.</p>}
      <p className="muted small">Found in the footer / date / header placeholders of each slide, on the slide master and layouts, and in text repeated along the top or bottom of several slides.
        A reference replaces the typed words everywhere with one placeholder whose value is set in one place.</p>
    </div>
  );
}

function MakeReference({ item, sg, bindings, editTemplate, close }: {
  item: Json; sg: Json; bindings: string; editTemplate: (label: string, ops: EditOp[], extra?: EditExtra) => Promise<boolean>; close: () => void;
}) {
  const [name, setName] = useState<string>(sg.name);
  const [fmt, setFmt] = useState<string>(sg.format ?? "");
  const [fixed, setFixed] = useState(true);
  const [busy, setBusy] = useState(false);
  const isDate = sg.type === "date";
  const ok = NAME_RE.test(name);
  async function go() {
    setBusy(true);
    try {
      const b = fixed ? (await postJson("/api/bindings/field", { bindings, path: name, set: { value: sg.value } })).bindings : undefined;
      const token = `{{${name}${fmt ? `|${fmt}` : ""}}}`;
      const ok2 = await editTemplate(`Made “${sg.text}” a reference (${name})`, [{ op: "reference_text", text: sg.text, token, places: item.places }],
        { seed: { [name]: sg.value }, bindings: b, focus: name });
      if (ok2) close();
    } finally { setBusy(false); }
  }
  return (
    <div className="hf-ref">
      <label className="small">Placeholder name<input value={name} onChange={(e) => setName(e.target.value.replace(/[^A-Za-z0-9_.]/g, ""))} aria-label="Reference name" /></label>
      {isDate && (
        <label className="small">Shown as<select value={fmt} onChange={(e) => setFmt(e.target.value)} aria-label="Date format">
          {[...new Set([sg.format, ...FORMATS.filter((f) => f.kind === "date").map((f) => f.value)])].map((v) => <option key={v} value={v}>{FORMATS.find((f) => f.value === v)?.label ?? v}</option>)}
        </select></label>
      )}
      <label className="inline small"><input type="checkbox" checked={fixed} onChange={(e) => setFixed(e.target.checked)} />
        same in every report (a fixed value: “{String(sg.value).slice(0, 40)}”)</label>
      <span className="muted small">{fixed ? "Change it once in 2 · Data → Rules → data; every slide follows." : "It comes from the data each run (typed, uploaded or from your data layer)."}
        {" "}Replaces it in {item.summary}.</span>
      <div className="row small"><button disabled={!ok || busy} onClick={go}>{busy ? "Working…" : "Make it a reference"}</button><button className="link" onClick={close}>cancel</button></div>
    </div>
  );
}
