/** Matching an uploaded report to the data store (otpl/report_match.py): what was recognised, and what of it is used. Pure. */
import { type Link, type Part, settled } from "./pagesModel.ts";
import { bindingFor, type BindingIndex } from "./fieldLookup.ts";

export type MatchPart = { slot: string; slide: number; title: string; kind: "table" | "chart"; name: string; how: "figures" | "headings" | null; link: Link | null; source: string | null; part: Part };
export type TypedValue = { slide: number; slide_id: number; shape_id: number; frame: number; para: number; start: number; end: number; typed: string; token: string; path: string; label: string };
export type TypedText = { slide: number; slide_id: number; shape_id: number; title: string; slot: string; name: string; typed: string };
export type Match = { client: { id: string; name: string } | null; found: boolean; parts: MatchPart[]; values: TypedValue[]; texts: TypedText[];
  contents: { slide: number; slide_id: number; shape_id: number; slot: string } | null; sections: Record<string, string> };

/** The parts of a report nothing fills yet: their figures are the ones typed in the deck, the same for every client. */
export function unfilled(m: { slots?: { id: string; type: string }[]; shared?: { disclosures?: { slot: string } | null } | null } | null, index: BindingIndex | null): string[] {
  if (!m || !index) return [];
  return (m.slots ?? []).filter((s) => s.type !== "toc" && s.type !== "image" && s.id !== m.shared?.disclosures?.slot && !bindingFor(index, s.id)).map((s) => s.id);
}

/** What was recognised by its figures is settled; a guess waits for someone to look at it. */
export const startWith = (r: Match): Record<string, Part> => Object.fromEntries(r.parts.map((p) => [p.slot, { ...p.part, id: p.slot, use: p.link ? "data" : null, link: p.link }]));

export type ValueLine = { key: string; label: string; typed: string; places: TypedValue[] };
/** The typed values, one line for each thing they say: "the client's name, on 3 slides". */
export function valueLines(values: TypedValue[]): ValueLine[] {
  const by = new Map<string, ValueLine>();
  for (const v of values) {
    const l = by.get(v.path);
    if (l) { l.places.push(v); if (!l.typed.split(", ").includes(v.typed) && v.path !== "slide.number") l.typed += `, ${v.typed}`; }
    else by.set(v.path, { key: v.path, label: v.label, typed: v.path === "slide.number" ? "1, 2, 3…" : v.typed, places: [v] });
  }
  return [...by.values()];
}

/** What is sent to be connected: the parts that are settled, and everything else that wasn't turned down. */
export function accepted(r: Match, parts: Record<string, Part>, no: Set<string>) {
  return { parts: r.parts.filter((p) => settled(parts[p.slot])).map((p) => ({ slot: p.slot, link: parts[p.slot].use === "data" ? parts[p.slot].link : null, part: parts[p.slot] })),
    values: r.values.filter((v) => !no.has(v.path)), texts: r.texts.filter((t) => !no.has(`text:${t.slot}`)), contents: no.has("contents") ? null : r.contents, sections: r.sections };
}

export type Tally = { all: number; sure: number; guess: number; none: number };
export const tally = (r: Match): Tally => ({ all: r.parts.length, sure: r.parts.filter((p) => p.how === "figures").length, guess: r.parts.filter((p) => p.how === "headings").length, none: r.parts.filter((p) => !p.how).length });
