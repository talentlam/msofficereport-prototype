"""Analyzer: walk a PPTX, propose slots and a draft manifest, and carry mappings over from a previous version."""
from __future__ import annotations

import io
import re
from collections import Counter, OrderedDict
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.oxml.ns import qn

from . import text as T
from .fonts import FontResolver, font_status
from .models import (ChartSlot, ImageSlot, Locator, Manifest, RepeatColumns, RowTypeSpec, SlideSpec, TableSlot, TextSlot,
                     TocSlot)
from .ooxml import iter_shapes
from .render import XY_TYPES
from .template_edit import paragraphs

def _auto_field(sh) -> bool:
    """Slide number, date and footer placeholders: PowerPoint fills them itself, so they aren't hard-coded data."""
    from pptx.enum.shapes import PP_PLACEHOLDER

    if sh.is_placeholder and sh.placeholder_format.type in (PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER):
        return True
    return sh.has_text_frame and any(f.get("type", "").startswith(("slidenum", "datetime"))
                                     for f in sh.text_frame._txBody.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}fld"))


def _field_kind(sh) -> str | None:
    """'slide_number' or 'date' when the text box holds PowerPoint's own field (kept up to date by PowerPoint)."""
    for f in sh.text_frame._txBody.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}fld"):
        t = f.get("type", "")
        if t == "slidenum":
            return "slide_number"
        if t.startswith("datetime"):
            return "date"
    return None


_DATAISH = re.compile(r"(\d[\d,.]*\s*%?|\$\s?\d|\b(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sept?(ember)?|oct(ober)?|nov(ember)?|dec(ember)?)\b|\bq[1-4]\b|\b20\d\d\b)", re.I)


def slugify(name: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip()).strip("_").lower()
    return s or "slot"


def _is_default_name(name: str) -> bool:
    return bool(re.match(r"^(table|chart|picture|textbox|text box|title|subtitle|content placeholder|rectangle|graphic frame|oval|google shape)\s*\d*$", name.strip(), re.I))


def _row_signature(tr) -> tuple:
    tcs = tr.findall(qn("a:tc"))
    first = tcs[0] if tcs else None
    fill = None
    if first is not None:
        tcPr = first.find(qn("a:tcPr"))
        if tcPr is not None:
            sf = tcPr.find(qn("a:solidFill"))
            if sf is not None and len(sf):
                fill = sf[0].get("val")
    bold = color = size = None
    for r in tr.iter(qn("a:r")):
        rPr = r.find(qn("a:rPr"))
        if rPr is not None:
            bold = rPr.get("b")
            size = rPr.get("sz")
            sf = rPr.find(qn("a:solidFill"))
            if sf is not None and len(sf):
                color = sf[0].get("val")
        break
    span = int(first.get("gridSpan", "1")) > 1 if first is not None else False
    return (fill, bold, color, span, size)


def _cell_text(tc) -> str:
    return "".join(t.text or "" for t in tc.iter(qn("a:t")))


_SCHEME_ALIAS = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2"}


def theme_colors(prs) -> dict[str, str]:
    """The deck's theme colours as '#RRGGBB' by name (accent1..6, dk1/lt1/dk2/lt2, hlink, and tx1/bg1/tx2/bg2)."""
    from lxml import etree

    try:
        master = prs.slide_masters[0]
        theme = next(r.target_part for r in master.part.rels.values() if r.reltype.endswith("/theme"))
        root = etree.fromstring(theme.blob)
    except Exception:  # noqa: BLE001 - a theme is optional
        return {}
    out = {}
    scheme = root.find(".//" + qn("a:clrScheme"))
    for el in scheme if scheme is not None else []:
        name = etree.QName(el).localname
        c = el.find(qn("a:srgbClr"))
        sysc = el.find(qn("a:sysClr"))
        val = c.get("val") if c is not None else sysc.get("lastClr") if sysc is not None else None
        if val:
            out[name] = f"#{val.upper()}"
    for alias, real in _SCHEME_ALIAS.items():
        if real in out:
            out[alias] = out[real]
    return out


