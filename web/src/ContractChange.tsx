// The data contract sits between the template and whoever fills it (SQL, uploads, the scheduler, agents).
// Any edit that changes it, on either side, is announced here in plain words: what changed, and whether the data
// people already send still works.
import { useEffect, useRef, useState } from "react";
import { type Json, postJson } from "./api";
import { Badge } from "./components";
import { deletePath, getPath, setPath } from "./placeholders";

const SAY: Record<string, (c: Json) => string> = {
  added: (c) => `New field ${c.path}${c.level === "breaking" ? " (required): the data must now include it" : " (optional)"}`,
  removed: (c) => `${c.path} is no longer used; the data can stop sending it`,
  now_shared: (c) => `${c.path} now comes from the shared pages; the data can stop sending it`,
  renamed: (c) => `${c.path} is now called ${String(c.detail).match(/'([^']+)'/)?.[1] ?? "something else"}: data sent under the old name no longer fits${c.moved ? ` (its ${c.moved} moved with it)` : ""}`,
  type_changed: (c) => `${c.path} changed kind (${c.detail}): the data must change shape`,
  now_required: (c) => `${c.path} is now required`,
  columns_added: (c) => `${c.path} has new column(s): ${c.detail}`,
  columns_removed: (c) => `${c.path} no longer has column(s): ${c.detail}`,
  row_types_added: (c) => `${c.path} accepts new kind(s) of row: ${c.detail}`,
  row_types_removed: (c) => `${c.path} no longer accepts row kind(s): ${c.detail}`,
  style_keys_removed: (c) => `${c.path} no longer has style(s): ${c.detail}`,
  series_styles_removed: (c) => `${c.path} no longer has series style(s): ${c.detail}`,
};

/** Watches the manifest; after each edit, diffs the contract against the one before and lists the changes until
 *  dismissed. `resetKey` changing (a different template loaded) starts over without announcing anything. */
export function ContractChange({ manifest, resetKey, open, bindings, setBindings, payload, setPayload }: {
  manifest: Json; resetKey: string; open: () => void;
  bindings: string; setBindings: (b: string) => void; payload: Json; setPayload: (p: Json) => void;
}) {
  const prev = useRef<Json>(null);
  // a rename keeps its rule and sample data, whichever screen it was made in (the rule is keyed by the contract name)
  const live = useRef({ bindings, payload });
  live.current = { bindings, payload };
  async function follow(renames: Record<string, string>): Promise<Record<string, string>> {
    const moved: Record<string, string> = {};
    let b = live.current.bindings, p = live.current.payload;
    for (const [from, to] of Object.entries(renames)) {
      const parts: string[] = [];
      if (b) {
        const r = await postJson("/api/bindings/field", { bindings: b, path: from, rename_to: to }).catch(() => null);
        if (r && r.bindings !== b) { b = r.bindings; parts.push("rule"); }
      }
      if (p && getPath(p, from) !== undefined && getPath(p, to) === undefined) { p = deletePath(setPath(p, to, getPath(p, from)), from); parts.push("sample data"); }
      if (parts.length) moved[from] = parts.join(" and ");
    }
    if (b !== live.current.bindings) setBindings(b);
    if (p !== live.current.payload) setPayload(p);
    return moved;
  }
  const key = useRef(resetKey);
  const [changes, setChanges] = useState<Json[]>([]);
  useEffect(() => {
    if (key.current !== resetKey || !manifest) { key.current = resetKey; prev.current = manifest; setChanges([]); return; }
    const base = prev.current;
    if (!base) { prev.current = manifest; return; }
    const t = setTimeout(() => {
      prev.current = manifest;
      postJson("/api/contract/diff", { base, manifest }).then(async (d) => {
        const moved = Object.keys(d.renames ?? {}).length ? await follow(d.renames) : {};
        if (d.level !== "none") setChanges((cs) => [...cs, ...d.changes.map((c: Json) => ({ ...c, moved: moved[c.path] }))].slice(-8));
      }).catch(() => {});
    }, 500);
    return () => clearTimeout(t);
  }, [manifest, resetKey]);
  if (!changes.length) return null;
  const breaking = changes.some((c) => c.level === "breaking");
  return (
    <div className={`contract-change ${breaking ? "breaking" : ""}`} role="status" aria-live="polite">
      <div className="row"><b>Data contract changed</b>
        <Badge tone={breaking ? "warn" : "info"}>{breaking ? "the data must change" : "existing data still works"}</Badge>
        <button className="link" aria-label="Dismiss" onClick={() => setChanges([])}>✕</button></div>
      <ul className="small">{changes.map((c, i) => <li key={i}>{(SAY[c.change] ?? ((x: Json) => `${x.path}: ${x.change}`))(c)}</li>)}</ul>
      <p className="muted small">The template only reads the contract, and whoever fills it (a SQL rule, an upload, the scheduler) only has to match it.
        {breaking ? " Tell the data owner, or update the rule, before this goes live." : ""}</p>
      <button className="secondary small" onClick={open}>See the data contract</button>
    </div>
  );
}
