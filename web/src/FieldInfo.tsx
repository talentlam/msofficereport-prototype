// What each data field is for: a description, a data type (with how to send it in JSON), an example, notes, and
// what depends on it. Suggested by the app from the template (POST /api/fields); edits are saved in
// manifest.fields and win over the suggestion.
import { useEffect, useMemo, useState } from "react";
import { type Json, postJson } from "./api";
import { Badge } from "./components";

export const TYPE_LABEL: Record<string, string> = {
  text: "Text", number: "Number", currency: "Amount (currency)", percent: "Percentage", date: "Date", boolean: "Yes / no",
  rich_text: "Formatted text", table: "Table", chart: "Chart data", image: "Picture", list: "List (repeated slides)",
};
const SCALAR_TYPES = ["text", "number", "currency", "percent", "date", "boolean"];

/** Field metadata for the whole manifest, refreshed when the manifest (or its data) changes. */
export function useFieldInfo(manifest: Json, payload: Json, bindings?: string) {
  const [info, setInfo] = useState<Json>(null);
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      postJson("/api/fields", { manifest, payload: payload ?? null, bindings: bindings ?? null }).then((r) => { if (live) setInfo(r); }).catch(() => {});
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [manifest, payload, bindings]);
  return info;
}

/** What else depends on a field: where it's shown, formats, rules, merges, slide conditions. */
export function impactOf(manifest: Json, path: string, usedIn: string[]): string[] {
  const out: string[] = [];
  if (usedIn.length) out.push(`shown in ${usedIn.join("; ")}`);
  const m = path.match(/^(?:(.+)\[\]\.)?([^.[\]]+)\[\]\.([^.[\]]+)$/) ?? path.match(/^()([^.[\]]+)\[\]\.([^.[\]]+)$/);
  const slotId = m ? m[2] : path;
  const col = m ? m[3] : null;
  const slot = manifest.slots?.find((s: Json) => s.id === slotId);
  if (slot && col) {
    if (slot.column_formats?.[col]) out.push(`formatted as ${slot.column_formats[col]}`);
    (slot.rules ?? []).forEach((r: Json, i: number) => {
      const refs = [r.cell, ...(r.cells ?? []), r.by, ...(String(r.when ?? "").match(/[A-Za-z_][A-Za-z0-9_]*/g) ?? [])];
      if (refs.includes(col)) out.push(`conditional formatting rule ${i + 1}${r.style ? ` (style “${r.style}”)` : r.scale ? " (colour scale)" : ""}`);
    });
    if (slot.merge?.columns?.includes(col)) out.push("repeated values are merged");
    if (slot.merge?.within?.includes(col)) out.push("merges never cross a change in it");
    if (slot.repeat_columns?.fields?.includes(col)) out.push("heads the repeated columns");
    if ((slot.options?.keep_with_next ?? []).length && col === slot.columns?.[0]) out.push("its group rows stay with the next row when paginating");
  }
  if (slot && !col) {
    if (slot.rules?.length) out.push(`${slot.rules.length} conditional formatting rule(s)`);
    if (!slot.optional) out.push("required: a deck can't be made without it");
  }
  (manifest.slides ?? []).forEach((s: Json, i: number) => {
    if (s.include_if && (s.include_if === path || s.include_if.startsWith(`${path}.`))) out.push(`slide ${i + 1} only appears when it has data`);
    if (s.repeat === path.replace(/\[\]$/, "")) out.push(`slide ${i + 1} repeats for each entry`);
  });
  if (!slot && !col && (manifest.tokens ?? []).includes(path) && !(manifest.optional_tokens ?? []).includes(path)) out.push("required");
  return out;
}

export function FieldSummary({ info, onOpen, open }: { info: Json; onOpen: () => void; open: boolean }) {
  if (!info) return null;
  const sug = info.suggested?.length && !info.reviewed;
  return (
    <div className="field-sum small">
      <Badge tone="info">{TYPE_LABEL[info.type] ?? info.type}</Badge>{" "}
      <span className={sug ? "muted" : ""}>{info.description}</span>{" "}
      {sug ? <span className="sug" title="Suggested by the app from the template: check it and adjust">suggested</span> : null}{" "}
      <button className="link small" onClick={onOpen}>{open ? "close" : "about…"}</button>
    </div>
  );
}

