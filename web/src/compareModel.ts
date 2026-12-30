/** A client's sample beside our reports: the pure part. Matching and the suggested start come from the server (otpl/compare.py). */
import type { Insert } from "./pagesModel";

export type Near = { key: string; score: number; both?: string[]; theirs_only?: string[] };
export type SamplePage = { slide: number; title: string; shared: "cover" | "contents" | "disclosures" | null; closest: Near[]; match: "sure" | "check" | "none"; picture: boolean };
export type OurPage = { key: string; title: string; reports: string[]; report: string; slide: number };
export type Comparison = { pages: SamplePage[]; slide_size: [number, number]; ours: OurPage[] };
export type Choice = { use: "ours" | "theirs" | "out"; key?: string };
export type Choices = Record<number, Choice>;
export type Suggestion = { start: "standard" | "ours" | "sample" | null; report: { slug: string; name: string; covers: number[]; extra: string[]; extra_ids: number[] } | null; wanted: number;
  lend: string[]; inserts: { slide: number; report: string | null; page: number; after: number | null }[]; build: number[]; pages: CustomPage[]; portfolios?: number; missing_data: { key: string; fields: string[]; fix: string[] }[] | null };
/** One page of a custom report, in the client's order: ours (a report and its page), or theirs (`report` null, the page counted from 0). */
export type CustomPage = { slide: number; report: string | null; page: number };
/** The custom report being put together: its name, their pages by where they are in the file, the pages of ours added to them, and the
 *  order once someone has changed it ("s3": the page for their fourth, "a:key": one of ours that was added). */
export type Own = { name: string; pages: Record<number, Insert>; added?: string[]; order?: string[] };
/** One comparison in progress; `also` are the cover-like pages someone wants compared after all. */
export type Compared = { file: File | null; // null: no sample, a custom report made of our pages only
  name: string; res: Comparison; choices: Choices; also: number[];
  kind?: "standard" | "custom"; // the first decision: start from a standard report, or make a custom one
  own?: Own }; // the custom report being put together

export function pageName(p: SamplePage): string { return p.title || `Page ${p.slide + 1} (no title)`; }

/** The pages to decide on: those that need a closer look first, the clear matches after. Covers, contents and disclosures aren't listed. */
export function toDecide(c: Compared): { look: SamplePage[]; sure: SamplePage[]; shared: SamplePage[] } {
  const listed = c.res.pages.filter((p) => !p.shared || c.also.includes(p.slide));
  return { look: listed.filter((p) => p.match !== "sure"), sure: listed.filter((p) => p.match === "sure"), shared: c.res.pages.filter((p) => p.shared && !c.also.includes(p.slide)) };
}
export function acceptSure(c: Compared): Choices {
  return { ...Object.fromEntries(toDecide(c).sure.map((p) => [p.slide, { use: "ours", key: p.closest[0].key } as Choice])), ...c.choices };
}
/** The next page without a decision after this one, going round to the start. */
export function nextOpen(c: Compared, choices: Choices, after: number | null): number | null {
  const { look, sure } = toDecide(c);
  const all = [...look, ...sure].map((p) => p.slide);
  const i = after === null ? -1 : all.indexOf(after);
  return [...all.slice(i + 1), ...all.slice(0, i + 1)].find((s) => !choices[s]) ?? null;
}

/** Before anyone decides anything: taking the closest of ours for every page where something was found. */
export function guess(c: Compared): Choices {
  const { look, sure } = toDecide(c);
  return Object.fromEntries([...look, ...sure].map((p) => [p.slide, p.match === "none" ? { use: "theirs" } : { use: "ours", key: p.closest[0].key }] as [number, Choice]));
}
export type First = { lean: "standard" | "custom"; title: string; why: string; rest: string[] };
/** The first decision, with what speaks for it: is one of our reports close enough? `rest`: their pages it doesn't have. */
export function firstLook(s: Suggestion, c: Compared): First {
  const n = s.report?.covers.length ?? 0, of = s.wanted, name = s.report?.name ?? "";
  const { look, sure } = toDecide(c);
  const rest = [...look, ...sure].filter((p) => !s.report?.covers.includes(p.slide)).map(pageName);
  if (!n) return { lean: "custom", title: "This looks like a custom report", why: "We found nothing close to their pages in our reports.", rest };
  const has = n === of ? (of === 1 ? "It has the page they sent" : `It has something close to all ${of} of their pages`) : `${n} of their ${of} pages look like pages in it`;
  if (4 * n >= 3 * of) return { lean: "standard", title: `This is close to our ${name}`, why: `${has}.`, rest };
  if (2 * n >= of) return { lean: "standard", title: `This is partly like our ${name}`, why: `${has}. The rest can be inserted for this client.`, rest };
  return { lean: "custom", title: "This looks like a custom report", why: `Our closest is ${name}: only ${n} of their ${of} pages look like pages in it.`, rest };
}
/** Taking the first decision settles the clear pages; the others still need a person. */
export function decideKind(c: Compared, kind: "standard" | "custom"): Compared {
  const { look } = toDecide(c);
  return { ...c, kind, choices: { ...(kind === "custom" ? Object.fromEntries(look.filter((p) => p.match === "none").map((p) => [p.slide, { use: "theirs" } as Choice])) : {}), ...acceptSure(c) } };
}