def _color(el, theme: dict[str, str]) -> str | None:
    """'#RRGGBB' of a:solidFill (scheme colours resolved through the theme; tints/shades ignored)."""
    if el is None:
        return None
    sf = el.find(qn("a:solidFill"))
    if sf is None:
        return None
    c = sf.find(qn("a:srgbClr"))
    if c is not None:
        return f"#{c.get('val', '').upper()}"
    sc = sf.find(qn("a:schemeClr"))
    if sc is not None:
        return theme.get(sc.get("val", ""))
    return None


def row_looks(gframe, resolver, theme: dict[str, str]) -> list[dict]:
    """How each row of a table looks in the template (its first cell with text, else its first cell): fill, text
    colour, bold, italic, size and font. Rows are the examples each row type copies, so this is their style."""
    out = []
    for tr in gframe.table._tbl.tr_lst:
        tcs = tr.findall(qn("a:tc"))
        tc = next((c for c in tcs if _cell_text(c).strip()), tcs[0] if tcs else None)
        look: dict[str, Any] = {}
        if tc is not None:
            look["fill"] = _color(tc.find(qn("a:tcPr")), theme) or next((_color(c.find(qn("a:tcPr")), theme) for c in tcs if _color(c.find(qn("a:tcPr")), theme)), None)
            body = tc.find(qn("a:txBody"))
            p = body.find(qn("a:p")) if body is not None else None
            r = p.find(qn("a:r")) if p is not None else None
            if p is not None:
                rf = resolver.resolve(r, p, body)
                look.update(bold=rf.bold, italic=rf.italic, size=rf.size, font=rf.family)
                rpr = r.find(qn("a:rPr")) if r is not None else None
                look["font_color"] = _color(rpr, theme)
            look["sample"] = _cell_text(tc).strip()[:40]
        out.append(look)
    return out


