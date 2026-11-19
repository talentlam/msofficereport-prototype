# msofficereport-prototype

Reuse an Office file as a data-driven template. Upload a PowerPoint deck, confirm the **slots** the engine finds (tables, charts, rich text, images, `{{tokens}}`), get a **data contract** (JSON Schema), and render a fresh deck for a new month or a different client from JSON, an Excel workbook or SQL. Tables that overflow spill onto continuation slides. Template tweaks are **regression-tested** against the same data before they're published.

PowerPoint first; the contract and payload are format-agnostic so Word and Excel renderers can plug in later. The full design is in [`docs/PLAN.md`](docs/PLAN.md); a how-to for every feature is in [`docs/FEATURES.md`](docs/FEATURES.md); a plain-language setup walkthrough for business users, with screenshots, is in [`docs/GUIDE.md`](docs/GUIDE.md).

## Try it

- **Hosted:** see the Vercel deployment linked in the repo's About section. Click **Load sample**, then walk the four steps.
- **Local:**

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
uvicorn app:app --reload            # API + built UI on http://127.0.0.1:8000  (API docs: /api/docs)
pytest -q                           # 42 tests; QA/visual tests run when LibreOffice is installed
```

UI development: `cd web && npm install && npm run dev` (proxies `/api` to port 8000). `npm run build` writes the UI into `public/`, which is committed so Vercel can serve it without a Node build.

## The sample

**Load sample** (or `otpl sample`) gives a mock quarterly investment report with fictional companies and mock data. It shows most features in one deck:
- **Cover:** placeholders and dates.
- **Contents:** page numbers worked out after pagination.
- **Portfolio summary:** KPIs, an allocation table with colour rules, and a doughnut chart.
- **Transactions:** any number of rows; spills onto continuation slides, and the slide is dropped when there are none.
- **Top 10 holdings:** a colour-scaled returns column and a bar chart.
- **Performance:** a line chart and a returns table.
- **Commentary:** rich text.
- **Disclosures:** text that shrinks to fit.
- **Footers:** "page / total".

The previous sample (a monthly client review) is kept as a test fixture in `otpl/fixtures_review.py`.

## How it works

```text
template.pptx + manifest.json ──▶ contract (JSON Schema)
payload (JSON | Excel | SQL bindings) ──▶ validate ─▶ expand (conditionals, repeats) ─▶ fill ─▶ measure ─▶ paginate ─▶ (QA) ─▶ output.pptx + report
```

| Concept | What it is |
| --- | --- |
| **Slot** | A bindable shape: `table`, `chart`, `rich_text`/`text`, `image`. Name a shape `slot:<id>` in PowerPoint's Selection Pane, or let the analyzer detect tables and charts. |
| **Token** | `{{path\|formatter:arg}}` anywhere in text. Formatters: `currency[:EUR]`, `number[:dp]`, `pct[:dp]`, `signed_pct`, `arrow[:band]` (▲ ▼ ▬), `date[:%b %Y]`, `upper`, `lower`, `title`, `default:'n/a'`. Templates are logic-less: nothing is eval'd. |
| **Manifest** | The template's contract: slots + locators, row types, style maps, rules, overflow policies, repeat/conditional slides. Versioned. |
| **Row types** | Each data row says `row_type: group0 / detail / subtotal / total`; the engine clones the matching *prototype row* from the template, so the designer owns the look. Prototype cells can hold `{{.field\|formatter}}`. Static text (e.g. "Total") survives when the data has no value for that column. |
| **Grouped rows from a database** | Add a column that says what each row is, then map it to a row type in the binding: `row_type: {from: gid, values: {"3": total, "1": subtotal, "0": detail}}` (e.g. `GROUPING_ID()` from `GROUP BY ROLLUP`), or `group_header: {by: region}` to insert a header row whenever `region` changes. Each row type is a prototype row in the template, so the template owns the look. |
| **Conditional formatting** | Manifest `rules`, re-evaluated against the full data set on every render: comparisons (`revenue < 0`), aggregates (`revenue >= @avg`, also `@min/@max/@median/@sum`), ranks (`"top": 1, "by": "revenue"`), colour scales (`"scale": {"stops": [[0, "#F8696B"], [0.4, "#63BE7B"]]}`). Rules can be limited to some `row_types`, target several `cells`, and compute per group (`"scope": "group", "group_by": "region"`). |
| **Merged cells** | Horizontal spans come from the prototype row (a group header that spans all columns). Vertical merges of repeated values are data-driven: `"merge": {"columns": ["region", "product"]}` (hierarchical; `"mode": "blank"` hides repeats instead). They are planned after pagination, so a span never crosses a slide and each continuation slide shows the value again. |
| **Style keys** | Data sends semantic keys (`"style": "highlight"`), never colours. Precedence: prototype row → style_map[row_type] → rules (`revenue < 0 → negative`) → data style keys → raw overrides (opt-in). |
| **Rich text** | Plain string, Markdown-lite (`**bold**`, `_italic_`, `[text](url)`, `- bullets`, auto-linked emails/URLs) or an explicit run list. Base font comes from the template. |
| **Overflow** | A font-metric estimator (bundled metric-compatible fonts) plans pagination: repeat header, keep-with-next for group headers, orphan control, continuation slides with "(cont. 2/3)" titles and an optional higher table top. Text boxes shrink or truncate. |
| **Change management** | `otpl diff` / `POST /api/diff`: contract diff (none / additive / breaking), payload validation, layout diff (gates publishing), visual pixel diff (review only). A re-uploaded template's slots are matched to the old version and its settings carried over. |

## CLI

```bash
otpl sample -o sample/                                   # mock investment report: template v1/v2, manifest, payload, data.xlsx, bindings.yaml
otpl analyze deck.pptx -o manifest.json                  # draft manifest (+ --base old.json to carry settings over)
otpl contract manifest.json                              # JSON Schema
otpl sample-payload manifest.json --xlsx payload.xlsx    # Excel payload workbook to fill in
otpl render -t sample/template_v1.pptx -m sample/manifest.json -p sample/payload.json -o out.pptx --qa
otpl render -t sample/template_v1.pptx -m sample/manifest.json --bindings sample/bindings.yaml --data sample/data.xlsx --param portfolio_id=GGP -o growth.pptx
otpl diff --base-template sample/template_v1.pptx --base-manifest sample/manifest.json --cand-template sample/template_v2.pptx -p sample/payload.json -o regression.html
```

## API

The authoring, render and diff endpoints are stateless: files travel with each request. The template library (`/api/templates/...`) stores templates and versions in Postgres (SQLite locally) plus the Blob store.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health`, `GET /api/sample`, `GET /api/sample/{file}` | Status and the demo bundle |
| `POST /api/analyze` | Detect slots → draft manifest, slide geometry, warnings (`base_manifest` to carry settings over) |
| `POST /api/contract` | JSON Schema + summary for a manifest |
| `POST /api/sample-payload?format=json\|xlsx` | Sample payload or Excel payload workbook |
| `POST /api/payload/from-excel` | Excel payload workbook → payload + validation errors |
| `POST /api/resolve` | Pull mode: run SQL bindings against an uploaded workbook (DuckDB) |
| `POST /api/validate` | Dry run: full render in memory, report only |
| `POST /api/render?format=json\|pptx` | Render; JSON returns `{report, file_b64}` |
| `POST /api/diff` | Regression report for a candidate template |
| `POST /api/batch/plan`, `POST /api/batch?format=json\|zip` | Production-style run: find the bindings' parameters and their values in a data workbook, then render one deck per client/portfolio (zip; failed decks under `failed/`) |
| `POST /api/blob/upload`, `GET /api/blob/download` | Large files via Vercel Blob (any file field also accepts `<field>_blob` = an uploaded pathname) |
| `GET/POST /api/templates` | Template library: list, or save a template (creates draft v1) |
| `GET /api/templates/{slug}`, `POST …/versions` | Versions, channels, client pins, golden payloads; start a draft (optionally from a new .pptx: settings carry over, renames become migrations) |
| `GET …/versions/{v}`, `…/file`, `…/contract`; `PUT …/manifest`; `POST …/ops` | Read a version; edit a draft (whole manifest, or small validated ops) |
| `PUT/DELETE …/golden/{name}` | Golden payloads: saved test data every new version is checked against |
| `POST …/versions/{v}/regress`, `…/publish` | Regression gate (pass / review / fail) and publish (freezes the version, moves a channel) |
| `PUT …/channels/{name}`, `PUT/DELETE …/clients/{key}` | Channels (canary, rollback) and per-client pins |
| `POST …/render`, `GET …/renders` | Render with a stored version (explicit version > client pin > channel) and the render history |

