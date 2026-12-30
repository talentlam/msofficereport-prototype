// Where work starts, and the two paths: a client (their reports, settings, gaps, deck) and a report (its data, a client, release).
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = (process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/") + "?workspace=demo";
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

  const clients = () => page.getByRole("button", { name: "Clients", exact: true }).click();
  const find = async (name) => { // from the home page
    await page.getByRole("button", { name: "Client", exact: true }).click();
    await page.getByLabel("Client: search").fill(name);
    await page.locator(".sp-opt", { hasText: name }).click();
  };
  const settings = page.getByRole("region", { name: "Their settings" });
  const decide = page.getByRole("region", { name: "What they decide" });

  await check("home: three places to start, by what is being changed, and the sample deck", async () => {
    for (const n of ["One client", "One report", "Every report"]) await page.getByRole("region", { name: n }).waitFor();
    await page.getByRole("button", { name: "Load the sample deck" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /^Step \d/ }).count(), 0); // a report's steps come with a report
    await shot("home");
  });

  await check("finding a client: the list stays inside the window, wide or short, with the menu shrunk too", async () => {
    const was = page.viewportSize();
    for (const [width, height] of [[1920, 970], [1280, 600]]) {
      await page.setViewportSize({ width, height });
      for (const menu of ["Collapse menu", "Expand menu"]) {
        await page.getByRole("button", { name: "Client", exact: true }).click();
        await page.locator(".sp-pop .sp-opt").first().waitFor();
        const b = await page.locator(".sp-pop").boundingBox();
        assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.width <= width && b.y + b.height <= height, `${width}x${height}: ${JSON.stringify(b)}`);
        await page.keyboard.press("Escape");
        await page.getByRole("button", { name: menu }).click();
      }
    }
    await page.setViewportSize(was);
  });

  await check("a report shows who gets it, without opening a deck or picking a client", async () => {
    await page.getByRole("button", { name: "Choose a report" }).click();
    await page.getByRole("button", { name: "See who gets Quarterly investment report" }).click();
    await page.getByText("5,000 clients").first().waitFor();
    await shot("report-clients");
    const uk = page.getByRole("group", { name: "Region" }).getByRole("button", { name: /^UK/ });
    const n = (await uk.innerText()).match(/[\d,]+$/)[0];
    await uk.click();
    await page.getByText(`${n} of 5,000 clients`).waitFor();
    await page.getByRole("button", { name: "Show everyone" }).click();
    await page.getByLabel("Find a client").fill("northwind");
    await page.getByText("1 of 5,000 clients").waitFor();
  });

  await check("from a report: one that nobody gets is set up for a client, with that report ticked", async () => {
    await page.getByRole("button", { name: /All reports/ }).click();
    await page.getByRole("button", { name: "See who gets Equity investment pack" }).click();
    await page.getByText("No client gets this report yet.").waitFor();
    await page.getByLabel("Set it up for").selectOption("CPF");
    await page.locator(".gj-recs li", { hasText: "Equity investment pack" }).waitFor({ timeout: 30000 });
    assert.equal(await page.locator(".gj-recs li.on").count(), 1);
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("from a report: any client's deck opens from the list, and the open report leads back to its clients", async () => {
    await page.getByRole("button", { name: "Choose a report" }).click();
    await page.getByRole("button", { name: "See who gets Fund review" }).click();
    await page.getByRole("button", { name: /^See the deck of/ }).first().click();
    await page.getByRole("button", { name: /receives it$/ }).waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: "Use this report's own" }).click(); // a change that isn't released yet
    await page.getByText("your changes are a draft").waitFor();
    await page.getByRole("button", { name: /receives it$/ }).click();
    await page.getByRole("button", { name: /^See the deck of/ }).first().click();
    await page.getByText(/^Showing your changes for/).waitFor({ timeout: 30000 });
    await page.getByText("your changes are a draft").waitFor(); // still there
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("an existing client opens on their settings; another benchmark shows which page changes, before and after", async () => {
    await find("Northwind Family Office");
    const bm = settings.getByLabel("Benchmark");
    await bm.waitFor({ timeout: 30000 });
    assert.equal(await bm.inputValue(), "BM-BAL-7030");
    await bm.selectOption("BM-GROWTH");
    await page.getByText("1 page in 1 report changes; the other 16 stay the same.").waitFor();
    const changed = decide.locator("li.changed");
    assert.equal(await changed.count(), 1);
    assert.match(await changed.innerText(), /Performance[\s\S]*Global Growth Index, was Balanced 70\/30 Index/);
    await page.getByRole("button", { name: "See Quarterly investment report before and after" }).click();
    await page.getByText("With Global Growth Index").waitFor({ timeout: 60000 });
    await page.locator(".sp-zoom img").nth(1).waitFor({ timeout: 60000 });
    await shot("client-settings");
    await page.getByRole("button", { name: "Put it back" }).click();
    assert.equal(await bm.inputValue(), "BM-BAL-7030");
  });

  await check("how often is set per report, and the period follows", async () => {
    await decide.getByLabel("How often: Activity statement").selectOption("quarterly");
    await decide.locator("li.changed", { hasText: "24 rows, was 11" }).waitFor();
    assert.match(await decide.locator(".cs-rep", { hasText: "Activity statement" }).innerText(), /30 June 2026/);
    await page.getByRole("button", { name: "Put it back" }).click();
  });

  await check("what is kept for a client is what their report's data journey runs with; a value tried there can be kept too", async () => {
    await settings.getByLabel("Benchmark").selectOption("BM-GROWTH");
    await page.getByRole("button", { name: "Keep for Northwind Family Office" }).click();
    await page.getByText("Kept for Northwind Family Office").waitFor();
    await page.getByRole("button", { name: "See every step of Quarterly investment report" }).click();
    await page.getByText("Set for Northwind Family Office.").waitFor({ timeout: 60000 });
    const bm = page.getByLabel("Run setting benchmark_id");
    await bm.waitFor({ timeout: 30000 });
    assert.equal(await bm.inputValue(), "BM-GROWTH");
    await bm.selectOption("BM-BAL-6040");
    await page.getByText("Trying other settings.").waitFor();
    await page.getByRole("button", { name: "Keep for Northwind Family Office" }).click();
    await page.getByText("Set for Northwind Family Office.").waitFor();
    await page.getByRole("button", { name: "All their settings" }).click();
    await settings.getByText("Chosen for them; Balanced 70/30 Index is on record.").waitFor({ timeout: 30000 });
    assert.equal(await settings.getByLabel("Benchmark").inputValue(), "BM-BAL-6040");
  });

  await check("picking another client changes the journey's settings", async () => {
    await page.getByRole("button", { name: "Step 2: Data" }).click();
    await page.getByRole("button", { name: "Preview for" }).click();
    await page.getByLabel("Preview for: search").fill("Woodgrove Foundation");
    await page.locator(".sp-opt", { hasText: "Woodgrove Foundation" }).click();
    await page.getByText("Set for Woodgrove Foundation.").waitFor({ timeout: 30000 });
    await page.waitForFunction(() => document.querySelector('[aria-label="Run setting benchmark_id"]')?.value === "BM-GROWTH");
    assert.equal(await page.getByLabel("Run setting portfolio_id").inputValue(), "GGP");
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("a new client starts from nothing: reports are recommended by their data and what similar clients get", async () => {
    await page.getByRole("button", { name: "New clients" }).click();
    await page.getByRole("button", { name: /^Fabrikam Charitable Trust/ }).click();
    await page.getByText("0 of 5 done").waitFor({ timeout: 30000 });
    await page.getByRole("button", { name: /Use these 4 reports/ }).click();
  });

  await check("a setting nobody has filled in is a gap; choosing it completes the report", async () => {
    await page.getByRole("button", { name: /^Close the data gaps/ }).or(page.getByRole("button", { name: /Close the data gaps/ })).first().click();
    const gaps = page.locator(".gj-table").first();
    assert.match(await gaps.locator("tr", { hasText: "Client settings" }).innerText(), /Returns/);
    await shot("checklist-client");
    await gaps.getByRole("button", { name: "Set it up" }).click();
    await settings.getByLabel("Region").selectOption("US"); // it decides their disclosures, and wasn't filled in
    await settings.getByLabel("Benchmark").selectOption("BM-BAL-6040");
    await page.getByRole("button", { name: "Keep for Fabrikam Charitable Trust" }).click();
    await page.getByRole("button", { name: /^Next: check their deck/ }).click({ timeout: 30000 }); // no data gaps left
    await shot("new-client-ready");
  });

  await check("connection map: what's missing, traced from report to source; a click keeps the trace", async () => {
    await page.evaluate(() => localStorage.removeItem("otpl.clientDetails"));
    await page.reload();
    await clients();
    await page.getByRole("tab", { name: /Connection map/ }).click();
    await page.getByLabel(/Only what's missing/).waitFor({ timeout: 30000 });
    await page.locator(".gj-node", { hasText: "Performance review" }).waitFor();
    await page.locator(".gj-node", { hasText: "Client settings" }).click();
    await page.mouse.move(5, 5);
    await page.getByText(/Client settings fills 3 fields/).waitFor();
    await shot("map-client");
  });

  await check("assistant: a brief becomes a plan with owners; nothing changes until approved", async () => {
    await page.getByRole("tab", { name: /Assistant plan/ }).click();
    await page.locator(".gj-chips .chip", { hasText: "Fabrikam" }).click();
    await page.getByText("Recommend 4 reports").waitFor({ timeout: 30000 });
    await page.getByText("Set up Fabrikam Charitable Trust's client settings").waitFor();
    await page.getByRole("button", { name: /Approve all \d steps/ }).click();
    assert.ok(await page.locator(".gj-log li", { hasText: "Approved" }).count() >= 2);
    await shot("assistant");
  });

  await check("their deck opens from the client, and the report's own path agrees with the recommendation", async () => {
    await page.getByRole("tab", { name: "Step by step" }).click();
    await page.getByRole("button", { name: /Check their deck/ }).click();
    await page.getByRole("button", { name: "Open Performance review for Fabrikam Charitable Trust" }).click();
    await page.getByRole("button", { name: "Preview for" }).filter({ hasText: "Fabrikam Charitable Trust" }).waitFor({ timeout: 60000 });
    await page.getByRole("button", { name: "Overview" }).click();
    await page.getByRole("button", { name: /Check it for a client/ }).waitFor();
    await page.getByText("75%").first().waitFor({ timeout: 30000 });
    await shot("report-path");
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