def analyze_table(gframe, slot_id: str, locator: Locator) -> tuple[TableSlot, list[str]]:
    tbl = gframe.table._tbl
    trs = list(tbl.tr_lst)
    notes: list[str] = []
    header_rows = 1 if len(trs) >= 2 else 0
    # a header can span several rows (cells merged down with rowSpan, e.g. "Return" over "1 yr | 3 yr"): every row a
    # header cell reaches down to is header too, so the data rows below keep their merges intact
    r = 0
    while r < header_rows < len(trs):
        for tc in trs[r].findall(qn("a:tc")):
            header_rows = max(header_rows, r + int(tc.get("rowSpan", "1")))
        r += 1
    header_rows = min(header_rows, max(len(trs) - 1, 0))
    if header_rows > 1:
        notes.append(f"the header is {header_rows} rows deep (merged cells)")
    n_cols = len(trs[0].findall(qn("a:tc")))
    labels: list[list[str]] = [[] for _ in range(n_cols)]
    for tr in trs[:header_rows]:
        k = 0
        for tc in tr.findall(qn("a:tc")):
            span = int(tc.get("gridSpan", "1"))
            t = _cell_text(tc).strip()
            if t and tc.get("hMerge") not in ("1", "true") and tc.get("vMerge") not in ("1", "true"):
                for j in range(k, min(k + span, n_cols)):
                    if t not in labels[j]:
                        labels[j].append(t)
            k += 1
    columns = [slugify(" ".join(lb)) if lb else f"col{k + 1}" for k, lb in enumerate(labels)]
    # dot tokens override column names and hint at types
    column_formats: dict[str, str] = {}
    all_fields: list[str] = []
    for tr in trs[header_rows:]:
        for k, tc in enumerate(tr.findall(qn("a:tc"))):
            for path, filters in T.find_tokens(_cell_text(tc)):
                if path.startswith(".") and len(path) > 1 and path[1:] not in all_fields:
                    all_fields.append(path[1:])
                if path.startswith(".") and k < len(columns):
                    columns[k] = path[1:]
                    if filters.strip("| ") and path[1:] not in column_formats:
                        column_formats[path[1:]] = filters.strip("| ")
    seen = Counter()
    columns = [c if not seen.update([c]) and seen[c] == 1 else f"{c}_{seen[c]}" for c in columns]
    # a dot token in the header row marks a repeated column (a transposed table: one column per fund, say)
    repeat = None
    if header_rows:
        for k, tc in enumerate(trs[0].findall(qn("a:tc"))):
            fields = [p[1:] for p, _ in T.find_tokens(_cell_text(tc)) if p.startswith(".") and len(p) > 1]
            if fields:
                repeat = RepeatColumns(proto_col=k, fields=fields)
                notes.append(f"column {k + 1} repeats once per entry of the data's `columns` ({', '.join(fields)} in the header)")
                break
    data_rows = trs[header_rows:]
    row_types: "OrderedDict[str, RowTypeSpec]" = OrderedDict()
    sig_rows: "OrderedDict[tuple, list[int]]" = OrderedDict()
    for i, tr in enumerate(data_rows, start=header_rows):
        marker = re.search(r"\{\{\s*@row\s+([\w-]+)\s*\}\}", "".join(_cell_text(tc) for tc in tr.findall(qn("a:tc"))))
        if marker:
            row_types.setdefault(marker.group(1), RowTypeSpec(proto_row=i))
            continue
        sig_rows.setdefault(_row_signature(tr), []).append(i)
    if sig_rows and not row_types:
        total_sig = None
        for sig, idxs in sig_rows.items():
            if len(sig_rows) > 1 and any("total" in _cell_text(trs[i].findall(qn("a:tc"))[0]).lower() for i in idxs):
                total_sig = sig  # a total row only counts as its own kind when it's formatted apart from the others
        rest = [s for s in sig_rows if s != total_sig]
        detail_sig = max(rest, key=lambda s: (len(sig_rows[s]), (s[0] is None) + (s[1] not in ("1", "true")), -list(sig_rows).index(s))) if rest else None
        g = 0
        for sig, idxs in sig_rows.items():
            if sig == total_sig:
                name = "total"
            elif sig == detail_sig:
                name = "detail"
            else:
                name = f"group{g}"
                g += 1
            row_types[name] = RowTypeSpec(proto_row=idxs[0])
        if len(sig_rows) == 1:
            notes.append("all data rows share one format: detected a single 'detail' row type")
    if not row_types:
        row_types["detail"] = RowTypeSpec(proto_row=max(header_rows, len(trs) - 1))
        notes.append("table has no data rows; header row reused as the detail prototype")
    for rt, spec in row_types.items():
        for r in trs[spec.proto_row].iter(qn("a:r")):
            rPr = r.find(qn("a:rPr"))
            if rPr is None or rPr.get("sz") is None:
                notes.append(f"prototype row '{rt}' has text without an explicit font size; overflow estimates may be off")
                break
    order = ["group0", "group1", "group2", "detail", "total"]
    ordered = OrderedDict(sorted(row_types.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else 99))
    sample = _table_sample(data_rows, columns, row_types, trs)
    slot = TableSlot(id=slot_id, locator=locator, columns=columns, header_rows=header_rows, row_types=dict(ordered),
                     column_formats=column_formats, repeat_columns=repeat, fields=[f for f in all_fields if f not in columns],
                     sample=sample, style_map={"negative": {"font_color": "#C00000"}, "highlight": {"fill": "#FFF2CC", "bold": True}})
    return slot, notes


