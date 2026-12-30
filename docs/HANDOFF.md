# Handoff: msofficereport-prototype (context from a previous Claude session)

> Moving to a new team or platform? Start with `AGENTS.md` (rules for any coding agent), then `docs/PORTING.md`
> (Azure / local Linux), `docs/ACCEPTANCE.md` (checks to run) and `docs/DEPENDENCIES.md` (licences).
> `tools/handoff-bundle.sh` packages the repository (source zip + full-history git bundle).

## Goal
Reuse an Office file (PowerPoint first; Word/Excel later) as a data-driven template: detect its
"slots", publish a data contract, render a new deck per month/client from JSON, Excel or SQL,
spill overflowing tables onto continuation slides, and regression-test template changes against
the same data. Users: report designers, PMs/clients tweaking templates, data engineers, agents.

## Where things are
- Rules for agents: AGENTS.md (CLAUDE.md imports it). Then README.md, docs/PLAN.md.
- Prototype host: Vercel (FastAPI preset, entry app.py, UI from public/, push to main = deploy). Agent working
  branches (`claude/**`) don't get preview deployments (vercel.json `git.deploymentEnabled`) to save Function
  Storage; CI still tests every PR. Remove that entry to get previews back. Platform
  differences are configured in otpl/hosting.py; see docs/PORTING.md for other hosts.
- CI: .github/workflows/ci.yml runs pytest with LibreOffice + uploads a sample regression.html.
- Plan: docs/PLAN.md.

