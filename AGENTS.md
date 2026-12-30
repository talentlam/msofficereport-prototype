# AGENTS.md: instructions for coding agents (Claude Code, Devin, or any other)

This file is for an agent picking the project up, whatever the tool: Claude Code reads it through `CLAUDE.md`;
for Devin, add it to the repository's Knowledge or point the session at it. People can read it too.

**What this is:** a report-template engine. A PowerPoint deck becomes a template: the engine finds its *slots*
(tables, charts, text, images, `{{tokens}}`), publishes a *data contract*, and renders a new deck per period or
client from JSON, Excel or SQL. Python package `otpl/`, FastAPI app (`app.py`, `otpl/api.py`), React/Vite UI in
`web/` built into `public/`.

## Read first, in this order
1. This file (rules and commands).
2. `docs/HANDOFF.md`: decisions, the state of things, every gotcha already hit, open items. Don't relearn them.
3. `docs/PORTING.md`: what may change when moving to a new platform (Azure, local Linux) and what may not.
4. `docs/ACCEPTANCE.md`: the checks to run before and after any change of platform or dependency.
5. `docs/PLAN.md` (architecture), `docs/FEATURES.md` (every feature, how to use it), `README.md`;
   `docs/PARAMETERS.md` before adding parameter rules (configured, looked up, computed).

## Invariants: never change these without the product owner's say-so
- **`otpl.engine.render()` stays pure:** (template bytes, manifest, payload) -> (bytes, report). No file, network,
  database or environment access inside it or anything it calls. Storage, hosting and previews sit around it.
- **The data contract is flat:** every field is a single value or rows & columns (a list of row objects whose keys
  are the columns), the shape a SQL query returns and a spreadsheet pastes as. Column names match case-insensitively.
  Older nested payloads are still accepted (`otpl/flat.py` converts at the door). Don't add nested shapes.
- **The presentation layer doesn't compute business values:** no grouping, sorting, totals or derived figures in
  the engine or UI. Drawing geometry is fine (waterfall bases, transposing, routing rows to row types).
- **Templates are logic-less.** Tokens are `{{path|formatter:arg}}`; never evaluate template text. New
  formatters go in `otpl/text.py` (`apply_filters` + `KNOWN_FILTERS`).
- **Lengths are EMU internally** (914400 per inch); convert at the edges (`EMU_PER_PT`, `EMU_PER_INCH` in models.py).
- **OOXML edits:** python-pptx first, then lxml on the part; never string-edit XML. Anything that adds or removes
  slides goes through `otpl/ooxml.py`, which keeps part names and relationships consistent.
- **Every render runs `qa.structural_check`;** changes to rendering or OOXML must keep the structural assertions in
  `tests/test_engine.py` green, and the chart gallery (`tests/test_chart_fidelity.py`) must stay at its bar.
- **Pagination is pure functions in `otpl/layout.py`;** extend the property test in `tests/test_layout.py` when
  changing it.
- **The delivered .pptx is never altered for previews.** Preview fixes (`otpl/renderprep.py`) apply only to the copy
  sent to LibreOffice.
- **The web UI only calls public `/api/*` endpoints;** agents and other clients use the same API.
- **Manifest edits go through `otpl/manifest_ops.py`** (validated, addressed by slot id).
- **No client data or branding in the repository.** Test decks are generated in code (`tests/chart_gallery.py`,
  `otpl/sample.py`); never commit a customer's deck, data or logo. No secrets in code, tests or docs.

## Preferences (follow unless the platform team decides otherwise)
- Open-source and free components first; note any licence in `docs/DEPENDENCIES.md`.
- Target platforms: **Azure** for hosted, **a local Linux dev machine** for development. These are preferences, not
  hard requirements: keep the code platform-neutral (configuration through environment variables, storage and
  rendering behind the modules listed in `docs/PORTING.md`).
