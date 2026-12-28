// A client's sample compared with our reports, page by page, up to what to start from.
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
const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/sample-${n}.png`, fullPage: true }); };
try {
  page.setDefaultTimeout(25000);
  await page.goto(URL);
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  const pick = (name) => page.getByRole("button", { name, exact: true });
  await check("a client's sample: beside our pages, decided page by page, and only then a suggestion", async () => {
    await pick("Compare a client's sample").click();
    await page.getByRole("button", { name: /^Custodian statement/ }).click();
    await page.getByText("6 pages to decide").waitFor();
    await page.getByAltText("Their page: Tax lots still held").waitFor();
    assert.ok(await pick("Use ours").isDisabled()); // nothing close was found: none of ours is picked for them
    await page.getByRole("button", { name: /Profit and loss/ }).click();
    await page.getByAltText("Our page: Income and expenses").waitFor();
    await page.getByText("Both show Description, Current and Prior.").waitFor();
    await shot("page");
    await pick("Use ours").click();
    assert.equal(await page.getByRole("region", { name: "What to start from" }).count(), 0);
    await pick("Use ours for these 3").click(); // the other clear matches
    await pick("Build theirs").click();
    await page.getByLabel("Another of our pages").selectOption({ label: "Fund comparison" });
    await page.getByAltText("Our page: Fund comparison").waitFor();
    await pick("Leave out").click();
    const out = page.getByRole("region", { name: "What to start from" });
    await out.getByText("It already has 4 of the 5 pages they asked for.").waitFor();
    assert.match(await out.innerText(), /Build new, like theirs\s+Tax lots still held/);
    assert.match(await out.innerText(), /They would go without Tax lots still held/);
    await shot("outcome");
  });

  await check("the comparison is still there after opening the report it suggests, and mostly new requests start from the sample", async () => {
    await pick("Open Accounting report").click();
    await page.getByText(/^Opened with Fabrikam/).waitFor();
    await page.getByRole("button", { name: "Guided journeys" }).click();
    await page.getByRole("radio", { name: /From a client's sample/ }).click();
    await page.getByRole("region", { name: "What to start from" }).waitFor();
    await pick("Compare another").click();
    await page.getByRole("button", { name: /^Private markets report/ }).click();
    await page.getByText("5 pages to decide").waitFor();
    for (let left = await page.getByText("Decide", { exact: true }).count() + 1; left > 0; left--) await pick("Build theirs").click();
    await page.getByText("None of our reports has a page they asked for.").waitFor();
    await pick("Open their sample").click();
    await page.getByText(/nobody receives it yet/).waitFor(); // a new report, not a new version of the open one
    await page.getByText(/^Detected/).waitFor();
    await page.evaluate(() => localStorage.clear());
    await page.reload();
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
