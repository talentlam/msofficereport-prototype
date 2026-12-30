/** Shared pages (covers and disclosures kept once and inserted into every report): the pure part.
 *  The rules are applied on the server (otpl/shared.py); this file only decides what to show. */
import type { Insert } from "./pagesModel";
import type { Each, Portfolio } from "./portfolioModel";
export type Audience = { rules?: { field: string; in: string[] }[]; clients?: string[]; portfolios?: Record<string, string[]> }; // which of a client's portfolios, when not all
export type Version = { v: number; effective: string; status: "draft" | "approved"; note?: string; text?: string; audience?: Audience;
  design?: string; color?: string; footer?: string; withdrawn?: boolean; tested?: { sha: string; on: string; decks: number; clients: number; ok: boolean };
  approved_by?: string; approved_on?: string };
export type Page = { id: string; kind: "cover" | "disclosure"; name: string; owner: string; about?: string; order: number; versions: Version[] };
export type Doc = { pages: Page[] };
export type FieldDef = { label: string; about: "client" | "report"; words: string; values: string[] };
export type Client = { id: string; name: string; region: string | null; type: string | null; holds: string[]; reports: string[]; like: string; new: boolean;
  off?: Record<string, number[]>; // pages switched off for them, by report
  inserts?: Record<string, Insert[]>; // pages of their own put into a standard report, by report
  portfolios?: Portfolio[]; each?: Record<string, Each>; // several portfolios, and what was decided for each (portfolioModel.ts)
  portfolio?: { id: string; name: string }; // the client as seen for one of them
  settings?: Record<string, string> }; // chosen for them instead of what is on record: {parameter: value} or {"report:parameter": value}
export type Group = { key: string; report: string; report_name: string; clients: number; decks?: number; sample: { id: string; name: string; client?: string }[]; // `id` and `name` say which portfolio, where a client has several
  like?: string;
  changes: { what: string; how: string; name: string }[]; pages: string[]; off?: number[]; inserts?: string[] };
export type Impact = { on: string; clients: number; decks: number; all_clients: number; reports: { slug: string; name: string; kind: string; clients: number }[];
  off?: { clients: number; pages: Record<string, number> } | null; // clients of a standard report with pages switched off
  inserts?: { id: string; name: string; pages: string[]; lost: string[]; waiting: string[] }[]; // clients with pages of their own in it
  groups: Group[]; cannot_tell: { count: number; sample: { id: string; name: string; missing: string[] }[] } };
/** What the open report is: one from the inventory (standard or custom), or a new one nobody receives yet. */
export type Origin = { slug: string | null; name: string; kind: "standard" | "custom" | "new"; clients: number; who?: string[];
  key?: string; aud?: Audience; names?: Record<string, string> }; // a report started here: where its versions are kept, and who was chosen

export function todayIso(d = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
/** "1 Mar 2027" (the date as written, whatever the time zone). */
export function day(iso: string | undefined): string {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1]} ${y}`;
}
export function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(b + "T00:00:00Z") - Date.parse(a + "T00:00:00Z")) / 86400000);
}
/** The next quarter start at least two weeks away: a sensible first suggestion for when a change starts. */
export function suggestStart(today: string): string {
  let [y, m] = today.split("-").map(Number);
  for (;;) {
    m = Math.floor((m - 1) / 3) * 3 + 4;
    if (m > 12) { m = 1; y += 1; }
    const s = `${y}-${String(m).padStart(2, "0")}-01`;
    if (daysBetween(today, s) >= 14) return s;
  }
}
/** Where a popup goes so that all of it is in the window: in line with its button, moved sideways as far as needed, below it
 *  or, where there is clearly more room, above it, and never taller than that room. */
export function popupPlace(button: { left: number; top: number; bottom: number }, width: number, window: { width: number; height: number }, gap = 8): { left: number; up: boolean; maxHeight: number } {
  const left = Math.max(gap, Math.min(button.left, window.width - width - gap)) - button.left;
  const below = window.height - button.bottom - 4 - gap, above = button.top - 4 - gap, up = below < 300 && above > below;
  return { left, up, maxHeight: Math.max(120, Math.min(480, up ? above : below)) };
}
export function plural(n: number, one: string, many = one + "s"): string { return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`; }

