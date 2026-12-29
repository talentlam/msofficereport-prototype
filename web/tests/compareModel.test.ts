import { test } from "node:test";
import assert from "node:assert/strict";
import { acceptSure, decideKind, firstLook, guess, nextOpen, outcome, outcomeText, toDecide, whyText, type Compared, type SamplePage, type Suggestion, reportNameOf, arranged, placed } from "../src/compareModel.ts";

const page = (slide: number, title: string, match: SamplePage["match"], shared: SamplePage["shared"] = null): SamplePage => ({ slide, title, match, shared, picture: false, closest: [{ key: `r/${slide}`, score: 0.9 }] });
const c = (choices: Compared["choices"] = {}, also: number[] = []): Compared => ({ file: null as unknown as File, name: "Sample", choices, also,
  res: { slide_size: [16, 9], pages: [page(0, "Cover", "none", "cover"), page(1, "Sectors", "sure"), page(2, "", "none"), page(3, "Gifts", "check")],
    ours: [1, 2, 3].map((n) => ({ key: `r/${n}`, title: `Ours ${n}`, reports: ["r"], report: "r", slide: n })) } });

test("pages that need a look come first; the cover isn't listed unless asked for", () => {
  assert.deepEqual([toDecide(c()).look.map((p) => p.slide), toDecide(c()).sure.map((p) => p.slide), toDecide(c()).shared.length], [[2, 3], [1], 1]);
  assert.deepEqual(toDecide(c({}, [0])).look.map((p) => p.slide), [0, 2, 3]);
});
test("accepting the clear matches keeps decisions already made and never touches the others", () => {
  assert.deepEqual(acceptSure(c()), { 1: { use: "ours", key: "r/1" } });
  assert.deepEqual(acceptSure(c({ 1: { use: "out" } })), { 1: { use: "out" } });
});
test("after a decision the next open page follows, going round", () => {
  assert.equal(nextOpen(c(), {}, null), 2);
  assert.equal(nextOpen(c(), { 1: { use: "out" }, 3: { use: "out" } }, 1), 2);
  assert.equal(nextOpen(c(), { 1: { use: "out" }, 2: { use: "out" }, 3: { use: "out" } }, 3), null);
});
test("the reasons name the columns", () => {
  assert.deepEqual(whyText({ key: "k", score: 1, both: ["Rating", "Weight"], theirs_only: ["Issues"] }), { both: "Both show Rating and Weight.", missing: "Not found on ours: Issues." });
});
test("the outcome says what to add, build and take out, and what the standard report would lack", () => {
  const s: Suggestion = { start: "ours", report: { slug: "r", name: "Equity pack", covers: [1], extra: ["r/3"], extra_ids: [3] }, wanted: 2, lend: [], inserts: [], build: [2], missing_data: [{ key: "r/1", fields: ["Sectors"], fix: ["holdings"] }] };
  const o = outcome(s, c({ 1: { use: "ours", key: "r/1" }, 2: { use: "theirs" }, 3: { use: "out" } }), () => "R", (t) => t);
  assert.equal(o.title, "Send the standard Equity pack with 1 insert, without Ours 3");
  assert.match(o.why, /^It has 1 of the 2 pages.*Page 3 \(no title\) is put in for this client only\.$/);
  assert.deepEqual(o.todo.map((t) => t.label), ["Inserted, from their file", "Switched off for them, they didn't ask for it", "Data this client doesn't have yet"]);
  assert.deepEqual(o.without, ["Page 3 (no title)"]);
  assert.match(outcomeText(o, "Contoso"), /^Contoso: Send the standard Equity pack with 1 insert/);
});

const near = (covers: number[], wanted: number): Suggestion => ({ start: "ours", report: covers.length ? { slug: "r", name: "Equity pack", covers, extra: ["r/3"], extra_ids: [3] } : null, wanted, lend: [], inserts: [], build: [], missing_data: null });
test("the first decision leans on how much of the request one report has, and names what it lacks", () => {
  assert.deepEqual(guess(c()), { 1: { use: "ours", key: "r/1" }, 2: { use: "theirs" }, 3: { use: "ours", key: "r/3" } });
  const f = firstLook(near([1, 3], 3), c());
  assert.deepEqual([f.lean, f.title, f.rest], ["standard", "This is partly like our Equity pack", ["Page 3 (no title)"]]);
  assert.match(firstLook(near([1, 2, 3], 3), c()).title, /close to our Equity pack/);
  assert.equal(firstLook(near([1], 3), c()).lean, "custom");
  assert.equal(firstLook(near([], 3), c()).lean, "custom");
});
test("choosing settles the clear pages and leaves the doubtful ones to a person", () => {
  assert.deepEqual(decideKind(c(), "standard").choices, { 1: { use: "ours", key: "r/1" } });
  assert.deepEqual(decideKind(c(), "custom").choices, { 1: { use: "ours", key: "r/1" }, 2: { use: "theirs" } });
});
test("pages they didn't ask for are switched off unless someone keeps them; custom stays custom", () => {
  const s: Suggestion = { ...near([1], 1), start: "standard", report: { ...near([1], 1).report!, extra: ["r/2", "r/3"], extra_ids: [2, 3] } };
  const all = c({ 1: { use: "ours", key: "r/1" }, 2: { use: "out" }, 3: { use: "out" } });
  assert.equal(outcome(s, all, () => "R", (t) => t).title, "Send the standard Equity pack, without Ours 2 and Ours 3");
  assert.equal(outcome(s, all, () => "R", (t) => t, ["r/2"]).title, "Send the standard Equity pack, without Ours 3");
  assert.match(outcome(s, { ...all, kind: "custom" }, () => "R", (t) => t).title, /^Make them a custom report/);
});

test("a custom report is called after the sample to start with", () => {
  assert.equal(reportNameOf("investment_committee-pack.PPTX"), "Investment committee pack");
});

test("added pages come last until moved; a page chosen later goes where the client's file has it", () => {
  assert.deepEqual(arranged(["s1", "s2"], ["a:x"]), ["s1", "s2", "a:x"]);
  const order = placed(["s1", "s2", "a:x"], "a:x", "s1");
  assert.deepEqual([order, placed(order, "a:x", null)], [["s1", "a:x", "s2"], ["a:x", "s1", "s2"]]);
  assert.deepEqual(arranged(["s1", "s2", "s3"], ["a:x"], order), ["s1", "a:x", "s2", "s3"]);
  assert.deepEqual(arranged(["s0", "s2"], ["a:y"], order), ["s0", "s2", "a:y"]); // s1 left out, x removed, y new
});