Set `OTPL_API_KEY` to require an `x-api-key` header on POST endpoints.

## Hosted limits (Vercel)

- **File size:** Vercel functions accept ~4.5 MB request bodies, so files up to 4 MB go straight to the API. With a **Vercel Blob store connected** to the project (Storage → Create → Blob → private → connect to `msofficereport-prototype`; this adds `BLOB_STORE_ID` for newer token-less stores, or `BLOB_READ_WRITE_TOKEN` for older ones, and both work), the UI uploads bigger files directly to the private store and the API reads them from there: limit **30 MB** (`OTPL_MAX_UPLOAD_MB`). Rendered decks too big to return inline are written back to the store and streamed. A daily cron (`/api/blob/cleanup`) deletes uploads and outputs older than 24 hours. Locally there's no 4 MB cap.
- **No LibreOffice on Vercel functions:** every hosted render is still validated against the Open XML schemas (openxml-audit, cross-checked in CI against Microsoft's Open XML SDK), which is what predicts PowerPoint's repair prompt. The render-QA overflow check and the pixel diff run locally or in CI (`otpl render --qa`, `otpl diff`, and the GitHub Actions workflow). Pagination itself uses the font-metric estimator and works everywhere.
- **Template library needs a database:** connect Postgres to the Vercel project (Storage → Neon or Supabase; it sets `DATABASE_URL`/`POSTGRES_URL`; use the pooled URL). Without one, `/api/templates` answers 503 and the rest of the app still works. Locally it uses SQLite under `.otpl/` automatically. See [`docs/persistence.md`](docs/persistence.md).

## Layout

```text
otpl/           engine (models, analyze, contract, text, styles, fonts, layout, render, engine, ooxml, data, diff, qa, cli, api, sample)
otpl/fonts/     Carlito / Caladea / Liberation Sans (OFL) for text measurement
web/            React + Vite test harness → builds into public/
app.py          Vercel FastAPI entrypoint
tests/          pytest suite (pagination properties, engine, data, contract, diff, API, LibreOffice QA)
docs/PLAN.md    the architecture plan; docs/spikes/ the original feasibility scripts
```

## Status against the plan

Built: M0–M3 (engine, analyzer, row types + style keys + rules, rich text, native charts with series styles and point highlights, images, repeat/conditional slides, estimator + pagination, Excel/DuckDB data layer), most of M4 (API, contract, validate, diff, and the template library: versions, manifest ops, golden payloads, regression gate on publish, channels, client pins, pinned renders with history) and an M5 test UI.
Since then: conditional formatting (aggregates, ranks, colour scales, per-group) and vertical cell merging.
Next: batch render per client, MCP server, Snowflake adapter test against a real account (`pip install -e ".[warehouse]"`, source `type: sqlalchemy, url_env: SNOWFLAKE_URL`), Word/Excel adapters.
