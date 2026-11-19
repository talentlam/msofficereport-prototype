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

On **1 · Template**, click any shape (coloured boxes are components; other text highlights on hover):

- **Change a label.** Each paragraph (or table cell) is an input; edit it and **Save**. Only the changed characters are
  replaced, so the rest of the paragraph keeps its formatting.
- **Make a placeholder.** Select part of a line, give it a name (`client.name`) and a format (number, currency,
  percent, date). The text becomes `{{client.name|...}}` and the data gets the original text as its starting value
  (`$524,400` → `524400`, `12.4%` → `0.124`), so the deck looks the same until the data changes.
- **Hard-code a placeholder.** Next to each `{{…}}` in the text, **hard-code it** replaces it with fixed text
  (pre-filled with the current data value).
- **Make fixed.** For a component (table, chart, text, picture): it then shows exactly as designed and its data is no
  longer needed. Recorded in `manifest.static_shapes`, so it **stays fixed when the deck is uploaded again** (matched by
  slide position and shape id) and can be undone with **Make it a component again**.
- **Make it a component.** For a fixed text box or picture: renames it `slot:<id>` in the file, and the whole box is
  filled from the data (seeded with its current text).

API: `POST /api/template/edit` (multipart: `template`, `manifest`, `ops` JSON list) returns the analysis of the new file
with the manifest's settings carried over, plus `template_b64`. Ops (`otpl/template_edit.py`):

```json
{"op": "replace_range", "slide_id": 256, "shape_id": 4, "frame": 0, "para": 0, "start": 0, "end": 9, "text": "{{report.kind}}"}
{"op": "replace_text",  "slide_id": 256, "shape_id": 6, "find": "{{client.name}}", "replace": "Acme Corp"}
{"op": "set_name",      "slide_id": 256, "shape_id": 8, "name": "slot:cover_note"}
{"op": "make_fixed",    "slide_id": 258, "shape_id": 15}
{"op": "make_component","slide_id": 256, "shape_id": 8, "slot_id": "cover_note"}
```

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
