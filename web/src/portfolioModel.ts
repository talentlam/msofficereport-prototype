/** One client with many portfolios: which reports each one gets, what holds a deck back, which decks are alike. Pure; tested
 *  with node --test. The same rules as otpl/portfolios.py: a deck is made for the client as seen for one portfolio. */
import type { Client } from "./sharedModel";

export type Portfolio = { id: string; name: string; kind?: string; holds?: string[] };
/** What was decided for one portfolio, kept with the client. Lists of pages and inserts are by report. */
export type Each = { reports?: string[]; settings?: Record<string, string>; holds?: string[]; off?: Record<string, number[]>; without?: Record<string, string[]>; fine?: Record<string, number[]> };
/** A page of one deck with something missing. `all`: nothing on it is filled. `choice`: left out, goes as it is, or (null) the deck waits. */
export type Missing = { page: number | null; insert?: string; title: string; parts: string[]; all: boolean; fix: string[]; choice: "out" | "fine" | null };
export type Cell = { usual: boolean; ready: boolean; missing: Missing[]; waiting: string[]; off: string[]; disclosures: string[]; unknown: string[] };
export type Grid = { portfolios: (Portfolio & { kind: string; holds: string[]; benchmark: string | null })[]; reports: { slug: string; name: string; cadence: string; purpose: string }[];
  cells: Record<string, Record<string, Cell>>; all: { slug: string; name: string; cadence: string; for: string[] }[] };
/** {portfolio: [reports]} */
export type Ticks = Record<string, string[]>;

export const portfoliosOf = (c: Pick<Client, "portfolios"> | null | undefined): Portfolio[] => ((c?.portfolios?.length ?? 0) > 1 ? c!.portfolios! : []);

function joined<T>(a: Record<string, T[]> = {}, b: Record<string, T[]> = {}): Record<string, T[]> {
  return Object.fromEntries([...new Set([...Object.keys(a), ...Object.keys(b)])].map((k) => [k, [...new Set([...(a[k] ?? []), ...(b[k] ?? [])])]]));
}

/** The client as seen for one portfolio: its data, settings, disclosures and pages. */
export function forPortfolio(c: Client, pid: string | undefined): Client {
  const p = portfoliosOf(c).find((x) => x.id === pid);
  if (!p) return c;
  const e = c.each?.[p.id] ?? {}, { portfolios: _p, each: _e, ...rest } = c;
  return { ...rest, like: p.id, portfolio: { id: p.id, name: p.name }, holds: e.holds ?? p.holds ?? c.holds, settings: { ...c.settings, ...e.settings }, off: joined(c.off, e.off),
    inserts: Object.fromEntries(Object.entries(c.inserts ?? {}).map(([slug, x]) => [slug, x.filter((i) => !e.without?.[slug]?.includes(i.id))])), reports: e.reports ?? c.reports };
}
/** Whose deck is shown first: the portfolio asked for, or the first one that gets the report. */
export function firstPortfolio(c: Client, slug?: string | null): string | undefined {
  const all = portfoliosOf(c);
  return (all.find((p) => slug && (c.each?.[p.id]?.reports ?? c.reports).includes(slug)) ?? all[0])?.id;
}
export const deckOf = (c: Pick<Client, "name" | "portfolio">) => (c.portfolio ? `${c.name} · ${c.portfolio.name}` : c.name);

/** Settings chosen while looking at one portfolio: how often a report comes is the client's, the rest is the portfolio's. */
export function splitSettings(x: Record<string, string>): { client: Record<string, string>; own: Record<string, string> } {
  const of = (perReport: boolean) => Object.fromEntries(Object.entries(x).filter(([k]) => k.includes(":") === perReport));
  return { client: of(true), own: of(false) };
}

