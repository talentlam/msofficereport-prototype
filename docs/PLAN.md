# Office Template Engine — Plan & Spec

Nov 15, 2026 · @Tal

## Summary and key decisions

Build a Python template engine with an API on top. It turns an Office file into a **template + manifest**, publishes a **data contract** (JSON Schema) for each template, and renders new decks from data that is either pulled via SQL bindings or pushed as JSON. PowerPoint comes first. Word and Excel plug in as extra renderers over the same core.

Decisions locked in (from your answers plus the spikes):

| Area | Decision |
| --- | --- |
| Formats | PPTX in v1. The core is format-agnostic; DOCX and XLSX are later renderers and analyzers |
| Slot authoring | Both. Auto-detect proposes slots, the author confirms or renames them in the UI, and the result is saved as a versioned manifest. Authors can also pre-tag in PowerPoint (shape names, `{{tokens}}`) |
| Stack | Python core library, FastAPI service, React web UI as a *test harness only*. Also a CLI, a Python SDK and an MCP server, so agents and citizen developers never depend on the UI |
| Charts | Native, editable charts: rewrite the chart's own cached data and embedded workbook |
| Data | Bindings are always SQL. In the prototype, Excel sheets are loaded into DuckDB; production swaps the connection to Snowflake or Postgres. Push mode (caller sends the payload JSON) bypasses data sources entirely |
| Templates are logic-less | Only `{{path\|formatter}}` inline. Grouping, conditionals and repeats live in the manifest or in SQL, never as code inside the slide |
| Styles | Template prototypes own the look. Data sends *semantic style keys* (`row_type`, `style: "negative"`) that a style map resolves. Raw colours only behind an opt-in flag |
| Overflow | Font-metric estimator plans pagination (matched LibreOffice within 1pt per row in the spike). A LibreOffice render verifies it as a QA step |

The engine is a pure function: `(template bytes, manifest, payload) → (output bytes, render report)`. Everything else (data resolution, storage, jobs, UI) wraps it. That keeps it testable and lets agents call it with just a payload.

## What the feasibility spikes proved

All six risky mechanics work with python-pptx 1.0.2 plus LibreOffice, so the plan builds on tested ground rather than assumptions. The spike scripts are attached in chat as a reference implementation for Claude Code.

| Mechanic | Result | Note for the build |
| --- | --- | --- |
| Token fill, incl. tokens split across runs | Works | Concatenate the paragraph's runs, map character offsets back to runs, write the value into the run where the token starts (it inherits that style), then prune empty runs |
| Rich text (bold word, `mailto:` link, underline) | Works | Clone the template's first run as the base style, then layer marks on top |
| Table rows by type (group0 / detail / total) | Works | Deep-copy prototype `<a:tr>` rows: fill, font and bold all carry over |
| Native chart refresh | Works | `chart.replace_data()` keeps series formatting by index and updates the embedded workbook |
| Overflow detection | Works two ways | The font-metric estimate matched LibreOffice's rendered row positions within 1pt across 26 rows. The PDF render (pdfplumber) exposes exact row geometry, even past the slide edge |
| Spill to continuation slides | Works | Slide cloning with chart parts copied, header repeated, group header kept with its first detail row: 6 groups became 4 slides |

Two gaps the spike exposed, both now in the plan: the Total row was stranded alone on the last slide (needs orphan control), and continuation slides kept the table at its original height (needs a continuation layout).

## Concepts and architecture

A render is a fixed pipeline of seven stages. Each stage is a separate module with typed inputs and outputs, so any one can be swapped (a new data source, a new file format) without touching the others.

```text
Inputs: Data (SQL bindings + params, or pushed payload) + Template version (file + manifest)
1 Resolve data -> 2 Validate (payload vs contract) -> 3 Expand structure (conditionals, repeats)
-> 4 Fill slots -> 5 Measure (font-metric estimate) -> 6 Paginate -> 7 QA render (LibreOffice)
-> Output (PPTX + render report)      [7 -> 6: re-plan if QA finds overflow, max 3 tries]
```

Stages 1–4 resolve and fill; stages 5–7 make it fit and prove it. Push mode skips only the queries in stage 1.

| Concept | What it is | Owned by |
| --- | --- | --- |
| Template | The uploaded Office file, immutable once versioned | Report designer |
| Manifest | JSON listing every **slot**: id, type, locator (where it lives in the file), options (overflow policy, style map, formatters) | Designer, via auto-detect + UI |
| Template version | Template bytes + manifest, pinned by every render | System |
| Slot | One bindable component: `text`, `rich_text`, `table`, `chart`, `image`, plus structural `repeat` and `conditional` | Manifest |
| Data contract | JSON Schema for the payload, **derived** from the manifest. Format-agnostic | Generated |
| Payload (IR) | The actual data per slot, validated against the contract | Data layer or caller |
| Binding set | Per slot: SQL query + column mapping + transforms, with named run parameters (`:client_id`, `:period`) | Data/analytics engineer |
| Render job | Template version + params + (binding set or payload) → output file + render report | Operator, agent, schedule |
| Render report | Warnings, overflow decisions, QA results, thumbnails, payload hash | Generated |

