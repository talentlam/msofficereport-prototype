// Shared pages end to end: a disclosure changed for one client and for many, a cover, a new report for one client,
// a standard report changed for one client only, and setting up a client whose details are missing.
// Run against a running app:  uvicorn app:app --port 8000   then   cd web && npm run e2e
// Whatever it approves or releases it takes back, so it can be run again.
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
  } catch (e) { results.push(["FAIL", name, e.message]); }
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/shared-${results.length}.png`, fullPage: true });
  await page.close();
};
const shared = (page) => page.getByRole("button", { name: "Shared pages", exact: true }).click();
const step = (page) => page.locator(".sp-step");
const pick = async (page, label, name) => {
  await page.getByRole("button", { name: label }).click();
  await page.getByLabel(`${label}: search`).fill(name);
  await page.locator(".sp-opt", { hasText: new RegExp(name, "i") }).first().click();
};
const approve = async (page) => {
  await page.getByRole("button", { name: /Looks right/ }).click();
  await page.getByLabel("Approved by").fill("A. Reviewer");
  await page.getByRole("button", { name: /Approve: starts/ }).click();
};
const takeBack = async (page) => {
  await page.locator(".sp-time li.scheduled button").first().click();
  await page.getByRole("button", { name: "Take it back to a draft" }).click();
  await page.getByRole("button", { name: "Continue the draft" }).click();
  await page.getByRole("button", { name: "Discard the draft" }).click();
  await page.locator(".sp-time li.scheduled").waitFor({ state: "detached" });
};

try {
  await Promise.all([
    check("a disclosure for one client: seen on their deck, approved with a start date, and can be taken back", async (page) => {
      await shared(page);
      await page.getByRole("table").getByRole("button", { name: "Woodgrove investment policy" }).click();
      await page.getByRole("button", { name: "Change it" }).click();
      await page.getByLabel("Wording").fill("This portfolio follows the Foundation's policy, which excludes tobacco and thermal coal.");
      await page.getByRole("button", { name: "See it on their deck" }).click();
      await page.locator(".sp-slide img").nth(1).waitFor(); // before and after, side by side
      await approve(page);
      await page.locator(".sp-time li.scheduled").waitFor(); // approved is not the same as in use
      assert.equal(await page.locator(".sp-time li.in-use").count(), 1);
      await takeBack(page);
    }),

    check("a standard report changed for one client becomes that client's own report; everyone else keeps theirs", async (page) => {
      await page.getByRole("button", { name: "Choose a report" }).click();
      await page.getByRole("button", { name: "Open Quarterly investment report" }).click();
      await page.getByText("5,000 clients receive it").waitFor();
      await page.locator('input[value="Top 10 holdings"]').first().fill("Largest holdings");
      await page.keyboard.press("Tab");
      await page.getByRole("button", { name: "Release the changes" }).click();
      await page.getByLabel("Only some clients").check();
      await pick(page, "Add a client", "woodgrove");
      await step(page).getByRole("button", { name: "Try it on their deck" }).click();
      await page.locator(".sp-slide img").nth(1).waitFor();
      await page.getByRole("button", { name: /Looks right/ }).click();
      await page.getByLabel("Released by").fill("A. Reviewer");
      await page.getByRole("button", { name: /Release on/ }).click();
      await page.getByRole("button", { name: "Take it back" }).first().click();
    }),
  ]);

  await Promise.all([
    check("a report's own cover: an uploaded slide is checked, filled in per client, and a shared cover can come back", async (page) => {
      await page.getByRole("button", { name: "Load the sample deck" }).click();
      const card = page.locator(".sp-card"), change = card.getByRole("button", { name: "Change", exact: true });
      await change.click();
      await card.getByRole("region", { name: "Shared covers" }).getByText("Used by many reports").waitFor();
      const own = card.getByRole("region", { name: "This report's own cover" });
      await own.locator('input[type="file"]').setInputFiles({ name: "notes.pptx", mimeType: "text/plain", buffer: Buffer.from("not a deck") });
      await own.getByText(/can't be opened/).waitFor();
      const made = await (await page.request.post(new globalThis.URL("api/shared/page", URL).href, { data: { version: { design: "split", color: "#7A1FA2" }, fields: { title: "Growth", client: "Prepared for Contoso Pension Fund", date: "30 September 2026" } } })).json();
      await own.locator('input[type="file"]').setInputFiles({ name: "cover.pptx", mimeType: "application/octet-stream", buffer: Buffer.from(made.file_b64, "base64") });
      const look = own.getByRole("region", { name: "Check your cover" });
      await look.getByText("sees “Prepared for Northwind Family Office”").waitFor();
      assert.equal(await look.getByLabel("What “Growth” shows").inputValue(), ""); // nothing suggests this one
      await look.getByLabel("What “Growth” shows").selectOption("portfolio");
      await look.getByRole("button", { name: "Use this cover" }).click();
      await page.getByText("This report has its own cover.").waitFor();
      await change.click();
      await own.getByText("The cover you uploaded").waitFor();
      if (SHOTS) { await own.locator(".sp-thumb img").waitFor(); await card.screenshot({ path: `${SHOTS}/own-cover.png` }); }
      await card.getByRole("button", { name: /^.*House cover/ }).click();
      await card.locator("tr", { hasText: "Cover" }).first().getByText("Shared", { exact: true }).waitFor();
    }),

    check("a disclaimer at the front and disclosures at the back: both are found, and the shared ones go where you say", async (page) => {
      const zip = await require("jszip").loadAsync(await (await page.request.get(new globalThis.URL("api/sample/template_v1.pptx", URL).href)).body());
      const third = "ppt/slides/slide3.xml", xml = await zip.file(third).async("string");
      zip.file(third, xml.replace(/<a:t>[^<]*<\/a:t>/, "<a:t>Disclaimer</a:t>"));
      await page.locator('input[type="file"][accept=".pptx"]').first().setInputFiles({ name: "both.pptx", mimeType: "application/octet-stream", buffer: await zip.generateAsync({ type: "nodebuffer" }) });
      const card = page.locator(".sp-card"), front = card.locator("tr", { hasText: "Also at the front" });
      await front.getByText("Disclaimer", { exact: true }).waitFor();
      await card.getByRole("button", { name: "Use the shared disclosures" }).click();
      const where = card.getByLabel("Where the disclosures go");
      await where.waitFor();
      assert.equal(await where.inputValue(), "back");
      if (SHOTS) await card.screenshot({ path: `${SHOTS}/both-disclaimers.png` });
      await where.selectOption("front");
      await page.waitForFunction(() => document.querySelector('[aria-label="Where the disclosures go"]')?.value === "front");
      await card.locator("tr", { hasText: "See which and why" }).getByText("slide 2", { exact: true }).waitFor();
      await card.getByRole("button", { name: /^Take out slide \d+, Disclaimer/ }).click();
      await card.getByRole("button", { name: /^Take out slide/ }).waitFor({ state: "detached" });
    }),

    check("a new report: its own cover and disclosures become the shared ones, and it starts for one client", async (page) => {
      await page.getByRole("button", { name: "Load the sample deck" }).click();
      await page.getByRole("button", { name: "Use the shared ones" }).click();
      await page.getByText("are now shared pages").waitFor();
      await page.getByRole("button", { name: "See which and why" }).click();
      await page.getByRole("button", { name: /Step 2: Data/ }).click();
      await page.getByText(/Nothing to send for the cover/).waitFor();
      await page.getByRole("button", { name: "Choose who receives it" }).click();
      await pick(page, "Add a client", "woodgrove");
      await step(page).getByRole("button", { name: /Try it/ }).click();
      await page.locator(".sp-slide img").first().waitFor();
      await page.getByRole("button", { name: /Looks right/ }).click();
      await page.getByLabel("Started by").fill("A. Reviewer");
      await page.getByRole("button", { name: /Start sending on/ }).click();
      await page.getByRole("button", { name: "Take it back" }).first().waitFor();
    }),

    check("setting up a client: a missing detail holds the decks back until it is filled in", async (page) => {
      await page.getByRole("button", { name: "New clients" }).click();
      await page.getByRole("button", { name: /^Contoso Pension Fund/ }).click();
      await page.getByRole("button", { name: /Use these/ }).click();
      const region = page.getByLabel("Region");
      await region.waitFor();
      assert.equal(await region.inputValue(), "");
      await region.selectOption("UK");
      await page.getByText("UK and EU clients").waitFor(); // the rule decides at once, in view
      await page.getByRole("button", { name: /^Next: / }).click();
      await page.getByRole("button", { name: /^Open .* for Contoso/ }).first().waitFor();
    }),
  ]);

  await check("a disclosure for many clients: a few test decks cover every one of them before it is approved", async (page) => {
    await shared(page);
    await page.getByRole("table").getByRole("button", { name: "UK and EU clients" }).click();
    await page.getByRole("button", { name: "Change it" }).click();
    await page.getByLabel("Wording").fill("For professional clients in the United Kingdom and the European Union. Your capital is at risk.");
    await page.getByRole("button", { name: "See who it reaches" }).click();
    await page.getByText(/1,\d\d\d clients/).first().waitFor();
    await step(page).getByRole("button", { name: "Try it early" }).click();
    await page.getByRole("button", { name: /Make the \d+/ }).click();
    await page.getByText(/came out right, covering/).waitFor({ timeout: 90000 });
    await approve(page);
    await takeBack(page);
  });
} finally {
  await browser.close();
}
for (const r of results) console.log(r[0], "-", r[1], r[2] ? `\n    ${r[2]}` : "");
if (results.some((r) => r[0] !== "ok")) process.exit(1);
