// A text box becomes PowerPoint's own page number; a placeholder or text box with no data can show a set text.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = (process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/") + "?workspace=demo";
const SHOTS = process.env.OTPL_E2E_SHOTS;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1500, height: 950 } });
const results = [];
const check = async (name, fn) => {
  try { await fn(); results.push(["ok", name]); } catch (e) { results.push(["FAIL", name, e.message]); }
};
try {
  await page.goto(URL);
  await page.getByRole("button", { name: "Load the sample deck" }).click();

  await check("a placeholder with no data can show a set text instead", async () => {
    await page.getByRole("button", { name: "Step 2: Data" }).click();
    await page.getByRole("button", { name: "Form", exact: true }).click();
    await page.getByRole("button", { name: "Data contract", exact: true }).click();
    const sel = page.getByLabel("When client.name has no value", { exact: true });
    await sel.selectOption("text");
    const input = page.getByLabel("Text shown when client.name has no value");
    await input.fill("Client name to follow");
    assert.equal(await sel.inputValue(), "text");
    if (SHOTS) await page.locator("tr", { has: sel }).screenshot({ path: `${SHOTS}/missing-choice.png` });
  });
  await check("a fixed text box becomes a page number field", async () => {
    await page.getByRole("button", { name: /Template/ }).first().click();
    await page.getByRole("button", { name: "✎ Edit text on the slides" }).click();
    await page.locator(".edit-canvas .hot:not(.is-slot)").first().waitFor();
    const box = page.locator(".edit-canvas .hot:not(.is-slot)").filter({ hasText: /Prepared for/ });
    await ((await box.count()) ? box.first() : page.locator(".edit-canvas .hot:not(.is-slot)").nth(2)).click();
    await page.getByRole("button", { name: "Make it a page number…" }).click();
    await page.getByLabel("Page number style").selectOption("page_n_of_m");
    if (SHOTS) await page.locator(".component-bar").screenshot({ path: `${SHOTS}/page-number-choice.png` });
    await page.getByRole("button", { name: "Make page number" }).click();
    await page.locator(".component-bar", { hasText: "PowerPoint field: slide number" }).waitFor({ timeout: 20000 });
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/page-number-done.png` });
  });

} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
