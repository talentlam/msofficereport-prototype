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

## Adding a table or chart (proposal, not built)

A table or chart is more than text: its look (fonts, fills, borders, axis, colours) is the design, so the question is
where that design comes from. Three options, which can coexist:

**A. In PowerPoint, then re-upload (works today).** Insert and style the table/chart in PowerPoint, type the example
rows (`{{.name}}`, `{{.value|currency}}`), upload the new file. Every existing setting is carried over and the new
component is reported as *new*. Best fidelity, but a round trip.

**B. "Add component" in the app (recommended next step).**
1. On the Template step, choose **Add table** or **Add chart**, then drag a rectangle on the slide.
2. Pick columns (name, format, alignment) or a chart type (bar, column, line, pie, combo) and series.
3. The server inserts a native object styled from the deck: tables take the theme's table style (or copy the look of
   an existing table in the deck: header fill, fonts, banding) with one header row and one example row of dot
   placeholders; charts are created by python-pptx with placeholder data and the theme colours.
4. The analyzer then sees a normal table/chart component; the data form gets its columns/series.

   Implementation: new ops in `template_edit.py`, `add_table {slide_id, box, columns, style_from?}` and
   `add_chart {slide_id, box, kind, series, categories}`, via python-pptx `shapes.add_table` / `add_chart`, then the
   same re-analysis as label edits. The box is drawn in EMU over the rendered slide (the slide view already knows the
   geometry). Effort: about two to three days including the drag UI.

**C. Component library.** Keep a "components" deck (the house table styles, KPI tiles, standard charts) in the template
library. **Add component** copies a shape from it onto the slide (shape copy plus its chart part and relationships,
through `ooxml.py`). Gives brand-consistent results without styling in the app; builds on B's UI.

Recommendation: ship B with "copy the look of the nearest table in this deck" as the default style, then add C once
there's a house components deck.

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