## Decisions (keep these)
- Python engine `otpl` + stateless FastAPI + React/Vite test UI (built into public/, committed).
  The UI only calls public /api/*; agents/citizen devs use the same API.
- render() is pure: (template bytes, manifest, payload) -> (pptx bytes, report).
- Manifest = slots (table/chart/rich_text/text/image) with locators (slide_id + shape_id),
  row types -> prototype rows, style_map, rules, overflow options, repeat/include_if slides.
  Contract (JSON Schema) is derived from it. Templates are logic-less: {{path|formatter}} only.
- Styles: data sends semantic keys (row_type, style: "highlight"), never colours. Precedence:
  prototype row -> style_map[row_type] -> rules -> data style keys -> raw overrides (opt-in).
- Overflow: font-metric estimator (bundled Carlito/Caladea/Liberation fonts) + pure pagination
  (repeat header, keep-with-next, orphan control, continuation slides). LibreOffice is QA only.
- Data: SQL bindings everywhere; prototype loads an uploaded workbook into DuckDB.
  Push mode = payload JSON or Excel payload convention.
- Change management: otpl diff / POST /api/diff -> contract diff (none/additive/breaking),
  payload validation, layout diff (gates publish), visual diff (review only, needs LibreOffice).
  Re-uploaded templates carry settings over by id / shape id / position; renames -> REVIEW.

## State
- 29 tests pass (pytest -q). Local: pip install -e ".[dev]"; uvicorn app:app.
- Verified live: sample renders 4 -> 8 slides (table 12/13/6 rows), v1->v2 diff = REVIEW
  (revenue_trend renamed), pull mode with client_id=GLOBEX works.

## Gotchas already hit
- Real decks (tests/test_real_decks.py): charts linked to an outside workbook (external c:externalData rel: python-pptx
  can't read it; ooxml.unlink_external_chart_data embeds new data, also when cloning slides); headers merged over two
  rows (analyze_table counts rowSpan into header_rows, carry_over takes header_rows from the file); duplicate shape ids
  (ooxml.fix_duplicate_shape_ids before save).
- python-pptx names new slides from the slide count -> duplicate part names after a delete;
  fixed in ooxml._ensure_unique_partname. structural_check runs on every render.
- YAML 1.1 parses a bare `on:` key as True (use `by:` in group_header).
- SVG wireframes must use points, not EMU (Chrome won't draw huge font sizes).
- Slide previews in the UI use PptxViewJS (web/src/slideRender.ts, lazy chunk). It attaches charts to slides by part
  name, so render() renumbers slide parts into presentation order (ooxml.renumber_slide_parts); otherwise cloned
  slides showed the wrong charts. Use a fresh canvas per slide and autoChartRerenderDelayMs: 0.
- Vercel limits: ~4.5 MB request/response bodies; no LibreOffice in functions. High-fidelity previews therefore use an
  external Gotenberg (OTPL_GOTENBERG_URL, docs/rendering.md); otpl/preview.py picks gotenberg > local soffice > none.
  Auth: Gotenberg basic auth (OTPL_GOTENBERG_USER/PASSWORD). GET /api/preview/check verifies a deployment.
  The AI box is hidden unless /api/health says assistant: true (user chose sentences for now).
- Fonts: otpl/fontlib.py (+ api_fonts.py, Setup page). Blob `fonts/<sha16>.<b64 meta>.<ext>` (metadata in the name,
  no index). Gotenberg fetches /api/fonts/list.txt at start (basic auth = its own creds). Sample deck uses Calibri.
- Component menu: otpl/components.py (CATALOG, builders using theme colours, gallery for previews), op add_component in
  template_edit (new slides via ooxml.add_slide_after), /api/components (+ /preview), web/src/AddComponent.tsx.
  carry_over/static shapes now match slides by slide_id when the file is the same (inserted slides shift nothing).
  Engine strips {{@row}} markers from every cell; display_copy hides them.
- Header/footer: manifest.header_footer (HeaderFooterSpec) + SlideSpec.header_footer opt-out; applied as a template
  edit (op header_footer -> apply_header_footer: native ftr/dt/sldNum placeholders + "Header" box, cloned from one
  reference); scan() is the importer; check() is the drift report in analysis. Engine: fill_master_tokens,
  refresh_slide_numbers. Page numbers = native a:fld slidenum + {{slide.count}}; master/layout tokens are deck-level.
- Data catalog: otpl/lineage.py (sqlglot column lineage from SQL rules), FieldInfo.source (recorded sources travel with
  the manifest into the library), otpl/catalog.py (field_uses + build), POST /api/catalog, web/src/Catalog.tsx.
- Field metadata: otpl/fieldinfo.py suggests on every call; manifest.fields stores only human edits (set_field op);
  rename/retoken/carry_over move keys. contract._annotate adds annotations only; shared SCALAR/RICH_TEXT are copied
  before annotating (they used to be shared by reference).
- AI settings (otpl/assist.py) need ANTHROPIC_API_KEY; ops are validated with manifest_ops before the UI shows them.
  Apply order in the UI: manifest ops first, then template set_format with that manifest (EditExtra.manifest), else
  the template edit's re-analysis overwrites the new rules.
- blobstore.client_token is a port of @vercel/blob's generateClientTokenFromReadWriteToken (read-write-token
  stores) and blobstore.presign a port of its presign() (token-less OIDC stores, BLOB_STORE_ID). Both are
  test-locked byte-for-byte (tests/test_blob.py). Keep them identical.
- The connected store is token-less (OIDC): there is no BLOB_READ_WRITE_TOKEN. The _VercelHeaders middleware
  in api.py hands request headers to the vercel SDK so it finds x-vercel-oidc-token.

- The user-facing sample (otpl/sample.py) is a mock quarterly investment report; the old monthly client
  review lives on as the test fixture otpl/fixtures_review.py (tests/conftest.py uses it).
- Navigation is a post-pagination pass (engine._finalize_navigation): SlideSpec.section, TocSlot (`slot:toc`),
  reserved tokens {{slide.number}}/{{slide.count}}/{{slide.section}} (text.is_reserved; FillContext defers them).
- Emptied paragraphs keep their size via text.keep_empty_paragraph_size (else LibreOffice/PowerPoint use 18pt and
  rows with blank cells grow taller than estimated).

## Parameters (configured, looked up, computed)
- Decided with the product owner: start date = the previous **calendar** period end (Sep 30 monthly -> Aug 31);
  calendar month-ends only, no business-day shifting; benchmarks from an effective-dated **table** for now (API
  lookups have a hook: `resolve_params(..., apis=)`); rules are **developer/agent-owned** in the bindings, the UI is
  read-only (Data -> Parameters). An editor may come later on the same rules; more likely agents add rules.
- `otpl/params.py` runs before every query (`resolve_bindings`, `data_map`, batch runs); `otpl/formula.py` is the
  formula language (parsed, never `eval`). Spec and agent guide: `docs/PARAMETERS.md`.
- Gotcha: YAML 1.1 reads a bare `on:` key as `True`. The lookup key is `in_force_on` (bare `on` still accepted).
- The sample now configures `as_of` + `frequency`, computes `start_date` / `ytd_start`, and looks up `benchmark_id`
  from `portfolio_benchmarks` (GBP changes benchmark on 2026-07-01). `period.end` is `{param: as_of}`;
  transactions are filtered to the period; returns to the benchmark in force. A batch run for an unknown
  portfolio now stops at the parameter step ("benchmark_id: the lookup found nothing ...") instead of rendering
  an empty deck.

## Data journey (UI) and the run pipeline
- The Data step's tabs are in two groups: *where the values come from* (Data journey, Parameters, Field by field
  [was "Rules → data"], SQL bindings) and *the values going into the report* (Form, JSON, Excel). The Form is the
  place to change values before rendering; the journey is how a run produces them. Journey is the default tab
  when there are bindings.
- `otpl/pipeline.py`: `journey()` (dry run: nodes, edges, rounds, steps, lineage `from_settings` / `reaches`) on top
  of `data_map()` (which now also returns `rules`: per-binding ok / rows / error); `run()` = parameters -> queries ->
  report data (form values under rule values) -> `render()`. Endpoints `/api/journey`, `/api/run`.
- UI: `web/src/Journey.tsx` (lines are SVG between card edges, only where the target column is to the right, so
  stacked columns on phones draw none); pure logic in `web/src/journeyModel.ts` (unit-tested). A clicked card stays
  selected over hover (hover replacing it was confusing); the trace sits in a sticky bar at the bottom so opening it
  doesn't move the board. Report fields are ordered by the card that fills them, to keep lines short.
- Sample: second-round lookup `benchmark_name` (SQL on the new `benchmarks` sheet) shown as `{{benchmark.name}}` in
  the returns title ("Returns vs Balanced 70/30 Index").

## The mapping: widget -> data contract <- data (decided with the product owner)
- Three layers. **Widget -> contract field** is the template's side: a text box shows `{{period.end}}`, a table or
  chart widget (shape `slot:...`) shows the field in its manifest `id` ("Name in the data"). **The data contract** is
  the list of fields. **Contract field <- data** is the data's side: a query column fills the field of the **same
  name** (ignoring case); the template's names lead. A name that doesn't match is a **configuration issue**: flagged,
  and fixed by mapping a column to the field (a `map:` in the bindings), never by renaming the contract to suit the data.
- Where the data side is written: a group query fills `group.field` from column `field`, or `map: {field: column}`
  (shape row, new); a table's `map.cells` / `cells_by_type` (contract column: query column); a chart's `map.series`
  / `pivot`; `{param: name}` for a parameter. `bindings_edit.set_mapping` + `POST /api/bindings/map` write them.
- `journey()` gives each contract field a `mapping` (column, how: same name / mapped / first column / parameter /
  missing, `issue`), each table field per-column mappings, and each query its `columns` and `unused` columns
  (sources now record `last_columns`, so even a query with no rows has them). The Data journey shows a fifth column,
  **On the slides** (widgets, from the deck's analysis in the browser), and a "Fill from" dropdown on every issue.

## Data journey as a graph: prototypes 1, 2, 3 (for the product owner's review)
- Ask: the user wanted the column layout (settings → enrichment rounds → queries → contract) to become a DAG: a SQL
  lookup that finds `benchmark_id` is the same kind of thing as a query that fills a table, inputs can pass straight
  into the contract, and new steps can be inserted anywhere (including ones that never reach the contract). Three
  prototypes were built side by side, as Data tabs "Data journey 1 · graph / 2 · work backwards / 3 · recipe", after
  ten review iterations (findings in the PR). The original Data journey tab is unchanged.
- Model: `web/src/dagModel.ts` (pure, unit-tested): `toGraph` turns `/api/journey` nodes into **steps** (input,
  query, formula, api; `gives` value or rows) and **targets** (contract fields); layer = 1 + the latest layer read;
  `draftsFor` (ways to define a missing step, from the catalog), `optionsFor` (sources for a contract field: the
  whole name, then the group's name as a column, then the last word; generic words such as "name" rank low alone),
  `layout`, `lineage`. Shared UI: `web/src/DagShared.tsx` (step editor, fill picker); views `DagGraph.tsx`,
  `DagPull.tsx`, `DagRecipe.tsx`.
- Backend: `bindings_edit.set_param` + `POST /api/bindings/param` (add, change, rename or remove a step before the
  queries; refuses a formula that can't be read or a loop; a name not defined yet is allowed, it is the next step).
  `journey()` returns `catalog` (workbook tables + columns, formula functions) and each parameter's `definition`;
  a formula or lookup that uses an undefined name now also shows it as a missing step.
- Limits found: a query that fills a report table can't be read by another step (only value steps are readable);
  a value lookup returns one value (no multi-column lookups yet); a table query's SQL is still edited under
  Field by field. Open: pick one prototype (or merge ideas) and replace the original Data journey with it.

## Where a value comes from (UI)
- Three sources everywhere: **fixed value** (bindings `value:`; same in every report), **parameter** (no rule; supplied each run by the scheduler, an upload or the data form),
  **SQL** (bindings `query:`). The placeholder popover offers all three; the Data form tags fields `fixed` / `from SQL`
  (from `/api/datamap` rules) and editing a fixed field rewrites the binding, not just the payload.
- Tables in the slide editor have tabs: Columns (header text, field, format), Rows (row kinds, empty/overflow/merge,
  row looks), Highlighting (styles then rules), Data (the rule), More (name in the data, transposed, every cell's text).
  `SlotEditor` takes `part` to render one tab; without it (the Component settings card) it shows all, grouped.

## The data contract in the UI
- Template reads the contract; the data side (SQL rules, uploads, scheduler, parameters) fills it. The component
  Data panel shows that chain (On the slide → Data contract → Data side); the SQL is shown for convenience only.
- `ContractChange` (web) diffs the contract after every manifest edit (`POST /api/contract/diff`, renames guessed by
  `contract.guess_renames`) and lists changes in plain words with "existing data still works" / "the data must
  change". A rename from any screen carries its binding and sample data along. The Data form's "Data contract" tab
  shows each field's source ("Filled by").

## Charts
- `otpl/chartdata.py` reads any chart's data from the XML (`read_chart`) and writes bubble, stock and
  pie-of-pie / bar-of-pie charts (`write_chart`: series caches + embedded workbook); python-pptx's `replace_data`
  still writes the common plots. The analyzer stores each chart's own data in `ChartSlot.sample`, so previews and
  sample payloads look exactly like the design (axes, bar widths, radar shape).
- `tests/test_chart_fidelity.py` over the generated gallery in `tests/chart_gallery.py` (13 families): decomposition,
  data + workbook agreement for same/more/fewer data, no new Open XML errors, and a pixel round trip (LibreOffice,
  zero tolerance, >= 99.5% of the chart area; all are 100%). Run it for every build.
- Waterfalls (a stacked chart whose first series is invisible) take one row per bar: `{"rows": [{label, value,
  kind: start|change|total}]}`, the shape a fact table / Snowflake query returns (SQL binding `shape: steps`,
  column names matched case-insensitively; an Excel sheet `label | value | kind`). The renderer stacks the bars
  from the running total (geometry only), reports a total that doesn't reconcile, and gives each bar the look the
  template gives its kind (start / up / down / total: fill and data-label format), wherever it is.
- Data sources: category charts map query columns to the template's series (`map: {category, series: {Open: OP}}`,
  by position without a map); scatter/bubble take rows `series, x, y[, size]` (`shape: points`); column names match
  whatever their case. A payload series named like a template series takes that series' place (look, combo plot).
- Formatting (settings, never data): `manifest.name_colors` (deck-wide name -> colour; pie/doughnut slices,
  single-series bars and series; unlisted names in a coloured chart get unused theme accents), `ChartSlot.axis`
  (min/max/step/format), `label_format`, `rules` (negative/positive/max/min/top/bottom/above/below -> colour), and
  `{{tokens}}` in chart/axis titles (analyzed into the contract). Helpers in `otpl/chartdata.py` keep dPt order.
- Decomposition: charts are named after their slide title (`performance_chart`; `chart_s<n>` without a title);
  `describe_chart` gives plain type names. `carry_over` keeps an existing id when the new one was auto-made.
- Known renderer limits (LibreOffice/Gotenberg, not the .pptx): a 100%-stacked line with decimal values can lose
  parts of the top (100%) line to floating-point clipping; LibreOffice < 24.8 draws pie-of-pie as a plain pie
  (Gotenberg 8 ships 26.x and draws it). Stock charts take 3 or 4 series (schema).

## Build stamp
- Bottom-left of the app: the interface build time (Vite `__BUILD_TIME__`, set when `public/` is built) and the
  server's commit (`/api/health` -> `build`: `VERCEL_GIT_COMMIT_SHA`/`REF`/`VERCEL_ENV`, or local git). Rebuild
  `public/` in every change so the time stays current.

- The popover must open complete, without waiting on the server (hosted calls can take seconds on a cold start).
  The editor fetches the bindings index once (`POST /api/bindings/fields`) and looks fields up in the browser
  (`web/src/fieldLookup.ts`, the same rule as `bindings_edit.lookup`; shared cases in
  `tests/data/field_lookup_cases.json`). Format examples are fetched as soon as text is selected and cached
  (`web/src/lookups.ts`); until they arrive, the chosen format shows the selected text itself. Pinned by
  `tests/test_field_lookup.py`, `web/tests/fieldLookup.test.ts` (`npm test`) and the browser check
  `web/tests/e2e/placeholder-popover.mjs` (`npm run e2e`, every API call slowed to 1.5 s).

## Slide editor layout
- The editor is a one-screen workspace (`.slide-inline .slide-editor`, height `100vh - 62px`): slide and panel scroll
  separately (`overscroll-behavior: contain`); side by side from 720px of editor width (container query). Opening or
  moving snaps it under the header (`snapEditor`), and a ResizeObserver holds it there while things above change
  size, unless the user has scrolled away. The left nav scrolls itself, and shrinks to icons while editing on
  screens under 1500px. Checked with a 10-scenario x 7-viewport Playwright pass (all green).

## The flat data contract
- Every field is a single value or a table: a list of rows whose keys are the columns (what `SELECT a, b, c` returns,
  what a spreadsheet pastes as). Tables `[{row_type?, col...}]`; transposed tables one row per cell
  `[{row_type?, statistic, fund, value}]`; category charts `[{category, <series>: n, highlight?}]` (or long
  `category, series, value`); scatter/bubble `[{series, x, y, size?}]`; waterfall `[{label, value, kind}]`.
- `otpl/flat.py` converts both ways. The engine and the values preview call `to_internal` at the door; validation
  reads older nested payloads as their flat equivalent (`to_flat`), so saved library versions keep working. Sample
  payloads, Excel import, SQL rule results and the data form all produce the flat contract; the form's grids convert
  at the edge (`web/src/flat.ts`). The sample deck renders byte-identically from either form.

## Preview fidelity (PowerPoint vs LibreOffice)
- A chart left on "automatic" is drawn with the defaults of whichever program opens it. LibreOffice's differ from
  PowerPoint's: its own palette for automatic fills, its own marker shapes and its own axis scaling. Gotenberg
  (LibreOffice 26.8) also cuts off the last point of a scatter whose x-axis is automatic. The earlier "100%" chart
  fidelity was LibreOffice compared with LibreOffice, which can't catch this.
- `otpl/renderprep.py` `prepare(pptx)` writes PowerPoint's choices into the copy that goes to LibreOffice, only for
  previews and PDFs (`preview.to_pdf_report`, and `qa.to_pdf` with `prepare=True` by default). The delivered .pptx is
  never changed. It fills in:
  - series and point colours: the chart's colour-style part, else theme accents 1–6 and then their variants;
  - markers: the chart's style part (usually a circle at size 5), else for legacy charts the rotation diamond,
    square, triangle… at size 7;
  - value-axis min/max/step using Excel's rules (`nice_scale`; a bound the chart already fixes is kept). Bubble,
    100%-stacked and log axes are skipped.
- `renderprep.risks(pptx)` lists slides that may still differ: chartEx charts, 3-D charts, of-pie, bubble, data
  tables, trendlines, gradient fills, SmartArt, media and OLE objects. `/api/preview/pdf` returns both lists as
  `fidelity: {filled, risks}`.
- In the UI, slide captions show "preview may differ" (with the reasons) or "PowerPoint defaults" (what was filled in).
- Measuring it: "Compare with PowerPoint PDF…" in the slide toolbar (`web/src/fidelity.ts`), or
  `otpl fidelity deck.pptx powerpoint.pdf` (`otpl/fidelity.py`). Both score each slide by the share of drawn pixels
  that agree, at 640 px wide, with a 1-pixel and 48-level tolerance. Background pixels don't count. Slides below 95%
  are marked. The browser (pdf.js) and Python (pdfium) scores differ by about ±1 point.
- Still to do: calibrate the rules against a PowerPoint PDF export of the chart deck. The marker sizes, the
  radar-axis step and the colour variants for series 7+ are best guesses until then.

## Missing values, rich text from the data, PowerPoint fields
- **Missing values:** a text box or `{{placeholder}}` is *required* (error), *optional, empty*, or *optional, shows a
  set text*. Text box: `TextSlot.missing_text`, used only when the slot is optional, for an absent key, null or "".
  Placeholder: `Manifest.token_defaults`; a validator adds those paths to `optional_tokens`, so the contract and
  catalog treat them as optional without changes elsewhere. Re-upload carries `token_defaults` for placeholders that
  still exist. The set text skips formatters on purpose (it isn't a number or date). An optional text slot's
  contract also accepts null.
- **Rich text:** `Run` gained colour, size, font, strike, baseline and highlight; `Para` gained align and numbered.
  HTML is read with the stdlib `HTMLParser` (allow-list, nothing executed, link schemes as for Markdown).
  `options.markup` = auto | html | markdown | plain. *Auto* needs a real tag from the allow-list, so "< 5%" stays
  text. Numbered lists come only from HTML `<ol>` or JSON `numbered: true`, never from "1. " in plain text: PowerPoint
  restarts numbering at 1, so "3. Outlook" would silently become "1.". Highlight is written as `a:highlight`, in
  schema order.
- **PowerPoint fields:** template edit `make_field` turns a text box into the slide-number field (`a:fld
  type="slidenum"`, the same helper page numbers use). It drops any slot on that shape. The slide editor shows such
  boxes read-only: the in-place editor works on runs and would lose the field. PowerPoint itself has only two kinds
  of text field on slides: slide number, and date & time (`datetime`, `datetime1`-`datetime13`, formats set by the
  viewer's language). Slide count, section, file name and author aren't PowerPoint fields: use `{{slide.count}}`,
  `{{slide.section}}` or data. The date field isn't offered yet: it shows the date the deck is *opened*, which is
  rarely what a report wants (use `{{period.end|date:...}}`).

## Example data of an uploaded deck
`sample_payload()` uses the deck's own content wherever it has some:
- **Charts:** `ChartSlot.sample`.
- **Tables:** `TableSlot.sample`, the example rows when no data row holds a `{{.field}}`.
- **Text boxes:** `TextSlot.sample`, the box's text when it has no `{{token}}`.

Before this, tables and text boxes showed generic "Sample security" or "Revenue grew 12%" text, so an uploaded deck's preview didn't look like the deck. Placeholders still get made-up examples: the deck has no value for them.

Detection fix: a table whose data rows all look the same is one "detail" kind, even when one row says "Total". It used to type every row "total".

## Guided journeys (prototypes) and the report inventory
The full review, the 10 iterations and the recommendation are in `docs/UX-REVIEW.md`. Three prototypes sit under
Clients (one client) and Overview (the open report): step by step, with the connection map and assistant plan as "Other ways to see this".

- **Where to start (asked for by the product owner):** by what is being changed, not by tool. Home, Clients, Reports, Shared pages are always in
  the menu; a report's steps only while one is open. "Load the sample deck" stays on Home. Don't add a start button to Home without
  asking which of the three it belongs to.
- **A client's settings are the report's parameters.** The parameter list is the report's, the values are the client's: `params:` says
  `label`, `set_by` and `choose_from` (`docs/PARAMETERS.md`). `otpl/client_settings.py` `board()` lays out each setting, the pages that use it and what a tried
  value changes, page by page (the journey's steps, no render). Kept values are in the browser, `details[id].settings`:
  `benchmark_id` for all their reports, `activity-statement:frequency` for one (`estate.run_params`, mirrored in `clientModel.runSettings`: change both).
  Trying is always apart from keeping. Everything that makes a deck for a client uses `run_params`. A kept value is used the next time their reports run; **not built:** a start date for it, approval, saving on the server.
  - A setting's name in the UI comes from the server a moment later; a dropdown shows the draft at once (`at` in `ClientSettings.tsx`), or a
    second click lands on the old value.

- **Who gets a report** (Reports) is `web/src/ReportClients.tsx` on
  `POST /api/reports/usage` and `/api/reports/clients` (`estate.usage`, `estate.receivers`): counting, breakdown and paging
  happen on the server. They are POST because details and assignments are kept in the browser and sent along.
  A breakdown counts what the other filters leave, so a number is what clicking it shows. Clients who moved to a version of
  their own (a release for some clients) leave the standard report's list on its start date; `/api/estate` and Release
  still count them there.
- **Four standard packs** (`otpl/packs.py`): fixed income, equity, accounting, sustainability. Each is a list of slides
  from one catalogue with its own SQL; a field has the same columns and SQL in every report (`tests/test_packs.py`), so
  a slide can later be lent to another report. New, so no client receives them yet.
- **Client request flow** (`docs/ONBOARDING-FLOW.md`; the product owner said to build the comparison): read the
  client's sample, match it page by page to our reports, start from the closest, build only what's new. **Step 1 is
  built** ("They sent a sample"): `otpl/compare.py` (matching, `suggest`), `otpl/api_requests.py` (`/api/requests/*`),
  `otpl/sample_requests.py` (made-up samples), UI `web/src/Compare.tsx`, `compareModel.ts`. **Not built:** the
  stop on typed values, library reports instead of the demo ones.
  - **First decision** (`firstLook`, `decideKind` in `compareModel.ts`): close enough to a standard report, or custom, decided
    before any page. The product owner's three kinds: **standard** (some pages may be turned off; that is not a kind of its own), **standard with inserts**, **custom** with the standard cover, contents and disclosures. Use these words.
  - The comparison lives in `App` state: it survives opening a report, not a reload. The sample is never stored.
  - A match is "sure" only when most of their columns are ours, a column other than portfolio/benchmark matches, and
    the runner-up is clearly behind. `tests/test_compare.py` fails on any confident mistake: don't loosen it for recall.
  - Set `N` in `sample_requests.py` was never tuned on. If you tune on it, write a new set first.
  - Uploading while a report is open normally means a new version of it; "Open their sample" passes no base (`openSample`).
  - Measuring and assembling scripts: `experiments/onboarding/` (not part of the app). Gotchas for lending pages: `analyze.carry_over` matches by position,
  so when a slide is replaced by another with one table, remove the old slide's slots from the base manifest first;
  slide ids repeat across decks, so give a lent slide's slots their new slide id; lent slides keep the old footer and accent.
- **Demo inventory** (`otpl/inventory.py`): the four packs, and 6 reports cut from the sample (slides deleted with `ooxml.delete_slide`,
  cover renamed) and 4 clients. CPF and FCT are new, with partial data:
  `sample_data_workbook(extra_clients)` writes only the tables they "have". The sample workbook itself is
  unchanged: tests pin its two portfolios.
- **Readiness:** the report's data journey for the client (`portfolio_id`). A field counts as filled when its
  status is ok and a table has real rows, not just an empty total row. Each field reports `sources`, where it
  comes from, and `fix`, what to fix. A failure caused by the missing benchmark is fixed in the client
  settings, not in the table.
- **Recommendation:** readiness × 0.75 + peers. Similar clients (same segment) add 0.25; other clients add 0.12.
  The UI ticks every ready report, plus any that similar clients get and that are at least 75% there
  (`defaultChoice`).
- **Endpoints:** `GET /api/demo/inventory`, `/api/demo/recommend/{client}` and `/api/demo/report/{slug}` (files
  like `/api/sample`; the data workbook holds every client). Readiness is cached per (report, client), at
  about 1–1.5 s per client the first time.
- **Gotchas:**
  - A report opened from the inventory has `inventory-data.xlsx` as its workbook. The report path offers new
    clients only then, because the sample workbook doesn't have them.
- **Not real yet:** assigning, scheduling and "Approve" are prototype buttons. Nothing is saved. The next step
  is to move the inventory onto the library (versions and client pins).

## Shared pages, effective dates, releases (decided with the product owner)
- The rule for users: "Shared things are changed in one place. Everything else in your report is yours." No link/copy
  choice, no widget library, no popularity ranking (slides other than covers, contents and disclosures are reused 3-4
  times in 100,000 reports; whole packs are what gets reused).
- An approved change starts on its **effective date** (the day the deck goes out counts) and can be tried before it.
- `otpl/shared.py` is pure: `resolve()` (what applies, with reasons) -> `compose()` (puts it into template, manifest,
  payload) -> the unchanged `engine.render()`. `render_with(pages, ...)` wraps them. Storage and HTTP: `api_shared.py`,
  table `shared_docs` (one row per revision). The hosted app has Postgres, so shared pages are
  saved there for everyone (releases and filled-in client details stay in the browser). No database: the browser keeps the document and
  sends it as `doc`.
- A client detail that a rule needs and nobody filled in is "unknown", never "no": the deck is an error and held back.
- **Pages switched off for a client:** people manage reports, not pages (their current system is page by page, and change
  is hard to manage there). Kept with the client as `off: {report slug: [slide ids]}`, never on the report. `shared.pages_off`
  drops ids the report no longer has and the cover, contents and disclosures; `leave_out` removes the slides before
  `compose` and `engine.render`. `Pages.report` says which report it is; a version of a client's own passes the
  report it came from (`base` in `/api/shared/impact` and `/try`, `standardOf` in the UI).
  - `render_with` and `impact` must decide disclosures from the same trimmed manifest (`without`), or the
    release step's groups won't match the decks. A page's own disclosure goes with the page.
  - `impact` groups clients by pages off only for a change to the report itself (`same_words`), not for a shared page.
  - Kept in this browser with the client's other details and sent along (`details`), so a batch or library run started
    outside the browser doesn't know them. Move them to the server with the other client details.
- **Inserts** (`otpl/inserts.py`; the product owner kept this kind because most custom reports are one client's): `inserts:
  {report slug: [{id, title, from, after, ready, typed, deck, manifest}]}` on the client, `deck` a one-page .pptx in base64
  (about 40 KB, 1 MB at most). Order in `render_with`: `put_in`, then `leave_out`, `compose`, `engine.render`.
  - A lent page is a copy: later changes to the report it came from don't reach it. Its data still does, by field name
    (`Pages.data`, `estate.insert_data`); a part whose id the report already has is renamed and filled from the same field.
  - A page from the client's file comes with `parts` (`otpl/connect.py`): each table, chart, text box or picture is filled from
    our data (`link`), stays as typed, or comes off. Undecided parts make the deck an error (`insert_typed`), and `impact`
    lists the client as `waiting` instead of testing them, so they don't block everyone's release.
  - A guessed link has `guess: true` and doesn't count as decided until someone confirms it. Keep that: a wrong guess would
    otherwise send wrong numbers without anyone having looked.
  - A link holds names only and `connect.rule` writes the query, with every column checked against the table. Never accept a query from the browser here.
  - The engine keeps a typed cell when the row doesn't mention its column (that is how a typed "Total" label survives), so
    `connect.every_cell` sends null for every empty cell. Without it the client's old figure stays in the deck.
  - Sources are our tables (`table:`), what already fills our reports (`field:`, with worked-out columns and totals) and
    commentaries (`text:`). `tax_lots` is a demo table no report of ours shows. `$8k` is written `$8,000`: there is no short-money formatter.
  - Not built: several figures in one text box, filling pictures or grouped shapes, worked-out columns (ask for them in the data), and transposed or scatter charts.
  - Footer, date and page number are taken off the insert and copied from the report's own first page, by shape name
    (`footer`, `page_number`) or placeholder type. A deck with other names keeps the insert without a footer.
  - `ooxml.import_slide` copies charts, pictures and links; SmartArt, video and embedded files are refused when adding.
  - Inserts live in the browser's storage (about 5 MB in all). Move them to the server with the other client details.
- Client details, inserts, custom reports and releases stay in the browser for now: the product owner said not to move them to the
  server yet, this is a prototype.
- **Custom report** (`otpl/custom.py`, `/api/requests/assemble`, UI `web/src/CustomReport.tsx`): `packs.frame` (cover, contents,
  disclosures) with the chosen pages put in by `inserts.put_in`, in the order of the client's file. What comes out is an ordinary new
  report (template, manifest, data connections) with `origin.aud` set to that client; nothing ties it to the inserts it was made from.
  - Parts of their pages get a readable name (`ten_largest_positions`), never one our own data goes by: `/api/clients/{id}/data` is
    merged into the open report by name and would overwrite it.
  - A part nobody connected becomes a required field without data, so the deck fails until it has some. The editor must not fill it with the
    typed values as an upload does, or it would pass unseen. A picture nobody decided about stops the assembly.
  - `connect.rule` and `field_rule` write the same query for an insert and a custom report (`estate.link_rule`); a `field:` source reuses
    our report's own query. `test_what_fills_our_reports_can_fill_their_page_with_the_same_rows` compares every one of them.
  - One of our pages in it is a copy, with its data connection copied too: later changes to our page or its query don't reach it. It
    takes the place of a page the client sent, or is added (`own.added`, `own.order` in `compareModel.ts`: only added pages move). Without a
    sample, `Compared.file` is null and every page is an added one (`/api/requests/pages`).
  - A transposed table of ours (`fund_comparison`) can't fill a page of theirs. Pages must have our page size (16:9).
  - Changing which pages are in it means putting it together again from the comparison, or editing the deck in PowerPoint and uploading it.
- `audience: {"clients": []}` is nobody; `{}` is everybody. Approval needs a passing test of the same content hash.
- A new draft starts from the latest approved version, including a scheduled one, or it would undo it.
- A shared cover adds its own placeholders to `manifest.tokens`; re-analysis must keep them (`_carry_shared`).
- `otpl/estate.py` is a made-up estate (5,003 clients, 29 without a region) for the prototype only.
- `/api/clients/{id}/data` never fills gaps with another client's numbers: it returns `missing`.
- In tests, don't unset `OTPL_DATABASE_URL`: that falls back to the developer's `.otpl/library.db`. Patch
  `api_shared._engine` for "no database".
- Open: PowerPoint upload for a shared cover; sign-in for approvals; releases on the server instead of the browser;
  a pilot's later date isn't tested separately; a placeholder used only on the deck's old cover is still asked for;
  a chart given an empty list of rows gives an Open XML validation warning (seen for a client with no performance data).

## A report's own cover (`otpl/cover.py`, UI `web/src/OwnCover.tsx`)
Asked for by the product owner: the choice of cover says which are shared and which is the report's own, and their own is one uploaded slide.
- `read()` writes onto the slide what it inherits (layout pictures, theme colours and fonts, master text sizes) and returns a one-slide file; `place()`
  puts that on the existing cover slide, so the slide id, section and other settings stay. The slide hides its layout (`showMasterSp="0"`) and is named
  "Own cover" in the file (`cSld name`): that is how `detect` knows it was chosen, also when it is only a picture. `ooxml.import_slide` does none of this
  (it takes the report's theme), so a client's insert whose look sits on its layout still loses it: use `cover.read` there too if that comes up.
- Inherited "shrink to fit" isn't copied: LibreOffice would shrink again what PowerPoint shows full size.
- Text on a coloured shape gets its colour from the shape's style; writing the default text colour onto it turns white text black.
- `draw_cover` now paints a white background and hides the layout, or an own cover's background would show behind a shared one.
- **Decided (product owner):** a standard report has one cover, the same for every client; only the names and dates on it change. Don't add a cover per
  client: a client who needs another cover gets a custom report. **Not built:** uploading a *shared* cover from PowerPoint.

## Disclaimers at the front, the back or both (`shared.legal_page`, `shared.detect`)
Product owner: "Some reports might have disclaimers in the back and some in the front."
- A page counts as legal wording by its heading, or when most of its sentences are legal and it has no table or chart. One line about past performance
  under a summary, or a footer pointing to the disclosures, doesn't count. The analyzer keeps it on the page (`SlideSpec.legal`), so it can't be switched off.
- `detect` returns `disclosures` (where the shared ones would go: the page already chosen, else a box named for them, else the page that says most) and
  `notices` (the others). Only page 1 is assumed to be something (the cover); contents and legal pages are found by what is on them.
- "The end of the report", where an insert that lost its place goes, is before the run of legal pages at the back, not before the first one.
- `/api/template/edit` has `move_slide` and `remove_slide`; the cover stays first.
- **Not built:** the shared disclosures in two places at once (short wording at the front, the full set at the back); headings in other languages.

## Two workspaces, one data store (`otpl/workspace.py`, `otpl/datastore.py`, `otpl/report_match.py`, `otpl/practice.py`)
Product owner: a made-up firm to look at, and the app itself empty so people can test uploading without that distraction; both on the general data store.
- **My workspace** opens first and starts empty: no reports, no shared pages; its clients are those in the data store. **Demo firm** is what the app showed before,
  plus two custom reports put together from our pages (`"assembled"` in `inventory.REPORTS`: never offered to other clients, left out of comparisons) and packs that some clients get.
- A request says which it is for: `X-Workspace: mine | demo` (`?workspace=` for links). Without it: the demo, so scripts and tests against the API didn't change. Server code asks
  `workspace.mine()`; **use `inventory.listed()` / `offered()`, not `REPORTS`,** for anything a person sees, and don't cache something that depends on the workspace without saying so in its key.
- The browser keeps the two apart: `kept("otpl.x")` names (`otpl.mine.x`), a database each. Moving over reloads the page. The database (shared pages) holds the demo's;
  one's own are kept in the browser ("not yet" on the server). The template library belongs to one's own workspace.
- **Matching by figures** (`report_match.match`): a finished report still shows its client's name and figures, so a table is recognised because the store has those very figures for
  that client, in the same rows; headings only make a guess that waits for a person. Typed values become placeholders only when the value, written in the same format, is what was typed;
  short numbers also need a word nearby or to be the only candidate. `first` on a link keeps "ten largest" at ten. `apply` does what was accepted, as template edits plus data connections.
- A total row says so in the first cell with anything in it, not always the first column ("", "Top 10 total", ...): `connect.total_in`.
- A report of one's own is saved as a draft in the browser while it is worked on (`drafts.ts`), until it goes out.
- Practice decks are rendered from the store's figures and stripped of our names for things (`practice.typed`), so recognising them is a fair test. The third is in other words, with a page we have no data for.
- **The data store seam:** `datastore.source()` is what to swap for a firm's own (anything with `run(sql, params)`); see `docs/PORTING.md`. **Not built:** a live connection from the app, choosing between stores,
  matching grouped tables (sections with subtotals) or figures written short ("$24.4m") in running text, contents pages typed as a list instead of a table.

## One client, many portfolios (`otpl/portfolios.py`, `otpl/client_decks.py`, UI `web/src/Portfolios.tsx`, `portfolioModel.ts`)
Product owner: a client's ten portfolios can each get different standard reports (fixed income for some, cash management and regulatory for others).
- **The rule:** a deck is made for *the client as seen for one portfolio*. `for_portfolio(client, id)` gives a plain client whose data, settings, disclosures and
  pages are that portfolio's, so rendering, trying, releasing and previews needed no new cases. The browser has the same function (`forPortfolio`): keep the two alike.
- Kept with the client, by portfolio: `each: {id: {reports, settings, holds, off, without, fine}}`. Region, client type, how often a report comes, pages switched off
  and inserts are the client's, the same for all; benchmark and "invests in" are the portfolio's. No `each[id].reports` means everything the client gets.
- An id may be a client's or a portfolio's: `estate.find()`. `/api/clients/{portfolio id}` answers the client's own record with `portfolio` saying which was asked for.
- What a portfolio starts with comes from its kind (`packs.SUITS`), not from its data: every report whose data happens to be there would be too many.
- **Held back, not sent empty.** A page with something missing holds that one deck until the data is there, the page is left out for that portfolio, or (when only
  part of it is empty) someone says it may go. A production run (`batch.py`) also holds back a deck with a page on which nothing is filled.
- Decks with the same pages are alike, so one of each is checked. Disclosures may differ within a group: they are tried on the shared pages.
- The grid reads settings and tables once per portfolio and report (about 20 ms). `inventory.readiness` runs the whole data journey (0.4 s): don't use it for a grid.
- "Make all" asks for five decks at a time (a deck takes about a second, half of it the file check), so an answer stays under the 4 MB and time limits.
- Two more standard reports, cash management and regulatory, and a made-up client, Litware Insurance Group, with ten portfolios.
- **Not built:** one deck covering several portfolios; leaving out a page that does have data for one portfolio only; a custom report's own missing-data list per portfolio;
  new portfolios joining by themselves. Single clients still see "Reports with gaps still run" (their gaps don't hold a deck back unless a page is empty).
- Fixed on the way: a table with a column called "kind" had its text lower-cased (meant for waterfall steps only).

## Keeping Blob usage low
Blob bills advanced operations (put, list) at 2,000 a month on Hobby. The biggest consumer was the font sync: it
listed `fonts/` on every POST to `/api/*`, at most every 30 s per instance. The UI fires `/api/format` and
`/api/journey` while you type, so that was dozens of lists an hour. Now:
- the sync runs only before endpoints that lay a deck out (`LAYOUT_PATHS` in `api.py`);
- it re-lists at most every 15 minutes (`OTPL_FONT_SYNC_SECONDS`; adding or removing a font refreshes the
  instance that did it at once; other instances catch up within that time);
- the library writes a template file only when no version already has it (content-addressed);
- a library download redirects to `/api/blob/download` on the stored `templates/<sha>.pptx`, instead of
  copying it to `outputs/` first;
- `OTPL_BLOB=off` leaves a connected store unused.
Pinned by `tests/test_fontlib.py`, `tests/test_library.py` and `tests/test_blob.py`.

## Open items / next steps
0. ON HOLD (Tal is fleshing out the contract first): repeated slides from keyed tables. Today a repeated slide's
   tables are nested in each item (`funds: [{fund_name, top_holdings: [...]}]`), the one non-flat part of the
   contract. Draft, to refine before building:
   - Parent table: one row per slide copy, with a key (`funds: [{fund_id, fund_name, aum}]`).
   - Child tables: plain tables carrying the key (`top_holdings: [{fund_id, rank, security, weight}]`); the slide
     setting "match rows on fund_id" routes each copy its own rows, in the order sent (no reordering or sums).
   - Keep accepting the nested form (convert at the door, like `otpl/flat.py`).
   - Open questions: nested repeats (fund -> share class); one contents entry per item; a key with no child rows
     (empty table + warning?) and child rows with no parent (error?); key type and case matching; whether
     single values per item (e.g. `{{item.fund_name}}`) stay on the parent row; how the contract, the data
     form, Excel sheets and SQL rules show the key link.
1. 30 MB uploads: a private Blob store is connected (OIDC; /api/health shows blob_mode "oidc") and the
   server side is verified live (/api/blob/cleanup lists the store). Still to test: a >4 MB browser upload
   end to end (presigned path) and streaming downloads >4.5 MB via /api/blob/download. Optional: CRON_SECRET.
2. Template library: BUILT (store.py, objects.py, manifest_ops.py, library.py, api_library.py, UI step 5).
   Hosted needs Postgres: connect Neon/Supabase to the Vercel project (sets DATABASE_URL/POSTGRES_URL; pooled
   URL), redeploy, then smoke-test /api/templates. Until then /api/templates returns 503. Alembic still TODO.
3. Batch render per client: BUILT as a mock production run (otpl/batch.py, POST /api/batch/plan + /api/batch, Render
   step panel; Excel workbook stands in for the warehouse). Next: run it from the library (pinned versions + client
   pins) and on a schedule.
4. MCP server (list_templates, get_contract, validate_payload, render, get_render).
5. Snowflake: sqlalchemy source exists (sources: {x: {type: sqlalchemy, url_env: SNOWFLAKE_URL}});
   test against a real account.
6. Validation without LibreOffice: done for package validity (openxml-audit on every API render, pinned 0.8.0,
   cross-checked in CI by tools/ooxml-validate = Microsoft's Open XML SDK). Still open: a hosted *renderer* for
   visual checks. Options: Microsoft Graph `GET /drive/items/{id}/content?format=pdf` (real PowerPoint engine,
   needs an M365 tenant), Aspose.Slides (commercial), or LibreOffice in a Vercel Sandbox/Gotenberg worker.
7. PINNED until the PowerPoint workflow is settled (product owner, Dec 2026): the same process for Word, then Excel, behind the
   same contract and payload (GitHub issue 9; formats compared in `docs/PLAN.md`, "Word and Excel").
   - Settle first for PowerPoint: client settings, inserts and releases kept on the
     server instead of the browser; sign-in for approvals; a trial with real users and real decks.
   - Carries over: the data contract, parameters and client settings, effective dates, shared disclosures, standard / inserts / custom.
   - Rethink, because it leans on slides: "pages switched off" and "inserts" are slide ids today. In Word they'd be sections (text
     flows, so there are no fixed pages); in Excel, sheets. The sample comparison and the cover (one slide) need their own version too.
8. In-place template editing: BUILT (otpl/template_edit.py, POST /api/template/edit, ShapeEditor.tsx; labels,
   make/hard-code placeholders, fixed <-> component, manifest.static_shapes). On-slide editor (SlideEditor.tsx,
   placeholders.ts): selection toolbar, Ctrl+K / {{, smart name/format suggestions, chips, rename everywhere,
   replace all, find values, SQL source per placeholder (/api/bindings/field), undo/redo. Next: "Add table/chart" in the app,
   see docs/adding-components.md (option B, then a components deck).
9. Data map (otpl/datamap.py, POST /api/datamap, DataMap.tsx): rules -> test inputs -> output per field; per-field
   rule changes; render from output. Friendly format/style/rule editors (StyleEditors.tsx) + Developer view toggle.
10. Transposed tables: TableSlot.repeat_columns (render.expand_columns, engine._split_wide_tables for sideways
   continuation), row formats via row types, SQL shape: matrix, MergeSpec.within. Sample slides 7 (ROLLUP grouped
   table) and 8 (fund comparison). Not yet: conditional formatting "best in the row" across repeated columns.
