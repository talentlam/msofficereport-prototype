# UX review: from a report to its data (and from a client to reports)

> **Since then:** the starts described here were merged into Home, Clients, Reports and Shared pages, by what is being changed, and
> the client's path gained "Their settings". Prototype A is the default; B and C are "Other ways to see this" below it.
> See section 14a and 14b of `docs/FEATURES.md`. The rest of this page is the review as it was written.

The app has gained many features: slots, placeholders, the data contract, parameters, SQL bindings, the data
journey, the library and production runs. This review asks whether a business user can still follow the path

**report → the data it needs (the mapping file) → where that data comes from → a deck for a client**

and tests three ways to guide them. The prototypes are under **Guided journeys** in the left menu
(`web/src/Guided.tsx`, model in `web/src/guidedModel.ts`, demo inventory in `otpl/inventory.py`).

## What the review found in the current app
1. **The menu follows the tool, not the goal.** Template / Data / Render / Compare / Library are the engine's
   stages. A business user's questions are different: "what does this report need?", "can we send it to this
   client?", "what's missing?".
2. **The mapping file is hidden.** The data contract, which links the report to the data, sits as a sub-tab of
   the Form on the Data step. Most people never find it, yet it's the hand-off to the data team.
3. **Too many places for "where the data comes from".** The Data step has 10 tabs in 3 groups: Data journey,
   Parameters, Field by field, SQL bindings, Form, JSON, Excel, and three journey prototypes. Each one is right
   for someone, but none says which to start with.
4. **The words change from screen to screen.** Slots, components and placeholders mean nearly the same thing.
   Contract, payload, data shape and JSON overlap. So do bindings, rules, journey and parameters.
5. **No "how ready is this?".** Nothing says, for a given client, which parts of a report will be filled and
   which won't, or who has to fix them.
6. **The library is a dead end for clients.** Versions and client pins exist, but nothing turns them into "a new
   client like this one should get these reports".
7. **The empty start page was written for developers** (`slot:<id>`, `{{path|formatter}}`). It now leads with the
   mapping file, and offers "Set up reports for a client" next to the sample and upload.

## The two ways in
- **From a report** (today's usual start): the sample, or an uploaded deck. The journey explains the report:
  its slides, the fields they need, where each field comes from, and what comes back for a client.
- **For a client** (as the inventory grows): pick a client, and each report in the inventory is ranked by how
  much of it the client's data fills (a dry run of its data journey for that client) and by which similar
  clients receive it. The gaps are grouped by what to fix: one missing table can block several reports.

The recommendation is deterministic and explainable (`otpl/inventory.py`: `readiness()`, `recommend()`), with
no AI. An assistant can call the same endpoints (`/api/demo/inventory`, `/api/demo/recommend/{client}`,
`/api/demo/report/{slug}`) and explain the result.

## The three prototypes
| | A · Checklist | B · Connection map | C · Assistant plan |
|---|---|---|---|
| Shape | 5 milestones, one open at a time, each linking to the screen that does the work | Three columns: slides or reports → the mapping file → data sources, joined by lines | A plain-words brief becomes a plan: tasks with an owner (You, Assistant, Data team) and approvals |
| From a report | What's in it · What data it needs · Where each field comes from · Try it for a client · Save and assign | Each slide's fields and their sources; point at a box to trace it, click to keep it | "What does this report need?" gets an answer: fields by source, and what to connect |
| For a client | Pick the client · Choose reports (recommended) · Close the gaps · Preview · Assign | Only what's missing (default), plus a "to fix, in order of impact" table | "Set up quarterly reporting for X", or "Why isn't X's review ready?" |
| Best for | First-time and occasional users; onboarding a client | Explaining a report to a data team; impact checks | Frequent users; the AI-assisted flow later |
| Watch out | Hides how fields connect | Dense past ~40 fields (hence the missing-only filter) | Rules only read a few phrasings until AI |

## Iterations (each one screenshotted and challenged on UX, business value and effort)
1. **First build.** Every prototype worked from both starts. Problems: field names read as code
   ("benchmark · name"); the client map was a hairball (21 fields, red lines from every report); the checklist
   ticked all 6 reports for a new client; the assistant gave 9 tasks with 9 approval buttons; "explain" was
   shown as tasks with nothing to do.
2. **Readable and focused.** Labels became words ("Benchmark name", "Summary QTD return"). The map gained "Only
   what's missing" (on by default) and top-aligned columns. Choosing reports now needs a confirm ("Use these 3
   reports"). The data team's requests became one task. "Explain" became an answer.
3. **One recommendation everywhere.** A, B and C had picked reports differently. They now share one rule: every
   ready report, plus any that similar clients get and that are at least 75% there. The map lists what's ready
   to send and what's not recommended yet, and gained a fix list. The assistant shows how it got the plan and
   offers "Approve all".
4. **Honest data, room to grow.** The report path offered new clients the sample workbook doesn't hold, so they
   would falsely read 0%. It now offers only clients the deck's data has, and a report opened for a client
   brings that client's data. The recommendation list shows the recommended reports first, with "Show 3 more".
   The home page offers "Set up reports for a client".
5. **No silent defaults.** A client was pre-picked, so step 1 looked done though nobody chose one; now
   "Choose a client…" comes first. Notices name the client, not its id. Reports a client already receives are
   marked.
6. **Blame the cause, not the symptom.** "Returns" was sent to the data team, but it fails because the client
   has no benchmark set. Each gap now carries a `fix` (what to fix), separate from its `sources` (where it comes
   from). The data-team request drops from 2 tables to 1, and the map draws the red line to the client settings.
7. **Narrow window and "why".** At 1100px the map still reads. "Why isn't Contoso's performance review ready?"
   answers "92% ready, disclosures missing (no rows in commentary)" with one next step.
8. **Interaction fix.** Clicking a map box didn't keep the trace, because moving the mouse away cleared it. Now
   pointing previews and clicking pins. Keyboard focus traces too.
9. **Tests.**
   - `web/tests/guidedModel.test.ts`: labels, tables a query reads, empty tables, slides, the root cause,
     grouping by source, the default choice, and reading a brief.
   - `tests/test_inventory.py`: readiness, sources and fix, and the endpoints.
   - `web/tests/e2e/guided-journeys.mjs`: the browser flow.
   Writing the browser test found one more bug: coming back to the guided journeys after opening a report
   snapped back to "For a client", and the chosen reports were forgotten. The start now follows the open report,
   and the chosen reports are remembered per client.
10. **Final pass.** The start page copy is now in business words, and the map's pin state and wording were
    checked.

## Recommendation
Combine them rather than pick one:
- **B's three-column picture is the mental model.** Show it wherever the mapping file appears. Every person who
  touches the report (designer, analyst, data team) can read it the same way.
- **A's checklist is the default home for a report or a client.** It is what a business user does; each step
  opens the detailed screen (Template, Data, Render, Library) only when needed.
- **C's plan is the same checklist, driven by intent.** When the AI assistant arrives, it fills in A's steps from
  a brief: recommend reports, draft requests, propose connections. Every change stays a proposal with an owner
  and an approval.

Suggested next changes to the main app, in order:
1. Rename the user-facing "data contract" to **mapping file**, and give it its own place in the menu, not a
   sub-tab of the Form.
2. Collapse the Data step's tabs to three: **Where it comes from** (journey; field by field and SQL in developer
   view), **Values** (form, Excel, JSON), and **Mapping file**.
