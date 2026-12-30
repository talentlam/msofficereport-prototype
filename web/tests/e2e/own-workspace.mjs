// One's own workspace: it starts empty; a downloaded report is uploaded as if it were new, matched to the data store, seen for
// another client and sent. Nothing of it shows in the demo firm, and nothing of the demo firm shows here.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
import { createRequire } from "node:module";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const URL = process.env.OTPL_E2E_URL ?? "http://127.0.0.1:8000/";
const SHOTS = process.env.OTPL_E2E_SHOTS;

const browser = await chromium.launch();
const results = [];
const check = async (name, fn) => {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 950 } })).newPage();
  page.setDefaultTimeout(30000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => void d.accept());
  try {
    await page.goto(URL);
    await fn(page);
    assert.deepEqual(errors, []);
    results.push(["ok", name]);
  } catch (e) { results.push(["FAIL", name, e.message]); if (SHOTS) await page.screenshot({ path: `${SHOTS}/own-fail-${results.length}.png`, fullPage: true }); }
  await page.close();
};
const shot = async (page, name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true }); };
const button = (page, name) => page.getByRole("button", { name, exact: true });
/** Download a practice report and hand it back as someone would. */
const practise = async (page, name) => {
  const [d] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: `Download ${name}` }).click()]);
  await page.getByRole("region", { name: "Upload a report" }).locator('input[type="file"]').setInputFiles({ name: d.suggestedFilename(), mimeType: "application/octet-stream", buffer: await readFile(await d.path()) });
  return page.getByRole("region", { name: "Match it to the data store" });
};

try {
  await Promise.all([
    check("empty at first; a practice report is recognised by its figures, connected, and sent to a client", async (page) => {
      await page.getByRole("heading", { name: "Bring in your first report" }).waitFor();
      await button(page, "Reports").click();
      await page.getByText("No reports yet.").waitFor();
      await button(page, "Home").click();
      const match = await practise(page, "Family wealth review");
      await match.getByText("6 of 6 tables and charts").waitFor();
      assert.equal(await match.getByLabel("Whose figures").inputValue(), "GBP"); // their name is in the deck
      await match.getByText("The same figures as Holdings").first().waitFor();
      await shot(page, "own-match");
      await match.getByRole("button", { name: "Use these" }).click();
      await page.getByText(/^Connected: 6 tables and charts, \d+ typed values, 2 texts/).waitFor();
      await match.waitFor({ state: "detached" });
      // for another client the same report shows their figures
      await page.getByRole("button", { name: "Preview for" }).click();
      await page.locator(".sp-opt", { hasText: "Woodgrove Foundation" }).click();
      await button(page, "Final output").click();
      await page.getByText("Getting their data").waitFor({ state: "detached" });
      await page.getByRole("button", { name: "Choose who receives it" }).click();
      await page.getByRole("button", { name: "Add a client" }).click();
      await page.locator(".sp-opt", { hasText: "Woodgrove Foundation" }).click();
      await page.getByRole("button", { name: "Try it on their deck" }).click();
      await page.getByRole("button", { name: "Looks right: choose the start" }).click();
      await page.getByLabel("Started by").fill("A. Tester");
      await page.getByRole("button", { name: /^Start sending on/ }).click();
      await page.getByText("gets “Family wealth review”").waitFor();
      await button(page, "Clients").click();
      await page.getByRole("button", { name: /^Woodgrove Foundation/ }).click();
      await page.getByRole("button", { name: "Open Family wealth review" }).waitFor();
      await shot(page, "own-client");
      await button(page, "Clients").click();
      await page.getByRole("button", { name: /^Contoso Pension Fund/ }).click();
      await page.getByText("Nothing yet.").waitFor();
    }),

    check("in a client's own words: what the data store lacks is asked about, not guessed", async (page) => {
      const match = await practise(page, "Bond portfolio review");
      await match.getByText("5 of 6 tables and charts").waitFor();
      await match.getByText("The same figures as Bond holdings, the first 10").waitFor();
      const funding = match.locator(".cn-parts > li", { hasText: "Funding level" });
      await funding.getByText("The data store has nothing like it").waitFor();
      await shot(page, "own-harder");
      await match.getByRole("button", { name: "Use these" }).click();
      const rest = page.getByRole("region", { name: "Match it to the data store" });
      await rest.getByRole("heading", { name: "Still without data" }).waitFor();
      await rest.getByLabel("Table", { exact: true }).selectOption("off");
      await rest.getByRole("button", { name: "Use what I chose" }).click();
      await rest.waitFor({ state: "detached" });
      await button(page, "Final output").click();
      await page.getByText("Producing the deck").first().waitFor({ state: "detached" });
    }),

    check("two workspaces: a report made here isn't in the demo firm, and is still here afterwards", async (page) => {
      const match = await practise(page, "Treasury board pack");
      await match.getByText("9 of 9 tables and charts").waitFor();
      await match.getByRole("button", { name: "Use these" }).click();
      await page.getByText(/^Connected: 9 tables and charts/).waitFor();
      await page.waitForTimeout(1500); // it is kept a moment after the last change
      await button(page, "Demo firm").click();
      await page.getByRole("heading", { name: "What are you working on?" }).waitFor();
      await button(page, "Reports").click();
      await page.getByText("5,000 clients").first().waitFor();
      assert.equal(await page.getByText("Not sent yet").count(), 0);
      // a custom report of theirs, as its client gets it
      const [d] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download Fund review as PowerPoint" }).click()]);
      assert.match(d.suggestedFilename(), /^Fund review - .*\.pptx$/);
      await button(page, "Clients").click();
      await page.getByRole("button", { name: "Northwind Family Office" }).waitFor();
      await shot(page, "demo-clients");
      await button(page, "My workspace").click();
      await page.getByRole("heading", { name: "Your reports" }).waitFor();
      await button(page, "Open Treasury board pack").click();
      await page.getByRole("region", { name: "This report" }).getByLabel("Portfolio").waitFor();
      assert.equal(await page.getByRole("region", { name: "This report" }).getByLabel("Portfolio").inputValue(), "LIT-07");
      assert.equal(await page.getByRole("region", { name: "Match it to the data store" }).count(), 0);
      await button(page, "Data store").click();
      await page.getByRole("button", { name: /^cash_flows/ }).click();
      await page.getByRole("columnheader", { name: "money_in" }).waitFor();
    }),
  ]);
} finally {
  await browser.close();
  for (const [s, n, m] of results) console.log(`${s} - ${n} ${m ? `\n    ${m}` : ""}`);
  if (results.some((r) => r[0] === "FAIL") || results.length < 3) process.exitCode = 1;
}
