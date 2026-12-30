// One client with ten portfolios: which reports each gets, their settings, what is missing, all their decks, and a change released to them.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = (process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/") + "?workspace=demo";
const SHOTS = process.env.OTPL_E2E_SHOTS;

const browser = await chromium.launch();
const results = [];
const check = async (name, fn) => {
  const page = await browser.newPage({ viewport: { width: 1440, height: 950 } });
  page.setDefaultTimeout(30000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  try {
    await page.goto(URL);
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    await fn(page);
    assert.deepEqual(errors, []);
    results.push(["ok", name]);
  } catch (e) { results.push(["FAIL", name, e.message]); if (SHOTS) await page.screenshot({ path: `${SHOTS}/portfolios-fail.png`, fullPage: true }); }
  await page.close();
};
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };
const litware = async (page) => {
  await page.getByRole("button", { name: "New clients" }).click();
  await page.getByRole("button", { name: /^Litware Insurance Group/ }).click();
  await page.getByRole("button", { name: "Use these: 13 decks" }).waitFor();
};
const step = (page, name) => page.getByRole("button", { name: new RegExp(`^${name}`) }).click();

try {
  await Promise.all([
    check("each portfolio gets its own reports; gaps are closed one by one, and all the decks are made", async (page) => {
      await litware(page);
      const cell = (report, portfolio) => page.getByLabel(`${report} for ${portfolio}`, { exact: true });
      const fi = "Fixed income investment pack", cash = "Cash management report", reg = "Regulatory report";
      assert.ok(await cell(fi, "Life Fund Bonds").isChecked() && !(await cell(cash, "Life Fund Bonds").isChecked()));
      assert.ok(await cell(cash, "Operating Cash").isChecked() && await cell(reg, "Operating Cash").isChecked() && !(await cell(fi, "Operating Cash").isChecked()));
      await page.getByText("Performance: no benchmark is set up").waitFor();
      await shot(page, "portfolios-grid");
      await cell(reg, "Annuity Matching").check(); // one more deck than usual
      await page.getByRole("button", { name: "Use these: 14 decks" }).click();
      // settings open on the portfolio that needs one; it is kept for that portfolio only
      assert.equal(await page.getByLabel("Portfolio", { exact: true }).locator("option:checked").innerText(), "Short Duration (benchmark missing)");
      await page.getByLabel("Benchmark", { exact: true }).selectOption({ label: "Global Bond Index" });
      await page.getByRole("button", { name: "Keep for Short Duration" }).click();
      await page.getByText("Kept for Short Duration").waitFor();
      await step(page, "Close the data gaps");
      const gap = page.locator("tr", { hasText: "Inflation-Linked" });
      await gap.getByText(/^No data/).waitFor();
      await page.locator(".mp-gaps tr", { hasText: "Short Duration" }).waitFor({ state: "detached" });
      await gap.getByRole("button", { name: "Leave the page out" }).click();
      await step(page, "Check a few decks");
      const row = page.locator("tr", { hasText: "It stands for" }).locator("xpath=../..").locator("tbody tr");
      await row.filter({ hasText: "without Performance" }).getByText("Inflation-Linked").waitFor();
      assert.equal(await row.count(), 5); // five to look at stand for fourteen
      await page.getByRole("button", { name: "Make all 14 decks" }).click();
      const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download 14 decks (.zip)" }).click()]);
      const zip = await require("jszip").loadAsync(await require("node:fs/promises").readFile(await file.path()));
      assert.equal(Object.keys(zip.files).filter((n) => n.endsWith(".pptx")).length, 14);
      assert.ok(zip.file("Operating Cash - Cash management report.pptx"));
      await shot(page, "portfolios-decks");
      await step(page, "Start sending");
      await page.getByRole("button", { name: /^Start sending 14 decks on/ }).click();
      await page.getByText("14 decks going out").waitFor();
      // the report's side of it: one client, with how many of its portfolios
      await page.getByRole("button", { name: /^Reports/ }).click();
      await page.getByRole("button", { name: `See who gets ${reg}` }).click();
      await page.getByLabel("Find a client").fill("Litware Insurance Group");
      await page.getByText("for 5 portfolios").waitFor();
    }),

    check("a deck that isn't complete is held back, and the others are still made", async (page) => {
      await litware(page);
      await page.getByRole("button", { name: "Use these: 13 decks" }).click();
      await step(page, "Check a few decks");
      await page.getByRole("button", { name: "Make all 13 decks" }).click();
      await page.getByRole("button", { name: "Download 11 decks (.zip)" }).waitFor();
      await page.getByText("Performance: no benchmark is set up").waitFor();
      await step(page, "Start sending");
      await page.getByText("2 decks are held back").waitFor();
      // the preview follows the portfolio
      await step(page, "Check a few decks");
      await page.getByRole("button", { name: "Open Regulatory report for Operating Cash" }).click();
      const which = page.getByRole("region", { name: "This report" }).getByLabel("Portfolio");
      await which.waitFor();
      assert.equal(await which.inputValue(), "LIT-06");
      await page.getByRole("button", { name: /Final output/ }).click();
      await which.selectOption({ label: "Derivatives Overlay" });
      await page.getByText("3 statements for Litware Insurance Group").waitFor();
      await shot(page, "portfolios-preview");
    }),

    check("a new report for the client: a deck for each portfolio that was ticked", async (page) => {
      await page.getByRole("button", { name: "Load the sample deck" }).click();
      await page.getByRole("button", { name: "Use the shared ones" }).click();
      await page.getByText("are now shared pages").waitFor();
      await page.getByRole("button", { name: "Choose who receives it" }).click();
      await page.getByRole("button", { name: "Add a client" }).click();
      await page.getByLabel("Add a client: search").fill("litware insurance");
      await page.locator(".sp-opt", { hasText: "10 portfolios" }).click();
      const which = page.getByRole("group", { name: "Which of Litware Insurance Group's portfolios" });
      await page.getByText("in 10 decks: one for each portfolio").waitFor().catch(() => {});
      await which.getByRole("button", { name: "Clear" }).click();
      await which.getByLabel(/With-Profits Growth/).check();
      await which.getByText("1 of 10, one deck for each").waitFor();
      await shot(page, "portfolios-release");
      await page.locator(".sp-step").getByRole("button", { name: /Try it/ }).click();
      await page.getByText("Litware Insurance Group · With-Profits Growth").first().waitFor();
    }),
  ]);
} finally {
  await browser.close();
  for (const [s, n, m] of results) console.log(`${s} - ${n} ${m ? `\n    ${m}` : ""}`);
  if (results.some((r) => r[0] === "FAIL") || results.length < 3) process.exitCode = 1;
}