export function inForce(p: Page, on: string): Version | null {
  const ok = p.versions.filter((v) => v.status === "approved" && v.effective <= on).sort((a, b) => (a.effective === b.effective ? a.v - b.v : a.effective < b.effective ? -1 : 1));
  const best = ok[ok.length - 1];
  return best && !best.withdrawn ? best : null;
}
/** What a new change starts from: the last approved version, even one that hasn't started, so it isn't undone by accident. */
export function latest(p: Page): Version | null {
  return p.versions.filter((v) => v.status === "approved" && !v.withdrawn).sort((a, b) => (a.effective === b.effective ? b.v - a.v : a.effective < b.effective ? 1 : -1))[0] ?? null;
}
/** The version clients have just before this one starts. */
export function beforeIt(p: Page, v: { v: number; effective: string }): Version | null {
  return inForce({ ...p, versions: p.versions.filter((x) => x.v !== v.v && (x.effective < v.effective || (x.effective === v.effective && x.v < v.v))) }, v.effective);
}
export function draftOf(p: Page): Version | null { return p.versions.find((v) => v.status === "draft") ?? null; }
export function scheduled(p: Page, on: string): Version[] {
  return p.versions.filter((v) => v.status === "approved" && v.effective > on).sort((a, b) => (a.effective < b.effective ? -1 : 1));
}
/** Where a version stands, in the words the timeline uses. */
export function standing(p: Page, v: Version, on: string): "draft" | "scheduled" | "in use" | "ended" {
  if (v.status === "draft") return "draft";
  if (v.effective > on) return "scheduled";
  const last = p.versions.filter((x) => x.status === "approved" && x.effective <= on).sort((a, b) => (a.effective === b.effective ? a.v - b.v : a.effective < b.effective ? -1 : 1)).pop();
  return last?.v === v.v ? "in use" : "ended";
}
export function audienceText(a: Audience | undefined, fields: Record<string, FieldDef>, names: Record<string, string> = {}): string {
  if (a?.clients && !a.clients.length) return "Nobody yet";
  if (a?.clients?.length) return a.clients.length <= 2 ? a.clients.map((c) => names[c] ?? c).join(" and ") + " only" : `${a.clients.length} named clients`;
  const or = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} or ${xs[xs.length - 1]}`);
  const parts = (a?.rules ?? []).filter((r) => r.in.length).map((r) => `${fields[r.field]?.words ?? r.field} ${or(r.in)}`);
  const s = parts.join(", and ");
  return s ? s[0].toUpperCase() + s.slice(1) : "Every client";
}
/** An audience someone has finished choosing: "clients that match" needs a rule, "named clients" a name. */
export function audienceChosen(a: Audience | undefined): boolean {
  if (a?.clients) return a.clients.length > 0;
  return !a?.rules || a.rules.some((r) => r.in.length > 0);
}
/** Word-by-word difference, for showing a rewording in place. */
export function diffWords(a: string, b: string): { t: string; k: "same" | "out" | "in" }[] {
  const cut = (s: string) => s.split(/(\s+|[,.;:])/).filter(Boolean);
  const x = cut(a), y = cut(b);
  const L = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: { t: string; k: "same" | "out" | "in" }[] = [];
  const push = (t: string, k: "same" | "out" | "in") => { const l = out[out.length - 1]; if (l && l.k === k) l.t += t; else if (t) out.push({ t, k }); };
  let i = 0, j = 0;
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) { push(x[i], "same"); i++; j++; }
    else if (i < x.length && (j >= y.length || L[i + 1][j] >= L[i][j + 1])) push(x[i++], "out");
    else push(y[j++], "in");
  }
  return out;
}
/** What a group of clients would see, in words: "UK and EU clients reworded, Funds added". */
/** What sets one combination apart: the disclosures not every combination gets. */
export function pagesText(g: Group, all: Group[]): string {
  const extra = (g.pages ?? []).filter((p) => !all.every((x) => x.pages?.includes(p)));
  const twin = all.slice(0, all.indexOf(g)).some((x) => x.pages?.join() === g.pages?.join() && String(x.off ?? "") === String(g.off ?? "") && String(x.inserts ?? "") === String(g.inserts ?? ""));
  return (extra.length ? `The usual ones and ${extra.join(", ")}` : "The usual ones") + (twin ? " (different data)" : "");
}
export function changesText(g: Group): string {
  return g.changes.map((c) => (c.what === "cover" ? (c.how === "new look" ? `${c.name}: new look` : `${c.how}: ${c.name}`) : `${c.name} ${c.how}`)).join(", ") || "same shared pages";
}
export type TryResult = { client: { id: string; name: string }; on: string; ok: boolean; slides: number; slides_before: number | null; problems: string[]; warnings?: string[];
  changed: { how: string; before: number | null; after: number | null; title: string }[]; after?: Deck; before?: Deck };
export type Deck = { slides: unknown[]; slide_size: [number, number]; file_b64: string };
export function verdict(groups: Group[], results: Record<string, TryResult>): { done: number; ok: number; bad: Group[]; covered: number; finished: boolean } {
  const got = groups.filter((g) => results[g.key]);
  const bad = got.filter((g) => !results[g.key].ok);
  return { done: got.length, ok: got.length - bad.length, bad, covered: got.filter((g) => results[g.key].ok).reduce((n, g) => n + g.clients, 0), finished: groups.length > 0 && got.length === groups.length };
}
/** Different report versions a client list gets when a change starts with a few first. */
export type Release = { report?: Origin; v: number; effective: string; by: string; on: string; note: string; clients: number; pilot?: { clients: string[]; until: string } };

/** Reports started in this browser (new ones, and a standard report changed for some clients), at their latest version. */
export function ownReports(releases: Record<string, Release[]>): { key: string; r: Release }[] {
  return Object.keys(releases).map((key) => ({ key, r: [...releases[key]].sort((a, b) => b.v - a.v)[0] })).filter((x) => !!x.r?.report && !x.r.report.slug);
}
