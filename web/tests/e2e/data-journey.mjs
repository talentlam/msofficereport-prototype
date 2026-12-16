// The Data journey page: run settings -> enrichment rounds -> queries -> report data -> render, with tracing.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/";

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
const results = [];
const check = async (name, fn) => {
  try { await fn(); results.push(["ok", name]); } catch (e) { results.push(["FAIL", name, e.message]); }
};
const card = (text) => page.locator(".jr-node", { hasText: text }).first();
try {
  await page.goto(URL);
  await page.getByRole("button", { name: "Load sample" }).first().click();
  await page.getByRole("button", { name: /Data/ }).first().click();
  await page.waitForSelector(".jr-node", { timeout: 20000 });

  await check("the journey opens first, with a column per step and per round of enrichment", async () => {
    const heads = await page.locator(".jr-col h3").allInnerTexts();
    assert.deepEqual(heads.map((h) => h.replace(/\s*\(\d+\)$/, "").replace(/^\d\s*/, "").trim()),
      ["Run settings", "Enrichment, round 1", "Enrichment, round 2", "Queries", "Report data (JSON)"]);
  });

  await check("run settings show the values the run uses", async () => {
    assert.equal(await page.getByLabel("Run setting portfolio_id").inputValue(), "GBP");
    assert.equal(await page.getByLabel("Run setting as_of").inputValue(), "2026-09-30");
  });

  await check("clicking a report field traces it back through both lookups to the run settings", async () => {
    await card("benchmark.name").click();
    const chain = await page.locator(".jr-trace").innerText();
    for (const s of ["portfolio_id", "as_of", "benchmark_id", "benchmark_name", "Balanced 70/30 Index"]) assert.ok(chain.includes(s), `trace lacks ${s}: ${chain}`);
    assert.ok(!(await card("frequency").getAttribute("class")).includes(" lit"), "frequency doesn't feed the benchmark name");
  });

  await check("another report date changes the lookups downstream", async () => {
    await page.getByLabel("Run setting as_of").fill("2026-06-30");
    await page.waitForFunction(() => [...document.querySelectorAll(".jr-node")].some((n) => n.textContent.includes("Balanced 60/40 Index")), null, { timeout: 10000 });
  });

  await check("render runs the same pipeline and returns a deck", async () => {
    await page.getByRole("button", { name: "Render this run" }).click();
    await page.waitForSelector(".jr-render .badge", { timeout: 60000 });
    assert.match(await page.locator(".jr-render").innerText(), /\d+ slides/);
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r.join("  "));
if (results.some((r) => r[0] === "FAIL")) process.exit(1);
