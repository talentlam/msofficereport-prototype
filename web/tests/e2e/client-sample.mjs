// A client's sample compared with our reports, page by page, up to what to start from.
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
const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/sample-${n}.png`, fullPage: true }); };
try {
  page.setDefaultTimeout(25000);
  await page.goto(URL);
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  const pick = (name) => page.getByRole("button", { name, exact: true });
  const out = page.getByRole("region", { name: "What to start from" });
  const first = page.getByRole("region", { name: "Standard or custom" });
  await check("standard or custom comes first; then only the pages that need a look", async () => {
    await pick("They sent a sample").click();
    await page.getByRole("button", { name: /^Custodian statement/ }).click();
    await first.getByText("This is partly like our Accounting report").waitFor();
    assert.match(await first.innerText(), /4 of their 6 pages look like pages in it\. The rest can be inserted for this client/);
    assert.match(await first.innerText(), /It doesn't have Tax lots still held and Reclaimable withholding tax: inserted/);
    await shot("first");
    await pick("Start from the standard").click();
    await page.getByText("6 pages compared, 2 left to decide").waitFor();
    await page.getByAltText("Their page: Tax lots still held").waitFor();
    assert.ok(await pick("Use ours").isDisabled()); // nothing close was found: none of ours is picked for them
    assert.equal(await out.count(), 0);
    await pick("Use theirs").click();
    await page.getByLabel("Another of our pages").selectOption({ label: "Fund comparison" });
    await page.getByAltText("Our page: Fund comparison").waitFor();
    await pick("Leave out").click();
    await out.getByText("Send the standard Accounting report with 1 insert, without Fees and charges").waitFor();
    assert.match(await out.innerText(), /Inserted, from their file\s+Tax lots still held/);
    assert.match(await out.innerText(), /Those stay ours and keep getting our changes/);
    await shot("outcome");
    await pick("Make it a custom report").click(); // and back
    await out.getByText("Make them a custom report, with our cover, contents and disclosures").waitFor();
    await pick("Change this decision").click();
    await pick("Start from the standard").click();
    await pick("Use theirs").click();
    await pick("Leave out").click();
    await out.getByText("Send the standard Accounting report with 1 insert, without Fees and charges").waitFor();
  });

  await check("standard with an insert: their page goes in after its page, and is filled from our data", async () => {
    await out.getByRole("button", { name: /^Set it up for Fabrikam/ }).click();
    const row = page.locator(".gj-recs li", { hasText: "Accounting report" });
    await row.getByText("Without Fees and charges, with Tax lots still held").waitFor();
    await row.getByRole("button", { name: "Change the pages of Accounting report" }).click();
    // our data has it under another name: found, matched column by column, and shown with their numbers
    await row.getByLabel("Where Acquired comes from").waitFor();
    assert.equal(await row.getByLabel("Where Acquired comes from").inputValue(), "bought");
    await row.getByText(/8 rows for Fabrikam/).waitFor();
    await row.getByText(/deck is held back/).waitFor(); // a guess isn't a decision
    assert.equal(await row.getByLabel("Where Tax lots still held goes").locator("option:checked").innerText(), "Realised gains and losses");
    await shot("insert");
    await row.getByRole("button", { name: "It's right, use it" }).click();
    await row.getByText(/deck is held back/).waitFor({ state: "detached" });
    await shot("insert-ready");
    await row.getByLabel("Where Quantity comes from").selectOption(""); // undecided: held back
    await row.getByText(/deck is held back/).waitFor();
    await row.getByText(/Choose where Quantity comes from/).waitFor();
    await row.getByLabel("Where Quantity comes from").selectOption("-");
    await row.getByText(/deck is held back/).waitFor({ state: "detached" });
    await row.getByLabel("Where Quantity comes from").selectOption("quantity");
    await row.getByLabel("Table", { exact: true }).selectOption({ label: "Realised gains" }); // another source: matched again
    await row.getByText(/Choose where Quantity and Unrealised gain come from/).waitFor();
    await row.getByLabel("Table", { exact: true }).selectOption({ label: "Tax lots" });
    await row.getByText("8 rows for Fabrikam", { exact: false }).waitFor();
    await row.getByText(/deck is held back/).waitFor({ state: "detached" });
    // and one of our own pages, from another report
    await row.getByRole("button", { name: "Insert a page from another report" }).click();
    await row.getByLabel("Page to insert").selectOption({ label: "Sector weights" });
    await row.getByText("Without Fees and charges, with Tax lots still held and Sector weights").waitFor();
    await shot("insert-ours");
    await row.getByRole("button", { name: "Remove the insert Sector weights" }).click();
    await page.getByRole("button", { name: "They sent a sample" }).click(); // the comparison is still there
  });

  await check("a page they can do without: they stay on the standard report, with the pages they didn't ask for switched off", async () => {
    await page.getByRole("button", { name: /Tax lots still held/ }).click();
    await pick("Leave out").click();
    await out.getByText("Send the standard Accounting report, without Fees and charges").waitFor();
    await shot("standard");
    await out.getByRole("button", { name: /^Set it up for Fabrikam/ }).click();
    const row = page.locator(".gj-recs li", { hasText: "Accounting report" });
    await row.getByText("Without Fees and charges").waitFor();
    await row.getByRole("button", { name: "Change the pages of Accounting report" }).click();
    assert.ok(!(await row.getByLabel("Fees and charges", { exact: true }).isChecked()) && await row.getByLabel("Transactions", { exact: true }).isChecked());
    await shot("setup");
  });

  await check("a custom report is put together: our pages and theirs between our cover, contents and disclosures", async () => {
    await page.getByRole("button", { name: "They sent a sample" }).click();
    await pick("Compare another").click();
    await page.getByRole("button", { name: /^Private markets report/ }).click();
    await first.getByText("This looks like a custom report").waitFor();
    await pick("Make it custom").click();
    await page.getByLabel("Another of our pages").selectOption({ label: "Fund comparison" }); // the one page that needs a look
    await pick("Use ours").click();
    await out.getByText("Make them a custom report, with our cover, contents and disclosures").waitFor();
    await pick("Put their report together").click();
    const mine = page.getByRole("region", { name: "Their report" });
    await mine.getByText("ours, from Quarterly investment report, with its data").waitFor();
    const titles = await mine.locator(".cr-pages > li > b").allInnerTexts();
    assert.deepEqual(titles, ["Commitments and capital calls", "IRR and multiples", "Fund comparison", "Pipeline", "Market commentary"]); // in the order of their file
    await mine.getByText(/deck is held back until then/).waitFor();
    // these never change; the first one is left for later
    const row = (t) => mine.locator(".cr-pages > li", { hasText: t });
    await row("IRR and multiples").locator("select").first().selectOption("stays");
    await row("Pipeline").locator("select").first().selectOption("stays");
    await mine.getByText(/^Commitments and capital calls still has parts to decide/).waitFor();
    // a slide of ours they didn't send, put where it belongs; one already in the report isn't offered again
    await pick("Add one of our slides").click();
    const offered = await mine.getByLabel("Our slide to add").locator("option").allInnerTexts();
    assert.ok(offered.includes("Top 10 holdings") && !offered.includes("Fund comparison"), offered.join(", "));
    await mine.getByLabel("Our slide to add").selectOption({ label: "Top 10 holdings" });
    assert.equal((await mine.locator(".cr-pages > li > b").allInnerTexts()).at(-1), "Top 10 holdings");
    await mine.getByLabel("Where Top 10 holdings goes").selectOption({ label: "IRR and multiples" });
    await mine.getByText("ours, from", { exact: false }).nth(2).waitFor();
    assert.deepEqual((await mine.locator(".cr-pages > li > b").allInnerTexts()).slice(1, 4), ["IRR and multiples", "Top 10 holdings", "Fund comparison"]);
    await mine.getByLabel("Name of the report").fill("Private assets review");
    await shot("custom");
    await pick("Open their report").click();
    const bar = page.getByRole("region", { name: "This report" });
    await bar.getByText("for Woodgrove Foundation, who doesn't receive it yet").waitFor();
    assert.match(await bar.innerText(), /Private assets review\s+Custom report/);
    await page.getByText(/Still without data: commitments and capital calls\. Connect it on 2 · Data/i).waitFor();
    await shot("custom-open");
    // not decided means not sent
    await bar.getByRole("button", { name: "Start sending it" }).click();
    await page.getByText("Woodgrove Foundation").first().waitFor();
    await pick("Try it on their deck").click();
    await page.getByText("There is no data for commitments and capital calls").waitFor();
    assert.ok(await pick("Looks right: choose the start").isDisabled());
    await shot("custom-held");
  });

  await check("their report, once every part is decided, starts for that one client", async () => {
    page.once("dialog", (d) => void d.accept());
    await page.getByRole("button", { name: "Clients", exact: true }).click();
    await page.getByRole("button", { name: "They sent a sample" }).click();
    const mine = page.getByRole("region", { name: "Their report" }); // still there, as it was left
    await mine.locator(".cr-pages > li", { hasText: "Commitments and capital calls" }).locator("select").first().selectOption("stays");
    await pick("Open their report").click();
    await page.getByText(/Every part has its data/).waitFor();
    const bar = page.getByRole("region", { name: "This report" });
    await bar.getByRole("button", { name: "Start sending it" }).click();
    await pick("Try it on their deck").click();
    await pick("Looks right: choose the start").click();
    await page.getByLabel("Started by").fill("Sam");
    await page.getByRole("button", { name: /^Start sending on/ }).click();
    await page.getByText(/Woodgrove Foundation gets “Private assets review”/).waitFor();
    await page.getByText(/Nothing goes out before then/).waitFor(); // they had no version of it before
    await shot("custom-started");
    await bar.getByRole("button", { name: "Switch report" }).click();
    await page.getByRole("button", { name: "Open Private assets review" }).click(); // and it is there to open again, as theirs
    await bar.getByText("only Woodgrove Foundation receives it").waitFor();
    await shot("custom-again");
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("no sample: a custom report from our slides, and what this client has no data for", async () => {
    await pick("They sent a sample").click();
    await pick("Make a custom report from our slides").click();
    const mine = page.getByRole("region", { name: "Their report" });
    assert.ok(await pick("Open their report").isDisabled());
    await page.getByLabel("Client", { exact: true }).selectOption({ label: "Contoso Pension Fund" });
    for (const t of ["Top 10 holdings", "Credit quality", "Sector weights"]) { await pick("Add one of our slides").click(); await mine.getByLabel("Our slide to add").selectOption({ label: t }); }
    await mine.getByText(/^Contoso Pension Fund doesn't have the data for this page yet/).first().waitFor();
    await page.getByLabel("Client", { exact: true }).selectOption({ label: "Northwind Family Office" });
    await mine.getByText(/doesn't have the data/).first().waitFor({ state: "detached" });
    await mine.getByRole("button", { name: "Remove Credit quality" }).click();
    await mine.getByLabel("Where Sector weights goes").selectOption({ label: "Contents" });
    await mine.getByLabel("Name of the report").fill("Family review");
    await shot("custom-ours");
    await pick("Open their report").click();
    await page.getByText(/^Put together for Northwind Family Office.*Every part has its data/).waitFor();
    await page.getByRole("button", { name: "Step 3: Render" }).click();
    await page.getByRole("button", { name: /^Render/ }).last().click();
    await page.locator(".stats").getByText("OK", { exact: true }).waitFor();
    await shot("custom-ours-render");
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("a page with two tables: both get their guess, and neither undoes the other", async () => {
    await pick("They sent a sample").click();
    await page.getByRole("button", { name: /^Equity review/ }).click();
    await pick("Make it custom").click();
    await page.getByRole("button", { name: /Attribution: contributors and detractors/ }).click();
    await pick("Use theirs").click();
    for (let n = 0; n < 9; n++) { // whatever else needs a look
      await out.or(pick("Use ours")).first().waitFor();
      if (await out.count()) break;
      await pick("Use ours").click({ timeout: 3000 }).catch(() => {}); // it goes away with the last page to decide
    }
    await pick("Put their report together").click();
    const row = page.getByRole("region", { name: "Their report" }).locator(".cr-pages > li", { hasText: "Attribution" });
    await row.getByRole("button", { name: "It's right, use it" }).nth(1).waitFor();
    await row.getByRole("button", { name: "It's right, use it" }).first().click();
    await row.getByRole("button", { name: "It's right, use it" }).click();
    await row.getByText("Ready", { exact: true }).waitFor();
    await shot("custom-two");
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });

  await check("pages switched off: seen and changed where you see who gets a report, and counted when a change goes out", async () => {
    await pick("Choose a report").click();
    await page.getByRole("button", { name: "See who gets Quarterly investment report" }).click();
    await page.getByRole("button", { name: "40 clients", exact: true }).click();
    await page.getByText("40 of 5,000 clients · pages switched off or inserted").waitFor();
    assert.match(await page.locator(".rc tbody tr").first().innerText(), /Without (Fund comparison|Market commentary)/);
    await page.getByRole("button", { name: "Show everyone" }).click();
    await page.getByLabel("Find a client").fill("Northwind");
    await page.getByRole("button", { name: "Change the pages of Northwind Family Office" }).click();
    await page.getByLabel("Transactions", { exact: true }).uncheck();
    await page.getByText("Without Transactions").waitFor();
    await page.getByRole("button", { name: "Insert a page from another report" }).click();
    await page.getByLabel("Page to insert").selectOption({ label: "Sector weights" });
    await page.getByText("Without Transactions, with Sector weights").waitFor();
    await page.getByLabel("Where Sector weights goes").selectOption({ label: "Portfolio summary" });
    await shot("who");
    await page.getByRole("button", { name: "See the deck of Northwind Family Office" }).click();
    const bar = page.getByRole("region", { name: "This report" });
    await bar.getByText("Without Transactions, with Sector weights").waitFor();
    await page.getByRole("button", { name: "Step 3: Render" }).click();
    await page.getByRole("button", { name: /^Render/ }).last().click();
    await page.getByText(/left out for Northwind Family Office: Transactions/).first().waitFor();
    await page.getByText(/inserted for Northwind Family Office: Sector weights/).first().waitFor();
    await page.locator(".stats").getByText("OK", { exact: true }).waitFor(); // its data came along with it
    await shot("render");
    await bar.getByRole("button", { name: "Who gets it" }).click();
    await page.getByText("41 of these clients have pages switched off:").waitFor();
    await page.getByText("1 client has pages of their own in this report.").waitFor();
    await shot("release");
    await page.evaluate(() => localStorage.clear());
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
