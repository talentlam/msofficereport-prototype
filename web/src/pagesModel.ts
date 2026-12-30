/** What is different for one client on a standard report, pages switched off and inserts: the pure part. They are kept with the client
 *  ({report: [slide ids]}); the server leaves the pages out when it makes the deck (otpl/shared.py). */
import type { RecItem } from "./guidedModel";

export type ReportPage = { id: number; title: string; fixed: "cover" | "contents" | "disclosures" | null; fields: string[] };
/** A page of the client's own, put into the standard report after one of its pages. The page itself (`deck`) is kept with the client. */
export type Insert = { id: string; title: string; from: string; after: number | null; ready: boolean; parts?: Part[]; deck: string; manifest: unknown };
/** Something on a page from the client's file that can change, and what was decided about it (otpl/connect.py). */
export type Part = { id: string; kind: "table" | "chart" | "text" | "picture" | "group"; name: string; columns: { name: string; label: string; typed: string }[];
  total: { label: string; adds: string[] } | null; slot: unknown; use: "data" | "stays" | "off" | null; link: Link | null };
export type Link = { source: string; columns?: Record<string, string | null>; where?: { column: string; value: string } | null; total?: string[]; first?: number; guess?: boolean };
/** Decided: it stays, comes off, or every column says where it comes from (null: left blank). */
export function settled(p: Part): boolean {
  if (p.use === "stays" || p.use === "off") return true;
  if (p.use !== "data" || !p.link?.source || p.link.guess) return false; // a guess waits for someone to look at it
  const cols = p.link.columns ?? {};
  return p.kind === "text" || (p.columns.every((c) => c.name in cols) && Object.values(cols).some(Boolean));
}
/** The insert with one part changed; it is ready once every part is decided. */
export function withPart(i: Insert, id: string, d: Partial<Part>): Insert {
  const parts = (i.parts ?? []).map((p) => (p.id === id ? { ...p, ...d } : p));
  return { ...i, parts, ready: parts.every(settled) };
}
type AnyManifest = { slides?: { slide_id: number; section?: string | null; legal?: boolean }[]; slots?: { id: string; type: string; locator: { slide_id: number } }[]; shared?: { cover?: { slide_id: number } | null; disclosures?: { slot: string } | null } | null };

/** The open report's pages, named as in its contents page. */
export function pagesOf(m: AnyManifest | null | undefined): ReportPage[] {
  const slots = m?.slots ?? [], box = m?.shared?.disclosures?.slot ?? "disclosures", cover = m?.shared?.cover?.slide_id;
  return (m?.slides ?? []).map((s, i) => {
    const here = slots.filter((x) => x.locator.slide_id === s.slide_id);
    const fixed = s.slide_id === cover || i === 0 ? "cover" : here.some((x) => x.type === "toc") ? "contents" : here.some((x) => x.id === box) || s.legal ? "disclosures" : null;
    return { id: s.slide_id, title: s.section || `Page ${i + 1}`, fixed, fields: here.map((x) => x.id) };
  });
}
/** Which standard report a report is, or was started from. */
export function standardOf(o: { slug: string | null; key?: string } | null): string | undefined {
  return o?.slug ?? (o?.key?.includes(":") ? o.key.split(":")[0] : undefined);
}
export const names = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
/** The pages that are off, by name. Ids the report no longer has, and pages that are always included, don't count. */
export function offTitles(pages: ReportPage[], off: number[] | undefined): string[] {
  return pages.filter((p) => !p.fixed && off?.includes(p.id)).map((p) => p.title);
}
/** What makes a client's report different from the standard one, in one line: "without Fees, with Tax lots". Empty when nothing does. */
export function difference(pages: ReportPage[], off: number[] | undefined, inserts?: { title: string }[]): string {
  const gone = offTitles(pages, off);
  return [gone.length ? `without ${names(gone)}` : "", inserts?.length ? `with ${names(inserts.map((i) => i.title))}` : ""].filter(Boolean).join(", ");
}
/** The report's pages and the client's inserts in the order they come out. An insert whose page is gone comes last, before the disclosures. */
export function inOrder(pages: ReportPage[], inserts: Insert[]): ({ page: ReportPage } | { insert: Insert; lost: boolean })[] {
  const lost = inserts.filter((i) => !pages.some((p) => p.id === i.after)).map((insert) => ({ insert, lost: true }));
  let end = pages.length; // where the disclosures at the back start; a disclaimer at the front isn't the end
  while (end > 0 && pages[end - 1].fixed === "disclosures") end -= 1;
  const out: ({ page: ReportPage } | { insert: Insert; lost: boolean })[] = [];
  pages.forEach((page, i) => { if (i === end) out.push(...lost); out.push({ page }, ...inserts.filter((x) => x.after === page.id).map((insert) => ({ insert, lost: false }))); });
  return end === pages.length ? [...out, ...lost] : out;
}
/** How ready a report is for a client once some pages are off: data that only those pages show isn't needed. */
export function readyWithout(item: RecItem, pages: ReportPage[], off: number[] | undefined): RecItem {
  if (!off?.length) return item;
  const on = new Set(pages.filter((p) => p.fixed || !off.includes(p.id)).flatMap((p) => p.fields));
  const gone = new Set(pages.filter((p) => !p.fixed && off.includes(p.id)).flatMap((p) => p.fields).filter((f) => !on.has(f)));
  const r = item.readiness, needs = r.needs.filter((n) => !gone.has(n.field)), ready = needs.filter((n) => n.ok).length;
  const percent = needs.length ? Math.round(100 * ready / needs.length) : 100;
  return { ...item, verdict: percent === 100 ? "ready" : percent >= 60 ? "gaps" : "missing", readiness: { ...r, needs, ready, total: needs.length, percent, gaps: r.gaps.filter((g) => !gone.has(g.field)) } };
}
/** Pages a client has no data for yet: every one of these shows something that comes back empty. */
export function pagesWithoutData(item: RecItem, pages: ReportPage[]): Set<number> {
  const bad = new Set(item.readiness.needs.filter((n) => !n.ok).map((n) => n.field));
  return new Set(pages.filter((p) => !p.fixed && p.fields.some((f) => bad.has(f))).map((p) => p.id));
}
/** What still has to be said about their pages. `must`: a picture or the like that data can't fill, so it has to stay or come off
 *  before the report can be made. `later`: parts without data; the report can be made, and is held back until they have some. */
export function undecided(pages: Insert[]): { must: string[]; later: string[] } {
  const open = pages.flatMap((i) => (i.parts ?? []).filter((p) => !settled(p)).map((p) => ({ title: i.title, p })));
  return { must: [...new Set(open.filter((x) => !x.p.slot).map((x) => x.title))], later: [...new Set(open.filter((x) => x.p.slot).map((x) => x.title))] };
}
