/** The guided-journey prototypes' shared model: one picture of "report -> data it needs -> where it comes from",
 *  built from the deck's analysis and its data journey (report path) or from the inventory's readiness answer
 *  (client path). Pure functions, so they are unit-tested without a browser. */

/** `sources`: where the field comes from. `fix`: what to fix when it's missing (a failure caused by a missing
 *  client setting is fixed in the settings, not in the table that couldn't be read). */
export type Need = { field: string; label: string; kind?: string; sources: string[]; fix?: string[]; ok: boolean; slides?: number[]; why?: string };
export type SlideInfo = { index: number; title: string; fields: string[] };
export type Source = { id: string; label: string; kind: "table" | "settings" | "typed"; fields: string[]; missing: number };

const TOKEN_RE = /\{\{\s*([^}|\s]+)[^}]*\}\}/g;
const FROM_RE = /\b(?:FROM|JOIN)\s+([A-Za-z_]\w*)/gi;

/** A business label for a field path: "summary.market_value" -> "Summary · market value". */
export function fieldLabel(path: string, description?: string): string {
  if (description) return description;
  const s = path.replace(/_/g, " ").replace(/\s*·\s*|\./g, " ").replace(/\bqtd\b/i, "QTD").replace(/\bytd\b/i, "YTD");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** Tables a query reads, limited to the tables the data actually has (so CTE names and aliases drop out). */
export function tablesOf(sql: string, known: Set<string>): string[] {
  const out = new Set<string>();
  for (const m of sql.matchAll(FROM_RE)) if (known.size === 0 || known.has(m[1].toLowerCase())) out.add(m[1].toLowerCase());
  return [...out].sort();
}

/** A table or chart output with no real rows (none, or only empty total rows). */
export function noRows(out: unknown): boolean {
  if (!out || typeof out !== "object" || !("rows" in (out as Record<string, unknown>))) return false;
  const o = out as { rows: number; sample?: Record<string, unknown>[] };
  const sample = o.sample ?? [];
  return o.rows === 0 || (sample.length > 0 && sample.length >= o.rows
    && sample.every((r) => Object.keys(r).every((k) => k === "row_type") || r.row_type === "total" || r.row_type === "subtotal"));
}

type AnySlide = { index: number; shapes: { name?: string; text?: string; slot_id?: string | null; paragraphs?: { text: string }[] }[] };

/** Each slide's title and the fields it shows (slots by id, tokens by path). */
export function slidesOf(analysis: { slides?: AnySlide[] } | null): SlideInfo[] {
  return (analysis?.slides ?? []).map((s) => {
    const fields = new Set<string>();
    let title = "";
    for (const sh of s.shapes) {
      if (sh.slot_id) fields.add(sh.slot_id);
      const text = (sh.paragraphs ?? []).map((p) => p.text).join("\n") || sh.text || "";
      for (const m of text.matchAll(TOKEN_RE)) fields.add(m[1].trim());
      if (!title && text.trim() && !text.includes("{{") && (sh.name === "title" || /title/i.test(sh.name ?? ""))) title = text.trim();
    }
    if (!title) title = s.shapes.map((sh) => (sh.paragraphs ?? []).map((p) => p.text).join(" ").trim()).find((t) => t && !t.includes("{{")) ?? "";
    title = title.length > 40 ? title.slice(0, 38) + "…" : title;
    if (title === title.toUpperCase()) title = title.charAt(0) + title.slice(1).toLowerCase();
    return { index: s.index, title: title || `Slide ${s.index + 1}`, fields: [...fields] };
  });
}

type JNode = { id: string; name: string; kind?: string; status: string; required?: boolean; error?: string | null; output?: unknown;
  rule?: { kind?: string; query?: string; param?: string } | null };

/** The report path: every contract field, the slides it is on, where it comes from and whether it is filled. */
export function needsFromJourney(nodes: JNode[], slides: SlideInfo[], tables: string[], describe: (p: string) => string | undefined): Need[] {
  const known = new Set(tables.map((t) => t.toLowerCase()));
  return nodes.filter((n) => n.id.startsWith("f:")).map((n) => {
    const rule = n.rule ?? {};
    const src = rule.kind === "sql" || rule.query ? tablesOf(rule.query ?? "", known) : [];
    const sources = src.length ? src : rule.kind === "param" ? ["client settings"] : ["typed in"];
    const ok = n.status === "ok" && !noRows(n.output);
    const why = ok ? undefined : n.error ? String(n.error) : src.length ? `no rows in ${src.join(", ")}` : "comes back empty";
    const fix = !ok && /benchmark/i.test(String(n.error ?? "")) ? ["client settings"] : sources;
    const on = slides.filter((s) => s.fields.includes(n.name) || s.fields.some((f) => f.startsWith(n.name + "."))).map((s) => s.index);
    return { field: n.name, label: fieldLabel(n.name, describe(n.name)), kind: n.kind, sources, fix, ok, slides: on, why };
  });
}

/** The data sources behind a set of needs, with how many of their fields are missing ("fix once, fills N"). */
export function sourcesOf(needs: Need[]): Source[] {
  const by = new Map<string, Source>();
  for (const n of needs) for (const s of [...new Set([...n.sources, ...(n.ok ? [] : n.fix ?? [])])]) {
    const kind = s === "client settings" ? "settings" : s === "typed in" ? "typed" : "table";
    const label = sourceLabel(s);
    const src = by.get(s) ?? { id: s, label, kind, fields: [], missing: 0 };
    if (!src.fields.includes(n.field)) { src.fields.push(n.field); if (!n.ok && (n.fix ?? n.sources).includes(s)) src.missing += 1; }
    by.set(s, src);
  }
  const order = { table: 0, settings: 1, typed: 2 };
  return [...by.values()].sort((a, b) => b.missing - a.missing || order[a.kind] - order[b.kind] || b.fields.length - a.fields.length || a.label.localeCompare(b.label));
}

/** Who usually fixes a gap in this source. */
export function ownerOf(source: string): "Data team" | "You" {
  return source === "client settings" || source === "typed in" ? "You" : "Data team";
}

export type RecItem = { slug: string; name: string; purpose: string; cadence: string; verdict: "ready" | "gaps" | "missing"; current: boolean;
  reasons: string[]; peers_same: string[]; peers_other: string[]; score: number;
  readiness: { ready: number; total: number; percent: number; gaps: { field: string; label: string; why: string; tables: string[] }[]; needs: Need[] } };

/** The client path: data gaps across the chosen reports, one line per source, with the reports each one blocks. */
export function gapsAcross(items: RecItem[]): { source: string; owner: string; fields: string[]; reports: string[]; unblocks: string[] }[] {
  const by = new Map<string, { source: string; owner: string; fields: Set<string>; reports: Set<string> }>();
  for (const it of items) for (const n of it.readiness.needs) {
    if (n.ok) continue;
    for (const s of n.fix ?? n.sources) {
      const g = by.get(s) ?? { source: s, owner: ownerOf(s), fields: new Set<string>(), reports: new Set<string>() };
      g.fields.add(fieldLabel(n.field)); g.reports.add(it.name); by.set(s, g);
    }
  }
  return [...by.values()].map((g) => {
    // a report is unblocked by this fix when this is the only source it is still missing
    const unblocks = items.filter((it) => {
      const missing = new Set(it.readiness.needs.filter((n) => !n.ok).flatMap((n) => n.fix ?? n.sources));
      return missing.size === 1 && missing.has(g.source);
    }).map((it) => it.name);
    return { source: g.source, owner: g.owner, fields: [...g.fields], reports: [...g.reports], unblocks };
  }).sort((a, b) => b.reports.length - a.reports.length || a.source.localeCompare(b.source));
}

/** The assistant prototype's brief, read by rules today: which client, which cadence, what kind of request. */
export function parseBrief(text: string, clients: { id: string; client: string; name: string }[]): { clientId: string | null; cadence: string | null; intent: "setup" | "explain" | "fix" } {
  const t = text.toLowerCase();
  const c = clients.find((x) => t.includes(x.client.toLowerCase()) || t.includes(x.id.toLowerCase()) || x.client.toLowerCase().split(" ").some((w) => w.length > 4 && t.includes(w)));
  const cadence = /\bmonthly\b/.test(t) ? "Monthly" : /\bquarterl/.test(t) ? "Quarterly" : /semi|half[- ]year/.test(t) ? "Semi-annual" : null;
  const intent = /why|explain|what.*need|where.*come/.test(t) ? "explain" : /fix|missing|gap|broken/.test(t) ? "fix" : "setup";
  return { clientId: c?.id ?? null, cadence, intent };
}

/** A source's display name: "holdings" -> "Holdings table", "client settings" -> "Client settings". */
export function sourceLabel(s: string): string {
  if (s === "client settings") return "Client settings";
  if (s === "typed in") return "Typed in by you";
  return `${s.charAt(0).toUpperCase()}${s.slice(1).replace(/_/g, " ")} table`;
}

/** The reports to start with for a client: all ready ones, plus ones similar clients receive that are mostly there. */
export function defaultChoice(items: RecItem[]): string[] {
  return items.filter((i) => i.verdict === "ready" || (i.verdict === "gaps" && i.peers_same.length > 0 && i.readiness.percent >= 75)).map((i) => i.slug);
}
