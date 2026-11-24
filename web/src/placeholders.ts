// Pure helpers for making placeholders: detect what a piece of text is, suggest a name and a format, turn the
// text into a starting data value, and find data-looking text that isn't a placeholder yet.
import type { Json } from "./api";

export const TOKEN = /\{\{\s*([@.]?[A-Za-z_][\w.\[\]-]*|\.)\s*((?:\|[^|}]*)*)\}\}/g;
export const NAME_RE = /^[A-Za-z_]\w*(\.[A-Za-z_]\w*)*$/;

export type Fmt = { value: string; label: string; kind: "text" | "number" | "date" };
export const FORMATS: Fmt[] = [
  { value: "", label: "unchanged", kind: "text" },
  { value: "upper", label: "UPPER CASE", kind: "text" },
  { value: "title", label: "Title Case", kind: "text" },
  { value: "number", label: "number", kind: "number" },
  { value: "number:1", label: "number, 1 decimal", kind: "number" },
  { value: "number:2", label: "number, 2 decimals", kind: "number" },
  { value: "currency", label: "dollars", kind: "number" },
  { value: "currency:EUR", label: "euros", kind: "number" },
  { value: "currency:GBP", label: "pounds", kind: "number" },
  { value: "pct", label: "percent", kind: "number" },
  { value: "pct:1", label: "percent, 1 decimal", kind: "number" },
  { value: "signed_pct:1", label: "percent with + / −", kind: "number" },
  { value: "arrow", label: "trend arrow", kind: "number" },
  { value: "date:%K quarter %Y", label: "quarter in words", kind: "date" },
  { value: "date:Q%Q %Y", label: "quarter", kind: "date" },
  { value: "date:Q%Q", label: "quarter only", kind: "date" },
  { value: "date:%B", label: "month only", kind: "date" },
  { value: "date:%Y", label: "year only", kind: "date" },
  { value: "date:%B %Y", label: "month and year", kind: "date" },
  { value: "date:%b %Y", label: "short month and year", kind: "date" },
  { value: "date:%B %d, %Y", label: "full date", kind: "date" },
  { value: "date:%b %d, %Y", label: "short date", kind: "date" },
  { value: "date:%d/%m/%Y", label: "day/month/year", kind: "date" },
  { value: "date:%m/%d/%Y", label: "month/day/year", kind: "date" },
  { value: "date:%Y-%m-%d", label: "ISO date", kind: "date" },
];
export const fmtKind = (f: string): Fmt["kind"] =>
  /^(number|currency|pct|signed_pct|arrow)/.test(f) ? "number" : f.startsWith("date") ? "date" : "text";

export function getPath(obj: Json, path: string): unknown {
  return path.split(".").reduce((o: Json, k) => (o && typeof o === "object" ? o[k] : undefined), obj);
}
export function setPath(obj: Json, path: string, value: unknown): Json {
  const out = { ...(obj ?? {}) };
  const keys = path.split(".");
  let cur: Json = out;
  for (const k of keys.slice(0, -1)) {
    cur[k] = cur[k] && typeof cur[k] === "object" && !Array.isArray(cur[k]) ? { ...cur[k] } : {};
    cur = cur[k];
  }
  cur[keys[keys.length - 1]] = value;
  return out;
}
export function deletePath(obj: Json, path: string): Json {
  const keys = path.split(".");
  if (!obj || typeof obj !== "object") return obj;
  if (keys.length === 1) { const { [keys[0]]: _, ...rest } = obj; return rest; }
  const [k, ...more] = keys;
  if (!obj[k] || typeof obj[k] !== "object") return obj;
  const inner = deletePath(obj[k], more.join("."));
  return Object.keys(inner).length ? { ...obj, [k]: inner } : deletePath(obj, k);
}

export const slug = (s: string, n = 32) =>
  s.toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "n$1").slice(0, n).replace(/_+$/, "");

