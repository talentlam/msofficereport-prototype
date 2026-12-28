/** What is different for one client on a standard report, pages switched off and inserts: the pure part. They are kept with the client
 *  ({report: [slide ids]}); the server leaves the pages out when it makes the deck (otpl/shared.py). */
import type { RecItem } from "./guidedModel";

export type ReportPage = { id: number; title: string; fixed: "cover" | "contents" | "disclosures" | null; fields: string[] };
/** A page of the client's own, put into the standard report after one of its pages. The page itself (`deck`) is kept with the client. */
export type Insert = { id: string; title: string; from: string; after: number | null; ready: boolean; typed: string[]; deck: string; manifest: unknown };
type AnyManifest = { slides?: { slide_id: number; section?: string | null }[]; slots?: { id: string; type: string; locator: { slide_id: number } }[]; shared?: { cover?: { slide_id: number } | null; disclosures?: { slot: string } | null } | null };

/** The open report's pages, named as in its contents page. */
export function pagesOf(m: AnyManifest | null | undefined): ReportPage[] {
  const slots = m?.slots ?? [], box = m?.shared?.disclosures?.slot ?? "disclosures", cover = m?.shared?.cover?.slide_id;
  return (m?.slides ?? []).map((s, i) => {
    const here = slots.filter((x) => x.locator.slide_id === s.slide_id);
    const fixed = s.slide_id === cover || i === 0 ? "cover" : here.some((x) => x.type === "toc") ? "contents" : here.some((x) => x.id === box) ? "disclosures" : null;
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
  const end = pages.findIndex((p) => p.fixed === "disclosures");
  const out: ({ page: ReportPage } | { insert: Insert; lost: boolean })[] = [];
  pages.forEach((page, i) => { if (i === end) out.push(...lost); out.push({ page }, ...inserts.filter((x) => x.after === page.id).map((insert) => ({ insert, lost: false }))); });
  return end < 0 ? [...out, ...lost] : out;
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