Pipeline order matters: **resolve data → validate against contract → expand structure (conditionals, then repeats) → fill → measure → paginate → QA render**. Repeats expand before pagination, so each repeated slide paginates on its own.

The manifest is format-specific (locators point into PPTX XML), while the contract and payload are format-agnostic. A Word version of the same report can therefore accept the identical payload.

## Template authoring and slot detection

Slots come from two sources that merge into one manifest: what the author tagged in PowerPoint, and what the analyzer detects in untagged files. The author always confirms the result in the UI before the version is published.

**Author tags (zero-UI path, works in plain PowerPoint)**

- **Shape name** = slot id. Set it in PowerPoint's Selection Pane, e.g. `sales_table`. A `slot:` prefix marks it as intentional.
- **Inline tokens** for scalars inside any text: `{{client.name}}`, `{{kpi.revenue|currency}}`, `{{period.end|date:%b %Y}}`.
- **Column tokens** in a table's prototype row bind columns: `{{.revenue|currency}}` (leading dot = field of the current row).
- **Row-type markers** (optional): `{{@row group0}}` in a prototype row's first cell. The UI can set the same thing without markers.

**Auto-detect (analyzer)**

The analyzer walks every slide and shape (including groups and layout placeholders) and emits a draft manifest:

1. Classify each shape: text, table, chart (type, series count, category count), picture, group.
2. Tables: treat row 0 as header if formatting differs; cluster the remaining rows by **formatting signature** (fill, bold, font colour, indent, merged span). Each cluster becomes a proposed row type, e.g. 'navy fill, bold, spans 4 cols' → `group0`.
3. Text: find tokens; flag text that looks like data (numbers, dates, month names) as a *suggested* slot with a confidence score.
4. Charts: record plot types; flag combo charts (bar + line) for review.
5. Warnings: fonts not installed on the server, prototype rows without explicit font size, duplicate shape names, tokens split across runs.

**Stable identity.** Slots are located by slide id (`sldId`, survives reordering) + shape id + name, with a fingerprint (type, bbox, text hash). When a designer uploads a revised template, the analyzer diffs fingerprints and carries existing slot mappings over. Unmatched slots are flagged rather than silently dropped.

**Authoring guide.** Ship a one-page guide for designers: name your shapes, keep one prototype row per row type, set explicit font sizes in prototype rows, and use brand fonts that are installed on the server. Most rendering problems trace back to violating one of these.

## Data contract and IR

Every template version publishes `GET /templates/{id}/versions/{v}/contract`: a JSON Schema generated from the manifest. It is the single thing a data producer, citizen developer or agent needs to know. The payload uses one shape per slot type, defined once as Pydantic models (the IR) shared by all renderers.

Manifest excerpt (what the author confirmed):

```json
{
  "template": "monthly-client-review", "version": 3,
  "slots": [
    {"id": "summary", "type": "rich_text", "locator": {"slide_id": 256, "shape_id": 5},
     "options": {"overflow": "shrink", "min_font_pt": 10}},
    {"id": "sales_table", "type": "table", "locator": {"slide_id": 256, "shape_id": 7},
     "columns": ["region", "product", "units", "revenue"],
     "row_types": {"group0": {"proto_row": 1}, "detail": {"proto_row": 3}, "total": {"proto_row": 4}},
     "rules": [{"when": "revenue < 0", "cell": "revenue", "style": "negative"}],
     "options": {"overflow": "paginate", "repeat_header": true,
                 "keep_with_next": ["group0"], "min_rows_last_page": 3}}
  ]
}
```

Payload that satisfies the generated contract:

```json
{
  "client": {"name": "Acme Corp"}, "period": {"end": "2026-10-31"},
  "summary": "Revenue grew **12%** month over month. Questions: ops@acme.com",
  "sales_table": {"rows": [
    {"row_type": "group0", "cells": {"region": "North"}},
    {"row_type": "detail", "cells": {"product": "Widgets", "units": 120, "revenue": 4800}},
    {"row_type": "detail", "cells": {"product": "Gadgets", "units": 40, "revenue": -200},
     "style": {"product": "highlight"}},
    {"row_type": "total", "cells": {"region": "Total", "units": 160, "revenue": 4600}}
  ]},
  "rev_chart": {"categories": ["Aug", "Sep", "Oct"],
                "series": [{"name": "Revenue", "values": [10, 12, 13.4]},
                           {"name": "Target", "values": [11, 11, 12], "style": "target"}]}
}
```

Contract rules:

- Cell values stay **typed** (numbers, ISO dates). The template's formatter decides the display, so the same data renders `$4,600` for one client and `4 600 €` for another (locale per render).
- `row_type` must be one of the manifest's declared types; unknown types fail validation with the slot id and row index.
- A field may hold a plain string, Markdown-lite or an explicit run list (see Text). All three normalise to the same IR.
- A validate-only endpoint (`POST /renders:validate`) runs data resolution, contract validation and layout planning, and returns the page plan without writing a file. That gives agents a cheap way to check their work.

## Styles (Q2)

Support both of your cases through one mechanism: data never carries formatting, it carries **semantic keys**, and the template decides what each key looks like. Case 1 (the PPT keeps its styles) is just the case where the only keys are row types. Case 2 (data drives the style) adds per-row or per-cell keys plus manifest rules.