// ------------------------------------------------------------------ what is this text?
const MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];
const MON = "(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\\.?";
const DATE_PATTERNS: [RegExp, string, (m: RegExpMatchArray) => [number, number, number]][] = [
  [new RegExp(`^${MON}\\s+(\\d{1,2}),?\\s+(\\d{4})$`, "i"), "", (m) => [+m[3], mon(m[1]), +m[2]]],
  [new RegExp(`^(\\d{1,2})\\s+${MON}\\s+(\\d{4})$`, "i"), "date:%d %B %Y", (m) => [+m[3], mon(m[2]), +m[1]]],
  [new RegExp(`^${MON}\\s+(\\d{4})$`, "i"), "date:%B %Y", (m) => [+m[2], mon(m[1]), 1]],
  [/^(\d{4})-(\d{2})-(\d{2})$/, "date:%Y-%m-%d", (m) => [+m[1], +m[2], +m[3]]],
  [/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/, "date:%m/%d/%Y", (m) => [+m[3], +m[1], +m[2]]],
];
// quarters: stored as the quarter's last day (2026-06-30), the usual "period end" of a quarterly report
const QWORD = "(first|second|third|fourth|1st|2nd|3rd|4th)";
const QN: Record<string, number> = { first: 1, second: 2, third: 3, fourth: 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4 };
const QEND = (y: number, q: number): [number, number, number] => [y, q * 3, [31, 30, 30, 31][q - 1]];
const QUARTER_PATTERNS: [RegExp, (m: RegExpMatchArray) => [number, number, number], (t: string) => string][] = [
  [new RegExp(`^${QWORD}\\s+quarter(\\s+of)?\\s+(\\d{4})$`, "i"), (m) => QEND(+m[3], QN[m[1].toLowerCase()]),
    (t) => `date:${/^\d/.test(t) ? "%O" : /^[A-Z]/.test(t) ? "%K" : "%k"} quarter${/\sof\s/i.test(t) ? " of" : ""} %Y`],
  [/^Q([1-4])\s+(\d{4})$/i, (m) => QEND(+m[2], +m[1]), () => "date:Q%Q %Y"],
  [/^(\d{4})\s+Q([1-4])$/i, (m) => QEND(+m[1], +m[2]), () => "date:%Y Q%Q"],
  [/^([1-4])Q\s*(\d{4})$/i, (m) => QEND(+m[2], +m[1]), () => "date:%QQ %Y"],
];
function mon(s: string) { return MONTHS.findIndex((x) => x.startsWith(s.toLowerCase().replace(".", "").slice(0, 3))) + 1; }

function parseDate(t: string): { iso: string; fmt: string } | null {
  for (const [re, get, fmtOf] of QUARTER_PATTERNS) {
    const m = t.match(re);
    if (!m) continue;
    const [y, mo, d] = get(m);
    return { iso: `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`, fmt: fmtOf(t) };
  }
  for (const [re, fmt0, get] of DATE_PATTERNS) {
    const fmt = fmt0 === "date:%B %Y" && /^[a-z]{3}\.?\s/i.test(t) && !/^may\s/i.test(t) ? "date:%b %Y" : fmt0;
    const m = t.match(re);
    if (!m) continue;
    const [y, mo, d] = get(m);
    if (!mo || mo > 12 || d > 31) continue;
    const longMonth = /^[a-z]+/i.test(t) && t.split(/\s/)[0].replace(/[.,]/g, "").length > 3;
    const f = fmt || (longMonth ? "date:%B %d, %Y" : "date:%b %d, %Y");
    return { iso: `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`, fmt: f };
  }
  return null;
}

/** The format a piece of text is most likely shown in. */
export function detectFormat(text: string): string {
  const t = text.trim();
  const dec = (s: string) => (s.split(".")[1] ?? "").replace(/\D/g, "").length;
  let m = t.match(/^([+\-−]?)(\d[\d,]*(?:\.\d+)?)\s?%$/);
  if (m) return m[1] ? `signed_pct:${dec(m[2])}` : `pct${dec(m[2]) ? `:${dec(m[2])}` : ""}`;
  m = t.match(/^[-−]?\s?([$€£])\s?\d/);
  if (m) return m[1] === "€" ? "currency:EUR" : m[1] === "£" ? "currency:GBP" : "currency";
  const d = parseDate(t);
  if (d) return d.fmt;
  if (/^[-−]?\d{1,3}(,\d{3})+(\.\d+)?$/.test(t) || /^[-−]?\d+\.\d+$/.test(t)) return dec(t) ? `number:${dec(t)}` : "number";
  if (/^[-−]?\d+$/.test(t)) return "number";
  return "";
}

/** The data value that, with `fmt`, shows `text` again: "$524,400" -> 524400, "12.4%" -> 0.124, "October 2026" -> "2026-10-01". */
export function seedValue(text: string, fmt: string): unknown {
  const t = text.trim();
  const kind = fmtKind(fmt);
  if (kind === "number") {
    const n = Number(t.replace(/−/g, "-").replace(/[^0-9.\-]/g, ""));
    if (t && !Number.isNaN(n)) return /pct/.test(fmt) && t.includes("%") ? Math.round(n * 1e6) / 1e8 : n;
  }
  if (kind === "date") return parseDate(t)?.iso ?? t;
  return t;
}