export const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
export function whyText(n: Near): { both: string; missing: string } {
  return { both: n.both?.length ? `Both show ${list(n.both)}.` : "", missing: n.theirs_only?.length ? `Not found on ours: ${n.theirs_only.join(", ")}.` : "" };
}

export const SWITCHED_OFF = "Switched off for them, they didn't ask for it";
export type Outcome = { title: string; why: string; todo: { label: string; items: string[] }[]; without: string[] };
/** The suggestion in words. `without`: what the client would go without if they got the closest standard report as it is. */
export function outcome(s: Suggestion, c: Compared, reportName: (slug: string) => string, sourceName: (t: string) => string, keep: string[] = []): Outcome {
  if (c.kind === "custom" && s.start) s = { ...s, start: "sample" };
  const ours = new Map(c.res.ours.map((p) => [p.key, p]));
  const page = (n: number) => pageName(c.res.pages[n]);
  const title = (k: string) => ours.get(k)?.title ?? k;
  const n = s.report?.covers.length ?? 0;
  const without = Object.entries(c.choices).filter(([k, v]) => v.use !== "out" && !s.report?.covers.includes(Number(k))).map(([k]) => page(Number(k)));
  const todo: Outcome["todo"] = [];
  const add = (label: string, items: string[]) => { if (items.length) todo.push({ label, items }); };
  if (s.start === "ours") add("Inserted, from our other reports", s.lend.map((k) => `${title(k)} (${reportName(ours.get(k)!.report)})`));
  if (s.start === "sample") add("Our pages, with their data", Object.values(c.choices).filter((v) => v.use === "ours").map((v) => `${title(v.key!)} (${reportName(ours.get(v.key!)!.report)})`));
  if (s.start !== "standard") add(s.start === "ours" ? "Inserted, from their file" : "Their pages, filled from our data", s.build.map(page));
  const off = s.report?.extra.filter((k) => !keep.includes(k)).map(title) ?? [];
  if (s.start !== "sample") { add(SWITCHED_OFF, off); add("They also get", s.report!.extra.filter((k) => keep.includes(k)).map(title)); }
  add("Data this client doesn't have yet", (s.missing_data ?? []).map((m) => `${title(m.key)}: ${list(m.fix.map(sourceName))}`));
  const pages = (k: number) => `${k} page${k === 1 ? "" : "s"}`;
  if (s.start === "standard") return { title: `Send the standard ${s.report!.name}${off.length ? `, without ${list(off)}` : ""}`, why: s.wanted === 1 ? "It has the page they asked for, so there is no extra report to look after." : `It has all ${pages(s.wanted)} they asked for, so there is no extra report to look after.`, todo, without: [] };
  if (s.start === "ours") return { title: `Send the standard ${s.report!.name} with ${without.length} insert${without.length === 1 ? "" : "s"}${off.length ? `, without ${list(off)}` : ""}`, why: `It has ${n} of the ${pages(s.wanted)} they asked for. Those stay ours and keep getting our changes. ${list(without)} ${without.length === 1 ? "is" : "are"} put in for this client only.`, todo, without };
  return { title: "Make them a custom report, with our cover, contents and disclosures", why: c.kind === "custom" && s.report ? `${s.report.name} has ${n} of the ${pages(s.wanted)} they asked for.` : s.report ? `Our closest report, ${s.report.name}, has only ${n} of the ${pages(s.wanted)} they asked for.` : "None of our reports has a page they asked for.", todo, without };
}
export function outcomeText(o: Outcome, who: string): string {
  return [`${who ? `${who}: ` : ""}${o.title}. ${o.why}`, ...o.todo.map((t) => `${t.label}:\n${t.items.map((i) => `- ${i}`).join("\n")}`)].join("\n\n");
}

/** What a custom report is called to start with: the sample's name, tidied. */
export function reportNameOf(file: string): string {
  const t = file.replace(/\.pptx$/i, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}
/** The pages in order: as arranged by hand, with pages it doesn't know yet where the client's file has them. Added pages come last until moved. */
export function arranged(theirs: string[], added: string[], order: string[] = []): string[] {
  const out = order.filter((id) => theirs.includes(id) || added.includes(id));
  theirs.forEach((id, i) => { if (!out.includes(id)) out.splice(i ? out.indexOf(theirs[i - 1]) + 1 : 0, 0, id); });
  return [...out, ...added.filter((id) => !out.includes(id))];
}
/** Move a page to right after another one; null: first. */
export function placed(order: string[], id: string, after: string | null): string[] {
  const out = order.filter((x) => x !== id);
  out.splice(after === null ? 0 : out.indexOf(after) + 1, 0, id);
  return out;
}
