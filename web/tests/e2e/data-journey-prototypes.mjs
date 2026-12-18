// The three Data journey prototypes (graph, work backwards, recipe): every value is a step, steps form a graph,
// and a step can be added from what the system offers. Run against a running app:
//   uvicorn app:app --port 8000   then   cd web && npm run e2e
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
const tab = (n) => page.getByRole("button", { name: new RegExp(`^Data journey ${n}`) }).click();
const editYaml = async (f) => {
  await page.getByRole("button", { name: /^SQL bindings/ }).click();
  const ta = page.getByLabel("Bindings YAML");
  await ta.fill(f(await ta.inputValue()));
};
try {
  await page.goto(URL);
  await page.getByRole("button", { name: "Load sample" }).first().click();
  await page.getByRole("button", { name: /Data/ }).first().click();
  await page.waitForSelector(".jr-node", { timeout: 20000 });

  await check("1 · graph: lookups and queries are steps in layers; a contract field traces back to the inputs", async () => {
    await tab(1);
    await page.waitForSelector(".dg-node");
    const titles = await page.locator(".dg-coltitle b").allInnerTexts();
    assert.deepEqual(titles, ["What the run is given", "Layer 1", "Layer 2", "Data contract"]);
    await page.locator(".dg-target", { hasText: "benchmark.name" }).click();
    for (const n of ["benchmark_name", "benchmark_id", "portfolio_id", "as_of"])
      assert.match(await page.locator(".dg-node", { hasText: n }).first().getAttribute("class"), /lit|sel/, n);
    assert.match(await page.locator(".dg-node", { hasText: "frequency" }).first().getAttribute("class"), /dim/);
  });

  await check("1 · graph: a step nothing defines is shown, and the first suggestion defines it from the right table", async () => {
    await editYaml((y) => y.replace(/  benchmark_id:\n    lookup:.*\n    description:.*\n/, ""));
    await tab(1);
    await page.waitForSelector(".dg-banner");
    await page.getByRole("button", { name: "Define…" }).click();
    const sql = await page.getByLabel("SQL").inputValue();
    assert.match(sql, /FROM portfolio_benchmarks WHERE portfolio_id = :portfolio_id AND :as_of BETWEEN/);
    await page.getByRole("button", { name: "Add step" }).click();
    await page.waitForSelector(".dg-banner", { state: "detached", timeout: 15000 });
    const card = page.locator(".dg-node", { hasText: "benchmark_id" }).first();
    assert.match(await card.innerText(), /BM-BAL-7030/);
    assert.match(await page.locator(".dg-inspect").innerText(), /Doesn't reach the report itself: it feeds other steps/);
  });

  await check("2 · work backwards: a field's chain unfolds back to the inputs, one level per step", async () => {
    await tab(2);
    await page.locator(".pl-row", { hasText: "benchmark_name" }).first().click();
    const tree = await page.locator(".pl-tree").innerText();
    assert.match(tree, /benchmark_name needs benchmark_id/);
    assert.match(tree, /benchmark_id needs portfolio_id and as_of/);
  });

  await check("2 · work backwards: a field with no source is offered the right column first", async () => {
    await editYaml((y) => y.replace(/  client:\n    query: .*\n    shape: row\n/, ""));
    await tab(2);
    await page.locator(".pl-row", { hasText: "needs a source" }).first().click();
    const first = page.locator(".pl-ask .dg-draft").first();
    assert.match(await first.innerText(), /client from portfolios/);
    await first.click();
    assert.equal(await page.getByLabel("Contract field it fills").inputValue(), "client.name");
    await page.getByRole("button", { name: "Add step" }).click();
    await page.waitForFunction(() => !document.querySelector(".pl-list-head")?.textContent?.includes("need attention"), null, { timeout: 15000 });
  });

  await check("3 · recipe: a new step lands in its layer, and a name it reads that nothing gives is asked for next", async () => {
    await tab(3);
    await page.getByRole("button", { name: "+ add a step here" }).first().click();
    await page.getByRole("radio", { name: /Work it out/ }).click();
    await page.getByLabel("Step name").fill("fx_start");
    await page.getByLabel("Formula").fill("EOMONTH(as_of, -1) + fx_lag_days");
    await page.getByRole("button", { name: "Add step" }).click();
    await page.waitForSelector(".dg-editor-head:has-text('fx_lag_days')", { timeout: 15000 });
    assert.match(await page.locator(".rc-landed").innerText(), /fx_start is in layer 1 because it reads as_of and fx_lag_days/);
    assert.match(await page.locator(".rc-todo").innerText(), /fx_start reads fx_lag_days, but no step gives it/);
    await page.getByLabel("Step name").fill("fx_lag_days");
    await page.getByLabel("Input type").fill("number");
    await page.getByLabel("Example value").fill("2");
    await page.getByRole("button", { name: "Add step" }).click();
    await page.waitForSelector(".rc-todo", { state: "detached", timeout: 15000 });
    assert.match(await page.locator(".rc-step").filter({ has: page.locator(".rc-step-head code", { hasText: /^fx_start$/ }) }).innerText(), /gives\s+2026-09-02/);
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r.join("  "));
if (results.some((r) => r[0] === "FAIL")) process.exit(1);