// ------------------------------------------------------------------ names
type Ctx = { slide: Json; shape: Json; para: Json; start: number; end: number; payload: Json; tokens: string[] };

function scalars(obj: Json, prefix = "", out: [string, unknown][] = []) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return out;
  for (const [k, v] of Object.entries(obj)) {
    const p = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v)) { if (!("rows" in v) && !("series" in v)) scalars(v, p, out); }
    else if (!Array.isArray(v)) out.push([p, v]);
  }
  return out;
}

function nearbyLabel({ slide, shape, para, start }: Ctx): string {
  const before = para.text.slice(0, start).replace(/[{}]/g, "");
  const m = before.match(/([A-Za-z][A-Za-z &/'-]{1,40}?)\s*[:\-–—]\s*$/);
  if (m) return m[1];
  const paras: Json[] = shape.paragraphs ?? [];
  if (para.cell && para.cell[0] > 0) {
    const head = paras.find((p) => p.cell && p.cell[0] === 0 && p.cell[1] === para.cell[1] && p.text.trim());
    if (head) return head.text;
  }
  const i = paras.indexOf(para);
  for (let k = i - 1; k >= 0; k--) {
    const t = paras[k].text.trim();
    if (t && !t.includes("{{") && t.length <= 40 && !paras[k].cell) return t;
    if (t) break;
  }
  // a short label just above the shape, overlapping it horizontally
  let best: { d: number; t: string } | null = null;
  for (const o of slide.shapes) {
    if (o === shape || o.kind !== "text") continue;
    const t = (o.paragraphs ?? []).map((p: Json) => p.text).join(" ").trim();
    if (!t || t.includes("{{") || t.length > 40) continue;
    const gap = shape.top - (o.top + o.height);
    const overlap = Math.min(o.left + o.width, shape.left + shape.width) - Math.max(o.left, shape.left);
    if (gap >= -shape.height * 0.2 && gap < shape.height * 1.5 + 200000 && overlap > 0 && (!best || gap < best.d)) best = { d: gap, t };
  }
  return best?.t ?? "";
}

/** The group (first part of the name): the one the shape's own placeholders use, else the slide title's last word. */
function groupOf({ slide, shape }: Ctx): string {
  const own = (shape.paragraphs ?? []).flatMap((p: Json) => [...p.text.matchAll(TOKEN)].map((m) => m[1].trim()))
    .filter((p: string) => /^[A-Za-z_]/.test(p) && !p.startsWith("slide.") && p.includes("."));
  if (own.length) return own[0].split(".")[0];
  const title = slide.shapes.find((s: Json) => s.title || s.name.toLowerCase() === "title");
  const t = title?.paragraphs?.[0]?.text?.trim();
  return (t && !t.includes("{{") && slug(t.split(/\s+/).slice(-1)[0] ?? "", 20)) || slug(shape.name.replace(/^slot:/, "").split(/[_\s]/)[0], 20) || `slide${slide.index + 1}`;
}

/** Up to four names for the selected text, best first: a matching data value, then label- and text-based names. */
export function suggestNames(ctx: Ctx): { name: string; why: string }[] {
  const text = ctx.para.text.slice(ctx.start, ctx.end).trim();
  const fmt = detectFormat(text);
  const seed = seedValue(text, fmt);
  const out: { name: string; why: string }[] = [];
  const add = (name: string, why: string) => { if (NAME_RE.test(name) && !out.some((o) => o.name === name)) out.push({ name, why }); };
  for (const [p, v] of scalars(ctx.payload)) {
    if (v !== null && v !== "" && (v === seed || String(v) === text)) add(p, "already in the data with this value");
  }
  // a date already in the data for the same quarter or month: reuse it, shown with this format
  if (fmtKind(fmt) === "date" && typeof seed === "string" && /^\d{4}-\d{2}/.test(seed)) {
    const per = /%[QKk]/.test(fmt) ? "quarter" : /%d/.test(fmt) ? "day" : /%[Bbm]/.test(fmt) ? "month" : "year";
    const key = (iso: string) => per === "quarter" ? `${iso.slice(0, 4)}Q${Math.floor((+iso.slice(5, 7) - 1) / 3)}` : per === "day" ? iso.slice(0, 10) : per === "month" ? iso.slice(0, 7) : iso.slice(0, 4);
    for (const [p, v] of scalars(ctx.payload)) {
      if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}/.test(v) && key(v) === key(seed)) add(p, `a date already in the data (${v}) in the same ${per}: reused, shown as “${text}”`);
    }
  }
  const group = groupOf(ctx);
  const label = nearbyLabel(ctx);
  if (label && slug(label) !== group) add(`${group}.${slug(label)}`, `from the label “${label.trim().slice(0, 30)}”`);
  // "12 months", "Top 10 holdings": a bare number is named after the word that follows it
  const next = ctx.para.text.slice(ctx.end).match(/^\s+([A-Za-z]{3,})/)?.[1];
  if (next && /^\d[\d,.]*$/.test(text)) add(`${group}.${slug(next)}`, `from “${text} ${next}”`);
  if (text && !/\d/.test(text) && text.length <= 40) add(`${group}.${slug(text)}`, "from the text");
  if (!out.length) add(`${group}.${fmtKind(fmt) === "date" ? "date" : fmtKind(fmt) === "number" ? "value" : "text"}`, "generic");
  return out.slice(0, 4);
}

// ------------------------------------------------------------------ find values not yet templatized
const VALUE_RE = new RegExp([
  `${MON}\\s+\\d{1,2},?\\s+\\d{4}`, `\\d{1,2}\\s+${MON}\\s+\\d{4}`, `${MON}\\s+\\d{4}`, `\\d{4}-\\d{2}-\\d{2}`, `\\d{1,2}/\\d{1,2}/\\d{4}`,
  `[-−]?\\s?[$€£]\\s?\\d[\\d,]*(?:\\.\\d+)?(?:\\s?[KMB]n?\\b)?`, `[+\\-−]?\\d[\\d,]*(?:\\.\\d+)?\\s?%`, `\\b\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?\\b`, `\\b\\d+\\.\\d+\\b`, `\\b\\d{2,}\\b`,
].join("|"), "gi");

export type Found = { slide: Json; shape: Json; para: Json; start: number; end: number; text: string; fmt: string; name: string; sure: boolean };

/** Data-looking text (amounts, percentages, dates, large numbers) outside placeholders, on the given slides. */
export function findValues(slides: Json[], payload: Json, tokens: string[]): Found[] {
  const out: Found[] = [];
  for (const slide of slides) {
    for (const shape of slide.shapes) {
      if (shape.slot_id && shape.kind !== "table") continue; // whole-box components are filled anyway
      for (const para of shape.paragraphs ?? []) {
        const busy = [...para.text.matchAll(TOKEN)].map((m) => [m.index!, m.index! + m[0].length]);
        for (const m of para.text.matchAll(VALUE_RE)) {
          const start = m.index! + (m[0].length - m[0].trimStart().length), end = m.index! + m[0].trimEnd().length;
          if (busy.some(([a, b]) => start < b && end > a)) continue;
          const text = para.text.slice(start, end);
          const fmt = detectFormat(text) || "number";
          const name = suggestNames({ slide, shape, para, start, end, payload, tokens })[0]?.name ?? "value";
          const sure = !/^\d+$/.test(text); // a bare whole number ("Top 10") is often wording, not data: offered, not ticked
          out.push({ slide, shape, para, start, end, text, fmt, name, sure });
        }
      }
    }
  }
  return out;
}

/** Every other place `text` appears in the deck (outside placeholders): [{slide, shape, count}]. */
export function occurrences(slides: Json[], text: string): { slide: Json; shape: Json; count: number }[] {
  if (!text.trim()) return [];
  const out = [];
  for (const slide of slides) {
    for (const shape of slide.shapes) {
      let count = 0;
      for (const p of shape.paragraphs ?? []) {
        let k = 0;
        while ((k = p.text.indexOf(text, k)) >= 0) { count++; k += text.length; }
      }
      if (count) out.push({ slide, shape, count });
    }
  }
  return out;
}

/** The smallest range to replace to turn `a` into `b`, so formatting outside it is kept. */
export function diff(a: string, b: string) {
  let s = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s++;
  let e = 0;
  while (e < a.length - s && e < b.length - s && a[a.length - 1 - e] === b[b.length - 1 - e]) e++;
  return { start: s, end: a.length - e, text: b.slice(s, b.length - e) };
}
