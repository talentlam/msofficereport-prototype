/** A client's sample beside our reports: the pure part. Matching and the suggested start come from the server (otpl/compare.py). */
export type Near = { key: string; score: number; both?: string[]; theirs_only?: string[] };
export type SamplePage = { slide: number; title: string; shared: "cover" | "contents" | "disclosures" | null; closest: Near[]; match: "sure" | "check" | "none"; picture: boolean };
export type OurPage = { key: string; title: string; reports: string[]; report: string; slide: number };
export type Comparison = { pages: SamplePage[]; slide_size: [number, number]; ours: OurPage[] };
export type Choice = { use: "ours" | "theirs" | "out"; key?: string };
export type Choices = Record<number, Choice>;
export type Suggestion = { start: "standard" | "ours" | "sample" | null; report: { slug: string; name: string; covers: number[]; extra: string[] } | null; wanted: number;
  lend: string[]; build: number[]; missing_data: { key: string; fields: string[]; fix: string[] }[] | null };
/** One comparison in progress; `also` are the cover-like pages someone wants compared after all. */
export type Compared = { file: File; name: string; res: Comparison; choices: Choices; also: number[] };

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

export const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
export function whyText(n: Near): { both: string; missing: string } {
  return { both: n.both?.length ? `Both show ${list(n.both)}.` : "", missing: n.theirs_only?.length ? `Not found on ours: ${n.theirs_only.join(", ")}.` : "" };
}

export type Outcome = { title: string; why: string; todo: { label: string; items: string[] }[]; without: string[] };
/** The suggestion in words. `without`: what the client would go without if they got the closest standard report as it is. */
export function outcome(s: Suggestion, c: Compared, reportName: (slug: string) => string, sourceName: (t: string) => string): Outcome {
  const ours = new Map(c.res.ours.map((p) => [p.key, p]));
  const page = (n: number) => pageName(c.res.pages[n]);
  const title = (k: string) => ours.get(k)?.title ?? k;
  const n = s.report?.covers.length ?? 0;
  const without = Object.entries(c.choices).filter(([k, v]) => v.use !== "out" && !s.report?.covers.includes(Number(k))).map(([k]) => page(Number(k)));
  const todo: Outcome["todo"] = [];
  const add = (label: string, items: string[]) => { if (items.length) todo.push({ label, items }); };
  if (s.start === "ours") add("Add from our other reports", s.lend.map((k) => `${title(k)} (${reportName(ours.get(k)!.report)})`));
  if (s.start === "sample") add("Pages we already have, with their data", Object.values(c.choices).filter((v) => v.use === "ours").map((v) => `${title(v.key!)} (${reportName(ours.get(v.key!)!.report)})`));
  if (s.start !== "standard") add("Build new, like theirs", s.build.map(page));
  if (s.start === "ours") add("Take out, they didn't ask for it", s.report!.extra.map(title));
  if (s.start === "standard") add("They also get", s.report!.extra.map(title));
  add("Data this client doesn't have yet", (s.missing_data ?? []).map((m) => `${title(m.key)}: ${list(m.fix.map(sourceName))}`));
  const pages = (k: number) => `${k} page${k === 1 ? "" : "s"}`;
  if (s.start === "standard") return { title: `Send the standard ${s.report!.name}`, why: s.wanted === 1 ? "It has the page they asked for, so there is no extra report to look after." : `It has all ${pages(s.wanted)} they asked for, so there is no extra report to look after.`, todo, without: [] };
  if (s.start === "ours") return { title: `Make them their own report, starting from our ${s.report!.name}`, why: `It already has ${n} of the ${pages(s.wanted)} they asked for.`, todo, without };
  return { title: "Make them their own report, starting from their sample", why: s.report ? `Our closest report, ${s.report.name}, has only ${n} of the ${pages(s.wanted)} they asked for.` : "None of our reports has a page they asked for.", todo, without };
}
export function outcomeText(o: Outcome, who: string): string {
  return [`${who ? `${who}: ` : ""}${o.title}. ${o.why}`, ...o.todo.map((t) => `${t.label}:\n${t.items.map((i) => `- ${i}`).join("\n")}`)].join("\n\n");
}