export function FieldInfoEditor({ path, info, all, manifest, setManifest, usedIn, close }: {
  path: string; info: Json; all: Record<string, Json>; manifest: Json; setManifest: (m: Json) => void; usedIn: string[]; close: () => void;
}) {
  const stored = manifest.fields?.[path] ?? {};
  const save = (patch: Json) => {
    const next = { ...stored, ...patch };
    for (const k of Object.keys(next)) if (next[k] === "" || next[k] === null || next[k] === undefined) delete next[k];
    const fields = { ...(manifest.fields ?? {}) };
    if (Object.keys(next).length) fields[path] = next; else delete fields[path];
    setManifest({ ...manifest, fields });
  };
  const impact = useMemo(() => impactOf(manifest, path, usedIn), [manifest, path, usedIn]);
  const columns = Object.entries(all).filter(([k]) => k.startsWith(`${path}[].`));
  const structured = ["table", "chart", "image", "list"].includes(info.type);
  const [exampleText, setExampleText] = useState<string | null>(null);
  const exampleShown = exampleText ?? (info.example === undefined || info.example === null ? "" : typeof info.example === "string" ? info.example : JSON.stringify(info.example));

  return (
    <div className="field-editor">
      <div className="card-head"><b>About <code>{path}</code></b><button className="link" onClick={close}>close</button></div>
      <div className="form-row">
        <label>What it is <span className="muted small">(for the data engineer and the report designer)</span>
          <textarea rows={2} value={stored.description ?? info.description ?? ""} onChange={(e) => save({ description: e.target.value })} aria-label="Description" />
        </label>
        <label>Data type
          <select value={info.type} onChange={(e) => save({ type: e.target.value })} aria-label="Data type" disabled={structured}>
            {(structured ? [info.type] : SCALAR_TYPES).map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
          </select>
          <span className="small muted">Send {info.how}.</span>
        </label>
      </div>
      {!structured ? (
        <label>Example value <span className="muted small">(as it would appear in the JSON)</span>
          <input value={exampleShown} onChange={(e) => setExampleText(e.target.value)} aria-label="Example"
            onBlur={() => { if (exampleText === null) return; let v: Json = exampleText; try { v = JSON.parse(exampleText); } catch { /* keep text */ } save({ example: v }); setExampleText(null); }} />
        </label>
      ) : (
        <div>
          <span className="label">JSON shape <span className="muted small">(what to send for <code>{path.split("[].").pop()}</code>; values from {info.suggested?.includes("example") ? "this month's data or a made-up example" : "your example"})</span></span>
          <pre className="code small json-shape">{JSON.stringify({ [path.split("[].").pop()!]: info.example }, null, 2)}</pre>
        </div>
      )}
      {columns.length > 0 && (
        <div>
          <span className="label">Columns</span>
          <table className="grid compact">
            <thead><tr><th>Column</th><th>Type</th><th>What it is</th><th>Example</th><th>If it changes</th></tr></thead>
            <tbody>{columns.map(([k, ci]) => {
              const cs = manifest.fields?.[k] ?? {};
              const saveCol = (patch: Json) => {
                const next = { ...cs, ...patch };
                for (const x of Object.keys(next)) if (next[x] === "" || next[x] == null) delete next[x];
                const fields = { ...(manifest.fields ?? {}) };
                if (Object.keys(next).length) fields[k] = next; else delete fields[k];
                setManifest({ ...manifest, fields });
              };
              return (
                <tr key={k}>
                  <td><code>{k.split("[].").pop()}</code></td>
                  <td><select value={ci.type} onChange={(e) => saveCol({ type: e.target.value })} aria-label={`Type of ${k}`}>
                    {SCALAR_TYPES.map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}</select></td>
                  <td><input value={cs.description ?? ci.description ?? ""} onChange={(e) => saveCol({ description: e.target.value })} aria-label={`Description of ${k}`} /></td>
                  <td className="small mono">{ci.example === undefined || ci.example === null ? "" : JSON.stringify(ci.example)}</td>
                  <td className="small">{impactOf(manifest, k, []).join("; ") || <span className="muted">only shown</span>}</td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      )}
      <SourceField stored={stored.source} suggested={info.suggested?.includes("source") ? info.source : null} save={(v) => save({ source: v })} />
      <label>Notes <span className="muted small">(owner, source system, who else uses it: what to check before changing it)</span>
        <textarea rows={2} value={stored.notes ?? ""} placeholder="e.g. From the performance engine (daily close). Also used in the client portal. Owner: data platform team."
          onChange={(e) => save({ notes: e.target.value })} aria-label="Notes" />
      </label>
      <div>
        <span className="label">If it changes <span className="muted small">(worked out from the template)</span></span>
        {impact.length ? <ul className="small impact">{impact.map((x) => <li key={x}>{x}</li>)}</ul> : <p className="small muted">Nothing else depends on it.</p>}
      </div>
      <label className="inline small"><input type="checkbox" checked={!!stored.reviewed} onChange={(e) => save({ reviewed: e.target.checked || undefined })} />
        Checked: the description and type are right {info.suggested?.length ? <span className="muted">(still suggested: {info.suggested.join(", ")})</span> : null}</label>
    </div>
  );
}

/** "Comes from": the data model columns behind a field. Suggested from the SQL rule; recorded here for data that
 * arrives some other way (an upload, or a payload your data layer sends), so the data catalog can trace it. */
function SourceField({ stored, suggested, save }: { stored?: string[]; suggested: string[] | null; save: (v: string[] | undefined) => void }) {
  const [text, setText] = useState<string | null>(null);
  const shown = text ?? (stored ?? suggested ?? []).join(", ");
  return (
    <label>Comes from <span className="muted small">(data model columns, e.g. positions.market_value; used by the data catalog)</span>
      <input value={shown} placeholder="table.column, table.column" aria-label="Comes from"
        onChange={(e) => setText(e.target.value)}
        onBlur={() => { if (text === null) return; const v = text.split(",").map((x) => x.trim()).filter(Boolean); save(v.length ? v : undefined); setText(null); }} />
      {!stored?.length && suggested?.length ? <span className="small muted">Suggested from the SQL rule. <button className="link small" onClick={(e) => { e.preventDefault(); save(suggested); }}>keep it</button></span> : null}
    </label>
  );
}
