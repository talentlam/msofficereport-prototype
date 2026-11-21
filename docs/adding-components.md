# Fixed vs templatized, editing in place, and adding tables or charts

## How the analyzer decides today

`otpl/analyze.py` is rules-based (no AI). For each shape on each slide:

| In the deck | Becomes |
| --- | --- |
| Text containing `{{path\|formatter}}` | The placeholder is filled from the data; the rest of the text stays **fixed** |
| Text box or picture named `slot:<id>` (Selection Pane) | A whole-box **component** (`rich_text` / `image`) |
| Any other text box | **Fixed**. If it looks like data (numbers, dates) it's listed under "Possible slots not bound yet", nothing is applied |
| Any table | Always a `table` component (`slot:toc` → contents table) |
| Any chart | Always a `chart` component |
| Any other picture | Fixed (listed as a possible image slot) |
| A shape the author marked fixed (`manifest.static_shapes`) | Fixed, whatever its kind |

So the wrong guesses it can make are: a table or chart that should stay as designed (a fee schedule), a value typed as
plain text ("Acme Corp"), or a placeholder that should really be fixed wording.

## Correcting it in the app (built)

On **1 · Template**, click **✎ Edit text on the slides** (or click any text on a slide). The slide opens large and you
edit the text where it sits:

- **Change wording:** click a text box, type, press **Enter** (Esc cancels). Only the changed characters are replaced,
  so the rest of the line keeps its formatting.
