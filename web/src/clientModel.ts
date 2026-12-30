/** A client's settings: what their reports run with, and what a change to them does. Pure; tested with node --test. */
import type { Client } from "./sharedModel";

export type Choice = Record<string, string>;
export type SettingRow = { key: string; name: string; label: string; by: "client" | "report" | "run"; about: string; value: string | null; shown: string; record: string | null; record_shown: string;
  options: { value: string; label: string }[]; leads_to: { label: string; value: string }[] };
export type BoardPage = { id: number; title: string; fixed: string | null; uses: string[]; changes: { part: string; how: string }[]; missing: string[]; stays: string[] };
export type BoardReport = { slug: string; name: string; cadence: string; settings: SettingRow[]; pages: BoardPage[] };
export type Board = { settings: SettingRow[]; reports: BoardReport[] };

/** What a run for this client is given (as otpl/estate.py run_params): their portfolio, and what was chosen for them. */
export function runSettings(c: Pick<Client, "id" | "like" | "settings"> | null | undefined, slug?: string): Choice {
  if (!c) return {};
  const out: Choice = { portfolio_id: c.like || c.id };
  for (const [k, v] of Object.entries(c.settings ?? {})) {
    const at = k.lastIndexOf(":"), report = at < 0 ? "" : k.slice(0, at), name = k.slice(at + 1);
    if (v && name !== "portfolio_id" && (!report || report === slug)) out[name] = v;
  }
  return out;
}

/** One choice made; choosing what is on record anyway keeps nothing, so a later change of the record still counts. */
export function choose(settings: Choice, key: string, value: string, record: string | null): Choice {
  const out = { ...settings };
  if (!value || value === record) delete out[key]; else out[key] = value;
  return out;
}

export const sameChoice = (a: Choice = {}, b: Choice = {}) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

/** What was tried in a report's data journey, as this client's own settings: `kinds` says who sets each parameter. */
export function keepTried(settings: Choice, tried: Choice, kinds: Record<string, string | undefined>, slug?: string): Choice {
  const out = { ...settings };
  for (const [n, v] of Object.entries(tried)) {
    const by = kinds[n];
    if (n === "portfolio_id" || !(by === "client" || (by === "report" && slug))) continue;
    const key = by === "report" ? `${slug}:${n}` : n;
    if (v) out[key] = v; else delete out[key];
  }
  return out;
}

/** The pages a setting is used on, over all the reports shown. */
export function usedOn(b: Board, s: Pick<SettingRow, "key" | "name">): { report: string; title: string }[] {
  const slug = s.key.includes(":") ? s.key.slice(0, s.key.lastIndexOf(":")) : null;
  return b.reports.filter((r) => !slug || r.slug === slug).flatMap((r) => r.pages.filter((p) => p.uses.includes(s.name)).map((p) => ({ report: r.name, title: p.title })));
}

export const changedPages = (b: Board) => b.reports.flatMap((r) => r.pages.filter((p) => p.changes.length).map((p) => ({ report: r, page: p })));

/** "2 pages in 1 report change; the other 11 stay the same." */
export function reachText(b: Board): string {
  const n = changedPages(b), all = b.reports.reduce((k, r) => k + r.pages.length, 0), reports = new Set(n.map((x) => x.report.slug)).size;
  if (!n.length) return "No page changes.";
  const rest = all - n.length;
  return `${n.length} page${n.length === 1 ? "" : "s"}${b.reports.length > 1 ? ` in ${reports} report${reports === 1 ? "" : "s"}` : ""} change${n.length === 1 ? "s" : ""}${rest ? `; the other ${rest} stay the same` : ""}.`;
}
