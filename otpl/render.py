"""Per-slot fillers for PPTX: rich text, tables (prototype rows + style keys + rules), charts, images."""
from __future__ import annotations

import base64
import copy
import io
import re
from typing import Any

from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn
from pptx.table import _Cell

from . import text as T
from .fonts import FontResolver, text_frame_height_pt
from .layout import plan_merges
from .models import (
    EMU_PER_PT,
    ChartSlot,
    ImageSlot,
    RenderReport,
    SlotReport,
    StyleSpec,
    TableSlot,
    TextSlot,
)
from .styles import apply_cell_style, apply_font, evaluate_rules, raw_style, set_color

DOT_TOKEN = re.compile(r"\{\{\s*\.([\w.]+)\s*((?:\|[^|}]*)*)\}\}")
ROW_MARKER = re.compile(r"\{\{\s*@row\s+[\w-]+\s*\}\}")


# ================================================================== text slots
def fill_text_slot(shape, slot: TextSlot, value: Any, style_map: dict[str, StyleSpec], resolver: FontResolver,
                   report: RenderReport) -> SlotReport:
    paras = T.to_paragraphs(value, autolink=slot.options.autolink, markup=slot.options.markup)
    if slot.type == "text":
        paras = [T.Para([T.Run(T.plain_text(paras))])]

    def style_lookup(key, font):
        if key in style_map:
            apply_font(font, style_map[key])
        else:
            report.add("warning", "unknown_style", f"style key '{key}' is not in the style map", slot.id)

    T.fill_rich_text(shape.text_frame, paras, style_lookup, warn=lambda msg: report.add("warning", "text_style", msg, slot.id))
    sr = SlotReport(slot=slot.id, type=slot.type)
    need, avail = text_frame_height_pt(shape, resolver)
    if need > avail + 0.5 and slot.options.overflow != "none":
        if slot.options.overflow == "shrink":
            scale = shrink_text(shape, resolver, slot.options.min_font_pt)
            sr.font_scale = round(scale, 3)
            need, avail = text_frame_height_pt(shape, resolver)
            if need > avail + 0.5:
                report.add("warning", "text_overflow", f"text still overflows at minimum font size ({need:.0f}pt > {avail:.0f}pt)", slot.id)
            else:
                report.add("info", "text_shrunk", f"font scaled to {scale:.0%} to fit", slot.id)
        else:
            truncate_text(shape, resolver)
            report.add("warning", "text_truncated", "text truncated to fit its box", slot.id)
    return sr


def _runs_with_sizes(shape, resolver: FontResolver):
    body = shape.text_frame._txBody
    for p in body.findall(qn("a:p")):
        for r in p.findall(qn("a:r")):
            yield r, resolver.resolve(r, p, body).size


def shrink_text(shape, resolver: FontResolver, min_pt: float) -> float:
    base = list(_runs_with_sizes(shape, resolver))
    if not base:
        return 1.0
    smallest = min(s for _, s in base)
    scale = 1.0
    while True:
        need, avail = text_frame_height_pt(shape, resolver, 1.0)
        if need <= avail + 0.5:
            return scale
        nxt = scale - 0.05
        if smallest * nxt < min_pt:
            nxt = min_pt / smallest
            if nxt >= scale - 1e-6:
                return scale
        scale = nxt
        for r, size in base:
            rPr = r.find(qn("a:rPr"))
            rPr.set("sz", str(int(round(size * scale * 100))))


def truncate_text(shape, resolver: FontResolver) -> None:
    body = shape.text_frame._txBody
    while True:
        need, avail = text_frame_height_pt(shape, resolver)
        if need <= avail + 0.5:
            return
        ps = body.findall(qn("a:p"))
        runs = ps[-1].findall(qn("a:r"))
        if len(ps) > 1 and (not runs or len("".join(r.findtext(qn("a:t")) or "" for r in runs)) < 4):
            body.remove(ps[-1])
            continue
        if not runs:
            return
        t = runs[-1].find(qn("a:t"))
        words = (t.text or "").rstrip("…").split(" ")
        if len(words) <= 1:
            if len(runs) > 1:
                ps[-1].remove(runs[-1])
                continue
            t.text = "…"
            return
        t.text = " ".join(words[:-1]) + "…"


