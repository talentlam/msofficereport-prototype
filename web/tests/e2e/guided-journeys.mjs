// The guided-journey prototypes: from a report to its data, or from a client to recommended reports and their gaps.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/";
const SHOTS = process.env.OTPL_E2E_SHOTS;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
const results = [];
const check = async (name, fn) => {
  try { await fn(); results.push(["ok", name]); } catch (e) { results.push(["FAIL", name, e.message]); }
};
const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/guided-${n}.png`, fullPage: true }); };
try {
  await page.goto(URL);
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  await check("a new client starts from the home page, and nothing is picked for them", async () => {
    await page.getByRole("button", { name: "Set up reports for a client" }).click();
    await page.getByRole("radio", { name: /For a client/ }).waitFor();
    assert.equal(await page.getByLabel("Client").first().inputValue(), "");
    await page.getByText("0 of 6 done").waitFor();
  });

  await check("checklist: reports are recommended by the client's data and peers; gaps are grouped by what to fix", async () => {
    await page.getByLabel("Client").first().selectOption("FCT");
    await page.getByText("Activity statement").first().waitFor({ timeout: 30000 });
    await page.getByRole("button", { name: /Use these 3 reports/ }).click();
    await page.getByLabel("Region").selectOption("US"); // it decides their disclosures, and wasn't filled in
    await page.getByRole("button", { name: /^Next: close the data gaps/ }).click();
    const gaps = page.locator(".gj-table").first();
    await gaps.getByText("Client settings").waitFor();
    // returns is blocked by the missing benchmark: fixed in the settings, so the data team is asked for one table
    assert.match(await gaps.locator("tr", { hasText: "Client settings" }).innerText(), /Returns/);
    assert.equal(await gaps.locator("tr", { hasText: "Data team" }).count(), 1);
    await shot("checklist-client");
  });

  await check("connection map: only what's missing, traced from report to source; a click keeps the trace", async () => {
    await page.getByRole("tab", { name: /Connection map/ }).click();
    await page.getByLabel(/Only what's missing/).waitFor();
    await page.locator(".gj-node", { hasText: "Performance review" }).waitFor();
    await page.locator(".gj-node", { hasText: "Client settings" }).click();
    await page.mouse.move(5, 5);
    await page.getByText(/Client settings fills 2 fields/).waitFor();
    await shot("map-client");
  });

  await check("assistant: a brief becomes a plan with owners; nothing changes until approved", async () => {
    await page.getByRole("tab", { name: /Assistant plan/ }).click();
    await page.locator(".gj-chips .chip", { hasText: "Fabrikam" }).click();
    await page.getByText("Recommend 3 reports").waitFor({ timeout: 30000 });
    await page.getByText(/Ask the data team for 1 table: performance/).waitFor();
    await page.getByRole("button", { name: /Approve all 3 steps/ }).click();
    await page.getByText(/Hello, for Fabrikam Charitable Trust/).waitFor();
    assert.ok(await page.locator(".gj-log li", { hasText: "Approved" }).count() >= 3);
    await shot("assistant");
  });

  await check("from a report: open one for the client, and the report path agrees with the recommendation", async () => {
    await page.getByRole("tab", { name: /Checklist/ }).click();
    await page.getByRole("button", { name: /Preview the first deck/ }).click();
    await page.locator(".gj-plain li", { hasText: "Performance review" }).getByRole("button", { name: "Open in the editor" }).click();
    await page.getByRole("button", { name: "Preview for" }).filter({ hasText: "Fabrikam Charitable Trust" }).waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: /Guided journeys/ }).click();
    await page.getByRole("button", { name: /Try it for a client/ }).click();
    await page.getByText("75%").first().waitFor({ timeout: 30000 });
    await shot("report-path");
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