/** To start with: the reports usual for each kind of portfolio. */
export const usualTicks = (g: Grid): Ticks => Object.fromEntries(g.portfolios.map((p) => [p.id, g.all.filter((r) => r.for.includes(p.kind)).map((r) => r.slug)]));
export const columnsOf = (t: Ticks): string[] => [...new Set(Object.values(t).flat())];
export function toggled(t: Ticks, pid: string, slug: string): Ticks {
  const has = t[pid] ?? [];
  return { ...t, [pid]: has.includes(slug) ? has.filter((x) => x !== slug) : [...has, slug] };
}
/** Tick or clear one report for several portfolios. */
export const setAll = (t: Ticks, pids: string[], slug: string, on: boolean): Ticks =>
  Object.fromEntries(Object.entries({ ...Object.fromEntries(pids.map((p) => [p, [] as string[]])), ...t }).map(([p, x]) => [p, !pids.includes(p) ? x : on ? [...new Set([...x, slug])] : x.filter((s) => s !== slug)]));
export const sameTicks = (a: Ticks, b: Ticks) => { const k = (t: Ticks) => JSON.stringify(Object.entries(t).filter(([, x]) => x.length).map(([p, x]) => [p, [...x].sort()]).sort()); return k(a) === k(b); };

export type DeckRow = { portfolio: Portfolio; slug: string; report: string; cell: Cell };
export function decksOf(g: Grid, t: Ticks): DeckRow[] {
  const name = new Map(g.all.map((r) => [r.slug, r.name]));
  return g.portfolios.flatMap((p) => (t[p.id] ?? []).filter((s) => g.cells[p.id]?.[s]).map((slug) => ({ portfolio: p, slug, report: name.get(slug) ?? slug, cell: g.cells[p.id][slug] })));
}

/** One line per thing to fix: the same page with the same thing missing, for however many portfolios. */
export type Gap = { key: string; slug: string; report: string; m: Missing; who: Portfolio[]; choice: Missing["choice"] };
export function gapsOf(decks: DeckRow[]): Gap[] {
  const by = new Map<string, Gap>();
  for (const d of decks) for (const m of d.cell.missing) {
    const key = [d.slug, m.insert ?? m.page, m.parts.join(), m.fix.join(), m.choice ?? ""].join("|");
    const g = by.get(key);
    if (g) g.who.push(d.portfolio); else by.set(key, { key, slug: d.slug, report: d.report, m, who: [d.portfolio], choice: m.choice });
  }
  return [...by.values()].sort((a, b) => Number(!!a.choice) - Number(!!b.choice));
}
/** What a choice about a page changes for one portfolio. */
export function decided(e: Each | undefined, slug: string, m: Missing, choice: Missing["choice"]): Each {
  const put = <T,>(x: Record<string, T[]> | undefined, v: T, on: boolean) => ({ ...x, [slug]: [...(x?.[slug] ?? []).filter((y) => y !== v), ...(on ? [v] : [])] });
  if (m.insert) return { ...e, without: put(e?.without, m.insert, choice === "out") };
  return { ...e, off: put(e?.off, m.page!, choice === "out"), fine: put(e?.fine, m.page!, choice === "fine") };
}

/** Decks with the same pages, so checking one says how the others look. Those held back are in none. `more`: the disclosures
 *  a deck has beyond the first one's (those are kept, and tried, on the shared pages). */
export type Alike = { slug: string; report: string; decks: (DeckRow & { more: string[] })[]; without: string[] };
export function alike(decks: DeckRow[]): Alike[] {
  const by = new Map<string, Alike>();
  for (const d of decks) {
    if (!d.cell.ready) continue;
    const without = [...d.cell.off, ...d.cell.missing.filter((m) => m.insert && m.choice === "out").map((m) => m.title)];
    const key = JSON.stringify([d.slug, without, d.cell.missing.filter((m) => m.choice === "fine").map((m) => m.title)]);
    const a = by.get(key);
    if (a) a.decks.push({ ...d, more: d.cell.disclosures.filter((x) => !a.decks[0].cell.disclosures.includes(x)) }); else by.set(key, { slug: d.slug, report: d.report, decks: [{ ...d, more: [] }], without });
  }
  return [...by.values()];
}

/** "no benchmark is set up", "no data for returns and performance chart" */
export function whyMissing(m: Missing): string {
  const parts = m.parts.length < 3 ? m.parts.join(" and ") : `${m.parts.slice(0, -1).join(", ")} and ${m.parts[m.parts.length - 1]}`;
  return m.fix[0] === "benchmark" ? "no benchmark is set up" : m.all ? "no data" : `no data for ${parts}`;
}
