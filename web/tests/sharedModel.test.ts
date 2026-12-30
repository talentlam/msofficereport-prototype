import { test } from "node:test";
import assert from "node:assert/strict";
import { audienceChosen, audienceText, beforeIt, day, diffWords, inForce, latest, ownReports, pagesText, plural, popupPlace, scheduled, standing, suggestStart, verdict } from "../src/sharedModel.ts";
import type { FieldDef, Group, Page, TryResult } from "../src/sharedModel.ts";

const page = (versions: Partial<Page["versions"][number]>[]): Page => ({ id: "p", kind: "disclosure", name: "P", owner: "Compliance", order: 1,
  versions: versions.map((v, n) => ({ v: n + 1, status: "approved", effective: "2026-01-01", ...v })) });
const fields: Record<string, FieldDef> = { region: { label: "Region", about: "client", words: "clients in", values: ["UK", "EU"] } };
const group = (key: string, clients: number, pages: string[] = []): Group => ({ key, report: "r", report_name: "R", clients, sample: [], changes: [], pages });

test("the version in use changes on its day; a draft never starts by itself", () => {
  const p = page([{}, { effective: "2027-01-01" }, { effective: "2026-06-01", status: "draft" }]);
  assert.equal(inForce(p, "2026-12-31")?.v, 1);
  assert.equal(inForce(p, "2027-01-01")?.v, 2);
  assert.deepEqual(p.versions.map((v) => standing(p, v, "2026-12-31")), ["in use", "scheduled", "draft"]);
  assert.deepEqual(p.versions.map((v) => standing(p, v, "2027-01-01")), ["ended", "in use", "draft"]);
  assert.deepEqual(scheduled(p, "2026-12-31").map((v) => v.v), [2]);
});

test("a withdrawn page is not in use, and a new change starts from the last real wording", () => {
  const p = page([{ text: "a" }, { effective: "2027-01-01", text: "b" }, { effective: "2027-04-01", withdrawn: true }]);
  assert.equal(inForce(p, "2027-05-01"), null);
  assert.equal(latest(p)?.text, "b");
  assert.equal(beforeIt(p, p.versions[1])?.v, 1);
});

test("the suggested start is a quarter start at least two weeks away", () => {
  assert.equal(suggestStart("2026-11-02"), "2027-01-01");
  assert.equal(suggestStart("2026-12-26"), "2027-04-01"); // 1 January is only six days off
  assert.equal(suggestStart("2027-01-01"), "2027-04-01");
});

test("audiences in words: nobody is never shown as every client", () => {
  assert.equal(audienceText({}, fields), "Every client");
  assert.equal(audienceText({ clients: [] }, fields), "Nobody yet");
  assert.equal(audienceText({ clients: ["a"] }, fields, { a: "Example Endowment" }), "Example Endowment only");
  assert.equal(audienceText({ rules: [{ field: "region", in: ["UK", "EU"] }] }, fields), "Clients in UK or EU");
  assert.ok(audienceChosen({}) && !audienceChosen({ clients: [] }) && !audienceChosen({ rules: [{ field: "region", in: [] }] }));
});

test("a rewording shows only the words that changed", () => {
  assert.deepEqual(diffWords("Capital is at risk.", "Your capital is at risk.").filter((x) => x.k === "same").map((x) => x.t).join(""), " is at risk.");
  assert.deepEqual(diffWords("same", "same"), [{ t: "same", k: "same" }]);
});

test("a test run is finished when every group is tried, and one bad group counts against it", () => {
  const g = [group("g1", 900), group("g2", 100)];
  const ok = { ok: true } as TryResult, bad = { ok: false } as TryResult;
  assert.equal(verdict(g, { g1: ok }).finished, false);
  assert.deepEqual([verdict(g, { g1: ok, g2: ok }).finished, verdict(g, { g1: ok, g2: ok }).covered], [true, 1000]);
  assert.deepEqual(verdict(g, { g1: ok, g2: bad }).bad.map((x) => x.key), ["g2"]);
  assert.equal(verdict([], {}).finished, false);
});

test("combinations are told apart by the disclosures not everyone gets", () => {
  const g = [group("g1", 2, ["About", "UK and EU"]), group("g2", 1, ["About"])];
  assert.equal(pagesText(g[0], g), "The usual ones and UK and EU");
  assert.equal(pagesText(g[1], g), "The usual ones");
});

test("dates and counts as people write them", () => {
  assert.equal(day("2027-03-01"), "1 Mar 2027");
  assert.equal(plural(1, "client"), "1 client");
  assert.equal(plural(5000, "client"), "5,000 clients");
});

test("reports started here are listed at their latest version; releases of our own reports are not", () => {
  const rel = (v: number, slug: string | null) => ({ v, effective: "2027-01-01", by: "A", on: "2026-12-01", note: "", clients: v, report: { slug, name: `R${v}`, kind: "custom" as const, clients: v } });
  const got = ownReports({ "quarterly:GBP": [rel(2, null), rel(1, null)], quarterly: [rel(1, "quarterly")], gone: [] });
  assert.deepEqual(got.map((x) => [x.key, x.r.v]), [["quarterly:GBP", 2]]);
});

test("a popup stays inside the window: sideways, below or above its button", () => {
  const at = (left: number, top: number) => ({ left, top, bottom: top + 36 }), big = { width: 1920, height: 970 };
  assert.deepEqual(popupPlace(at(500, 300), 290, big), { left: 0, up: false, maxHeight: 480 }); // room enough: in line with the button
  assert.equal(popupPlace(at(1800, 300), 290, big).left, 1920 - 290 - 8 - 1800); // near the right edge: moved left
  assert.equal(popupPlace(at(2, 300), 290, big).left, 6);
  const low = popupPlace(at(500, 325), 290, { width: 1280, height: 600 });
  assert.deepEqual([low.up, low.maxHeight], [true, 313]); // more room above
  assert.deepEqual([popupPlace(at(500, 325), 290, { width: 1280, height: 720 }).up, popupPlace(at(500, 325), 290, { width: 1280, height: 720 }).maxHeight], [false, 347]);
});