**The contract for grouped tables.** Each row carries `row_type` (an enum declared in the manifest) and optionally `level` (grouping depth). The mapping `row_type → look` lives in the manifest, so whoever owns the template owns the look:

```json
"row_types": {
  "group0": {"proto_row": 1},
  "group1": {"proto_row": 2},
  "detail": {"proto_row": 3},
  "total":  {"proto_row": 4}
},
"style_map": {
  "negative":  {"font_color": "accent2"},
  "highlight": {"fill": "#FFF4CC", "bold": true},
  "muted":     {"font_color": "tx1", "italic": true}
}
```

- **Prototype rows** (template-owned): the engine deep-copies the prototype `<a:tr>` for each data row, so fills, borders, fonts, merged spans and heights come straight from the designer's PowerPoint.
- **Style keys** (data-driven): a row or cell may send `"style": "highlight"` or a per-cell map. The style map resolves keys to formatting. Theme colour names (`accent2`) are preferred over hex so client theme swaps still work.
- **Rules** (computed in the engine): `{"when": "revenue < 0", "cell": "revenue", "style": "negative"}`. Producers don't have to know about colouring; the template encodes the business convention.
- **Raw overrides**: `{"fill": "#FF0000"}` sent in data. Off by default; enabled per template with `allow_inline_style: true` as an escape hatch.

**Conditional formatting on refresh** (added Nov 18). Rules are evaluated against the whole data set before any row is filled, so anything relative to the data is recomputed every month: `revenue >= @avg` (also `@min/@max/@median/@sum`), `"top": 3, "by": "revenue"` (ties included), colour scales on one numeric cell (`"scale": {"stops": [[0, "#F8696B"], [0.4, "#63BE7B"]]}`, hex only because theme colours can't be interpolated). A rule can be limited to `row_types` (default `detail` for aggregates, ranks and scales, so totals don't skew them), target several `cells`, and compute per group: `"scope": "group"` splits on other row types (between `group0` headers), and `"group_by": "region"` also splits flat rows when the field changes. Evaluation is a pure function (`styles.evaluate_rules`). Icon sets are a formatter instead (`{{.mom|arrow}}` → ▲ ▼ ▬), so they stay logic-less.

**Merged cells on refresh.** Horizontal spans are template-owned: a prototype row with `gridSpan` (e.g. a group header across all columns) is cloned as is. Vertical merges depend on the data, so the manifest declares them: `"merge": {"columns": ["region", "product"], "row_types": ["detail"], "mode": "merge" | "blank"}`. Columns are hierarchical (a product run never crosses a region boundary). Merges are planned by a pure function (`layout.plan_merges`) **after** pagination, once per page, so a span never crosses a slide and each continuation slide shows the value at its top. Rows are measured unmerged, which is conservative. `structural_check` verifies every `rowSpan` has matching `vMerge` cells, because a broken span triggers PowerPoint's repair prompt.

**Precedence** (later wins, like CSS): prototype row → style map entry for the `row_type` → manifest rules → data style key → raw override. The render report lists every raw override used, so designers can see when data is bypassing the template.

**SQL produces the contract directly.** `GROUP BY ROLLUP(region, product)` with `GROUPING_ID()` yields exactly the group0 / group1 / detail / total structure. The binding maps grouping id to row type (`{3: "total", 1: "group0", 0: "detail"}`), so the warehouse does the grouping and sorting. Engine-side grouping (`group_by: [region]` on flat data, with generated subtotals) is a later extension for push-mode callers who send flat rows.

## Text and rich text (Q3)

Yes, text gets its base style from the template, and data adds only **marks** on top. A token's value inherits the run it sits in. A rich-text slot inherits its first run's font, size and colour. Bold, italic, underline and links are layered on that base, so a bolded word keeps the brand font.

**Three accepted input forms, one IR.**

| Input | Example | Best for |
| --- | --- | --- |
| Plain string | `"Revenue grew 12%"` | Most slots |
| Markdown-lite | `"Revenue grew **12%**. Email [ops](mailto:ops@acme.com)"` | Humans, LLM-written commentary, Excel cells |
| Run list | `[{"text": "12%", "bold": true}, {"text": "ops@acme.com", "link": "mailto:ops@acme.com"}]` | Programmatic producers needing exact control |

The IR is `paragraphs[] → runs[]`, each run carrying `text` and `marks` {bold, italic, underline, strike, superscript, link, style\_key}. The Markdown-lite subset is deliberately small: `**bold**`, `_italic_`, `[text](url)`, `- bullets` (mapped to the placeholder's paragraph levels, so bullets use the template's indents), and line breaks. No raw HTML is ever parsed.

**Auto-linking.** Bare emails and URLs become hyperlinks automatically (`mailto:` for emails), configurable per slot. Links use the theme's hyperlink colour, and underline comes from PowerPoint's hyperlink default unless the style map overrides it.

**Scalar formatters.** A fixed, safe set: `currency[:code]`, `number[:decimals]`, `pct[:decimals]`, `date[:fmt]`, `upper`, `default:'n/a'`, plus a locale per render. No arbitrary expressions, so a template can't execute code. That rules out the eval-style approach some existing libraries take.