# ================================================================== tables
def _cell_bindings(proto_tr, slot: TableSlot, names: list[str] | None = None) -> list[tuple[str, str, bool]]:
    """Per cell: (field, filter chain, uses_tokens)."""
    names = names if names is not None else slot.columns
    out = []
    for c, tc in enumerate(proto_tr.findall(qn("a:tc"))):
        txt = "".join(t.text or "" for t in tc.iter(qn("a:t")))
        m = DOT_TOKEN.search(txt)
        if m:
            out.append((m.group(1), m.group(2) or "", True))
        else:
            field = names[c] if c < len(names) else ""
            out.append((field, slot.column_formats.get(field, ""), False))
    return out


def _write_cell_text(tc, value_text: str) -> None:
    body = tc.find(qn("a:txBody"))
    ps = body.findall(qn("a:p"))
    for p in ps[1:]:
        body.remove(p)
    p = ps[0]
    runs = p.findall(qn("a:r"))
    for r in runs[1:]:
        p.remove(r)
    for br in p.findall(qn("a:br")):
        p.remove(br)
    if runs:
        runs[0].find(qn("a:t")).text = value_text
    else:
        r = p.makeelement(qn("a:r"), {})
        end = p.find(qn("a:endParaRPr"))
        rPr = copy.deepcopy(end) if end is not None else p.makeelement(qn("a:rPr"), {"lang": "en-US"})
        rPr.tag = qn("a:rPr")
        r.append(rPr)
        t = r.makeelement(qn("a:t"), {})
        t.text = value_text
        r.append(t)
        if end is not None:
            end.addprevious(r)
        else:
            p.append(r)
    T.keep_empty_paragraph_size(p)


def _replace_dot_tokens(tc, row_cells: dict, locale: str, errors: list) -> None:
    for p in tc.iter(qn("a:p")):
        from pptx.text.text import _Paragraph

        para = _Paragraph(p, None)
        def resolve(path, f):
            v = T.lookup(row_cells, path, None)
            try:
                return T.apply_filters(v, T.parse_filters(f), locale)
            except (ValueError, TypeError) as exc:
                errors.append(f"{path}: {exc}")
                return "" if v is None else str(v)

        T.replace_tokens_in_paragraph(para, resolve, dot=True)
        for r in p.findall(qn("a:r")):
            t = r.find(qn("a:t"))
            if t is not None and t.text and ROW_MARKER.search(t.text):
                t.text = ROW_MARKER.sub("", t.text)


# ================================================================== repeated columns (transposed tables)
def _rewrite_dot_tokens(tc, resolver) -> None:
    from pptx.text.text import _Paragraph

    for p in tc.iter(qn("a:p")):
        T.replace_tokens_in_paragraph(_Paragraph(p, None), resolver, dot=True)


def expanded_names(slot: TableSlot, n: int) -> list[str]:
    """The template's column names after the example column was repeated n times."""
    rc = slot.repeat_columns
    if rc is None or rc.proto_col >= len(slot.columns):
        return list(slot.columns)
    p = rc.proto_col
    return [*slot.columns[:p], *[slot.columns[p]] * n, *slot.columns[p + 1:]]


def column_cells(cells: dict, columns: list[dict], j: int) -> dict:
    """What the body cells of repeated column j see: the row's fields, the column's own fields, and for each
    list-valued field its j-th entry."""
    col = columns[j] if j < len(columns) and isinstance(columns[j], dict) else {}
    out = {k: v for k, v in cells.items() if not isinstance(v, list)}
    out.update(col)
    out.update({k: (v[j] if j < len(v) else None) for k, v in cells.items() if isinstance(v, list)})
    return out