def _table_sample(data_rows, columns: list[str], row_types, trs) -> dict | None:
    """The table's own example rows as data (row type + one value per column), so the preview shows what the designer
    typed. Only when no data row holds a placeholder: a row of {{.field}} tokens is a pattern, not an example."""
    if not data_rows or any(T.find_tokens(_cell_text(tc)) for tr in data_rows for tc in tr.findall(qn("a:tc"))):
        return None
    by_row = {spec.proto_row: name for name, spec in row_types.items()}
    sig_type = {_row_signature(trs[spec.proto_row]): name for name, spec in row_types.items()}
    rows = []
    for tr in data_rows:
        i = trs.index(tr)
        rt = by_row.get(i) or sig_type.get(_row_signature(tr)) or next(iter(row_types), "detail")
        tcs = [tc for tc in tr.findall(qn("a:tc")) if tc.get("hMerge") not in ("1", "true")]
        cells = {c: _cell_text(tcs[k]).strip() for k, c in enumerate(columns) if k < len(tcs)}
        if any(cells.values()):
            rows.append({"row_type": rt, "cells": cells})
    return {"rows": rows} if rows else None


def _title_like(shape) -> bool:
    if shape.is_placeholder:
        try:
            return shape.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
        except ValueError:
            return False
    return shape.name.lower().strip() == "title"


