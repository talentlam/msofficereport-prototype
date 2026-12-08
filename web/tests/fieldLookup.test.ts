// The browser's copy of the bindings lookup rule, checked against the cases the server tests use
// (tests/data/field_lookup_cases.json), plus the cache that lets the popover open with answers fetched ahead.
// Run: cd web && npm test   (node --test, no extra packages)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bindingFor, makeCache, sourceFor } from "../src/fieldLookup.ts";

const shared = JSON.parse(readFileSync(new URL("../../tests/data/field_lookup_cases.json", import.meta.url), "utf8"));

test("the browser looks fields up exactly as the server does", () => {
  for (const c of shared.cases) assert.deepEqual(bindingFor(shared.index, c.path), c.want, c.path);
});

test("the popover's source follows the binding", () => {
  const at = (p: string) => sourceFor(bindingFor(shared.index, p));
  assert.equal(at("period.end").source, "sql");
  assert.match(at("period.end").sql!, /SELECT max/);
  assert.deepEqual(at("report.kind"), { source: "value", value: "Quarterly" });
  assert.deepEqual(at("firm"), { source: "value", value: "Example Partners" });
  assert.deepEqual(at("disclaimer"), { source: "value", value: undefined }); // a structured value isn't typed into the box
  assert.equal(at("client.name").source, "typed"); // covered by a group's query: offered, not forced
  assert.equal(at("nothing").source, "typed");
});

test("a prefetched answer is there synchronously, and asking twice costs one call", async () => {
  let calls = 0;
  const cache = makeCache(async (k: string) => { calls++; await new Promise((r) => setTimeout(r, 20)); return k.toUpperCase(); });
  assert.equal(cache.peek("a"), undefined);
  const [x, y] = await Promise.all([cache.get("a"), cache.get("a")]); // selection prefetch + popover open, in flight together
  assert.equal(x, "A"); assert.equal(y, "A"); assert.equal(calls, 1);
  assert.equal(cache.peek("a"), "A"); // the popover's first paint reads this
  await cache.get("a"); assert.equal(calls, 1);
});

test("a failed fetch isn't cached, so the next ask tries again", async () => {
  let calls = 0;
  const cache = makeCache(async () => { calls++; if (calls === 1) throw new Error("cold start timed out"); return 1; });
  await assert.rejects(cache.get("k"));
  assert.equal(await cache.get("k"), 1);
  assert.equal(calls, 2);
});

test("the cache stays small", async () => {
  const cache = makeCache(async (k: string) => k, 3);
  for (const k of ["a", "b", "c", "d"]) await cache.get(k);
  assert.equal(cache.peek("a"), undefined);
  assert.equal(cache.peek("d"), "d");
});
