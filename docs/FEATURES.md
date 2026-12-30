# Feature guide

Everything the prototype does today, and how to use each feature. For the architecture see [`PLAN.md`](PLAN.md); for the next milestone see [`persistence.md`](persistence.md).

**Contents:** [The workflow](#the-workflow) · [Slots](#1-slots) · [Tokens and formatters](#2-tokens-and-formatters) · [Tables: row types and grouping](#3-tables-row-types-and-grouping) · [Styles](#4-styles-style-keys-and-the-style-map) · [Conditional formatting](#5-conditional-formatting) · [Merged cells](#6-merged-cells) · [Overflow and pagination](#7-overflow-and-pagination) · [Rich text](#8-rich-text) · [Charts](#9-charts) · [Images](#10-images) · [Repeat and conditional slides](#11-repeat-and-conditional-slides) · [Getting data in](#12-getting-data-in) · [Template changes and regression](#13-template-changes-and-regression) · [Large files and blob storage](#14-large-files-and-blob-storage) · [Interfaces](#15-interfaces-ui-cli-api) · [Limits](#16-known-limits)

## The workflow

```text
1. Upload a .pptx          → the analyzer proposes slots (tables, charts, text, images, {{tokens}})
2. Confirm the manifest    → rename slots, pick row types, styles, rules, merges, overflow policy
3. Get the contract        → JSON Schema of the data the template needs (+ a sample payload or Excel sheet)
4. Render                  → payload (JSON / Excel / SQL) → validate → fill → paginate → .pptx + report
```

In the web UI, click **Load the sample deck** on Home to walk these four steps with a ready-made monthly review deck.

---

## 1. Slots

A slot is a shape the engine fills with data.

| Type | Fills | Payload |
| --- | --- | --- |
| `table` | A PowerPoint table, row by row from prototype rows | `{"rows": [...]}` |
| `chart` | A native chart (data and embedded workbook rewritten, so "Edit Data" works) | `{"categories": [...], "series": [...]}` |
| `rich_text` / `text` | A text box or placeholder | String, Markdown-lite or a run list |
| `image` | A picture, keeping position and crop frame | Data URI or base64 |

**How to:**

- **Tag in PowerPoint (recommended).** In the Selection Pane (Home → Arrange → Selection Pane), name a shape `slot:sales_table`. The id becomes `sales_table`.
- **Let the analyzer find them.** Tables and charts are detected automatically; you confirm or rename them in step 2.
- Mark a slot `optional: true` if the data may leave it out.
- **Correct it in the app.** On the Template step, **✎ Edit text on the slides** opens an on-slide editor: edit wording in
  place, select words → **Make placeholder** (Ctrl+K or `{{`; name, format and starting value suggested, live examples,
  replace-all, optional SQL source), click a placeholder chip to rename / reformat / hard-code / remove it, find values
  still typed into slides, undo/redo, make a component fixed or a fixed box a component. Fixed choices are kept in `manifest.static_shapes` across re-uploads.
  How the analyzer decides, the API ops, and the proposal for adding tables/charts: [`adding-components.md`](adding-components.md).

## 2. Tokens and formatters

Put `{{path|formatter:arg}}` anywhere in text: titles, text boxes, table cells. The path reads from the payload (`{{client.name}}`). Inside a table's prototype row, `{{.field}}` reads from that row's cells.

| Formatter | Example | Output |
| --- | --- | --- |
| `currency[:CODE]` | `{{kpi.revenue\|currency}}`, `\|currency:EUR` | `$359,407`, `359 407 €` (locale-aware) |
| `number[:dp]` | `{{.units\|number}}` | `6,955` |
| `pct[:dp]` | `{{.margin\|pct:1}}` | `22.1%` |
| `signed_pct[:dp]` | `{{kpi.mom\|signed_pct:1}}` | `+12.4%` |
| `arrow[:band]` | `{{.mom\|arrow:0.01}}` | `▲` / `▼` / `▬` (flat within ±band) |
| `date[:fmt]` | `{{period.end\|date:%B %Y}}` | `October 2026` |
| `upper`, `lower`, `title` | `{{client.name\|upper}}` | `ACME CORP` |
| `default:'text'` | `{{note\|default:'n/a'}}` | `n/a` when empty |

Chain formatters left to right: `{{x|default:0|currency}}`. Templates are logic-less: there are no `if` or loop tags, and nothing is evaluated. Conditions and repeats live in the manifest (sections 5, 6 and 11).

## 3. Tables: row types and grouping

Every data row says what kind of row it is (`row_type`). The engine copies the matching **prototype row** from the template for each data row, so whoever designs the template owns the look: fills, borders, fonts, heights and spans.

**How to set up the template table:**

1. Row 0: header.
2. Next rows: one prototype row per row type, e.g. row 1 `group0` (region header, navy, spans all columns), row 2 `detail`, row 3 `subtotal`, row 4 `total`.
3. Put `{{.field|formatter}}` tokens in the prototype cells, or leave them plain and set `column_formats`.
4. Static text in a prototype row (e.g. "Total") is kept when the data has no value for that column.

Manifest:

```json
"columns": ["region", "product", "units", "revenue"],
"row_types": {"group0": {"proto_row": 1}, "detail": {"proto_row": 2}, "subtotal": {"proto_row": 3}, "total": {"proto_row": 4}}
```

Payload:

```json
[
  {"row_type": "group0",   "region": "North"},
  {"row_type": "detail",   "product": "Widgets", "units": 1200, "revenue": 48000},
  {"row_type": "subtotal", "region": "North subtotal", "units": 2150, "revenue": 92200},
  {"row_type": "total",    "units": 6955, "revenue": 359407}
]
```

A table is a list of rows whose keys are the columns: what `SELECT row_type, region, product, units, revenue ...`
returns, and what a spreadsheet pastes as. (The older `{"rows": [{"row_type", "cells": {...}}]}` is still accepted.)

**Grouped rows from a database.** Your query returns a column that says what each row is; the binding maps it to a row type.

```yaml
sales_table:
  query: |
    SELECT region, product, SUM(units) AS units, SUM(revenue) AS revenue,
           GROUPING_ID(region, product) AS gid
    FROM sales WHERE client_id = :client_id
    GROUP BY ROLLUP(region, product)
    ORDER BY region NULLS LAST, gid, product
  shape: table
  map:
    row_type: {from: gid, values: {"3": total, "1": subtotal, "0": detail}}   # column value -> row type
    group_header: {by: region, row_type: group0, cells: {region: region}}     # insert a header row when region changes
    cells_by_type:                                                            # optional: different columns per row type
      detail: {product: product, units: units, revenue: revenue}
      total:  {units: units, revenue: revenue}
```

Any column works, not just `GROUPING_ID()`: e.g. `row_type: {from: kind, values: {H: group0, D: detail, T: total}}`, or `row_type: kind` if the column already holds the type names.

## 4. Styles: style keys and the style map

Data never sends colours. It sends **semantic keys**, and the manifest decides what each key looks like.

```json
"style_map": {
  "negative":  {"font_color": "#C00000"},
  "highlight": {"fill": "#FFF4CC", "bold": true},
  "muted":     {"font_color": "tx1", "italic": true}
}
```

- Properties: `fill`, `font_color`, `bold`, `italic`, `underline`. Colours are `#RRGGBB` or theme names (`accent1`–`accent6`, `tx1`, `tx2`, `bg1`, `bg2`, `dk1`, `lt1`, `hlink`). Prefer theme names, so a client theme swap still works.
- A style map can be global (manifest level) or per table (slot level; it wins).
- **From data:** a row sends `"style": "highlight"` (whole row) or `"style": {"product": "highlight"}` (one cell).
- **Raw colours:** `"raw_style": {"fill": "#FF0000"}` only works when the slot has `allow_inline_style: true`; the report counts every use.

**Precedence (later wins):** prototype row → `style_map[row_type]` → rules → data style keys → raw overrides.

## 4a. Friendly editors and Developer view

Table settings show number formats per column (a template edit: `set_format` rewrites `{{.col|format}}` in the
example rows; a default is kept), the style map as a table (fill, text colour, B/I/U, preview; theme colours or
#RRGGBB), and conditional-formatting rules as editable sentences (simple comparisons and top/bottom; other rules are
summarised). Placeholders' formats are listed under Template settings. Chart number formats are picked from common
Excel codes. **Developer view** (sidebar) shows the JSON/YAML/format codes instead.

## 5. Conditional formatting

Rules live in the table slot's `rules` list and are **re-evaluated on every render against the whole data set**. Thresholds, averages, rankings and colour scales therefore follow the data when it refreshes.

| You want | Rule |
| --- | --- |
| Negative revenue in red | `{"when": "revenue < 0", "cell": "revenue", "style": "negative"}` |
| Whole row muted for a status | `{"when": "status == 'closed'", "style": "muted"}` |
| Several conditions | `{"when": "units > 100 and revenue < 0 or flag == true", ...}` |
| Above average | `{"when": "revenue >= @avg", "cells": ["product", "revenue"], "style": "highlight"}` |
| Best product overall | `{"top": 1, "by": "revenue", "cells": ["product"], "style": "best"}` |
| Best product **per region** (grouped rows) | `{"top": 1, "by": "revenue", "scope": "group", "style": "best"}` |
| Best product per region (flat rows) | `{"top": 1, "by": "revenue", "scope": "group", "group_by": "region", "style": "best"}` |
| Bottom 3 | `{"bottom": 3, "by": "margin", "cell": "margin", "style": "negative"}` |
| Heat-map colour scale | `{"cell": "margin", "scale": {"stops": [[0, "#F8696B"], [0.2, "#FFEB84"], [0.4, "#63BE7B"]]}}` |
| Colour scale on the text | add `"target": "font_color"` inside `scale` |
| Trend arrows | Not a rule: use the `arrow` formatter in the cell, `{{.mom\|arrow}}` |

Details:

- **Operators:** `< <= > >= == != in not in`, joined with `and` / `or`. Literals: numbers, `'strings'`, `true`/`false`, `null`, `[lists]`.
- **Aggregates:** `@avg`, `@min`, `@max`, `@median`, `@sum`, computed over the same field.
- **`row_types`** limits a rule to some rows. Rules that use aggregates, ranks or scales default to `detail` rows, so subtotals and totals don't skew them. `row_type` can also be used in a condition: `"when": "row_type == 'total'"`.
- **Targets:** `cell` (one column), `cells` (several), or neither (the whole row).
- **`scope: "group"`:** aggregates and ranks are computed per group. Groups are runs of matching rows between other row types (e.g. between `group0` headers), and with `group_by` a new group also starts when that field changes.
- **Ties:** `top`/`bottom` include ties.
- **Colour scales:** need `#RRGGBB` stops in ascending order (theme colours can't be blended). Values outside the range clamp to the end colours.
- Bad rules are rejected when the manifest is saved, or reported as `bad_rule` in the render report.

## 6. Merged cells

**Horizontal (template-owned).** Merge cells in a prototype row in PowerPoint, for example a group header that spans all columns. Every cloned row keeps the span. Nothing to configure.

**Vertical (data-driven).** Merge repeated values down a column:

```json
"merge": {"columns": ["region", "product"], "row_types": ["detail"], "mode": "merge"}
```

- **Columns are hierarchical:** a `product` run never crosses a `region` boundary.
- **`within`:** columns that bound the runs without merging themselves, e.g. `"within": ["region"]` merges repeated
  sectors but never across two regions. In the UI: "…but only within".
- **`mode: "blank"`:** keeps separate cells and hides the repeats, which is lighter and keeps zebra striping and borders intact.
- **Which rows merge:** only rows of the listed `row_types` (default `detail`). Any other row breaks a run, and empty values never merge.
- **Pagination:** merges are planned **after** pagination, so a merged cell never crosses a slide and each continuation slide shows the value again at its top.
- **In the UI:** the table editor has "Merge repeated values in columns" and a merge/blank switch.

## 6a. Transposed tables (a column per item) and row formats

When the number of columns comes from the data, for example one column per fund the portfolio holds with the
statistics as rows:

- **In the template:** draw the table with the label column(s) and **one example column**. Its header reads the
  column's name with a dot placeholder, e.g. `{{.fund}}`; its body cells read the value, e.g. `{{.value|pct:1}}`.
  A dot placeholder in the header row is how the analyzer recognises a repeated column (`repeat_columns`); in the
  UI it's the "Repeat a column for each item" box.
- **Row formats:** in a transposed table each row is a kind of statistic, so the format belongs to the row. Keep one
  example row per kind (mark it with `{{@row percent}}`, `{{@row currency}}`, …) formatted as it should look; each
  data row's `row_type` picks one. The UI lists them under "Row formats" with live examples. (Ordinary tables can
  also format a row type differently: "Formats by row type".)
- **Data:**

  ```json
  "fund_comparison": [
    {"row_type": "currency", "statistic": "Market value", "fund": "Fabrikam Global Equity", "value": 6021800},
    {"row_type": "currency", "statistic": "Market value", "fund": "Northwind Global Bond",  "value": 2661500},
    {"row_type": "percent",  "statistic": "Yield",        "fund": "Fabrikam Global Equity", "value": 0.0187},
    {"row_type": "percent",  "statistic": "Yield",        "fund": "Northwind Global Bond",  "value": 0.0418}
  ]
  ```

  One row per cell (long form, as a query returns it): the renderer lays the funds out as columns, in the order they
  first appear, and the statistics as rows.
- **Width and continuation:** the example column's width is shared by the columns on a slide. More than
  `max_per_slide` (default 6) continue on extra slides, with the label column repeated and the title suffixed
  "(6–8 of 8)"; the contents page shows the slide range.
- **From SQL:** `shape: matrix` turns long rows into this shape, so the query never needs to know how many funds
  there are:

  ```yaml
  fund_comparison:
    query: |
      SELECT fund, 'Market value' AS statistic, market_value AS value, 'currency' AS kind FROM funds WHERE portfolio_id = :portfolio_id
      UNION ALL SELECT fund, 'Yield', yield, 'percent' FROM funds WHERE portfolio_id = :portfolio_id
    shape: matrix
    map: {column: fund, row: statistic, value: value, row_type: kind}
  ```

## 6b. Grouped tables with summary rows from SQL

One query can return the group headers' data, the detail rows, a subtotal per group and a grand total, each column
summarised its own way. The sample's "Funds by asset class" (see `SAMPLE_BINDINGS` in `otpl/sample.py`):

```sql
SELECT
  CASE WHEN GROUPING(asset_class) = 1 THEN 'total'
       WHEN GROUPING(fund) = 1 THEN 'subtotal' ELSE 'detail' END        AS rt,
  asset_class,
  CASE WHEN GROUPING(asset_class) = 1 THEN 'Total portfolio'
       WHEN GROUPING(fund) = 1 THEN 'Total ' || lower(asset_class) ELSE fund END AS fund,
  SUM(market_value)                                                      AS market_value,  -- summed
  ROUND(SUM(weight), 4)                                                  AS weight,        -- summed
  ROUND(SUM(duration * market_value)
        / SUM(CASE WHEN duration IS NOT NULL THEN market_value END), 2)  AS duration,      -- weighted average
  ROUND(AVG(yield), 4)                                                   AS yield          -- simple average
FROM funds WHERE portfolio_id = :portfolio_id
GROUP BY ROLLUP (asset_class, fund)
ORDER BY GROUPING(asset_class), MIN(class_sort), GROUPING(fund), SUM(market_value) DESC, fund
```

- `ROLLUP` adds a row per asset class (fund is NULL) and one for everything (both NULL); `GROUPING()` tells them apart
  and becomes the `row_type`, which picks the example row (bold subtotal, dark total).
- Each column picks its aggregate: `SUM` for amounts and weights, a market-value-weighted average for duration
  (`AVG(duration)` for a plain average), `AVG` for yield, `COUNT(*)`, `MIN`, `MAX`… `AVG` skips NULLs, so equity funds
  without a duration don't drag it down.
- The group header rows ("Equity", "Fixed income") come from the binding's `map.group_header: {by: asset_class}`,
  which inserts one whenever `asset_class` changes; the template's header row is merged across the table, so every
  copy spans it. A header is kept with the rows that follow it when the table continues on another slide.
- Works the same on Snowflake and Postgres (`GROUPING SETS` / `ROLLUP` are standard SQL); for databases without them,
  `UNION ALL` a detail query, a `GROUP BY asset_class` query and an ungrouped total.

## 7. Overflow and pagination

The engine measures every row with real font metrics before writing the file, then applies the table's `options.overflow` policy:

| Policy | Behaviour |
| --- | --- |
| `paginate` (default) | Spill onto continuation slides |
| `shrink` | Reduce fonts down to `min_font_pt`, then paginate if still too tall |
| `truncate` | Show what fits plus a "+ n more rows" row |
| `error` | Fail the render |
| `none` | Ignore (reported as a warning) |

Pagination options:

| Option | Default | Meaning |
| --- | --- | --- |
| `repeat_header` | `true` | Header row on every page |
| `keep_with_next` | `["group0", "group1"]` | Never end a page on these row types |
| `min_rows_last_page` | `3` | Orphan control (no lonely Total row) |
| `continuation_top_in` | same as page 1 | Move the table higher on continuation slides |
| `continuation_keep` | `[]` | Other slots to keep on continuation slides (the rest are removed) |
| `continuation_title` | `" (cont. {page}/{pages})"` | Title suffix |
| `max_bottom_in` | slide height − 0.5in | Lowest edge the table may reach |
| `safety_margin` | `0.04` | Spare height left for renderer differences |

**Text boxes:** `options.overflow` is `shrink` (down to `min_font_pt`), `truncate` (with "…") or `none`.

Only one table per slide can paginate; a second one on the same slide is truncated.

## 8. Rich text

A text slot accepts three forms, all styled with the template's font:

- **Plain:** `"Revenue grew 12%"`.
- **Markdown-lite:** `**bold**`, `_italic_`, `[text](url)`, `- bullets` (which use the template's indents), and line breaks. Bare emails and URLs become links unless the slot sets `autolink: false`.
- **Run list:** `[{"text": "12%", "bold": true}, {"text": "ops@acme.com", "link": "mailto:ops@acme.com"}]`.
  A run may also carry `color` and `highlight` (`#RRGGBB`, `#RGB`, `rgb(r,g,b)`, a CSS name like `red`, or a theme
  name like `accent2`), `size` (points), `font`, `strike`, `superscript` / `subscript`, `underline` and `style` (a
  style key).
- **Paragraphs with their own layout:** `{"paragraphs": [{"text": "Centred", "align": "center"},
  {"runs": [...], "numbered": true, "level": 1}]}`: `align` (left, center, right, justify), `bullet`, `numbered`,
  `level` (0-4).
- **HTML (a safe subset)**, so styled text can come straight from a database column: `b`/`strong`, `i`/`em`, `u`,
  `s`/`del`, `sup`/`sub`, `mark`, `a href` (http, https, mailto, tel only), `br`, `p`/`div`/`h1`-`h6` (with
  `text-align`), `ul`/`ol`/`li`, and `span`/`font` with `color`, `background-color`, `font-size` (pt or px),
  `font-family`, `font-weight`, `font-style`, `text-decoration`. Other tags are dropped and their text kept;
  `script` and `style` are dropped with their content. Nothing is executed.

How a string is read is the slot's `options.markup`: `auto` (default: HTML when it contains HTML tags, else
Markdown-lite), `html`, `markdown`, or `plain` (shown exactly as typed). In the app: the text box's sentence
"Styling in the data is …". Styling from the data is layered over the template's look: whatever the data doesn't set
(font, size, colour) stays as designed. A colour that isn't one is reported (`text_style` warning) and left as the
template has it. Shrink-to-fit still applies, so a size from the data can be scaled down to fit, never up.

## 9. Charts

```json
"revenue_trend": {
  "categories": ["Aug", "Sep", "Oct"],
  "series": [{"name": "Revenue", "values": [455, 490, 551], "style": "revenue"},
             {"name": "Target",  "values": [460, 480, 500], "style": "target"}],
  "number_format": "$#,##0\"k\"",
  "highlight": [{"category": "Oct", "style": "highlight"}]
}
```

- **Series styling:** `series_styles` in the manifest maps a style key to the template series whose formatting it copies (`{"revenue": 0, "target": 1}`).
- **Point highlights:** `highlight` colours one point using a style-map entry that has a `fill`.
- **XY charts:** series carry `points: [[x, y], ...]` instead of `values`.
- **Long-format SQL** (`month, series, value`): pivot it in the binding with `pivot: {index: month, columns: series, values: value}`.

## 10. Images

Send a data URI or base64: `"logo": "data:image/png;base64,..."`, or `{"data_uri": "...", "fit": "cover"}`. The `fit` options are `contain` (default), `cover` (crops to fill) and `stretch`. URLs are not fetched in the prototype.

## 11. Repeat and conditional slides

These go in the manifest's `slides` list, keyed by slide id:

```json
"slides": [
  {"slide_id": 258, "repeat": "regions"},           // one slide per item; tokens use {{item.name}}
  {"slide_id": 259, "include_if": "incidents.rows"}  // dropped when empty or false
]
```

On a repeated slide, a slot whose id matches a key in the item takes its data from that item (e.g. each region's own chart).

## 11a. Table of contents and page numbers

Slide numbers are only known once the deck is laid out: conditional slides drop out, repeated slides multiply and long tables spill onto continuation slides. So the engine fills these last, after pagination:

- **Sections:** give a template slide a section title (step 1 → Template settings → *Section (contents)*, or `"section"` in the manifest's `slides`). Every output slide made from it (repeats and continuation slides included) belongs to that section.
- **Contents table:** a table named `slot:toc` in PowerPoint, with a header row and one example row. The engine adds one row per section, in output order, using these placeholders in the example row's cells:
  - `{{.title}}`: the section title
  - `{{.page}}`: the first slide
  - `{{.pages}}`: "4" or "4–5"
  - `{{.last_page}}`: the last slide

  A section whose slides were all dropped doesn't appear.
- **Page numbers anywhere:** `{{slide.number}}`, `{{slide.count}}` and `{{slide.section}}` in any text, e.g. a footer "{{slide.number}} / {{slide.count}}". These are reserved: they're not part of the data contract and can't be sent in the payload.
- **A text box as PowerPoint's own page number:** in step 1 → *Edit text on the slides*, select a text box and choose
  **Make it a page number…** ("3", "Page 3", "3 of 12", "Page 3 of 12", "3 / 12"). The box becomes PowerPoint's
  slide-number field in its existing font, so PowerPoint keeps it right when slides are added or moved after the deck
  is made; the "of 12" part is `{{slide.count}}`, filled at render. A data component turned into a page number stops
  being filled from the data. API: template edit `{"op": "make_field", "slide_id", "shape_id", "field":
  "slide_number", "before": "Page ", "after": " of {{slide.count}}"}`. The analysis marks such boxes
  (`shapes[].field`: `slide_number` or `date`) and they're never treated as data.
- **The render report** lists the computed sections (`slots[type=toc].details.sections`).

In the sample, 24 transactions fill slides 4–5, so the contents read "Transactions 4–5" and every later section shifts by one. With no transactions the slide disappears and the contents close the gap. With 70 transactions they span four slides.

## 12. Getting data in

| Mode | How |
| --- | --- |
| **JSON (push)** | `POST /api/render` with `payload`; or `otpl render -p payload.json` |
| **Excel (push)** | Download the payload workbook (`/api/sample-payload?format=xlsx` or `otpl sample-payload --xlsx`). Fill sheet `fields` (path, value) and one sheet per table (`row_type`, columns…, `style`) and per chart. Upload it to `/api/payload/from-excel`. |
| **SQL bindings (pull)** | A YAML file with one SQL query per field and a `shape` (`value`, `row`, `rows`, `table`, `chart`). Run it with `/api/resolve` or `otpl render --bindings bindings.yaml --data data.xlsx --param client_id=GLOBEX`. In the prototype, each sheet of the uploaded workbook is a SQL table (DuckDB). Production points `source` at Snowflake or Postgres (`type: sqlalchemy, url_env: SNOWFLAKE_URL`) with the same queries. |

Always check first with `POST /api/validate`. It runs a full render in memory and returns only the report: contract errors, missing tokens, unknown styles, overflow decisions and the page plan.

## 12a. Production run (one deck per client)

The Render step's **Production run** panel mocks what a scheduler does in production. An **Excel file stands in for the warehouse**: each sheet is a SQL table.

1. **Data file:** upload one, or use the one loaded with the sample. The sample's has two portfolios.
2. **Parameter and values:** the app finds the `:parameters` your SQL bindings use (e.g. `:portfolio_id`) and lists their values from the data file. It prefers a "master" sheet where each value appears once, and labels values with that sheet's `name` column.
3. **Run:** tick the clients to run. For each one the bindings pull its data, the payload is checked against the contract, and a deck is rendered and validated.
4. **Results:** a table per client shows status, slides, rows pulled per table and notes (e.g. "32 rows over 3 slides").
   - **Preview** shows any deck in the browser.
   - **Download all (.zip)** gets every deck plus `report.json`.
   - Decks with errors go in a `failed/` folder, the way a scheduler would hold them back.

API: `POST /api/batch/plan` (bindings + data file → parameters and values) and `POST /api/batch` (template, manifest, bindings, data file, `param`, `values` → per-run results and the zip). Up to 50 decks per run. On Vercel a zip too big to return inline goes through the Blob store. In code: `otpl.batch.discover_params` and `otpl.batch.batch_render`.

## 12a2. Parameters (configured → looked up → computed)
Before any query runs, the run's configured values (portfolio, report date, frequency) become every parameter the
report needs: some **looked up** (the benchmark in force on the report date, from a table), some **computed** by a
formula (`PRIOR_PERIOD_END(as_of, frequency)`: Sep 30 monthly gives Aug 31). Each goes into the SQL as `:name`,
into the report as a field (`period.end: {param: as_of}`), or both. **Data → Parameters** shows the whole flow
read-only, with "Try with" for another configuration. Rules, functions and how to add them: `docs/PARAMETERS.md`.

## 12a3. Data journey (the whole pipeline, traced)
**Data → Data journey** (the first tab when there are SQL bindings) shows how a run produces the report's data:
**1 run settings** → **2 enrichment** (parameters looked up or computed, one column per round: the benchmark from the
portfolio, then the benchmark's name from the benchmark) → **3 queries** (SQL with the parameters as `:name`) →
**4 report data** (the JSON, each field marked by where it comes from) → **5 render**. Click any card to trace it
from the run settings into the JSON; change a run setting to see another run; **Render this run** runs the same
pipeline for real (`POST /api/run`). The Data tabs are grouped: *where the values come from* (Data journey,
Parameters, Field by field, SQL bindings) and *the values going into the report* (Form, JSON, Excel workbook: see
or change them before rendering). Spec: `docs/PARAMETERS.md`; API: `POST /api/journey` (dry run), `POST /api/run`.

**How query columns meet the data contract.** The template's names are the contract (a text box's `{{period.end}}`,
a table widget's "Name in the data"), and the data must provide them: each query column fills the contract field of
the same name. The Data journey's **Data contract** column says, for every field, which column fills it ("← income of
summary · same name") or that none does ("⚠ no column 'income' in the summary query"): a configuration issue, fixed
with the **Fill from** dropdown (it writes a `map:` into the bindings). Click a query to see each of its columns and
the field it fills; **On the slides** lists the widgets that show each field.

## 12a4. Data journey prototypes 1, 2, 3 (for review: the journey as a graph of steps)
Three ways to show and build the same thing, under **Data → Prototypes to review**. In all three every value is a
**step**: given by the run (✎ input), looked up with SQL (⛁ query: a lookup that returns one value and a query that
fills a table are the same kind of step), or worked out (ƒ formula). A step reads other steps by name (`:as_of` in
SQL, `as_of` in a formula), so the steps form a graph, and the **layers** follow from it: inputs are layer 0, a
step is one layer after the latest step it reads. A step doesn't have to reach the data contract: `benchmark_id`
exists only to feed `benchmark_name` and the returns query.
- **1 · graph**: every step on one canvas, laid out in layers, lines for "reads" and "fills"; flip it to put the
  contract on the left. **+** on a step: look something up with it, work something out from it, show it in the report.
- **2 · work backwards**: start from a contract field and its chain opens step by step back to the inputs ("benchmark_name
  needs benchmark_id"; "benchmark_id needs portfolio_id and as_of"). Filters: needs attention, steps not in the report.
- **3 · recipe**: the steps as a list in the order a run works them out, a map of the graph beside it, and a **to do**
  list of what the system found (a name nothing gives, a field with no source, a name that doesn't match) with fixes.

**Adding a step, and what the system offers.** A name a step reads that nothing gives (`:benchmark_id`) shows as a
dashed "?" step; **Define…** offers ready-made ways, best first: a lookup in a table of the data source that has that
column, keyed on the steps the run already has and, for an effective-dated table, in force on `as_of`; then "the run
gives it" or a formula. A contract field with no source is offered, best first: a step of the same name, a column a
query already returns, a new lookup of a matching column, a new input. Saving a step that reads another undefined name
asks for that one next. Steps are written to the bindings' `params:` (`POST /api/bindings/param`); a step shown in
the report gets `{param: name}` (`POST /api/bindings/map`). `POST /api/journey` now also returns `catalog` (the
tables a query can read, with their columns, and the formula functions) and each step's `definition`.

## 12b. Rules → data (data map, the "Field by field" tab)

The Data step's **Field by field** tab (`POST /api/datamap`) lists every field of the contract with where it's used in
the template, the rule that supplies it (a SQL binding, a column of a group binding such as `client` → `client.name`,
a fixed `value:`, a `template:` pattern, or typed in the form) and what that rule returns for the test parameters
against the data file. Each binding runs on its own, so a broken query is reported on its field and the others still
run. The output payload (rules over typed values) is validated and can be used, downloaded, or rendered into a deck.
Rules are changed per field (`POST /api/bindings/field` with `set: {query}`, `set: {value}` or `remove`); in the YAML,
`fields:` are the rules and `params:` only test values.

## 12c. What each field is for (field metadata)

Every field of the contract, and every table column, has a **description**, a **data type** (text, number, amount,
percentage, date, yes/no, formatted text, table, chart, picture, list), **how to send it** in the JSON (e.g. a
percentage is the ratio 0.123, a date is "2026-09-30"), an **example**, **notes** (owner, source system, who else uses
it) and a **reviewed** tick.

- **Suggested by the app** from the template on every call (`otpl/fieldinfo.py`): types from the placeholder's format
  (`|currency`, `|pct`, `|date`) or the name (`*_date`, `weight`, `market_value`), descriptions from the names
  ("Summary QTD return", "Weight, a column of the holdings table"), examples from this month's data. Suggestions are
  marked *suggested* until a person edits or ticks them; nothing goes stale, because only edits are stored.
- **Edited** in 2 · Data → Field by field → *about…* (tables show their JSON shape and a row per column), stored in
  `manifest.fields` (manifest op `set_field`). Renaming a placeholder or a table carries its metadata along, and so
  does re-uploading the deck.
- **Impact:** the editor lists what depends on the field: where it's shown, its format, conditional formatting rules
  and merges that use the column, slides that only appear (or repeat) because of it, whether a deck can be made
  without it.
- **Data engineers** get it in the contract: `POST /api/contract` returns `fields`, and the JSON Schema carries
  `description` (with how to send it), `examples`, `format: date`, `x-otpl-type` and `x-otpl-notes` (annotations
  only: validation is unchanged). *Show data contract* lists it and downloads a **data dictionary (.csv)**.
  `POST /api/fields` returns it for any manifest (with examples from a payload).

**Dates and quarters (formatter `date`):** strftime codes plus quarter codes: `%Q` → 2, `%K` → Second, `%k` → second,
`%O` → 2nd. One date (`2026-06-30`) shows as `Q%Q %Y` → Q2 2026, `%K quarter %Y` → Second quarter 2026, `%B` → June,
`%Y` → 2026. Making a placeholder from "Second quarter 2026", "Q2 2026", "2026 Q2", "2Q 2026" or "2nd quarter 2026"
stores the quarter's last day and keeps the wording; "Jun 2026" / "June 2026" store the month's first day. The
placeholder popover suggests an existing date in the same quarter/month (e.g. `period.end`) to reuse.

## 12h. Header & footer (one definition, per-slide opt-out)

Decided after a design debate (detect-what's-there vs a copied component): **one definition, stored in the manifest,
written into the PowerPoint file with PowerPoint's own placeholders.**

- **The definition** (`manifest.header_footer`): footer text, date, page-number style (3 · 3 / 10 · 3 of 10 · Page 3 ·
  Page 3 of 10), header text; any of them may hold `{{placeholders}}`. **Per-slide opt-out**: `slides[].header_footer`
  (the cover, a divider). Template settings → **Header & footer**: sentences plus a row of slide toggles.
- **Applied as a template edit** (`header_footer` op, `apply_header_footer`): every opted-in slide gets the footer,
  date and slide-number placeholders (and a header box: slides have no header placeholder), each copied from one
  reference with a fixed position, so they're identical everywhere; opted-out slides lose them. The .pptx shows
  exactly what's rendered, and designers can still restyle it in PowerPoint (then "make them all match again").
- **Page numbers** use PowerPoint's slide-number field; "of N" is `{{slide.count}}` after pagination; continuation and
  repeated slides inherit from their slide; **new slides** (e.g. "+ Add component" on a new slide) get the header &
  footer automatically.
- **Existing decks**: the analyzer (`scan`) finds footers wherever they are (footer/date/slide-number placeholders,
  master and layout text, text repeated along the edges) and **"Use these as the deck's header & footer"** adopts them
  (their shapes keep position and style; slides without them are opted out). Typed words in the footer or header can
  become **references** (one placeholder with a fixed-value rule). Master/layout text can be referenced too; its
  tokens are filled once per deck.
- **Drift check**: on every re-analysis (e.g. after re-uploading an edited deck) slides that differ from the
  definition are listed ("slide 4: no footer") with **Make them all match again**.

## 12g. Data catalog (what a data point change touches)

**▦ Data catalog** (sidebar) answers "this column is changing: which templates, reports and components does it
touch?". Look up by **data model column** (`holdings.market_value`) or **report field** (`holdings[].market_value`):

- **Columns → fields:** from the SQL rules, parsed with sqlglot (`otpl/lineage.py`: aliases, expressions such as
  `SUM(a) / b`, UNION branches, CTEs and subqueries, `SELECT *` followed to the base table), and from what people
  record per field under *about… → Comes from* (`manifest.fields[path].source`), for data that arrives by upload or a
  payload your data layer sends. *Record them with the template* stores the SQL-derived sources in the manifest, so
  they're versioned with the template and known in the library without the rules.
- **Fields → templates → components** (`otpl/catalog.py`): every live (channel) version and the latest draft of each
  library template, plus the template open in the editor. Each use says slide, component and how: shown
  (placeholder, table column, component), formatted, highlighting rule, merge, repeated column heading, slide condition
  or repetition; with an impact level: *breaks a report* (shown where required), *shown*, *changes slides*, *changes
  the look*.
- Fields with no known source are listed so they can be filled in. Download as CSV (one line per use).

API: `POST /api/catalog` {manifest?, analysis?, bindings?, name?} (`?format=csv`); `POST /api/fields` takes
`bindings` to suggest each field's source.

## 12f. Component menu

**+ Add component** in the slide editor adds ready-made tables, charts, KPI tiles and text blocks (35, common in
financial reports) to a slide of your deck, styled from its theme. See `docs/adding-components.md`.

## 12e. How each kind of row looks

A table's settings show **How each kind of row looks**: header, detail, group, subtotal and total rows with a preview
built from their example row in PowerPoint (fill, text colour, bold/italic, font; the analysis returns these as
`row_looks` per table, with the deck's `theme_colors`). **Restyle** adds a style named after the row type to the
table's style map (fill, text colour, B/I/U), layered on top of the example row in every deck; **reset to PowerPoint**
removes it. A shared style with that name applies too (marked *shared*). Precedence, later wins: example row →
row-type style → conditional formatting → style keys sent in the data. Fonts, sizes and borders stay in PowerPoint.

## 12d. Optional vs required

A **required** component or placeholder with no data is an error: the render report isn't ok. An **optional** one is
cleared so nothing from the template shows through: a table keeps only its header row (or is removed if it has none),
a text box is emptied (keeping its font size), a chart or picture is removed, and an optional `{{placeholder}}` is
left blank. The report notes each as info (`slot_absent`, `optional_token_blank`). Before, an optional table kept its
example rows with raw `{{.field}}` tokens. The UI explains this on hover wherever "optional" appears.

**A set text instead of empty.** A text box or `{{placeholder}}` can show a text of your choice (such as "n/a" or
"No commentary this quarter") when the data has no value for it: the key is absent, null or an empty string. Text
box: the slot's `missing_text` (it must be optional), or the sentence "When there's no text, the deck shows this text
instead: …". Placeholder: the manifest's `token_defaults` (`{"client.name": "n/a"}`; a placeholder with a set text is
optional), the manifest edit `{"op": "set_token_default", "path": "client.name", "text": "n/a"}` (`null` removes it),
or step 2 → Form → *Data contract*, where each placeholder and text box has *required / optional, empty / optional,
shows…*. The report notes `slot_default_text` and `token_default_used` as info. The set text is shown as written (a
text box reads it like any other text, so it may hold Markdown or HTML). A `|default:...` written in the template
itself still works; the setting here doesn't need PowerPoint. Table cells already fall back to empty for a missing
column, as before.

## 13. Template changes and regression

- **Re-upload a changed deck:** `POST /api/analyze` with `base_manifest`, or `otpl analyze new.pptx --base old.json`. Slots are matched to the old version by name or position, and their settings are carried over. The response lists matched, new, missing and renamed slots.
- **Regression report:** `POST /api/diff`, or `otpl diff --base-template … --cand-template … -p payload.json -o report.html`. It shows:
  - the contract diff (none / additive / breaking)
  - whether the payload still validates
  - the layout diff (pages, rows, geometry), which is the gate
  - a pixel diff for review (needs LibreOffice)
- **Saved versions:** the template library (§13b) keeps every version and gates publishing on this regression.

## 13b. Template library: versions, golden payloads, publishing

Saved templates live in the library (UI step **6 · Library**, or `/api/templates/...`). Locally it needs nothing; hosted it needs a Postgres database (see §14).

1. **Save:** "Save as new template" stores the .pptx (once, by its hash) and your manifest as **draft v1**.
2. **Add golden payloads:** saved test data, e.g. last month's real payload and an edge case. "Add the current payload" saves what's loaded in step 2.
3. **Run the regression:** every golden payload is rendered with the draft and its parent version, and compared on four things:
   - contract changes
   - whether the payload still validates
   - layout changes (pages, rows, geometry)
   - Open XML validity
   The verdict is **pass**, **review** (e.g. a renamed slot or layout changes) or **fail**.
4. **Publish:** freezes the version and points the `published` channel at it.
   - **pass** publishes directly.
   - **review** needs "I reviewed the changes" (`approve_review: true`).
   - **fail** always blocks.
   Any later edit to the draft or the golden set makes the run stale, so you run it again.
5. **Change it later:**
   - **Open in editor** loads any version into steps 1–4.
   - Then use **Save edits to draft vN**, or **Save edits as a new draft** for a published version.
   - Uploading a new .pptx before saving re-matches the slots against the base version, carries every setting over, and records renamed shapes as **migrations**, so old payloads and bindings keep working.
6. **Roll out:**
   - Channels point at versions. "Make published" on an older version is a rollback.
   - A client can follow a channel or be pinned to one version.
   - Renders through the library (`POST /api/templates/{slug}/render`) use explicit version > client pin > channel, and record the version and payload hash.

Edits over the API can be small ops instead of a whole manifest (`POST …/versions/{v}/ops`). Each is validated immediately, and slots are addressed by id:

```json
{"ops": [
  {"op": "set", "slot": "sales_table", "path": "options.min_rows_last_page", "value": 4},
  {"op": "add_rule", "slot": "sales_table", "rule": {"when": "revenue < 0", "cell": "revenue", "style": "negative"}},
  {"op": "set_merge", "slot": "sales_table", "merge": {"columns": ["region"]}},
  {"op": "rename_slot", "from": "rev_chart", "to": "revenue_chart"}
]}
```

Other ops: `unset`, `remove_rule`, `set_style` / `remove_style` (global, or a table's own with `slot`), `set_slide` (repeat / include_if). Locators can't be edited: a slot moves to another shape only through a new template file.

## 13a. Validating output without LibreOffice

The check that matters most, "will PowerPoint open this without a repair prompt?", needs no renderer. Every render can validate the package against the Open XML schemas and semantic rules, the same checks as Microsoft's Open XML SDK `OpenXmlValidator`, using the pure-Python [openxml-audit](https://github.com/BramAlkema/openxml-audit).

- **API:** `/api/validate` and `/api/render` always run it, including on Vercel. The report gets `ooxml_validation` (`valid`, `errors[]` with part, XPath and message), plus an `ooxml_invalid` warning when something fails.
- **CLI:** `otpl render` / `otpl validate` run it by default; pass `--no-validate-ooxml` to skip it.
- **Regression:** `otpl diff` / `/api/diff` fail a candidate template whose output doesn't validate.
- **CI:** cross-checks the sample decks with Microsoft's own validator (`tools/ooxml-validate`, .NET). This catches any drift between openxml-audit and the official SDK. It has already found one: openxml-audit 0.8.0 checks only the lower bound of chart axis ids, while the SDK also enforces the 2,147,483,647 maximum.
- **Python:** `otpl.qa.ooxml_validate(pptx_bytes)`.
- **Cost:** about 0.3–0.5 s per deck.

What it doesn't do: it doesn't render, so it can't confirm text fits visually. Pagination uses the font-metric estimator either way. LibreOffice remains optional, for render QA and pixel diffs locally and in CI.

## 14. Large files and blob storage

Vercel functions accept about 4.5 MB per request. Without a blob store, files up to **4 MB** work directly. With one connected:

- the browser uploads files up to 30 MB (`OTPL_MAX_UPLOAD_MB`) straight to the store, and the API reads them by pathname (`<field>_blob` form fields)
- rendered decks too big to return inline are written back to the store and streamed from `/api/blob/download`
- a daily cron (`/api/blob/cleanup`, 07:00 UTC) deletes everything under `uploads/` and `outputs/` older than 24 hours

### What uses the store, and what each use costs

Blob bills **advanced operations** (writes and lists; 2,000 a month on Hobby), **simple operations** (reads;
10,000) and storage. The app keeps them low:

| Use | Folder | When | Operations |
| --- | --- | --- | --- |
| Large uploads | `uploads/` | Only for a file over ~4.3 MB, once per file per browser session | 1 write, 1 read per request that needs it |
| Large outputs | `outputs/` | Only for a deck or PDF too big to return inline (over ~3 MB) | 1 write, 1 read |
| Library files | `templates/` | Saving a version with a new file; an identical file is not written again | 1 write; a download streams it where it is (1 read), never copies it |
| Uploaded fonts | `fonts/` | A server instance lists them before the first layout, then at most every 15 minutes (`OTPL_FONT_SYNC_SECONDS`). Calls made while typing (format, journey, bindings) never list | 1 list per instance per 15 min of layout work, plus 1 read per font the first time |
| Cleanup cron | `uploads/`, `outputs/` | Daily | 2 lists, plus the deletes |

To stop using the store without disconnecting it, set `OTPL_BLOB=off` and redeploy. Uploads are then limited to
about 4 MB, large decks can't be returned, and the hosted library and font upload have nowhere to keep files.

### Choosing a free store for the prototype

| Option | Free allowance | Works with this code today? | Good to know |
| --- | --- | --- | --- |
| **Vercel Blob (recommended)** | Hobby: 1 GB stored, 10,000 simple ops (reads) and 2,000 advanced ops (uploads, lists) per month, 10 GB transfer | **Yes**: no code change | If a Hobby account goes over the limits, Blob is blocked for up to 30 days instead of being billed. The 24-hour cleanup keeps storage tiny. |
| Cloudflare R2 | 10 GB, 1M writes, 10M reads per month, no egress fees | No: needs an S3-style adapter in `blobstore.py` and a different browser upload | Signup may ask for a card even within the free tier |
| Supabase Storage | 1 GB, 50 MB max per file | No: needs an adapter | Free projects pause after a week of inactivity. Attractive if you also use Supabase Postgres for persistence. |

For a short-lived prototype that needs little space, **Vercel Blob** is the pick: it's free on Hobby, the code already supports it, it lives in the same dashboard as the deployment, and deleting it later is one click.

**Steps (about 2 minutes):**

1. Vercel dashboard → project **msofficereport-prototype** → **Storage** → **Create** → **Blob**.
2. Name it (e.g. `otpl-prototype`), choose **Private** access, and create it.
3. **Connect** it to the project for Production (and Preview if you test preview deployments). New stores add `BLOB_STORE_ID` and authenticate with Vercel's OIDC token, with no secret to copy; older stores add `BLOB_READ_WRITE_TOKEN`. The app supports both, and `/api/health` reports which one it found (`blob_mode`).
4. **Redeploy** (environment variables apply to new deployments only).
5. Optional: add a `CRON_SECRET` environment variable so only Vercel's cron can call `/api/blob/cleanup`.
6. Check: `/api/health` shows `"blob": true`, then upload a file over 4 MB in the UI. It should go through the store instead of failing.

**When you're done:** Storage → the store → Settings → **Delete store**. The app falls back to the 4 MB direct path automatically.

### Database for the template library

The library (§13b) stores its metadata in Postgres when hosted. Template files go to the Blob store under `templates/`, which the 24-hour cleanup never touches, so library files count against the 1 GB permanently. Each distinct .pptx is stored once.

1. Vercel dashboard → project → **Storage** → **Create** → **Neon** (or **Supabase**) → free plan → connect to the project. This sets `DATABASE_URL` / `POSTGRES_URL`. `OTPL_DATABASE_URL` overrides both.
2. Redeploy. `/api/health` should show `"library": "postgres"`, and the tables are created on first use.
3. Use the provider's **pooled** connection string. Each Vercel invocation is short-lived, so the app opens no pool of its own.

Locally, nothing is needed: the library uses SQLite at `.otpl/library.db` and files under `.otpl/objects/`.

## 14a. Where to start: one client, one report, or every report
**Home** asks what you are changing. The same places are at the top of the menu on every screen:

| You want to | Go to | Usually |
|---|---|---|
| Set up a client, or change what one gets | **Clients** (also: "They sent a sample") | Client onboarding, account managers |
| Change a report for everyone who gets it, see who that is, or add a report from a PowerPoint | **Reports** | Report builders |
| Change a cover or disclosure everywhere | **Shared pages** | Compliance, brand |

**Load the sample deck** is there to look around. A report's own steps (Overview, Template, Data, Render, Release, Compare
versions) are in the menu only while a report is open.

## 14b. The two paths: a client, and a report
Both have five steps and look alike. A client's changes less: which reports, their settings and pages, never the report itself.
- **Their settings (step 2 of a client's path):** a report's parameters are the same for everyone; the values are the client's.
  On the left: portfolio, benchmark, report date, region, client type, what they invest in. On the right: the pages of their reports, with the ones
  that use the setting you point at. **Choose another benchmark** (or how often a report comes) and the pages that change say what changes ("11 figures",
  "24 rows, was 11"); the others stay grey. **See … before and after** shows the slides side by side. Nothing is kept until **Keep for …**; **Put it back** undoes it.
  API: `POST /api/clients/{id}/settings`.
- **The data journey follows the client:** opened for a client (**See every step of …**, or **Preview for** in the bar), it runs with their settings
  and says so. Values tried there can be kept for them too.
- **Who gets a report (Reports):** no client and no open deck needed. Pick one of the reports (each shows how many clients get it) to see
  who they are: how many, by client type and region (click one to narrow the list), and a searchable list with what
  else each client gets. **See their deck** opens the report with that client's data. **Set it up for another client**
  continues with that client, with the report ticked. Also from an open report (its client count).
- **They sent a sample (Clients):** add the PowerPoint a client sent (or try a made-up one). **The first decision** comes
  first: is one of our reports close enough, or is this a custom report? Then each page
  that isn't a clear match is shown beside the closest of our pages, with the columns both show and the ones not found on ours. For each: **Use ours**, **Use
  theirs** or **Leave out**. The clear matches are settled for you and can be changed. Any of our
  pages can be picked, not only the closest. Cover, contents and disclosures are set aside, because the shared ones are
  used. Then it says what to make: the standard report (pages they didn't ask for are switched off, tick
  one to keep it), the standard report with inserts, or a custom report with our cover, contents and disclosures, with what to add and build, and
  the data the client is missing. API: `/api/requests/compare`, `suggest`, `reports/{slug}`, `samples`.
- **Putting a custom report together:** after the comparison, **Put their report together** lists the pages in the order of the
  client's file. Ours come with their data. For each table, chart, text or picture on theirs, choose what fills it, as for an insert. Give the report a
  name and choose **Open their report**: it has our shared cover, contents and disclosures, and everything else in it can be edited. A part still
  without data can be connected later on 2 · Data; the client's deck is held back until then. Then **Start sending it**: the client is already chosen.
  **Add one of our slides** puts in a slide the client didn't send: choose it, then the page it comes after. Without a sample, **Make a custom report
  from our slides** starts with only those. Each is a copy: later changes to our slide don't reach it.
  Pages from their file need to be the same size as ours (widescreen). API: `/api/requests/assemble`.
- **Pages switched off for a client:** a client can get a standard report without some of its pages and still be on the
  standard report. Switch pages off when you choose their reports, in the list of who gets a report, or in the bar at the
  top of an open report (**Change pages**). Cover, contents and disclosures always stay. Data only that page needs is no
  longer asked for, contents and page numbers adjust, and a disclosure that was only about that page goes too. The list of
  who gets a report shows and filters them. **4 · Release** says how many clients have which pages off, tests them
  apart, and says that a newly added page reaches them.
- **Inserts:** a page or two of a client's own in a standard report. They come from the client's file (through the
  comparison) or from another of our reports (**Insert a page from another report**, same places as switching pages off).
  Choose which page each comes after. Our pages stay ours and keep getting our changes; the insert is theirs alone. It gets
  the report's footer, page number and contents line, and any disclosure it needs. A page from our reports comes with its
  data. A page from their file is filled from our data too: for each table, chart or text box the app looks for the closest
  data we have, matches it column by column and shows the first row for that client. Confirm it, choose something else, leave a
  column blank, pick only some rows, or say that a part stays as typed or comes off the page. Until each part is decided, only
  that client's deck is held back. Values are written the way theirs were ($, %, dates), with thousands and millions in full. **4 · Release** lists who has inserts and which need a look.
- **An open report (Overview):** what is in it, the data it needs, where each field comes from and what each client sets, a check for one client, release.
- **A client:** reports from the inventory, recommended by how much of each the client's data fills and
  which similar clients receive it; then their settings, the data gaps, their deck, and the start.

**Other ways to see this, being tried out** (at the bottom of either path):
- **Step by step** (the default): the five steps, each with the screen that does the work.
- **Connection map:** slides or reports → the mapping file → data sources. Red lines show what's missing
  for the chosen client; "Only what's missing" is on by default. Point at a box to trace it, click to keep the
  trace.
- **Assistant plan:** type what you need ("Set up quarterly reporting for Fabrikam Charitable Trust", "Why
  isn't Contoso Pension Fund's performance review ready?", "What does this report need?"). Simple rules read it
  today. The plan lists tasks with an owner (You, Assistant, Data team); nothing changes until you approve.

The inventory has six standard packs (fixed income, equity, accounting, sustainability, cash management, regulatory; `otpl/packs.py`) and six smaller
reports. They and the clients are demo data generated in code (`otpl/inventory.py`); assigning is not saved yet. The
review behind them is in `docs/UX-REVIEW.md`.

## 14c. Shared pages, effective dates and releases
**Shared things are changed in one place. Everything else in your report is yours.** Covers and disclosures are kept
once (**Shared pages**, left menu) and put into each deck when it runs. They sit in a marked place in the report and
can't be edited there; the contents page is made from the report's sections.

- **Which cover, which disclosures:** a report chooses a cover design (or keeps its own). Disclosures choose
  themselves by rule: the client's region, type and holdings, what the report shows, or named clients. "See which and
  why" gives the reason for each. A client who needs extra wording gets an additional disclosure, not an edited copy.
- **Effective date:** an approved change starts on its date, not on the next run. The date that counts is the day the
  deck goes out. Until then it can be taken back. Withdrawing a page has a date too.
- **Trying it ahead:** clients who would see the same thing form one group; one test deck per group covers them all
  (a change for 1,600 clients needs about 20 decks). Test decks are stamped "do not send". Approval opens only after a
  passing test of exactly that wording, audience and date.
- **Missing client details:** if a rule needs a detail nobody filled in, that client's deck is held back and listed by
  name. It never goes out without the statement by accident, and it doesn't hold up other clients.
- **Uploading a deck:** the app recognises its cover and disclosures, offers the shared ones, turns the typed client
  name and date into placeholders, and points out any paragraph the shared disclosures don't have ("Keep it" drafts it).
- **Two workspaces** (switch at the top): *My workspace* is yours and starts empty; *Demo firm* is made up and all set up, with clients who get one report or many, standard and custom.
  Nothing crosses between them. Both are filled from the same **Data store** (left menu, to browse its tables).
- **Bring in a report:** upload a finished PowerPoint in your workspace. The app finds whose figures it shows and recognises each table and chart by them, whatever its headings; typed names, dates and
  figures become placeholders, and a typed contents table makes itself. You confirm, and choose for what the data store doesn't have. Then preview it for another client and release it.
- **Practice reports:** three to download on Home and upload as if a client had sent them. In the demo firm, **Reports** has a *Download* beside each custom report for the same purpose.
- **A client with many portfolios:** the first step is a grid, portfolios down the side and reports across the top. Each portfolio starts with the reports usual for
  its kind; tick or clear any of them. Every ticked pair says whether its deck is ready or what is missing. Then: a benchmark for the portfolio that has none, a page
  left out where there is no data (or a request to copy for the data team), a few decks to check that stand for the rest, all the decks in one download, and one start date.
  A deck that isn't complete is held back; the others go out. Try it with *Litware Insurance Group* under **Clients**.
- **Disclaimers at the front, the back or both:** they are found by what they say, wherever they are; an executive summary on page 2 stays a normal
  page. The shared disclosures go on one of those pages, and **Where** moves them to the front or the back. Any other page of legal wording is listed as
  *Only in this report*: it stays as typed, can be taken out, and can't be switched off for one client.
- **4 · Release:** who gets the report, try it on their decks, start date. A change to a standard report goes to
  everyone (optionally a few clients first) or to some clients, who then get a custom report of their own.
- **The cover of a report** (Template, Shared pages, **Change**): one of the *shared covers*, which Brand keeps up to date for every report that uses them,
  or *this report's own*, which is only in this report. To make your own, design it in PowerPoint on one slide and **Upload a slide**: you see how it will
  look, choose for each line whether it is the same for everyone or shows the client's name, the portfolio's name or the period's date
  (likely ones are suggested), then **Use this cover**. After that, edit it like any other slide, or go back to a shared one at any time. Pictures, colours and fonts from
  the file's own layout and theme come along. A slide of the same shape is scaled to the report's size; tables, charts and SmartArt must be pasted as a picture.
  API: `POST /api/shared/cover/read`, then `/api/template/edit` with an `own_cover` op.
- **Onboarding a client** (Clients): "Their settings" shows the disclosures they get and why.

API: `/api/shared`, `/api/shared/change`, `resolve`, `impact`, `reach`, `count`, `try`, `detect`, `page`;
`/api/clients`, `/api/estate`, `/api/reports/usage` and `/api/reports/clients` (who gets a report; made-up clients). Renders take `shared` = `{client, on, trial, doc, report, details}`; a client's `off` = `{report: [slide ids]}`. Limits: §16.

## 15. Interfaces: UI, CLI, API

**UI:** `/` on the deployment, or `uvicorn app:app --reload` locally. The steps are Template → Data → Render → Compare.

**Slide previews:** the Template step shows your uploaded deck, the Data step a live preview, and the Render step the output deck.
- **How it works (high fidelity):** when the server has a layout renderer, `POST /api/preview/pdf` lays the deck out with LibreOffice (a local `soffice`, or a [Gotenberg](https://github.com/gotenberg/gotenberg) service, MIT, set with `OTPL_GOTENBERG_URL`) and the browser draws the PDF pages with [pdf.js](https://github.com/mozilla/pdf.js) (Apache-2.0). Fonts, line breaks and charts then match PowerPoint closely. `/api/health` reports `renderer`; `GET /api/preview/check` lays out a test slide and reports ok / seconds / error. Setup (Cloud Run free tier, Gotenberg basic auth via `OTPL_GOTENBERG_USER` / `OTPL_GOTENBERG_PASSWORD`): `docs/rendering.md`.
- **Fallback:** without a renderer (plain Vercel), slides are drawn in the browser with [PptxViewJS](https://github.com/gptsci/pptxviewjs) (MIT, canvas, charts via Chart.js). Nothing is sent anywhere, but it's approximate. The caption under a slide says which one drew it.
- **Placeholders / Sample values / Final output:** the Template step shows placeholder names (`‹name›`, dotted underline, in the run's own style), sample values, or the real engine output (`/api/render`), slide for slide with "from template slide N · edit".
- **Size:** Small / Medium / Large switches the grid. Click a slide (or **⤢ full size**) for a full-screen view: ← → move between slides, Esc closes, and "component boxes" toggles the overlay.
- **Template step:** the component boxes sit on top of the rendered slides; click one to edit that slot. **Wireframe** shows the analyzer's raw view of every shape, including static ones.
- **Accuracy:** the browser fallback is approximate (fonts, line breaks and chart styling can differ); the LibreOffice layout is close but still not PowerPoint itself. Package validity is covered by §13a, and exact rendering by LibreOffice locally or in CI.

**Natural-language settings (two options):**
- **A. Describe it (AI):** `POST /api/assist` {manifest, request, slot?, payload?} -> {summary, changes: [{explain, op, kind, ok, error?}], questions}. Claude (`otpl/assist.py`, structured JSON output) turns "show negative amounts in red and bold the totals" into `manifest_ops` operations plus template `set_format` edits; every op is validated (one repair round if invalid) and nothing is applied until the user ticks and applies them (`POST /api/manifest/ops`, `/api/template/edit`), so Undo works. Needs `ANTHROPIC_API_KEY` on the server; `/api/health` reports `assistant`, and the AI box only appears when it is set. Only the settings and up to 4 sample rows of the focused table are sent.
- **B. Sentences (rules-based, no AI):** with Developer view off, table, text and slide settings are written as sentences with the choices inline ("If the rows don't fit on the slide, [continue on new slides], keeping at least [3] rows on the last slide…"; "[Merge] repeated values in [asset_class] (but only within each [region])"; "Slide 4 is listed in the contents as [Trades], appears [only when there's data in] [transactions.rows]"). Same manifest fields as the forms; Developer view shows the forms and JSON.

**Data step:**
- **Form** (default) is generated from the contract:
  - inputs for values, with format hints ("0.124 = 12.4%")
  - text areas for rich text
  - grids for tables (row type, columns, style key) and charts (categories × series, series style, highlight)
  - cards for repeated slides
- **Spreadsheet round-trip:** grids accept **Paste from Excel** (a tab-separated block with a header row; headers are matched to columns, and a `row_type` column sets group/subtotal/total rows). **Copy as spreadsheet** goes the other way.
- **Live preview:** re-renders about 0.9 s after the last edit and lists what needs fixing.
- **Data shape:** the contract as a table. Rename a slot (the loaded data follows; saved through the library, the rename becomes a migration) or toggle required/optional. New fields and columns come from the template: add the `{{placeholder}}` in PowerPoint and upload the deck again.
- **Re-uploading a deck** in step 1 re-matches it against the current manifest (`/api/analyze` with `base_manifest`), so every setting carries over and renamed slots keep their data.
- **JSON**, **Excel workbook** and **SQL bindings** tabs are unchanged.

**For business users:** [`GUIDE.md`](GUIDE.md) is a plain-language walkthrough with screenshots.

**Branding:** the look is a neutral, finance-style palette: near-black header, white and cool-grey surfaces, black primary buttons, one blue accent. To rebrand:
- **Colours:** change the CSS variables at the top of `web/src/styles.css` (`--primary`, `--header-bg`, `--accent`, …). Components only use those variables.
- **Name, tagline and mark:** change `web/src/brand.tsx`.
- **Then:** `npm run build` and commit `public/`.

**CLI:**

```bash
otpl sample -o sample/
otpl analyze deck.pptx -o manifest.json
otpl contract manifest.json
otpl sample-payload manifest.json --xlsx payload.xlsx
otpl render -t sample/template_v1.pptx -m sample/manifest.json -p sample/payload.json -o out.pptx --qa
otpl diff --base-template sample/template_v1.pptx --base-manifest sample/manifest.json --cand-template sample/template_v2.pptx -p sample/payload.json -o regression.html
```

**API:** interactive docs are at `/api/docs`. The endpoints are `analyze`, `contract`, `sample-payload`, `payload/from-excel`, `resolve`, `validate`, `render`, `diff` and `blob/*`. Set `OTPL_API_KEY` to require an `x-api-key` header on POST endpoints.

## 16. Known limits
- Shared pages: covers are drawn from a design, colour and footer (no PowerPoint upload for a shared cover yet).
  "Approved by" is typed: there is no sign-in. Releases and client details filled in are kept in this browser and
  nothing is sent to clients; without a database the shared pages are kept in the browser too.

- **PowerPoint only for now:** Word and Excel are planned.
- **Template library:** schema migrations are `create_all` for now (Alembic once the schema settles). The library endpoints follow `OTPL_API_KEY` for writes, but reads are open, so set the key or protect the deployment before storing real client data.
- **No LibreOffice on Vercel:** render QA and pixel diffs run locally or in CI. Pagination and Open XML validation work everywhere (section 13a).
- **Pagination:** one paginating table per slide; no paginating tables inside grouped shapes.
- **Merges are measured conservatively:** rows are measured before merging, so a table may paginate slightly earlier than strictly needed.
- **Charts:** combo charts map series to plots in template order.
- **Images:** URLs are not fetched (data URI or base64 only).
- **Real PowerPoint:** outputs (including merged cells) are checked with LibreOffice and structural checks; open them in PowerPoint before relying on them.