- Plain, user-facing wording in the UI: business terms over technical ones ("rows & columns", not "array of
  objects"); say what happens, not how.

## Commands
```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                   # full suite; LibreOffice-dependent tests skip without soffice
uvicorn app:app --reload                    # UI at http://127.0.0.1:8000, API docs at /api/docs
cd web && npm install && npm run build      # rebuilds the UI into public/ (commit the result)
cd web && npm run dev                       # UI dev server, proxies /api to :8000
cd web && npm test                         # UI unit tests (node --test, no packages)
cd web && npm run e2e                      # browser checks: placeholder popover, data journey + prototypes, home and the client and report paths, client sample, shared pages, many portfolios, one's own workspace (needs the app on :8000)
otpl --help                                 # CLI: sample, analyze, contract, render, validate, diff, fidelity
```
Library tests on Postgres: `OTPL_TEST_POSTGRES=postgresql://user@host:port/postgres pytest -q tests/test_library.py`.
Render QA, visual diffs and high-fidelity previews need LibreOffice (`soffice`) locally, or a Gotenberg service.

## How to work here
- Before changing behaviour, find the test that pins it; change or extend the test with the code.
- Keep request and response bodies under ~4 MB on hosted deployments; larger files go through the file store
  (`otpl/blobstore.py`, `<field>_blob` form fields).
- After a UI change: `npm run build`, commit `public/`, and check the change in a browser (Playwright is fine).
- Update `docs/HANDOFF.md` when you make a decision, hit a gotcha, or finish or open an item.
- Small, reviewable pull requests; the test suite green before merging.

## Where things are
| Area | Files |
|---|---|
| Analysis of an uploaded deck | `otpl/analyze.py`, `otpl/chartdata.py` (chart XML), `otpl/headerfooter.py` |
| Contract and payloads | `otpl/contract.py`, `otpl/flat.py`, `otpl/data.py` (Excel, SQL via DuckDB), `otpl/datamap.py` |
| Parameters (before SQL) | `otpl/params.py`, `otpl/formula.py`; spec and agent guide `docs/PARAMETERS.md` |
| Run pipeline, data journey | `otpl/pipeline.py` (`journey()` dry run, `run()` settings -> deck); UI `web/src/Journey.tsx`; as a graph of steps (prototypes) `web/src/dagModel.ts`, `DagShared.tsx`, `DagGraph.tsx`, `DagPull.tsx`, `DagRecipe.tsx` |
| A client's settings (benchmark, how often) and the pages they decide | `otpl/client_settings.py`, `estate.run_params`; UI `web/src/ClientSettings.tsx`, `clientModel.ts` |
| Paths for a client and a report, report inventory | `otpl/inventory.py` (demo reports and clients, readiness, recommendations; `/api/demo/*`), `otpl/packs.py` (the six standard packs); suggested client-request flow `docs/ONBOARDING-FLOW.md`; UI `web/src/Guided.tsx`, `ReportClients.tsx` (start from a report: who gets it), `web/src/guidedModel.ts`; review `docs/UX-REVIEW.md` |
| Two workspaces (own, empty / demo firm); the data store; matching an uploaded report to it; practice decks | `otpl/workspace.py`, `otpl/datastore.py`, `otpl/report_match.py`, `otpl/practice.py`, `otpl/api_store.py`; UI `web/src/workspace.ts`, `Mine.tsx`, `Connect.tsx`, `connectModel.ts`, `DataStore.tsx`, `drafts.ts` |
| A client with many portfolios: which gets what, all their decks | `otpl/portfolios.py` (pure), `otpl/client_decks.py`; UI `web/src/Portfolios.tsx`, `portfolioModel.ts` |
| Pages switched off or inserted for a client | `otpl/shared.py` (`pages_off`, `leave_out`), `otpl/inserts.py`, `otpl/connect.py` (their page filled from our data), `otpl/estate.py`; UI `web/src/ClientPages.tsx`, `InsertData.tsx`, `pagesModel.ts` |
| A custom report put together for one client | `otpl/custom.py`, `packs.frame`, `otpl/connect.py`; UI `web/src/CustomReport.tsx` |
| A client's sample compared with our reports | `otpl/compare.py`, `otpl/api_requests.py`, `otpl/sample_requests.py`; UI `web/src/Compare.tsx`, `compareModel.ts` |
| Shared pages (covers, disclosures), effective dates, releases | `otpl/shared.py` (pure), `otpl/api_shared.py`, `otpl/estate.py` (made-up clients); UI `web/src/SharedArea.tsx`, `SharedParts.tsx`, `ReportShared.tsx`, `Release.tsx`, `sharedModel.ts`, `useShared.ts` |
| A report's own cover (an uploaded slide) | `otpl/cover.py`, `own_cover` in `otpl/template_edit.py`; UI `web/src/OwnCover.tsx` |
| Rendering | `otpl/engine.py`, `otpl/render.py`, `otpl/layout.py`, `otpl/text.py`, `otpl/styles.py`, `otpl/ooxml.py` |
| Template edits | `otpl/template_edit.py`, `otpl/manifest_ops.py`, `otpl/components.py` |
| Change management | `otpl/diff.py`, `otpl/qa.py` |
| Previews | `otpl/preview.py`, `otpl/renderprep.py`, `otpl/fidelity.py` |
| Template library (state) | `otpl/library.py`, `otpl/store.py` (SQLAlchemy), `otpl/objects.py` (files) |
| Hosting glue | `app.py`, `otpl/api*.py`, `otpl/blobstore.py`, `vercel.json` (prototype host) |
| UI | `web/src/` (React); built output in `public/` |
| Tests | `tests/` (chart gallery: `tests/chart_gallery.py`) |