**Text overflow** in fixed text boxes: per-slot policy `shrink` (the engine computes a font scale with the same estimator and writes it, down to `min_font_pt`), `truncate` (with an ellipsis and a warning), or `error`. PowerPoint only recalculates autofit when a person edits the box, so the engine must compute it.

**Extension: generated commentary.** A `generated_text` slot type takes a prompt plus slot data and calls an LLM, then routes the result through human review before render. Monthly decks almost always have a 'what changed and why' paragraph, so this is a natural later add-on.

## Overflow and layout (Q4)

Yes, overflow can be detected before the file is written, and a table can spill onto continuation slides Word-style. The spike did exactly this. PowerPoint itself never reflows a table, so the engine does the measuring and splitting.

**Detection: estimate first, verify second.**

1. **Estimator (plans the layout).** For each filled row: wrap each cell's text using the real font file's glyph widths (Pillow `ImageFont.getlength`), with cell width minus left/right margins. Row height = max(prototype row height, lines × size × line spacing + top/bottom margins). Sum the heights against the available region. It is fast and deterministic, and in the spike it matched LibreOffice's render within 1pt per row.
2. **Render QA (verifies it).** Convert the output to PDF with LibreOffice, then read table geometry with pdfplumber (cell rectangles, word boxes). Any table or text box extending past its allowed region is a finding. If QA disagrees with the estimate, re-plan with 5% less capacity, up to 3 times, then report a warning.
3. **Safety margin.** PowerPoint and LibreOffice differ slightly in line breaking, so the planner leaves a configurable margin (default 4% of available height).

**Pagination policy (per table slot):**

| Option | Default | Meaning |
| --- | --- | --- |
| `overflow` | `paginate` | Or `shrink` (smaller font down to `min_font_pt`, then paginate), `truncate` (adds a 'n more rows' row), `error` |
| `max_bottom` | Slide bottom minus 0.5in | Region the table must fit in on the first slide |
| `repeat_header` | true | Header row on every page |
| `keep_with_next` | `[group0, group1]` | A group header never ends a page |
| `min_rows_last_page` | 3 | Orphan control: pulls rows back so a Total row never sits alone |
| `continuation` | `same_slide` | Clone the slide and drop shapes marked `once` (summary, chart), or `slide:<id>`: a designer-made continuation slide where the table starts higher and runs taller |
| `continuation_title` | `{title} (cont.)` | Suffix applied to the title slot |

