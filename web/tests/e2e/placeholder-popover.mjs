// The "Make placeholder" popover opens complete even when the server is slow (a cold start on a hosted platform):
// where the value comes from and how it will look are known on the first paint, not after a round trip.
//
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
// (OTPL_E2E_URL to point elsewhere; OTPL_E2E_DELAY_MS for the simulated server delay, default 1500.)
// Uses the Playwright that is installed on the machine (require('playwright')); it is not a dependency of the app.
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = (process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/") + "?workspace=demo";
const DELAY = Number(process.env.OTPL_E2E_DELAY_MS ?? 1500);
const FAST = Math.min(600, DELAY / 2); // the popover must be complete well before one slow round trip

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
const results = [];
const check = async (name, fn) => {
  try { await fn(); results.push(["ok", name]); } catch (e) { results.push(["FAIL", name, e.message]); }
};
try {
  await page.goto(URL);
  await page.getByRole("button", { name: "Load the sample deck" }).click();
  await page.getByRole("button", { name: "✎ Edit text on the slides" }).click();
  await page.locator(".edit-canvas .hot:not(.is-slot)").first().waitFor();
  await page.waitForTimeout(1500); // the editor has opened and fetched what it fetches up front
  // from now on every server call is slow
  await page.route("**/api/**", async (route) => { await new Promise((r) => setTimeout(r, DELAY)); await route.continue(); });

  const prepared = page.locator(".edit-canvas .hot:not(.is-slot)").filter({ hasText: /Prepared for/ });
  if (await prepared.count()) await prepared.first().click();
  else await page.locator(".edit-canvas .hot:not(.is-slot)").nth(2).click();
  const para = page.locator(".edit-box .para-edit").filter({ hasText: /Prepared for/ }).first();
  await para.waitFor();

  await check("selecting words shows “Make placeholder” at once", async () => {
    const t0 = Date.now();
    await para.evaluate((el) => {
      const t = [...el.childNodes].find((n) => n.nodeType === 3 && n.nodeValue.includes("Prepared"));
      const r = document.createRange(); const i = t.nodeValue.indexOf("Prepared");
      r.setStart(t, i); r.setEnd(t, i + "Prepared".length);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    });
    await page.locator(".float-bar").waitFor({ timeout: FAST });
    assert.ok(Date.now() - t0 < FAST, `${Date.now() - t0} ms`);
  });

  await check("the popover shows how the value will look on its first paint", async () => {
    await page.waitForTimeout(300); // a person takes this long to reach the button: the prefetch is under way
    const t0 = Date.now();
    await page.locator(".float-bar button").click();
    await page.locator(".popover").waitFor({ timeout: FAST });
    const shown = await page.locator(".popover .vl-shown").innerText();
    assert.equal(shown.trim(), "Prepared", `shown as “${shown}” ${Date.now() - t0} ms after the click`);
    assert.ok(Date.now() - t0 < FAST, `${Date.now() - t0} ms`);
  });
  await page.keyboard.press("Escape");

  await check("clicking a placeholder shows where its value comes from at once", async () => {
    const chip = para.locator("[data-tok]").first();
    const t0 = Date.now();
    await chip.click();
    await page.locator(".popover").waitFor({ timeout: FAST });
    const text = await page.locator(".popover").innerText();
    assert.match(text, /already comes from the SQL binding client/, "the group binding is named without waiting for the server");
    assert.ok(await page.locator('.popover .source-opt.on').filter({ hasText: "Parameter" }).count(), "Parameter is chosen");
    assert.ok(Date.now() - t0 < FAST, `${Date.now() - t0} ms`);
  });

  await check("a placeholder filled from a parameter says so", async () => {
    const name = page.getByLabel("Placeholder name");
    await name.fill("period.end");
    await page.waitForTimeout(300);
    assert.match(await page.locator(".popover").innerText(), /Filled from the parameter as_of/);
  });

  await check("renaming it re-checks the source without a server call", async () => {
    let asked = 0;
    page.on("request", (r) => { if (r.url().includes("/api/bindings/field")) asked++; });
    const name = page.getByLabel("Placeholder name");
    await name.fill("summary.income");
    await page.waitForTimeout(400);
    assert.match(await page.locator(".popover").innerText(), /SQL binding summary/);
    assert.equal(asked, 0);
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r.join("  "));
if (results.some((r) => r[0] === "FAIL")) process.exit(1);