def expand_columns(tbl, slot: TableSlot, columns: list[dict], locale: str) -> int:
    """Repeat the example column once per entry of `columns`. Returns how many columns it became.

    Header cells are filled right away from the column's fields; body cells get their dot tokens re-pointed at
    `__c<j>`, the per-column view of each row (column_cells). Widths: the example column's width is shared.
    Cells spanning the example column (e.g. a full-width group header) are widened to keep spanning.
    """
    rc = slot.repeat_columns
    p, n = rc.proto_col, max(1, len(columns))
    grid = tbl.find(qn("a:tblGrid"))
    gcs = grid.findall(qn("a:gridCol")) if grid is not None else []
    if p >= len(gcs):
        return 1
    w = int(gcs[p].get("w", "914400"))
    for j in range(n - 1, 0, -1):
        gc = copy.deepcopy(gcs[p])
        gcs[p].addnext(gc)
    for j, gc in enumerate(grid.findall(qn("a:gridCol"))[p:p + n]):
        gc.set("w", str(w // n + (w - (w // n) * n if j == n - 1 else 0)))
    for r, tr in enumerate(tbl.tr_lst):
        tcs = tr.findall(qn("a:tc"))
        if p >= len(tcs):
            continue
        tc = tcs[p]
        spanned = tc.get("hMerge") in ("1", "true") or int(tc.get("gridSpan", "1")) > 1
        if spanned:
            anchor = next(t for t in reversed(tcs[:p + 1]) if t.get("hMerge") not in ("1", "true"))
            anchor.set("gridSpan", str(int(anchor.get("gridSpan", "1")) + n - 1))
            filler = copy.deepcopy(tcs[p + 1] if tc is anchor and p + 1 < len(tcs) else tc)
            filler.set("hMerge", "1")
            filler.attrib.pop("gridSpan", None)
            for _ in range(n - 1):
                tc.addnext(copy.deepcopy(filler))
            continue
        clones = []
        for j in range(n):
            c = copy.deepcopy(tc)
            if r < slot.header_rows:
                col = columns[j] if j < len(columns) and isinstance(columns[j], dict) else {}

                def fill(path, f, col=col):
                    v = T.lookup(col, path, None)
                    try:
                        return T.apply_filters(v, T.parse_filters(f), locale) if v is not None else ""
                    except (ValueError, TypeError):
                        return str(v)
                _rewrite_dot_tokens(c, fill)
            else:
                _rewrite_dot_tokens(c, lambda path, f, j=j: "{{.__c%d.%s%s}}" % (j, path, f))
            clones.append(c)
        for c in reversed(clones):
            tc.addnext(c)
        tr.remove(tc)
    return n


def fill_table(gframe, slot: TableSlot, value: Any, global_styles: dict[str, StyleSpec], locale: str,
               report: RenderReport) -> tuple[SlotReport, list[str]]:
    """Fill the table with data rows cloned from prototype rows. Returns (report, row_types of data rows)."""
    tbl = gframe.table._tbl
    rc = slot.repeat_columns
    columns: list[dict] = []
    nrep = 1
    if rc is not None:
        columns = (value or {}).get("columns") or [] if isinstance(value, dict) else []
        if not columns:
            report.add("warning", "no_columns", "no `columns` in the data: the repeated column stays empty", slot.id)
        nrep = expand_columns(tbl, slot, columns, locale)
    names = expanded_names(slot, nrep)
    trs = list(tbl.tr_lst)
    rows = (value or {}).get("rows", []) if isinstance(value, dict) else (value or [])
    protos, bindings = {}, {}
    for rt, spec in slot.row_types.items():
        if spec.proto_row >= len(trs):
            report.add("error", "bad_proto_row", f"row type '{rt}' points at row {spec.proto_row}, table has {len(trs)} rows", slot.id)
            continue
        protos[rt] = copy.deepcopy(trs[spec.proto_row])
        bindings[rt] = _cell_bindings(protos[rt], slot, names)
    for tr in trs[slot.header_rows:]:
        tbl.remove(tr)
    styles = {**global_styles, **slot.style_map}
    col_index: dict[str, list[int]] = {}
    for k, name in enumerate(names):
        col_index.setdefault(name, []).append(k)
    default_rt = "detail" if "detail" in protos else next(iter(protos), None)
    # Rules see the whole data set (aggregates, ranks, colour scales), so evaluate them before filling rows.
    kept = [(i, row) for i, row in enumerate(rows) if (row.get("row_type") or default_rt) in protos]
    rule_rows = [(row.get("row_type") or default_rt, row.get("cells") if isinstance(row.get("cells"), dict) else {})
                 for _, row in kept]
    rule_actions, rule_errors = evaluate_rules(slot.rules, rule_rows, set(protos))
    for e in rule_errors:
        report.add("error", "bad_rule", e, slot.id)
    for r in slot.rules:
        for col in r.target_cells() or []:
            if col not in col_index:
                report.add("warning", "unknown_rule_column", f"rule targets column '{col}', which is not in the table's columns", slot.id)
    actions_by_row = {i: acts for (i, _), acts in zip(kept, rule_actions)}
    table = gframe.table
    types: list[str] = []
    for i, row in enumerate(rows):
        rt = row.get("row_type") or default_rt
        if rt not in protos:
            report.add("error", "unknown_row_type", f"row {i}: row_type '{rt}' is not declared (known: {', '.join(protos)})", slot.id)
            continue
        cells = row.get("cells", {}) if isinstance(row.get("cells"), dict) else {}
        if rc is not None:  # each repeated column reads its own view of the row
            cells = {**cells, **{f"__c{j}": column_cells(cells, columns, j) for j in range(nrep)}}
        tr = copy.deepcopy(protos[rt])
        tbl.append(tr)
        types.append(rt)
        for c, tc in enumerate(tr.findall(qn("a:tc"))):
            if tc.get("hMerge") in ("1", "true"):
                continue
            field, filters, tokens = bindings[rt][c]
            if tokens:
                errs: list[str] = []
                _replace_dot_tokens(tc, cells, locale, errs)
                for e in errs:
                    report.add("warning", "format_error", f"row {i}: {e}", slot.id)
            elif field and field in cells:
                v = cells.get(field)
                if isinstance(v, list):  # a list-valued field in a repeated column: this column's entry
                    j = c - (rc.proto_col if rc else 0)
                    v = v[j] if 0 <= j < len(v) else None
                try:
                    _write_cell_text(tc, T.apply_filters(v, T.parse_filters(filters), locale) if v is not None else "")
                except (ValueError, TypeError) as exc:
                    report.add("warning", "format_error", f"row {i} column {field}: {exc}", slot.id)
                    _write_cell_text(tc, str(v))
            # else: no data for this column -> keep the prototype's static text (e.g. a 'Total' label)
        for t in tr.iter(qn("a:t")):  # {{@row kind}} markers never show, also in cells with only static text
            if t.text and ROW_MARKER.search(t.text):
                t.text = ROW_MARKER.sub("", t.text)
        # styles, in precedence order
        ncols = len(tr.findall(qn("a:tc")))

        def style_cells(spec: StyleSpec, col: str | None):
            targets = range(ncols) if col is None else col_index.get(col, [])
            for k in targets:
                apply_cell_style(_Cell(tr.findall(qn("a:tc"))[k], table), spec)

        if rt in styles:
            style_cells(styles[rt], None)
        for cols, what in actions_by_row.get(i, []):
            spec = what if isinstance(what, StyleSpec) else styles.get(what)
            if spec is None:
                report.add("warning", "unknown_style", f"rule style '{what}' not in style map", slot.id)
                continue
            for col in cols or [None]:
                style_cells(spec, col)
        ds = row.get("style")
        if isinstance(ds, str):
            ds = {None: ds}
        for col, key in (ds or {}).items():
            if key in styles:
                style_cells(styles[key], col)
            else:
                report.add("warning", "unknown_style", f"row {i}: style key '{key}' not in style map", slot.id)
        raw = row.get("raw_style")
        if raw:
            if not slot.allow_inline_style:
                report.add("warning", "inline_style_blocked", f"row {i}: raw_style ignored (allow_inline_style is off)", slot.id)
            else:
                items = raw.items() if all(isinstance(v, dict) for v in raw.values()) else [(None, raw)]
                for col, spec in items:
                    style_cells(raw_style(spec), col)
                    report.inline_overrides += 1
    return SlotReport(slot=slot.id, type="table", rows=len(types)), types


def _cell_text(tc) -> str:
    return "".join(t.text or "" for t in tc.iter(qn("a:t")))


def apply_merges(gframe, slot: TableSlot, row_types: list[str]) -> int:
    """Merge (or blank) repeated values in the data rows currently in this table. Returns the number of spans.

    Runs after pagination, once per page, so a span never crosses a slide and every continuation slide
    shows the value again at its top. Only the anchor keeps its text; covered cells are emptied.
    """
    spec = slot.merge
    if spec is None or not spec.columns:
        return 0
    tbl = gframe.table._tbl
    data_trs = list(tbl.tr_lst)[slot.header_rows:]
    if len(data_trs) != len(row_types):
        return 0
    width = len(data_trs[0].findall(qn("a:tc"))) if data_trs else len(slot.columns)
    names = expanded_names(slot, width - len(slot.columns) + 1) if slot.repeat_columns else list(slot.columns)
    cols = [names.index(c) for c in spec.columns if c in names]
    bounds = [names.index(c) for c in spec.within if c in names]
    grid = []
    for tr in data_trs:
        tcs = tr.findall(qn("a:tc"))
        row = []
        for c in range(len(names)):
            tc = tcs[c] if c < len(tcs) else None
            spanned = tc is None or tc.get("hMerge") in ("1", "true") or int(tc.get("gridSpan", "1")) > 1
            row.append(None if spanned else _cell_text(tc).strip())
        grid.append(row)
    spans = plan_merges(grid, row_types, cols, set(spec.row_types), bounds)
    for c, start, n in spans:
        anchor = data_trs[start].findall(qn("a:tc"))[c]
        if spec.mode == "merge":
            anchor.set("rowSpan", str(n))
        for tr in data_trs[start + 1:start + n]:
            tc = tr.findall(qn("a:tc"))[c]
            _write_cell_text(tc, "")
            if spec.mode == "merge":
                tc.set("vMerge", "1")
    return len(spans)


# ================================================================== charts
XY_TYPES = {XL_CHART_TYPE.XY_SCATTER, XL_CHART_TYPE.XY_SCATTER_LINES, XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS,
            XL_CHART_TYPE.XY_SCATTER_SMOOTH, XL_CHART_TYPE.XY_SCATTER_SMOOTH_NO_MARKERS}
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_DPT_BEFORE = {f"{C}{n}" for n in ("dLbls", "trendline", "errBars", "cat", "val", "xVal", "yVal", "smooth", "extLst", "shape", "bubbleSize", "bubble3D")}


def _sers(chart):
    return chart._chartSpace.findall(f".//{C}ser")


def fill_chart(gframe, slot: ChartSlot, value: dict, styles: dict[str, StyleSpec], report: RenderReport,
               colors: dict[str, str] | None = None) -> SlotReport:
    """Write the data into the native chart, then colour slices / bars / series named in the deck's colour list."""
    from .chartdata import apply_axis, apply_label_format, apply_name_colors, apply_rules

    sr = _fill_chart(gframe, slot, value, styles, report)
    cs = gframe.chart_part._element
    if colors and slot.chart_kind != "waterfall":  # a waterfall's bars are coloured by kind
        apply_name_colors(cs, colors)
    if slot.axis:
        apply_axis(cs, slot.axis.model_dump(exclude_none=True))
    if slot.label_format:
        apply_label_format(cs, slot.label_format)
    if slot.rules and slot.chart_kind not in ("xy", "bubble", "waterfall"):
        apply_rules(cs, [r.model_dump() for r in slot.rules], value or {})
    return sr


def _fill_chart(gframe, slot: ChartSlot, value: dict, styles: dict[str, StyleSpec], report: RenderReport) -> SlotReport:
    chart = gframe.chart
    value = value or {}
    series = value.get("series", [])
    # series named like the template's series go where those were (same look; in a combo, the same plot), the rest
    # follow in the order sent -- so wiring "Benchmark" to any query column still puts it on the line
    names_t = [(s.findtext(f"{C}tx//{C}v") or "") for s in _sers(chart)]
    if series and "rows" not in value and any(s.get("name") in names_t for s in series):
        by = {s.get("name"): s for s in series}
        series = [by[n] for n in names_t if n in by] + [s for s in series if s.get("name") not in names_t]
        value = {**value, "series": series}
    plots = chart._chartSpace.findall(f".//{C}plotArea/*")
    plot_kinds = [p.tag for p in plots if p.tag.endswith("Chart")]
    if len(plot_kinds) > 1:
        report.add("warning", "combo_chart", "combo chart: series are assigned to plots in template order", slot.id)
    snapshot = []
    for ser in _sers(chart):
        snapshot.append((copy.deepcopy(ser.find(f"{C}spPr")), copy.deepcopy(ser.find(f"{C}marker"))))
    from .chartdata import CUSTOM_PLOTS, kind_of, plot_kinds, write_chart

    kinds = plot_kinds(chart._chartSpace)
    if slot.chart_kind == "waterfall":
        from .chartdata import is_waterfall, write_waterfall
        from .ooxml import unlink_external_chart_data

        if not is_waterfall(chart._chartSpace):
            report.add("error", "not_a_waterfall", "the chart is set up as a waterfall but isn't a stacked chart with an invisible first series", slot.id)
            return SlotReport(slot=slot.id, type="chart", details={})
        unlink_external_chart_data(gframe.chart_part)
        for problem in write_waterfall(gframe.chart_part, value.get("rows") or []):
            report.add("error", "waterfall_data", problem, slot.id)
        return SlotReport(slot=slot.id, type="chart", details={"bars": len(value.get("rows") or [])})
    if CUSTOM_PLOTS & set(kinds):  # bubble, stock, pie-of-pie: python-pptx can't rewrite these, so write the XML directly
        from .ooxml import unlink_external_chart_data

        linked = unlink_external_chart_data(gframe.chart_part)
        if linked:
            report.add("info", "chart_unlinked", f"the chart was linked to an outside workbook ({linked}); its data is now embedded in the deck", slot.id)
        if "stockChart" in kinds and len(series) not in (3, 4):
            report.add("error", "stock_series", f"a stock chart takes 3 series (high, low, close) or 4 (open, high, low, close); got {len(series)}", slot.id)
            value = {**value, "series": series[:4]}
            series = value["series"]
        template_count = write_chart(gframe.chart_part, kind_of(kinds), value)
        if len(series) > template_count:
            report.add("warning", "extra_series", f"{len(series) - template_count} series beyond the template's {template_count}; they reuse the last series' look", slot.id)
        return SlotReport(slot=slot.id, type="chart", details={"series": len(series), "categories": len(value.get("categories", []))})
    is_xy = slot.chart_kind == "xy" or chart.chart_type in XY_TYPES
    if is_xy:
        cd = XyChartData()
        for s in series:
            sd = cd.add_series(s.get("name", ""))
            for pt in s.get("points", []):
                sd.add_data_point(pt[0], pt[1])
    else:
        cats = value.get("categories", [])
        cd = CategoryChartData(number_format=value.get("number_format") or slot.number_format or "General")
        cd.categories = cats
        for s in series:
            vals = s.get("values", [])
            if len(vals) != len(cats):
                report.add("error", "series_length", f"series '{s.get('name')}' has {len(vals)} values for {len(cats)} categories", slot.id)
            cd.add_series(s.get("name", ""), vals)
    template_count = len(snapshot)
    from .ooxml import unlink_external_chart_data

    linked = unlink_external_chart_data(gframe.chart_part)
    if linked:
        report.add("info", "chart_unlinked", f"the chart was linked to an outside workbook ({linked}); its data is now embedded in the deck", slot.id)
    chart.replace_data(cd)
    sers = _sers(chart)
    if len(series) > template_count:
        report.add("warning", "extra_series", f"{len(series) - template_count} series beyond the template's {template_count}; add series_styles to style them", slot.id)
    for i, s in enumerate(series):
        key = s.get("style")
        if key and key in slot.series_styles and i < len(sers):
            src = slot.series_styles[key]
            if src < len(snapshot):
                _apply_series_snapshot(sers[i], *snapshot[src])
        elif key and key not in slot.series_styles:
            report.add("warning", "unknown_series_style", f"series style '{key}' not in series_styles", slot.id)
    for hl in value.get("highlight", []) if not is_xy else []:
        _highlight_point(chart, sers, value.get("categories", []), hl, styles, report, slot.id)
    return SlotReport(slot=slot.id, type="chart", details={"series": len(series), "categories": len(value.get("categories", []))})


def normalize_chart_ids(chart) -> int:
    """Rewrite negative axis ids (python-pptx writes e.g. -2068027336) into the schema's range.

    Microsoft's Open XML SDK accepts c:axId/c:crossAx values 0..2147483647; PowerPoint tolerates negatives
    but the validator rejects them. Each negative id maps to id + 2**31 (distinct negatives stay distinct),
    bumped past any id already in use, and every occurrence maps the same way so axis references hold.
    """
    els = list(chart._chartSpace.iter(f"{C}axId", f"{C}crossAx"))
    used = {int(el.get("val")) for el in els if el.get("val") and not el.get("val").startswith("-")}
    mapping: dict[int, int] = {}
    n = 0
    for el in els:
        v = el.get("val")
        if not v or not v.startswith("-"):
            continue
        old = int(v)
        if old not in mapping:
            new = (old + 2**31) % 2**31
            while new in used:
                new = (new + 1) % 2**31
            used.add(new)
            mapping[old] = new
        el.set("val", str(mapping[old]))
        n += 1
    return n


def _apply_series_snapshot(ser, spPr, marker) -> None:
    old = ser.find(f"{C}spPr")
    if old is not None:
        ser.remove(old)
    anchor = ser.find(f"{C}tx") if ser.find(f"{C}tx") is not None else ser.find(f"{C}order")
    if spPr is not None:
        anchor.addnext(copy.deepcopy(spPr))
        anchor = ser.find(f"{C}spPr")
    if marker is not None and ser.getparent().tag in (f"{C}lineChart", f"{C}scatterChart", f"{C}radarChart"):
        old_m = ser.find(f"{C}marker")
        if old_m is not None:
            ser.remove(old_m)
        anchor.addnext(copy.deepcopy(marker))


def _highlight_point(chart, sers, cats, hl: dict, styles, report, slot_id) -> None:
    cat, key = hl.get("category"), hl.get("style", "highlight")
    series_idx = hl.get("series", 0)
    if cat not in cats or series_idx >= len(sers):
        report.add("warning", "bad_highlight", f"highlight category '{cat}' not found", slot_id)
        return
    spec = styles.get(key)
    if spec is None or not spec.fill:
        report.add("warning", "unknown_style", f"highlight style '{key}' needs a fill in the style map", slot_id)
        return
    from .chartdata import point_fill

    point_fill(sers[series_idx], cats.index(cat), spec.fill)


# ================================================================== images
def _decode_image(value: Any) -> bytes:
    if isinstance(value, dict):
        value = value.get("data_uri") or value.get("base64") or value.get("data")
    if not isinstance(value, str):
        raise ValueError("image payload must be a data URI or base64 string (URLs are not fetched in the prototype)")
    if value.startswith("data:"):
        value = value.split(",", 1)[1]
    return base64.b64decode(value)


def fill_image(shape, slot: ImageSlot, value: Any, report: RenderReport) -> SlotReport:
    from PIL import Image

    blob = _decode_image(value)
    fit = (value.get("fit") if isinstance(value, dict) else None) or slot.fit
    _, rId = shape.part.get_or_add_image_part(io.BytesIO(blob))
    blip = shape._element.blipFill.find(f"{A}blip")
    blip.set(qn("r:embed"), rId)
    shape.crop_left = shape.crop_right = shape.crop_top = shape.crop_bottom = 0
    w, h = Image.open(io.BytesIO(blob)).size
    fw, fh = shape.width, shape.height
    ir, fr = w / h, fw / fh
    if fit == "contain":
        if ir > fr:
            nh = int(fw / ir)
            shape.top, shape.height = shape.top + (fh - nh) // 2, nh
        else:
            nw = int(fh * ir)
            shape.left, shape.width = shape.left + (fw - nw) // 2, nw
    elif fit == "cover":
        if ir > fr:
            excess = 1 - fr / ir
            shape.crop_left = shape.crop_right = excess / 2
        else:
            excess = 1 - ir / fr
            shape.crop_top = shape.crop_bottom = excess / 2
    return SlotReport(slot=slot.id, type="image", details={"fit": fit, "pixels": [w, h]})


def table_font_bases(gframe, resolver: FontResolver) -> list[tuple[Any, float]]:
    """Snapshot each run's effective size so shrinking can be re-applied from the original sizes."""
    out = []
    for tr in gframe.table._tbl.tr_lst:
        for tc in tr.findall(qn("a:tc")):
            body = tc.find(qn("a:txBody"))
            for p in body.findall(qn("a:p")):
                for r in p.findall(qn("a:r")):
                    size = resolver.resolve(r, p, body).size
                    rPr = r.find(qn("a:rPr"))
                    if rPr is None:
                        rPr = r.makeelement(qn("a:rPr"), {"lang": "en-US"})
                        r.insert(0, rPr)
                    out.append((rPr, size))
    return out


def apply_font_scale(bases: list[tuple[Any, float]], scale: float) -> None:
    for rPr, size in bases:
        rPr.set("sz", str(int(round(size * scale * 100))))


__all__ = ["fill_text_slot", "fill_table", "apply_merges", "fill_chart", "fill_image", "table_font_bases", "apply_font_scale", "set_color", "EMU_PER_PT"]


def clear_optional_slot(shape, slot) -> str:
    """An optional component with no data this time: no template examples or {{tokens}} may show through.
    Tables keep their header rows only, text boxes are emptied, charts and pictures are removed.
    Returns what was done (for the report)."""
    from pptx.oxml.ns import qn

    from .models import TableSlot, TextSlot
    from .ooxml import remove_shape
    from .text import keep_empty_paragraph_size

    if isinstance(slot, TableSlot) and getattr(shape, "has_table", False) and shape.has_table:
        first = min((spec.proto_row for spec in slot.row_types.values()), default=0)
        tbl = shape.table._tbl
        trs = list(tbl.tr_lst)
        if first <= 0 or first >= len(trs):
            remove_shape(shape)
            return "removed"
        for tr in trs[first:]:
            tbl.remove(tr)
        shape.height = sum(int(tr.get("h", "0")) for tr in tbl.tr_lst) or shape.height
        return "header only"
    if isinstance(slot, TextSlot) and getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        body = shape.text_frame._txBody
        paras = body.findall(qn("a:p"))
        for p in paras[1:]:
            body.remove(p)
        p = paras[0]
        for t in p.iter(qn("a:t")):
            t.text = ""
        keep_empty_paragraph_size(p)  # the empty line keeps the template's font size
        for child in list(p):
            if child.tag in (qn("a:r"), qn("a:br"), qn("a:fld")):
                p.remove(child)
        return "emptied"
    remove_shape(shape)
    return "removed"