3. Add **Clients** to the library: who receives which report, readiness per client, and "fix once" gaps across
   reports. The demo `otpl/inventory.py` logic moves onto the library's real versions and pins.
4. Keep one vocabulary: report, slide, part (a table, chart or text), field, mapping file, source, client.

## The AI assistant, when it comes
What it would do, inside the same flow:
- Read any brief, and ask when unsure.
- Match a new client's columns to the mapping file by meaning, and propose the connections.
- Draft data requests and commentary for review.
- Explain a failed run in plain words, and notice when missing data lands.

Guardrails:
- It proposes; a person approves.
- It calls the same public `/api/*` endpoints as the UI.
- It never computes or invents business figures: numbers come from the data.
- Every approval goes in the activity log.

## Shared pages and releases: iterations
Each one was screenshotted in the running app and challenged: would a new user understand it, for a report that goes
to 1 client and for one that goes to 5,000?

| # | What was tried | What was wrong | What changed |
|---|---|---|---|
| 1 | List of shared pages | Couldn't tell what needs attention | "Coming up" with drafts and scheduled changes on top |
| 2 | Disclosure for 1,633 clients | Opening "Change it" already made a draft | A draft is kept only once something differs |
| 3 | Who it reaches, try, approve | Nobody checks 1,633 decks | One deck per group of clients who see the same (19 decks) |
| 4 | New report from a deck | "Link or copy?" confuses | An offer, "Use the shared ones"; no link/copy choice |
| 5 | Disclosure for 1 client | Four steps for one client is too many | Three steps: straight to their deck, before and after |
| 6 | New report for 1 client | It asked for version 2 right after releasing | A "Scheduled" screen saying what happens and when |
| 7 | Standard report, 5,000 clients | 27 clients with no region blocked everyone | They are listed and held back; everyone else goes ahead |
| 8 | A few clients first | The list showed ids | Names, and "everyone else from ..." |
| 9 | Custom report | Compared with the wrong version | Compared with what the client gets today |
| 10 | Start screen | Reports released here couldn't be found again | "Live reports", with what's coming up |
| 11 | Standard report, one client wants a change | Would have changed it for 5,000 | "Only some clients": they get a report of their own |
| 12 | Onboarding, a detail missing | Assigning was possible anyway | Blocked, naming the detail |
| 13 | Withdrawing a page | The words said "change" | Own wording and date |
| 14 | Phone width | Tables ran off the side | They wrap |
| 15 | Extra wording from onboarding | The internal name was printed in the client's deck; no way back | "Additional information", and back to the client |
| 16 | Cover with a change already scheduled | A new change would undo it; a colour change showed as "no change" | Starts from the scheduled one; slides are compared by looks |
| 17 | Uploaded deck | The typed client name would go to every client | It becomes a placeholder; missing paragraphs can be kept |
| 18 | Sending it to every client | Everyone would get the numbers typed in the deck | Blocked until data is connected |
| 19 | Filling in the region | The step closed at once, hiding the result | Stays open with the disclosures and why, then "Next" |
| 20 | Client with incomplete data | The last client's numbers stayed under the new name | Only their own numbers; what's missing is named |