- **Make a placeholder:** select words; a toolbar appears: **Make placeholder** (or **Ctrl+K**, or type `{{` where one
  should go). The popover comes filled in, so usually you just press Enter:
  - **Name:** suggested from the data (if "Acme Corp" is already `client.name`, that's offered first), from the label
    next to it ("Market value" → `summary.market_value`), the table column header, or the word after a number
    ("12 months" → `performance.months`). The box autocompletes existing names so they get reused.
  - **Shown as:** detected from the text ($ → dollars, % → percent with the same decimals, dates → the same pattern),
    listed in plain words with a live example computed by the engine for the current value.
  - **Starting value:** the selected text turned into data (`$524,400` → 524400, `12.4%` → 0.124), so the deck looks
    the same until the data changes.
  - **Where the value comes from:** typed in the data form, or **a SQL query** (Test runs it against the data file and
    shows the result). Choosing SQL writes a binding for that field into the SQL bindings; switching back removes it.
    If an existing binding already supplies the field (e.g. `client` supplies `client.name`), the popover says so.
  - **Also replace it elsewhere:** when the same text appears in other places, they're listed (ticked) and changed in
    one go.
  - **Checks:** invalid names, clashes with a component or a group name, and a name reused with a different kind of
    format are flagged before saving.
- **Change a placeholder:** placeholders show as `‹name›` chips with a small format badge ($, %, date); **Sample values**
  shows the data instead. Slide previews on the Template step use a display copy of the deck
  (`POST /api/template/display`) where every placeholder is a blue `‹name›`, so fixed text and data are easy to tell
  apart. The panel for the selected shape (fixed/component switch, table text, component settings) sits to the right
  of the slide on wide windows and below it on narrow ones. Click one to rename it (in every place, with its data and SQL binding moved along), change its
  format, switch its source to SQL, **Hard-code** it (pre-filled with the value as shown), or **Remove** it.
- **Find values to turn into placeholders:** lists amounts, percentages, dates and large numbers in fixed text on the
  slide or the whole deck, each with a suggested name and format. Bare whole numbers ("Top 10") are listed but not
  ticked. **Make N placeholders** does them all.
- **Undo / redo:** every edit is in the history (**Ctrl+Z**, **Ctrl+Shift+Z**, or the buttons and list); undo restores
  the file, settings, data and SQL bindings together.
- **See it in the data:** after adding a placeholder, **Show … in the data form** jumps to the field and highlights it.
- **Make fixed / make it a component:** under the slide, for the selected shape. A component made fixed shows exactly as
  designed and is recorded in `manifest.static_shapes`, so it **stays fixed when the deck is uploaded again** (matched
  by slide position and shape id); **Make it a component again** undoes it. A fixed text box or picture can become a
  component (renamed `slot:<id>` in the file).

API: `POST /api/template/edit` (multipart: `template`, `manifest`, `ops` JSON list) returns the analysis of the new file
with the manifest's settings carried over, plus `template_b64`. Ops (`otpl/template_edit.py`):

```json
{"op": "replace_range", "slide_id": 256, "shape_id": 4, "frame": 0, "para": 0, "start": 0, "end": 9, "text": "{{report.kind}}"}
{"op": "replace_text",  "slide_id": 256, "shape_id": 6, "find": "{{client.name}}", "replace": "Acme Corp"}
{"op": "replace_all",   "find": "Acme Corp", "replace": "{{client.name}}", "shapes": [[256, 6], [257, 4]]}
{"op": "retoken",       "path": "client.name", "to": "client.legal_name"}
{"op": "set_name",      "slide_id": 256, "shape_id": 8, "name": "slot:cover_note"}
{"op": "make_fixed",    "slide_id": 258, "shape_id": 15}
{"op": "make_component","slide_id": 256, "shape_id": 8, "slot_id": "cover_note"}
```

Supporting endpoints: `POST /api/format` (how a value looks with each formatter, for live examples) and
`POST /api/bindings/field` (point one field at a SQL query, back to typed data, or rename it; comments in the bindings
are kept when a field is appended).

`frame` is 0 for a text box, the row-major cell index for a table; `analyze()` lists each shape's `paragraphs` with
these coordinates. Slide and shape ids never change, so slot locators stay valid.

## Adding a table, chart, KPI tile or text block (built: the component menu)

In the slide editor, **+ Add component** opens a menu of ready-made components common in financial reports
(`otpl/components.py`, 35 of them), previewed in the deck's own theme colours and fonts:

- **Tables (14):** top holdings, allocation vs target, returns by period, calendar-year returns, transactions, sector
  exposure, fixed income characteristics, risk statistics, account summary, change in value, income summary, holdings
  grouped by asset class (group, subtotal and total rows), contributors and detractors, currency exposure.
- **Charts (12):** allocation doughnut and pie, allocation vs target bars, cumulative performance line, calendar-year
  returns columns, sector bars, market value area, monthly returns, top holdings bars, allocation over time (100%
  stacked), income by month (stacked), risk vs return scatter.
- **KPIs & text (9):** KPI tiles (amount, return), a row of three KPI tiles, commentary, key takeaways, callout box,
  footnote, section title, an "as of" line.

Pick one, then:

1. **Style:** a theme colour (accent 1–6 or dark: it follows the deck's theme, so the same component looks native in
   any deck), and per kind: table header (filled, light, underlined), text size, row lines, total row; chart legend
   and value labels; tile style. The preview redraws as you change them (`POST /api/components/preview` with
   `component` and `options`).
2. **Data:** start with example data (seeded into the data form), or a SQL query (written into the SQL bindings with
   the right shape: tables read a `row_type` column for total/group/subtotal rows, charts take categories from the first
   column and one series per further column, KPI tiles one row).
3. **Where:** in free space on the slide, in a box you draw on the slide, or on a new slide after this one (titled in
   the deck's own title style).

It's inserted with the template edit op `add_component` (so Undo works) and the deck is re-analysed: the new
component is an ordinary one (row looks, formats, conditional formatting, field metadata, contract). Tables mark
every example row with `{{@row kind}}`, so row types never depend on wording; signed columns get a "negative" rule;
the component's description becomes the field's description. Sections, conditions and fixed shapes of other slides
stay put when a slide is inserted (matched by slide id).

```json
{"op": "add_component", "slide_id": 258, "component": "top_holdings", "slot_id": "top_holdings",
 "box": [457200, 1600000, 7800000, 2200000], "options": {"color": "accent2", "header": "light"}, "new_slide": false}
```

Next steps: a **house components deck** in the template library (your own branded tables and charts, offered in the
same menu, copied with their chart parts through `ooxml.py`), and removing a component from the slide editor.

## Word and Excel

Tracked as a work item: [talentlam/msofficereport-prototype#9](https://github.com/talentlam/msofficereport-prototype/issues/9).

## Placeholder syntax: why `{{ }}` stays in the file

In the .pptx a placeholder stays `{{client.name|currency}}`:

- It's the de-facto template syntax (Mustache, Jinja, Liquid, docx-templater), so data teams and other tools recognise it.
- It's typed on any keyboard, PowerPoint doesn't autocorrect it (unlike quotes), and it never occurs in normal prose,
  so detection has no false positives. `[client]` or `<client>` would clash with real text; `«client»` (Word
  mail-merge style) is hard to type and gets mangled by copy/paste between apps.
- The same syntax works for Word and Excel later.

People shouldn't have to read or type the braces, though: the app shows placeholders as `‹name›` chips and coloured
labels, inserts them for you (select → **Make placeholder**), and only someone editing the deck in PowerPoint sees the
raw form.