def analyze(pptx_bytes: bytes, template_name: str = "template", base: Manifest | None = None) -> dict[str, Any]:
    prs = Presentation(io.BytesIO(pptx_bytes))
    resolver = FontResolver(prs)
    theme = theme_colors(prs)
    slides_out, slots, warnings, candidates = [], [], [], []
    tokens: dict[str, bool] = {}
    token_formats: dict[str, str] = {}
    used_ids: set[str] = set()
    name_counts = Counter()
    split_tokens = 0

    def unique(sid: str) -> str:
        base_id, k = sid, 2
        while sid in used_ids:
            sid = f"{base_id}_{k}"
            k += 1
        used_ids.add(sid)
        return sid

    from .shared import legal_page

    # shapes marked fixed in the previous version, by slide position (slide ids can change between files)
    static: set[tuple[int, int]] = set()
    if base is not None:
        base_pos = {sp.slide_id: k for k, sp in enumerate(base.slides)}
        static = {(base_pos[loc.slide_id], loc.shape_id) for loc in base.static_shapes if loc.slide_id in base_pos}
        # the same file edited in the app (slide ids kept): match by slide id, so inserting a slide shifts nothing
        if {s.slide_id for s in prs.slides} & set(base_pos):
            pos_now = {s.slide_id: k for k, s in enumerate(prs.slides)}
            static = {(pos_now[loc.slide_id], loc.shape_id) for loc in base.static_shapes if loc.slide_id in pos_now}
    static_out: list[Locator] = []

    for idx, slide in enumerate(prs.slides):
        sinfo = {"slide_id": slide.slide_id, "index": idx, "layout": slide.slide_layout.name, "shapes": []}
        for sh in iter_shapes(slide.shapes):
            name_counts[(slide.slide_id, sh.name)] += 1
            if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
                continue
            explicit = sh.name.lower().startswith("slot:")
            base_name = sh.name[5:] if explicit else sh.name
            kind = ("table" if getattr(sh, "has_table", False) and sh.has_table else
                    "chart" if getattr(sh, "has_chart", False) and sh.has_chart else
                    "picture" if sh.shape_type == MSO_SHAPE_TYPE.PICTURE else
                    "text" if getattr(sh, "has_text_frame", False) and sh.has_text_frame else "other")
            text_preview = ""
            if kind == "text":
                text_preview = sh.text_frame.text[:160]
            elif kind == "table":
                text_preview = " | ".join(_cell_text(tc) for tc in sh.table._tbl.tr_lst[0].findall(qn("a:tc")))[:160]
            info = {"shape_id": sh.shape_id, "name": sh.name, "kind": kind, "left": sh.left or 0, "top": sh.top or 0,
                    "width": sh.width or 0, "height": sh.height or 0, "text": text_preview, "slot_id": None,
                    "title": _title_like(sh) if kind == "text" else False,
                    "rows": len(sh.table._tbl.tr_lst) if kind == "table" else None,
                    "row_looks": row_looks(sh, resolver, theme) if kind == "table" else None,
                    "paragraphs": paragraphs(sh, fonts=resolver) if kind in ("text", "table") else [], "fixed": False,
                    "field": _field_kind(sh) if kind == "text" else None}
            # inline tokens
            frames = []
            if kind == "text":
                frames = [sh.text_frame]
            elif kind == "table":
                frames = [c.text_frame for row in sh.table.rows for c in row.cells]
            paras = [p for tf in frames for p in tf.paragraphs]
            if kind == "chart":  # {{placeholders}} in chart and axis titles
                from pptx.text.text import _Paragraph

                from .chartdata import title_paragraphs

                paras += [_Paragraph(p, None) for p in title_paragraphs(sh.chart_part._element)]
            for p in paras:
                full = "".join(r.text for r in p.runs)
                for m in T.TOKEN_RE.finditer(full):
                    path, filters = m.group(1), m.group(2) or ""
                    if path.startswith((".", "@")) or T.is_reserved(path):
                        continue
                    tokens[path] = tokens.get(path, False) or T.token_has_default(filters)
                    first = next((n for n, _ in T.parse_filters(filters) if n != "default"), None)
                    if first and path not in token_formats:
                        token_formats[path] = first
                    for fname, _ in T.parse_filters(filters):
                        if fname not in T.KNOWN_FILTERS:
                            warnings.append({"level": "error", "code": "unknown_formatter", "message": f"slide {idx + 1}, '{sh.name}': unknown formatter '{fname}' in {m.group(0)}"})
                    # split across runs?
                    pos = 0
                    for r in p.runs:
                        if pos < m.start() < pos + len(r.text) and m.end() > pos + len(r.text):
                            split_tokens += 1
                        pos += len(r.text)
            loc = Locator(slide_id=slide.slide_id, shape_id=sh.shape_id, shape_name=sh.name)
            sid = None
            if (idx, sh.shape_id) in static and kind in ("table", "chart", "picture", "text"):
                info["fixed"] = True
                static_out.append(loc)
            elif kind == "table" and explicit and slugify(base_name) in ("toc", "table_of_contents", "contents"):
                sid = unique(slugify(base_name))
                proto = 1 if len(sh.table._tbl.tr_lst) > 1 else 0
                cells = [_cell_text(tc) for tc in sh.table._tbl.tr_lst[proto].findall(qn("a:tc"))]
                cols = [next((p[1:] for p, _ in T.find_tokens(c) if p.startswith(".")), f"col{k + 1}") for k, c in enumerate(cells)]
                slots.append(TocSlot(id=sid, locator=loc, columns=cols, header_rows=proto, proto_row=proto))
            elif kind == "table":
                sid = unique(slugify(base_name) if (explicit or not _is_default_name(base_name)) else f"table_s{idx + 1}")
                slot, notes = analyze_table(sh, sid, loc)
                slots.append(slot)
                warnings += [{"level": "info", "code": "table_note", "message": f"{sid}: {n}", "slot": sid} for n in notes]
            elif kind == "chart":
                if explicit or not _is_default_name(base_name):
                    sid = unique(slugify(base_name))
                else:  # name it after the slide: "Performance" -> performance_chart (chart_s<n> when the slide has no title)
                    title = next((x.text_frame.text for x in slide.shapes if x.is_placeholder and x.has_text_frame
                                  and x.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)), "")
                    stem = slugify(title)[:40].strip("_") if title.strip() else ""
                    sid = unique(f"{stem}_chart" if stem and not T.find_tokens(title) else f"chart_s{idx + 1}")
                from .chartdata import read_chart

                rc = read_chart(sh.chart_part._element)  # straight from the XML: every chart type, no python-pptx plot lookup
                plots, series, cats = rc["plots"], rc["series"], rc["categories"]
                slots.append(ChartSlot(id=sid, locator=loc, chart_kind=rc["kind"], sample=rc["data"],
                                       series_styles={slugify(n): k for k, n in enumerate(series)} if len(series) > 1 and rc["kind"] != "waterfall" else {}))
                if rc["kind"] == "waterfall":
                    warnings.append({"level": "info", "code": "waterfall", "message": f"{sid}: waterfall chart; the data sends one row per bar (label, value, kind: start / change / total) and the bars are stacked from the running total", "slot": sid})
                from .chartdata import describe_chart

                info["chart"] = {"plots": plots, "series": series, "categories": [str(c) for c in cats], "label": describe_chart(sh.chart_part._element)}
                if len(plots) > 1:
                    warnings.append({"level": "info", "code": "combo_chart", "message": f"{sid}: {info['chart']['label'].lower()}; a series named like one in the template goes to the same part of the chart ({', '.join(series)}), others follow in order", "slot": sid})
            elif kind == "picture" and explicit:
                sid = unique(slugify(base_name))
                slots.append(ImageSlot(id=sid, locator=loc))
            elif kind == "text" and explicit:
                sid = unique(slugify(base_name))
                own = sh.text_frame.text.replace("\x0b", "\n").strip()
                slots.append(TextSlot(id=sid, locator=loc, type="rich_text",
                                      sample=own if own and not T.find_tokens(own) else None))
            elif kind == "text" and not T.find_tokens(sh.text_frame.text) and _DATAISH.search(sh.text_frame.text or "") and not info["title"] \
                    and not _auto_field(sh):
                candidates.append({"slide": idx + 1, "shape_id": sh.shape_id, "name": sh.name, "kind": "text",
                                   "reason": "text looks like data (numbers/dates) but has no tokens", "confidence": 0.6})
            elif kind == "picture":
                candidates.append({"slide": idx + 1, "shape_id": sh.shape_id, "name": sh.name, "kind": "picture",
                                   "reason": "picture could be an image slot (e.g. client logo); name it slot:<id> to bind it", "confidence": 0.3})
            info["slot_id"] = sid
            sinfo["shapes"].append(info)
        sinfo["legal"] = bool(slides_out) and legal_page(slide, prs.slide_height) is not None
        slides_out.append(sinfo)

    # fonts used by slots/text
    for slide in prs.slides:
        for sh in iter_shapes(slide.shapes):
            if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                body = sh.text_frame._txBody
                for p in body.findall(qn("a:p")):
                    for r in p.findall(qn("a:r")):
                        resolver.resolve(r, p, body)
            if getattr(sh, "has_table", False) and sh.has_table:
                for tr in sh.table._tbl.tr_lst:
                    for tc in tr.findall(qn("a:tc")):
                        body = tc.find(qn("a:txBody"))
                        for p in body.findall(qn("a:p")):
                            for r in p.findall(qn("a:r")):
                                resolver.resolve(r, p, body)
    for fam in sorted(resolver.missing):
        warnings.append({"level": "warning", "code": "font_not_bundled", "message": f"font '{fam}' has no metric-compatible file bundled; overflow estimates and previews use a fallback (upload it under Setup → Fonts)"})
    for (sid_, name), n in name_counts.items():
        if n > 1:
            warnings.append({"level": "warning", "code": "duplicate_shape_name", "message": f"shape name '{name}' appears {n} times on one slide; slot ids are taken from names"})
    if split_tokens:
        warnings.append({"level": "info", "code": "split_tokens", "message": f"{split_tokens} token(s) are split across text runs by PowerPoint; the engine handles this"})

    from .headerfooter import master_tokens, scan as scan_header_footer

    for path, fmt in master_tokens(prs).items():  # text on the slide master / layouts is shown on every slide
        tokens.setdefault(path, False)
        if fmt:
            token_formats.setdefault(path, fmt)
    header_footer = scan_header_footer(prs)

    manifest = Manifest(template=template_name, tokens=sorted(tokens), optional_tokens=sorted(p for p, d in tokens.items() if d),
                        token_formats=token_formats,
                        slides=[SlideSpec(slide_id=s["slide_id"], legal=s["legal"]) for s in slides_out], slots=slots,
                        static_shapes=static_out)
    mapping = None
    if base is not None:
        table_rows = {}
        for slide in prs.slides:
            for sh in iter_shapes(slide.shapes):
                if getattr(sh, "has_table", False) and sh.has_table:
                    table_rows[(slide.slide_id, sh.shape_id)] = len(sh.table._tbl.tr_lst)
        manifest, mapping = carry_over(base, manifest, slides_out, table_rows)
    if manifest.header_footer is not None:  # did someone change the header & footer in PowerPoint?
        from .headerfooter import check as check_header_footer

        header_footer["check"] = check_header_footer(prs, manifest.header_footer.model_dump(),
                                                     {sp.slide_id: sp.header_footer for sp in manifest.slides})
    return {
        "manifest": manifest.model_dump(mode="json"),
        "slides": slides_out,
        "slide_size": [prs.slide_width, prs.slide_height],
        "warnings": warnings,
        "fonts": [font_status(f) for f in sorted(resolver.used)],
        "header_footer": header_footer,
        "theme_colors": theme,
        "candidates": candidates,
        "mapping": mapping,
    }