**Font resolution** is the estimator's weak point. A run's effective font comes from an inheritance chain: run → paragraph → shape list style → layout placeholder → master text styles → theme (`+mn-lt` resolves to the theme's minor Latin font). Python-pptx resolves none of this. v1 walks run → paragraph → shape → table style → theme defaults, and the analyzer warns when a prototype row has no explicit size. Fonts map to files through fontconfig; metric-compatible substitutes (Carlito for Calibri) are fine, while missing brand fonts are a blocking warning.

**Mechanics.** Python-pptx has no slide clone or delete, so the build includes a small `ooxml_ops` module: clone a slide with its relationships (charts deep-copied with their embedded workbook; images shared), delete a slide and its orphaned parts, and reorder via `sldIdLst`. The spike's 40-line clone is the starting point. This module is the main source of 'PowerPoint found a problem with content' risk, so it gets the heaviest testing.

**v1 limits, validated at manifest time:** at most one paginating slot per slide (others must use `shrink` or `truncate`), and no paginating table inside a group shape. Charts with too many categories use a `top_n` transform with an 'Other' bucket instead of pagination.

## Charts and images

Charts stay native and editable: the engine rewrites the chart's cached values and its embedded workbook, so 'Edit Data' in PowerPoint shows this month's numbers.

**Charts**

- **Payload shapes:** category charts (`categories` + `series[]`), XY and bubble (`points[]`). Long-format SQL results (`month, series, value`) pivot in the binding layer, not the engine.
- **Series styling:** formatting is matched by series index, so the series count must line up with the template. Each series may carry a style key (`"style": "target"`) that maps to a prototype series in the template. Extra series beyond the template's count clone the formatting of a declared prototype series instead of getting PowerPoint defaults.
- **Point styling:** `points_style: {"Oct": "highlight"}` writes a data-point override (`c:dPt`), for example the current month in the accent colour.
- **Axes:** keep the template's fixed min/max, or set `axis: auto` to clear them. Number formats come from the template unless the slot overrides them.
- **Risk:** combo charts (bar + line on two axes) need series assigned to plots explicitly. The analyzer flags them and v1 supports them only with an explicit `plot` index per series.

**Images** (logos, maps, rendered visuals): a picture slot swaps the image binary in place and keeps position, crop and effects. Fit mode is `contain`, `cover` or `stretch`, computed against the original frame. Sources are a URL from an allow-list, a blob id, or base64 in push mode.

**Structural slots**

- `repeat`: one slide per item, e.g. one region slide for each row of a query. Each instance gets its own payload scope (`{{item.region}}`).
- `conditional`: keep or drop a slide or shape based on a payload flag or an empty dataset, with optional empty-state text ('No incidents this month').

## Data sources and bindings

Use SQL as the one binding language from day one. Excel isn't a special case: the prototype loads the workbook into DuckDB, each sheet or Excel Table as a SQL table, and bindings query it. Moving to Snowflake changes the connection, not the bindings.

**Two modes, same contract**

- **Pull:** template version + binding set + run params (`client_id=ACME, period=2026-10`). The engine runs each slot's query and shapes the result into the payload.
- **Push:** the caller sends the payload JSON (or an Excel file in the *payload convention*: one sheet per slot, named after the slot id, with a `row_type` column for tables). This is the easiest path for agents and citizen developers, and the right first milestone.

**Binding spec (per slot)**

```yaml
sales_table:
  source: warehouse          # named connection
  query: |
    SELECT region, product, SUM(units) AS units, SUM(revenue) AS revenue,
           GROUPING_ID(region, product) AS gid
    FROM sales WHERE client_id = :client_id AND period = :period
    GROUP BY ROLLUP(region, product)
    ORDER BY region NULLS LAST, gid DESC, product
  map:
    row_type: {from: gid, values: {3: total, 1: group0, 0: detail}}
    cells: {region: region, product: product, units: units, revenue: revenue}
rev_chart:
  source: warehouse
  query: SELECT month, series, value FROM kpi_trend WHERE client_id = :client_id
  transform: {pivot: {index: month, columns: series, values: value}}
```

**Adapters** (one interface: `run(sql, params) → Arrow table`)

| Adapter | Phase | Notes |
| --- | --- | --- |
| DuckDB (Excel, CSV, Parquet) | Prototype | Excel loaded via openpyxl or DuckDB's Excel extension; also the test fixture engine |
| Postgres / SQL Server | v1 | SQLAlchemy |
| Snowflake | v1 | `snowflake-sqlalchemy`, key-pair auth, read-only role |
| Data lake (Parquet / Iceberg on S3) | Later | DuckDB reads it directly |
| Semantic layer / dbt metrics | Later | For citizen developers who should pick datasets, not write SQL |

SQL dialects differ (DuckDB in testing vs Snowflake in production). Keep bindings to portable SQL and, if needed, transpile with SQLGlot at run time.

**Governance.** Queries are parameterized only, never string-built. Connections use read-only service roles, and row-level security in the warehouse enforces client isolation. Bindings are authored and approved by data engineers; citizen developers choose from a catalogue of approved binding sets and supply only parameters.

## API, SDK, MCP, web UI

The API is the product and every client is a peer: the web UI uses only public endpoints, so anything it can do, an agent or a Power Automate flow can do too. FastAPI generates the OpenAPI spec, which doubles as a custom-connector definition for low-code tools.

**Endpoints (v1)**

| Method + path | Purpose |
| --- | --- |
| `POST /templates` | Upload a file; runs the analyzer; returns a draft manifest + slide thumbnails |
| `GET /templates/{id}/versions/{v}` | Manifest, slot list, warnings |
| `PUT /templates/{id}/versions/{v}/manifest` | Save author edits (draft) |
| `POST /templates/{id}/versions/{v}:publish` | Freeze the version; renders can now pin it |
| `GET /templates/{id}/versions/{v}/contract` | JSON Schema for the payload |
| `GET /templates/{id}/versions/{v}/sample-payload` | Example payload, also downloadable as an Excel payload workbook |
| `POST /sources`, `POST /binding-sets` | Register connections and binding sets |
| `POST /renders:validate` | Dry run: data + validation + page plan, no file |
| `POST /renders` | Async render job; body = version + params + (binding\_set or payload) |
| `POST /renders:batch` | One job per param set, e.g. every client for October; zipped output |
| `GET /renders/{id}` | Status, render report, thumbnails, download URL |

**Other clients**

- **CLI** (`otpl analyze deck.pptx`, `otpl render --template t.pptx --manifest m.json --payload p.json`): works on local files with no server, which makes it ideal for Claude Code to test against.
- **Python SDK**: thin typed client generated from OpenAPI.
- **MCP server**: tools `list_templates`, `get_contract`, `validate_payload`, `render`, `get_render`. An agent reads the contract, builds a payload, validates, then renders.

**Web UI (test harness)**, React + Vite + TypeScript, four screens:

1. **Templates**: upload, list versions, publish.
2. **Mapper**: slide thumbnails with detected slots drawn as boxes (from shape geometry); click a box to set id, type, row types, overflow policy; see the contract update live.
3. **Data**: upload an Excel payload or pick a binding set + params; shows the resolved payload as JSON.
4. **Render**: validate, render, view output thumbnails beside the report's warnings, download.

Auth in the prototype is a single API key. The extension point is OAuth/OIDC with per-template roles (designer, data engineer, operator).

## Word and Excel

Word and Excel each add an analyzer + renderer pair behind the same `FormatAdapter` interface (`analyze`, `locate`, `fill_text`, `fill_rich_text`, `fill_table`, `fill_chart`, `fill_image`, `expand_structure`, `measure`). Contract, payload, data layer and API stay unchanged. The overflow problem mostly disappears in Word and changes shape in Excel.

| Concern | PowerPoint | Word (python-docx) | Excel (openpyxl) |
| --- | --- | --- | --- |
| Slot locator | Slide id + shape id | Content controls (SDT tags) or bookmarks; tokens in paragraphs | Defined names and Excel Tables (ListObjects) |
| Table overflow | Engine paginates | Native reflow: set repeat-header row (`tblHeader`), `cantSplit` rows, keep-with-next. No measurement needed | No pages. Row inserts must shift dependent ranges |
| Prototype rows | Clone `a:tr` | Clone `w:tr` | Copy cell styles row by row |
| Charts | Chart part + embedded workbook | Same chart part format as PPTX, so the chart code is reused | Charts reference sheet ranges: write the data, then update series refs |
| Rich text | `a:r` runs | `w:r` runs; hyperlinks need relationship ids | Rich text in a cell (openpyxl `CellRichText`) |
| Repeat | Clone slide | Clone a section or content-control block | Clone a sheet |
| Main risk | Slide clone fidelity | Section and numbering restarts | Formulas, named ranges, conditional-format ranges and pivots not updating after row inserts |

Excel needs one rule up front: when a table grows, recompute every range that points into it (defined names, Table `ref`, chart series, conditional formatting, data validation). Openpyxl does none of this automatically, and pivot caches can't be refreshed at all. So the plan is either to write data to a hidden data sheet that formulas reference, or to set the 'refresh on open' flag.

## Non-functional: security, storage, jobs, testing

The biggest quality risk is a file that PowerPoint opens with a 'repair' prompt, so testing gets more weight here than features do.

**Storage and jobs**

- Metadata (templates, versions, manifests, binding sets, renders) in SQLite for the prototype and Postgres later, via SQLAlchemy + Alembic.
- Files (templates, outputs, thumbnails) in a `BlobStore` interface: local disk now, S3 or Azure Blob later.
- Each render stores its payload snapshot and SHA-256, so any past report can be reproduced and audited.
- Jobs: run in-process for the prototype (FastAPI background tasks), with Arq or Celery on Redis later. LibreOffice runs in its own worker pool with one user profile per worker, because concurrent `soffice` calls on a shared profile fail.

**Security**

- Uploaded Office files are untrusted ZIPs: enforce size and entry-count limits (zip bombs) and parse XML with entity resolution disabled.
- No code execution from templates: tokens use the fixed formatter grammar.
- SQL parameterized only; read-only roles; client isolation via params + warehouse row-level security.
- Image URLs only from an allow-list (prevents server-side request forgery).
- Strip external links and macros from outputs (macro-enabled `.pptm` rejected at upload).

**Testing**

- **Fixture decks generated by code** (as in the spike), plus a few real decks from you, kept in `fixtures/`.
- **Golden tests:** render → PNG via LibreOffice → perceptual diff against approved images, with a tolerance.
- **Structural tests:** reopen with python-pptx; check that every relationship resolves, shape ids are unique per slide, and no orphaned parts remain.
- **Paginator property tests** (Hypothesis): no row lost or duplicated, header on every page, every page within capacity, keep-with-next and orphan rules hold.
- **Estimator accuracy test:** estimated vs rendered row positions within 2pt on the fixture set.
- **Real PowerPoint check** at every milestone: open the outputs on Windows and Mac PowerPoint and record any repair prompts. Optionally add the Open XML SDK validator (.NET) as a CI step.

## Template change management and regression

Template edits follow the same lifecycle as code: **draft → regression run → review → publish**. Every render pins a version, so a PM's tweak can't silently change another client's deck, and the change is tested against the same data as the version it replaces before anyone gets it.

**Three things change independently, each versioned on its own**

| Artifact | Who changes it | Typical change | How they change it |
| --- | --- | --- | --- |
| Template file | Designer / PM | Colours, fonts, layout, a new chart | Edit in PowerPoint, re-upload as a new draft |
| Manifest | PM / designer | Overflow policy, style map, formatters, row types | Mapper UI (or JSON via API) |
| Binding set | Data engineer | Query, column mapping | API / Git-backed YAML |

A render records all three versions plus the payload hash, so any output can be reproduced exactly.

**Compatibility classes, computed automatically on every draft**

- **Cosmetic** (patch): look-only edits; the contract is unchanged. Safe for every existing payload and binding.
- **Additive** (minor): a new optional slot, row type or style key. Old payloads still validate.
- **Breaking** (major): a slot removed, renamed or retyped, a new required field, a row type removed. Publishing needs either a migration map (`rev_chart → revenue_chart`, proposed by the analyzer from shape fingerprints) or a major version with updated bindings.

**Re-uploading without breaking things.** On upload, the analyzer matches every slot in the new file to the old one by fingerprint (type, position, text, name) and shows the mapper as a diff: matched, moved, new, missing. A designer who renamed a shape or moved a chart gets a proposed mapping instead of a broken slot.

**Rollout.** Report configurations point at a channel (`published`) or pin a version, and a client can override. A new version can go to a canary (one or two clients) before the channel moves. Rollback means pointing back to the old version. Versions are immutable and kept while anything references them.

**Regression harness**

Each template keeps a **golden payload set**: snapshots of real past renders (already stored per render) plus edge cases generated from the contract (empty table, one row, enough rows to paginate, very long text, negative values, optional slots missing). The harness renders the baseline and candidate versions against every golden payload and reports four layers:

1. **Contract diff:** breaking, additive or none.
2. **Validation:** does every golden payload still validate against the candidate's contract?
3. **Layout diff (the gate):** per slot: slide count, page plan, overflow decisions, row counts, shape geometry, new warnings. This is semantic and low-noise, so it decides pass/fail.
4. **Visual diff (for review):** per-slide PNGs side by side with changed pixels marked in red. This is too noisy to gate on: in the spike, widening a table by 0.4in changed 6.1% of the slide's pixels.

The tester marks each expected difference ('yes, the green group rows are intended'), which becomes the new baseline. Unexpected layout changes or breaking contract changes block publishing until approved. The same harness runs in CI on **engine** changes too: every published template × its golden payloads, so a code change can't quietly alter client decks.

Interfaces: `otpl diff --base 3 --candidate 4 --payloads golden/` (CLI, HTML report), `POST /templates/{id}/versions/{v}:regress` (API), and a Compare screen in the web UI.

The spike (`regress.py`) recoloured group rows, widened the table and renamed the chart: the contract diff flagged the rename as breaking, and the visual diff isolated the table region.

## Roadmap and milestones

The prototype is milestones M0–M5: the PPTX engine first, driven by the CLI, then data, then API, then UI. Each milestone ends in something runnable with explicit acceptance tests, so Claude Code can work one milestone per session. Word and Excel (M6–M7) come after the prototype is proven on a real deck.

| # | Scope | Done when |
| --- | --- | --- |
| M0 | Repo skeleton, Pydantic models (manifest, IR, render report), fixture-deck generator, CLI shell, CI with pytest + ruff + mypy; half-day Carbone comparison on the fixture deck | `otpl --help` runs; fixture decks build; CI green |
| M1 | Analyzer (detect slots, row-type clustering, warnings) + push-mode render: tokens (split-run safe), formatters, rich text, tables with prototype rows + style map + rules, chart `replace_data` + series styles, images | Fixture template + payload JSON renders; golden images match; the output opens in PowerPoint with no repair prompt |
| M2 | Layout: font resolution, estimator, paginator (repeat header, keep-with-next, orphan control, continuation slide), `ooxml_ops` (clone/delete/reorder), text shrink, `repeat` + `conditional` slots, LibreOffice QA loop, otpl diff regression CLI (contract + layout + visual diff) | 6-group fixture paginates with no stranded Total; property tests pass; estimator within 2pt |
| M3 | Data layer: Excel payload convention, DuckDB adapter, binding specs, ROLLUP → row\_type mapping, pivot / top\_n transforms, Snowflake adapter (tested against DuckDB, smoke-tested against a real account) | Same fixture renders from an Excel workbook in both push and pull modes with identical output |
| M4 | FastAPI service, storage, async jobs, contract + sample-payload + validate endpoints, batch render, MCP server, Python SDK, version channels + pinning, golden payload sets, regression gate on publish | An agent, via MCP alone, fetches a contract, builds a payload and gets a deck back |
| M5 | Web UI: templates, mapper with slot overlays, data, render with report | Onboarding a new real deck takes under an hour, end to end in the browser |
| M6 | Word adapter | The same payload renders a DOCX version of the report |
| M7 | Excel adapter | The same payload renders an XLSX version with ranges updated |

**Prototype success measures:** a real monthly deck onboarded in under 1 hour; 10 client variants rendered in under 60 seconds; zero repair prompts in PowerPoint; an operator makes no manual layout fixes on 9 of 10 outputs.

## Claude Code handoff

Give Claude Code this doc (exported as Markdown, saved as `docs/PLAN.md`), the spike scripts, and the `CLAUDE.md` below, then run one milestone per session using the prompts that follow.

**Repo layout**

```text
office-templater/
  CLAUDE.md
  docs/PLAN.md            # this document
  docs/spikes/            # spike scripts from this plan (reference only)
  src/otpl/
    models/               # manifest, IR payload, contract generation, render report
    analyze/pptx.py       # slot detection, row-type clustering, warnings
    render/pptx/          # text.py, rich_text.py, table.py, chart.py, image.py
    render/adapter.py     # FormatAdapter protocol (docx/xlsx plug in here)
    ooxml_ops/            # clone/delete/reorder slides, rel handling
    layout/               # fonts.py, estimate.py, paginate.py
    styles/               # style map, rules, precedence
    text/                 # token grammar, formatters, markdown-lite -> runs
    data/                 # adapters (duckdb, sqlalchemy, snowflake), bindings, transforms
    qa/                   # libreoffice render, pdf geometry checks, thumbnails
    engine.py             # pure render(template, manifest, payload) -> (bytes, report)
    cli.py
  api/                    # FastAPI app, storage, jobs
  mcp/                    # MCP server
  web/                    # React + Vite harness
  fixtures/               # generator scripts, decks, payloads, golden PNGs
  tests/
```

**CLAUDE.md (starter)**

```markdown
# office-templater
Read docs/PLAN.md before any change. Work one milestone at a time (see Roadmap).

## Rules
- engine.render() stays pure: no I/O, no network, no DB. Data resolution happens before it.
- Never eval template text. Tokens = {{path|formatter:arg}} only.
- All lengths in EMU internally; convert at edges.
- Any change in render/ or ooxml_ops/ needs a golden test and a structural test.
- New OOXML manipulation: check python-pptx first, then lxml on the part; never string-edit XML.

## Commands
- uv run pytest -q            # all tests
- uv run pytest -m golden     # render + image diff (needs soffice)
- uv run otpl render --template fixtures/basic.pptx --manifest fixtures/basic.manifest.json --payload fixtures/basic.payload.json -o out/

## Environment
Python 3.12, uv, LibreOffice (soffice) on PATH, fonts: Carlito/Caladea + brand fonts in fixtures/fonts.
```

**Session prompts**

1. *M0:* "Read docs/PLAN.md and CLAUDE.md. Implement M0 only. Port the spike's template generator into fixtures/. Stop when CI is green and show me the models."
2. *M1:* "Implement M1. Start from docs/spikes/fill.py and split\_runs.py. Write golden tests first for the basic fixture. Report any PowerPoint features python-pptx couldn't handle."
3. *M2:* "Implement M2. Start from docs/spikes/paginate.py and measure\_est.py. Add property tests for the paginator before the implementation. Fix the stranded-Total and continuation-layout gaps noted in the plan."
4. *M3 to M5:* one prompt each, naming the milestone's 'Done when' as the acceptance test.

Tip: in each session, ask Claude Code to propose its plan for the milestone and review it before letting it write code. Milestones M1 and M2 deserve that the most.

## Review log

The plan went through three review rounds, each read as a software architect, a hands-on coder and a product manager. These are the findings that changed it, newest round first.

| Round | Lens | Finding | Change made |
| --- | --- | --- | --- |
| 3 | PM | No buy-vs-build check. Carbone (Apache-2.0 core, tag-based, renders PPTX/DOCX/XLSX from JSON) and the Python `office-templates` library overlap with this | Half-day Carbone comparison added to M0. Build stays the default: neither is known to offer contract-first agent APIs, measured table pagination or a style-key contract, but verify before committing |
| 3 | Coder | Estimator accuracy depends on effective-font resolution, which python-pptx doesn't provide | Font resolution chain + warnings added to Overflow; listed in M2 |
| 3 | Architect | One stage diagram missing; readers rebuild the pipeline from a sentence | Pipeline diagram added to Concepts |
| 2 | Architect | Inline template logic (Jinja-style loops in slides) breaks when PowerPoint splits runs, and eval-based libraries are a code-execution risk | Templates made logic-less: tokens + fixed formatter grammar; structure lives in the manifest |
| 2 | Architect | Renders weren't reproducible | Payload snapshot + hash stored per render; renders pin a template version |
| 2 | Coder | Multiple paginating slots on one slide, or inside groups, has no clean answer | v1 limit: one paginating slot per slide, validated at manifest save |
| 2 | Coder | Combo charts break index-based series mapping | Analyzer flags them; explicit `plot` per series required |
| 2 | PM | The main job is 'run October for all 40 clients', which wasn't supported | `POST /renders:batch` with zipped output |
| 2 | PM | Agents and citizen devs shouldn't need SQL or the UI | Push mode, Excel payload convention, sample-payload endpoint, MCP server |
| 1 | Architect | Excel-vs-warehouse would fork the data code | One binding language (SQL); Excel loaded into DuckDB |
| 1 | Architect | Word/Excel later would mean rewrites | Format-agnostic contract + IR; `FormatAdapter` interface |
| 1 | Coder | Tokens split across runs (PowerPoint does this after spellcheck) | Paragraph-level replace algorithm, verified in spike |
| 1 | Coder | Overflow 'detection' was hand-waved | Estimator + render QA, both verified in spike |
| 1 | PM | Spike showed a stranded Total row and cramped continuation slides | `min_rows_last_page` orphan control and designer continuation slides |

Deliberately deferred: engine-side grouping (`group_by` on flat data), semantic-layer datasets, LLM commentary slots, OIDC roles, a manifest embedded inside the Office file, and a 'diff vs last month' review view.

## Open questions

None of these block M0–M2. The defaults shown are what Claude Code will assume unless you change them.

- [ ] **Real template:** can you share one real monthly deck (scrubbed) for fixtures? Default: code-generated fixtures only until you do.
- [ ] **Brand fonts:** which fonts do your templates use, and can they be installed on the render server? Default: Calibri/Carlito.
- [ ] **Who authors bindings:** data engineers only, or citizen developers too? Default: engineers write SQL; others pick binding sets.
- [ ] **Output delivery:** download only, or also email / SharePoint / S3 drop? Default: download + batch zip.
- [ ] **PDF output:** needed alongside PPTX? Default: yes, via the same LibreOffice step (fidelity differs slightly from PowerPoint's own export).
- [ ] **Hosting:** where will this run (cloud, on-prem, Windows-only)? Default: Linux container on any cloud.
- [ ] **Commentary:** do decks need written analysis each month? If so, LLM `generated_text` moves up from 'deferred'.

## Sources

- [Carbone on GitHub](https://github.com/carboneio/carbone): open-source report generator for DOCX/XLSX/PPTX; the open-source edition trails the enterprise edition by a major version
- [Carbone documentation](https://carbone.io/documentation.html): Apache license; LibreOffice required for PDF output
- [office-templates on PyPI](https://pypi.org/project/office-templates/): Python library that turns PPTX and XLSX files into templates
- [python-pptx documentation](https://python-pptx.readthedocs.io/)
