# Setting up a report: a guide for business users

This guide turns a PowerPoint deck you already produce every month into a **template**. Once that's done, each new month is: paste the new numbers, check the preview, download the deck.

You need PowerPoint and a browser. No coding. The first setup takes about an hour; after that a monthly deck takes minutes.

> Developers and data teams: the technical reference is [`FEATURES.md`](FEATURES.md).

**Contents:** [Words you'll see](#words-youll-see) · [1. Prepare your deck](#1-prepare-your-deck-in-powerpoint) · [2. Upload it and check the components](#2-upload-it-and-check-the-components) · [3. Fill in the data](#3-fill-in-the-data) · [4. Render and download](#4-render-and-download) · [5. Save and publish](#5-save-and-publish-it) · [Every month](#every-month) · [Changing the template later](#changing-the-template-later) · [Troubleshooting](#troubleshooting) · [When to ask for help](#when-to-ask-for-help)

---

## Words you'll see

| In the app | Means |
| --- | --- |
| **Template** | Your deck with placeholders where the numbers go. It keeps all your formatting. |
| **Component** (or *slot*) | A part of a slide that gets filled with data: a table, a chart, a text box or a picture. |
| **Placeholder** | Text in double braces, like `{{client.name}}`, that gets replaced with a value. |
| **Data** (or *payload*) | This month's numbers and text. You type or paste them into a form. |
| **Data shape** | The list of everything the template needs: which values, tables and charts. |
| **Golden data** | A saved copy of real data, used to test any change to the template before it goes live. |
| **Publish** | Make a template version the official one. Older versions stay available. |

---

**The menu on the left** has the five steps (numbered 1–5) and, under *Tools*, the data catalog and setup. Click
**‹ Shrink menu** to reduce it to icons with their step numbers, so the slides get more of the screen (hover an icon
for its name; **›** brings the full menu back). The app remembers your choice.

## 1. Prepare your deck (in PowerPoint)

Start from last month's finished deck and save a copy as `template.pptx`. Then make three kinds of changes.

### Values inside text: type a placeholder

Wherever a number or name changes each month, replace it with a placeholder in double braces. Keep the formatting you want (font, colour, bold); the value takes it on.

| Instead of | Type | You'll see |
| --- | --- | --- |
| Acme Corp | `{{client.name}}` | Acme Corp |
| October 2026 | `{{period.end\|date:%B %Y}}` | October 2026 |
| $524,400 | `{{kpi.revenue\|currency}}` | $524,400 |
| 12.4% | `{{kpi.growth\|pct:1}}` | 12.4% |
| +12.4% | `{{kpi.growth\|signed_pct:1}}` | +12.4% |
| 18,250 | `{{kpi.users\|number}}` | 18,250 |

The part after `|` only controls how the value **looks**. The data itself stays a plain number: you'll type `0.124`, and the slide shows `12.4%`.

Name things the way you'd describe them. `kpi.revenue` and `client.name` are just labels; the dot groups related values together in the form.

### Tables: keep one example row of each kind

1. Keep the **header row**.
2. Below it, keep **one row for each kind of row** your table has, formatted exactly as it should look. For example:
   - a navy **group header** row, e.g. "North"
   - a plain **detail** row
   - a shaded **subtotal** row
   - a bold **total** row
3. In each example row, type a placeholder with a dot where data goes: `{{.product}}`, `{{.units|number}}`, `{{.revenue|currency}}`. Text you type directly, like **Total**, stays as it is.
4. Delete all the other rows.

The app copies the right example row for every line of data, so long tables keep your formatting. When a table doesn't fit on the slide, it continues on extra slides, repeating the header.

### Charts and pictures: leave them as they are

Style the chart the way you want it (colours, axis, labels). The app replaces only the numbers, and "Edit Data" in PowerPoint keeps working.

### Optional: name your components

If you want a specific name (for example `summary` for a commentary box), use PowerPoint's Selection Pane: **Home → Arrange → Selection Pane**, double-click the shape and rename it `slot:summary`. Tables and charts are found automatically even without names.

> **Tip:** only one table per slide can spill onto extra slides. Put a long table on a slide of its own.

### Tables with a column per fund (or per anything)

If the number of columns changes, for example one column per fund the portfolio holds, keep one example column and type `{{.fund}}` in its header and `{{.value}}` in its cells. The app repeats that column for each fund; if there are more than fit, the table continues on the next slide. Each row is a kind of statistic, so give each its own example row formatted the way it should look (a percent row, a dollar row, a plain number row). The sample's **Fund comparison** slide shows how.

### Contents page and page numbers

Slide numbers change with the data: a long transactions list adds slides, and an empty one removes its slide. So don't type page numbers; let the report fill them in.

- **Contents page:** add a two-column table, name it `slot:toc` in the Selection Pane, and type `{{.title}}` and `{{.pages}}` in its second row. Then, in step 2, give each slide that should be listed a **Section** name. Each section gets a line with its page, or a range like "4–5" when it runs over several slides.
- **Page numbers:** type `{{slide.number}}` (and `{{slide.count}}` for the total) in a footer text box, e.g. `{{slide.number}} / {{slide.count}}`.

---

## 2. Upload it and check the components

Open the app. You start in **My workspace**, which is empty: on **Home**, click **Upload a report (.pptx)**, check what the app recognised under **Match it to the data store**, and click **Use these**. No report at hand? Download a practice one on the same page. To explore a finished example instead, switch to **Demo firm** at the top and click **Load the sample deck**.

![Start page](guide/01-start.png)

Above the slides, **Placeholders show: Placeholder names / Sample values / Final output** switches what you see. **Placeholder names** shows every placeholder as its name (`‹client.name›`, dotted underline, in the placeholder's own font and colour), so anything without the underline is fixed text. **Sample values** shows this month's value in its place. **Final output** shows the real deck the report engine makes, slide for slide (tables spilled onto extra slides, conditional slides dropped); each slide says which template slide it came from, and **edit** jumps back to it.

When the server has a layout renderer (LibreOffice, or a Gotenberg service), the slides are laid out by LibreOffice, so what you see is very close to PowerPoint; the caption under a slide says which renderer drew it. With sample values, charts and text boxes show their data too, and each example row of a table shows the first data row of its kind. If there's no data yet, example data is made up. The slide editor uses the same switch.

### The template and the data: what goes where

- The **template** decides **what** a slide needs: the placeholders, a table's columns, their formats and styles.
- A **rule** decides **where** each value comes from: a SQL query, a fixed value, or typed in the data form.

They're kept apart so the same template works with typed test data today and the database in production, but you see them together: click a table, chart or text box and the editor's **Data** section shows its rule, what it returns now, and which query column fills which table column. **change** switches the rule (typed, fixed, SQL); after switching away from a query, **↺ back to the SQL query** restores it. The same rules, for every field at once, are on **2 · Data → Field by field**.

Clicking a slide opens the editor in its place, under its row, so you don't scroll to the end of a long deck.

The app shows your slides with a coloured box around each component it found: blue for tables, orange for charts, green for text, purple for pictures. Click **⤢ full size** (or the slide itself) to see a slide large; use ← → to move between slides.

![Slides with their components](guide/02-components.png)

![A slide at full size](guide/04-full-size.png)

Click a box to see its settings. The ones worth checking:

![Settings of a table](guide/03-component-settings.png)

The settings read as sentences, with the choices in the blanks (dashed underline):

> If the rows don't fit on the slide, **[continue on new slides ▾]**, keeping at least **[3]** rows on the last slide, never ending a slide on a **[group0]** row, **[repeating the header row ▾]** and "**[ (continued)]**" added to the title.

Change a blank and the setting changes. The ones worth checking:

- **…copying the example row of its kind:** which example row each kind of line uses (group header, detail, subtotal, total). These are found from your formatting; just confirm them.
- **When there's no data for it:** "leaves the table empty" if it can be empty some months.
- **If the rows don't fit:** usually "continue on new slides"; "never ending a slide on a group row" keeps a group header with its rows, and "at least 3 rows on the last slide" avoids a lonely total row.
- **Merge / Blank out repeated values in…:** merge "Equity, Equity, Equity" into one cell, but only within each region.
- **Slot id:** the component's name in the data. Short and clear, like `transactions`.

**Or just say what you want.** The box marked **AI** at the top of the settings takes a request in your own words ("show negative amounts in red", "bold the total row", "keep 5 rows on the last slide"). It proposes the changes as a list you can tick; nothing changes until you click **Apply**, and **Undo** reverts it. It appears only when an AI key is set on the server (see `docs/rendering.md`); the sentences do the same job without it.

Further down, a table's settings show its **number formats** per column (pick "dollars", "percent, 1 decimal"… with a live example), its **styles** (named looks with fill, text colour and bold/italic/underline, previewed) and **conditional formatting** written as sentences ("When difference is below -0.02, style the difference cell as negative"). Tick **Developer view** in the left sidebar to see the underlying config (JSON) instead.

### Fixing what the app guessed, without going back to PowerPoint

Click **✎ Edit text on the slides** (or any text on a slide). The slide opens large; click a text box and edit it where it is.

- **Change the wording:** type, then press **Enter**. The formatting stays.
- **Make part of it change each month:** select the words (e.g. "Acme Corp"). A small **Make placeholder** button appears (or press **Ctrl+K**, or type `{{`). The app suggests a name and how it's shown, with a live example; press **Enter** to accept. The data form gets "Acme Corp" as its starting value, and **Show … in the data form** takes you there.
- **Dates written as words** ("Second quarter 2026", "Q2 2026", "June 2026"): select them and **Make placeholder**.
  The value becomes a real date (a quarter is stored as its last day, 2026-06-30), shown in the same words. Pick another
  format to show the same date as "Q2 2026", "Q2", "June", "2026" or "June 30, 2026", and reuse one date (say
  `period.end`) everywhere with a different format in each place.
- **What the name means:** under the name, `period › end` reads "the value *end* in the group *period*". Everything
  starting with `period.` arrives together in the data (`{"period": {"end": …}}`); no dot means a value on its own.
  The box below shows **In the data → Shown here as**: the data holds one plain value, the format only changes how it
  looks in this place.
- **The same text in other places** (a client name on every slide) is listed and replaced in one go.
- **Values from the database:** in the same box, choose **a SQL query**, type it and click **Test**. The query is saved in the SQL bindings for that value.
- **Placeholders show as blue `‹name›` chips** (switch to **Sample values** to see this month's data instead); on the slide previews they're blue `‹name›` labels, so anything in normal text is fixed. Click a chip to rename it, change how it's shown, hard-code it back to fixed text, or remove it.
- **Settings sit next to the slide** on a wide window (below it on a narrow one): click a table or chart to see its settings there.
- **Find values to turn into placeholders** lists the amounts, percentages and dates still typed into the slide (or the whole deck), with names ready; tick the ones you want.
- **Made a mistake?** **Undo** (Ctrl+Z) steps back through every change.
- **A table or chart that never changes** (a fee schedule, say): click it and **Make fixed (hard-code)**. It stays fixed when you upload a new version of the deck.
- **A whole text box that should come from the data** (a commentary paragraph): click it, give it an id, **Make it a component**.

To add a new table or chart, add it in PowerPoint and upload the deck again; your settings are kept.

Under **Template settings** (also as sentences: "Slide 4 is listed in the contents as Trades, appears only when there's data in transactions.rows and is shown once") you can also:
- give a slide a **Section** name, so it's listed in the contents page (see below)
- make a slide **repeat** for each item in a list (one slide per fund, say)
- **include a slide only if** there's data (the sample's transactions slide disappears in a quarter with no trades)

---

## 3. Fill in the data

Go to **2 · Data**. The form already holds example values; replace them with yours. The **Live preview** on the right redraws the deck about a second after you stop typing.

![Data form and live preview](guide/05-data-form.png)

- **Values** (names, dates, totals): type them in. Numbers can have thousands separators (`524,400`). Percentages are fractions: `0.124` for 12.4%.
- **Text boxes:** type normally. `**bold**`, `_italic_` and `[link text](https://…)` work, and lines starting with `- ` become bullets.
- **Tables and charts:** edit cells directly, or copy a block from Excel and click **Paste from Excel…**. Include the header row. For tables, add a `row_type` column saying which kind each line is (`group0`, `detail`, `subtotal`, `total`).

![Pasting a table from Excel](guide/06-paste-from-excel.png)

- **Copy as spreadsheet** does the reverse: it copies the table to paste into Excel, edit there, and paste back.
- **Repeated slides** (one per fund, for example) appear as a list: **+ Add item** copies the last one so you only change what differs.

If something's missing or wrong, the preview lists **What needs fixing** in plain words, for example "no data for required slot".

### Where the data comes from: **Data journey** and **Field by field**

The **Data journey** tab shows the whole pipeline at once: run settings → enrichment (looked-up and computed parameters, in rounds) → queries → report data (JSON) → render. Click anything to trace it from the run settings into the JSON.

The **Field by field** tab answers "where does each number on the deck come from?" It reads left to right:

1. **Rules:** for every field the template needs, its rule: a **SQL** query, a **fixed** value (the same in every deck), or **typed** in the form.
2. **Test inputs:** which client or portfolio to try (in production a scheduler sets this for each client) and the data file standing in for the database.
3. **Output data:** what the rules return, field by field, shown the way the deck will show it (`0.0436 → +4.4%`). Problems (a broken query, a required value with no data) are highlighted.

Click **change** on any field to switch its rule (for example from SQL to a fixed value). Then **Use as the deck's data**, **Download output (.json)**, or **Render a deck from it** to get the .pptx that production would produce for that client.

### Prefer Excel? Use the workbook

On the **Excel workbook** tab, click **Download Excel payload template**. It has a sheet for single values and a sheet per table and chart. Fill it in (or pass it to a colleague) and upload it back.

![Excel workbook option](guide/08-excel-workbook.png)

### Changing the shape of the data

The **Data shape** tab lists everything the template expects.

![Data shape](guide/07-data-shape.png)

- **Rename** a component, e.g. `market_commentary` → `commentary`. Your current data moves with it, and once you save the template, data prepared under the old name still works.
- **Untick "required"** for things that may be empty some months.
- **Adding** a new value, table column or chart happens in PowerPoint: add the placeholder (or column) to the deck and upload it again. Every setting you made is carried over to the new file automatically.

---

### Header & footer

**Template settings → Header & footer** sets one footer, date, page numbers and header for the whole deck. If the deck
already has footers, **Use these as the deck's header & footer** starts from them. Type the footer text (placeholders
like `{{client.name}}` work), pick how page numbers look ("Page 3 of 10"), and click the slide numbers to opt slides in
or out (the cover usually stays out). **Apply to the deck** writes it onto every opted-in slide in the same place and
style; new slides get it automatically and page numbers stay right when tables continue onto extra slides. If someone
changes a slide's footer in PowerPoint, the app lists it and offers **Make them all match again**.

### Which reports use a data point?

**▦ Data catalog** in the sidebar lists every data model column and report field the templates use. Search for the
one that's changing and open **details**: each template (live, draft, or the one open here), the slides and
components that use it, how (shown, formatted, a highlighting rule, a slide that only appears when it has data), and
whether a change would break a report or only change its look. **Download (.csv)** for a full list. Where a field's
source isn't known (typed or uploaded data), record it under **2 · Data → Field by field → about… → Comes from**.

### Add a table, chart or KPI tile

In the slide editor, click **+ Add component**. The menu has tables, charts, KPI tiles and text blocks common in
financial reports (holdings, allocation, returns, transactions, risk statistics, performance charts, commentary…),
shown in your deck's colours and fonts. Pick one, choose its colour and style (the preview updates), whether it starts
with example data or a SQL query, and where it goes: free space on this slide, a box you draw, or a new slide after
this one. Click **Add**. It's then a normal component: click it to change its settings, row looks and formats, and
**Undo** takes it out again.

### How each kind of row looks

Click a table: **How each kind of row looks** shows the header, detail, group, subtotal and total rows as they'll
appear. Each copies its example row in the PowerPoint table. Click **restyle** to change a row type's fill, text colour
or bold/italic/underline without going back to PowerPoint; **reset to PowerPoint** undoes it. For fonts, sizes and
borders, format the example row in PowerPoint and upload the deck again.

In the slide editor, **Sample values** now fills the whole slide: placeholders, the first rows of each table and
the charts.

### Say what each field is for

On **2 · Data → Field by field**, every field shows its type and a one-line description, suggested by the app (marked
*suggested*). Click **about…** to tune it: what it is, the data type (with how to send it, e.g. "a ratio: 0.123 for
12.3%"), an example, and notes such as the owner or source system. Tables show the exact JSON to send and a line per
column. **If it changes** lists what depends on the field (slides, formats, highlighting rules, merges), so you know
the impact before renaming or removing it. Tick **Checked** once it's right. Data engineers see the same in **Show
data contract** (and can download it as a data dictionary).

## 4. Render and download

Go to **3 · Render** and click **Render deck**, then **Download .pptx**.

![Render results](guide/09-render.png)

The report tells you:
- how many slides came out
- how long tables were split ("31 rows over 3 slides")
- anything to look at, such as text shrunk to fit or a value that couldn't be formatted

The file is also checked against PowerPoint's file format, so it opens without a "repair" message.

---

## 5. Save and publish it

Go to **6 · Library** and click **Save as new template**. Then:

1. **Add the current payload** saves this month's data as *golden data*. It becomes the test case for every future change.
2. **Run regression** renders the template with the golden data and checks it works.
3. **Publish v1** makes it the official version.

![Library: run the check, then publish](guide/10-library-before-publish.png)

The check gives one of three results:
- **pass:** nothing changed for existing data. Publish.
- **review:** something visible changed, such as a renamed component or a table that moved. Look at what's listed, tick **I reviewed the changes**, then publish.
- **fail:** existing data wouldn't work any more, for example a required component was removed. Fix the draft first.

---

## Every month

1. **6 · Library** → **Open in editor** on the published version.
2. **2 · Data**: paste the new numbers, or upload the filled-in workbook. Watch the preview.
3. **3 · Render** → **Download .pptx**.

If your data team has connected the template to a database, step 2 is done for you (the **SQL bindings** tab).

**Many clients at once:** in **3 · Render**, the **Production run** panel takes a data file (an Excel export standing in for the database), finds every client or portfolio in it, and renders all their decks in one go. It shows a status per client, a preview, and a zip with every deck. Any deck with problems is set aside in a `failed/` folder.

---

## Changing the template later

1. Edit the deck in PowerPoint (colours, layout, a new chart), or change settings in the app.
2. Upload the new deck (step 1) or make your changes, then in **6 · Library** click **Save edits as a new draft**.
3. **Run regression.** It tests the change against all golden data and shows exactly what's different.
4. **Publish.** If anything goes wrong, **Make published** on the previous version switches back instantly.

Clients can also stay on an older version while you try a new one: use **Client pins**.

---

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `{{something}}` still visible on a slide | The data has no value for it: fill it in on the Data step, or untick "required" under **Data shape** if it may be empty. |
| A table looks squashed, or a total sits alone on a slide | In the table's settings, raise **Min rows on last slide**, or set **Continuation slides: table top** to give continuation slides more room. |
| A component isn't found | Name the shape `slot:<name>` in PowerPoint's Selection Pane and upload again. |
| Numbers show as text (e.g. "12%") | Type the plain number (`0.12`); the template adds the % sign. |
| The preview looks slightly different from PowerPoint | The preview is drawn in your browser and is approximate. The downloaded file is what counts. |

---

## When to ask for help

Ask your data or IT team for:
- **Connecting to a database** (SQL bindings), so the data fills in automatically.
- **Colour rules:** highlight the best region, red for negative numbers, heat-map colours. These are a few lines of settings, explained in [`FEATURES.md`](FEATURES.md) §5.
- **Merging repeated cells** in tables (§6).
- **Automating** monthly decks for many clients at once.