def _carry_fields(fields: dict, renamed: dict[str, str]) -> dict:
    from .fieldinfo import rename

    for old, new in renamed.items():
        fields = rename(fields, old, new)
    return fields


def carry_over(base: Manifest, cand: Manifest, cand_slides: list[dict], table_rows: dict | None = None) -> tuple[Manifest, dict]:
    """Carry slot configuration from a previous version onto a re-uploaded template.

    Match order: same slot id -> same shape id and type on the slide at the same position -> only slot of that type on that slide.
    """
    base_by_id = {s.id: s for s in base.slots}
    base_slide_pos = {sp.slide_id: k for k, sp in enumerate(base.slides)}
    cand_slide_pos = {s["slide_id"]: s["index"] for s in cand_slides}
    matched, renamed, new, used = [], {}, [], set()
    out_slots = []
    for cs in cand.slots:
        b = base_by_id.get(cs.id)
        how = "id" if b and b.type == cs.type else None
        if not how:
            for bs in base.slots:
                if bs.id in used or bs.type != cs.type:
                    continue
                same_pos = base_slide_pos.get(bs.locator.slide_id) == cand_slide_pos.get(cs.locator.slide_id)
                if same_pos and bs.locator.shape_id == cs.locator.shape_id:
                    b, how = bs, "shape"
                    break
        if not how:
            same = [bs for bs in base.slots if bs.id not in used and bs.type == cs.type and base_slide_pos.get(bs.locator.slide_id) == cand_slide_pos.get(cs.locator.slide_id)]
            same_c = [x for x in cand.slots if x.type == cs.type and cand_slide_pos.get(x.locator.slide_id) == cand_slide_pos.get(cs.locator.slide_id)]
            if len(same) == 1 and len(same_c) == 1:
                b, how = same[0], "position"
        if how and b is not None:
            used.add(b.id)
            merged = b.model_copy(deep=True)
            merged.locator = cs.locator
            # an id the analyzer made up (the shape still has PowerPoint's default name) never renames a known slot:
            # its bindings, data and contract stay as they were; a name given in PowerPoint does rename it
            merged.id = b.id if (b.id != cs.id and _is_default_name(cs.locator.shape_name)) else cs.id
            if isinstance(merged, TableSlot) and isinstance(cs, TableSlot):
                n_rows = (table_rows or {}).get((cs.locator.slide_id, cs.locator.shape_id),
                                                max(spec.proto_row for spec in cs.row_types.values()) + 1)
                merged.header_rows = cs.header_rows  # the header's depth is the file's structure (merged header rows)
                if any(spec.proto_row >= n_rows or spec.proto_row < cs.header_rows for spec in merged.row_types.values()):
                    merged.row_types = cs.row_types  # prototype rows were removed or are now header: fall back to detection
                if len(cs.columns) != len(merged.columns):
                    merged.columns = cs.columns
                merged.column_formats = {**merged.column_formats, **cs.column_formats}  # formats typed in the file win
                if cs.repeat_columns is None:
                    merged.repeat_columns = None
                elif merged.repeat_columns is None:
                    merged.repeat_columns = cs.repeat_columns
                else:
                    merged.repeat_columns = merged.repeat_columns.model_copy(update={"proto_col": cs.repeat_columns.proto_col, "fields": cs.repeat_columns.fields})
            out_slots.append(merged)
            matched.append({"slot": cs.id, "base_slot": b.id, "by": how})
            if b.id != cs.id:
                renamed[b.id] = cs.id
        else:
            out_slots.append(cs)
            new.append(cs.id)
    missing = [s.id for s in base.slots if s.id not in used]
    slides = []
    base_slides_by_pos = {k: sp for k, sp in enumerate(base.slides)}
    base_by_sid = {sp.slide_id: sp for sp in base.slides}
    same_file = any(s["slide_id"] in base_by_sid for s in cand_slides)  # edited in the app: ids are stable
    for s in cand_slides:
        prev = base_by_sid.get(s["slide_id"]) if same_file else base_slides_by_pos.get(s["index"])
        slides.append(SlideSpec(slide_id=s["slide_id"], include_if=prev.include_if if prev else None, repeat=prev.repeat if prev else None,
                                section=prev.section if prev else None, header_footer=prev.header_footer if prev else True, legal=s.get("legal", False)))
    shared = _carry_shared(base.shared, renamed, out_slots, slides, base.slides)
    # a shared cover asks for values of its own (the client's name, the period) that the deck's text doesn't mention
    tokens = sorted({*cand.tokens, *(t for line in (shared.cover.fields.values() if shared and shared.cover else ())
                                     for t, _ in T.find_tokens(line) if not t.startswith(("slide.", ".", "@")))})
    merged_manifest = cand.model_copy(update={
        "slots": out_slots, "slides": slides, "version": base.version + 1, "template": base.template,
        "locale": base.locale, "style_map": base.style_map, "fields": _carry_fields(base.fields, renamed),
        "header_footer": base.header_footer, "shared": shared, "tokens": tokens,
        "token_defaults": {k: v for k, v in base.token_defaults.items() if k in tokens},
        "optional_tokens": sorted({*cand.optional_tokens, *(k for k in base.token_defaults if k in tokens)}),
    })
    return merged_manifest, {"matched": matched, "renamed": renamed, "new": new, "missing": missing}


def _carry_shared(shared, renamed: dict[str, str], slots: list, slides: list, base_slides: list):
    """Shared pages keep their place: the disclosures box follows a rename, the cover follows its slide (by id, or
    by position in a re-uploaded file). A place that is no longer in the deck is dropped."""
    if shared is None:
        return None
    from .models import CoverPlace, DisclosurePlace, SharedPages

    cover = None
    if shared.cover is not None:
        ids = [s.slide_id for s in slides]
        pos = next((k for k, s in enumerate(base_slides) if s.slide_id == shared.cover.slide_id), None)
        sid = shared.cover.slide_id if shared.cover.slide_id in ids else ids[pos] if pos is not None and pos < len(ids) else None
        cover = CoverPlace(page=shared.cover.page, slide_id=sid, fields=shared.cover.fields) if sid is not None else None
    disc = None
    if shared.disclosures is not None:
        slot = renamed.get(shared.disclosures.slot, shared.disclosures.slot)
        disc = DisclosurePlace(slot=slot) if any(s.id == slot for s in slots) else None
    return SharedPages(cover=cover, disclosures=disc) if cover or disc else None
