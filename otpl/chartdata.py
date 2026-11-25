"""Read and write a native chart's data straight from the chart XML, for every chart type.

python-pptx's `replace_data` covers the common plots (bar/column, line, area, pie, doughnut, radar, scatter) and the
engine keeps using it for those. It can't read or write bubble, stock or pie-of-pie / bar-of-pie charts, so for
them (and to read any chart's data) this module edits the series caches and the embedded workbook directly:

    read_chart(chart_space)  -> {"plots", "kind", "series", "categories", "data"}   # data = payload shape
    write_chart(chart_part, kind, data) -> number of template series reused

Payload shapes: category kinds {"categories": [...], "series": [{"name", "values"}]};
xy {"series": [{"name", "points": [[x, y], ...]}]}; bubble {"series": [{"name", "points": [[x, y, size], ...]}]}.
Pure functions over lxml elements and bytes; formatting (series fills, markers, labels, axes) is left untouched.
"""
from __future__ import annotations

import copy
import io
from typing import Any

from lxml import etree

C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
C = "{%s}" % C_NS
NS = {"c": C_NS}

# plots python-pptx's replace_data can't handle
CUSTOM_PLOTS = {"bubbleChart", "stockChart", "ofPieChart"}
# in a c:ser, the elements that may follow each data element (schema order), so a new one goes in the right place
_AFTER = {
    "tx": ("spPr", "invertIfNegative", "pictureOptions", "marker", "dPt", "dLbls", "trendline", "errBars", "explosion",
           "cat", "val", "xVal", "yVal", "smooth", "bubbleSize", "bubble3D", "shape", "extLst"),
    "cat": ("val", "smooth", "shape", "extLst"),
    "val": ("smooth", "shape", "extLst"),
    "xVal": ("yVal", "smooth", "bubbleSize", "bubble3D", "extLst"),
    "yVal": ("smooth", "bubbleSize", "bubble3D", "extLst"),
    "bubbleSize": ("bubble3D", "extLst"),
}


def _local(el) -> str:
    return etree.QName(el).localname


def _num(v: Any):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else f


def _cache(el) -> list:
    """Point values of a c:cat / c:val / c:xVal ... element (strRef, numRef, multiLvlStrRef or literal), by index."""
    if el is None:
        return []
    lvl = el.find(".//c:lvl", NS)  # multi-level categories: use the innermost level
    src = lvl if lvl is not None else el
    cnt = el.find(".//c:ptCount", NS)
    out: list = [None] * (int(cnt.get("val")) if cnt is not None else 0)
    for p in src.iterfind(".//c:pt", NS):
        i = int(p.get("idx"))
        if i >= len(out):
            out += [None] * (i + 1 - len(out))
        out[i] = p.findtext("c:v", namespaces=NS)
    return out


def plot_kinds(chart_space) -> list[str]:
    pa = chart_space.find(".//c:plotArea", NS)
    return [_local(p) for p in pa if _local(p).endswith("Chart")] if pa is not None else []


def kind_of(plots: list[str]) -> str:
    if "bubbleChart" in plots:
        return "bubble"
    if "scatterChart" in plots:
        return "xy"
    return "category"


def read_chart(chart_space) -> dict:
    """The chart's own data, in the payload shape for its kind (used as its example data)."""
    plots = plot_kinds(chart_space)
    if is_waterfall(chart_space):
        rows, _ = read_waterfall(chart_space)
        return {"plots": plots, "kind": "waterfall", "series": ["Base", "Value"],
                "categories": [r["label"] for r in rows], "data": {"rows": rows}}
    kind = kind_of(plots)
    sers = chart_space.findall(".//c:plotArea//c:ser", NS)
    names = [s.findtext("c:tx//c:v", namespaces=NS) or f"Series {i + 1}" for i, s in enumerate(sers)]
    if kind in ("xy", "bubble"):
        series = []
        for s, n in zip(sers, names):
            xs, ys, bs = _cache(s.find("c:xVal", NS)), _cache(s.find("c:yVal", NS)), _cache(s.find("c:bubbleSize", NS))
            if not xs:
                xs = list(range(1, len(ys) + 1))
            pts = [[_num(x), _num(y)] + ([_num(bs[i]) if i < len(bs) else None] if kind == "bubble" else []) for i, (x, y) in enumerate(zip(xs, ys))]
            series.append({"name": n, "points": pts})
        return {"plots": plots, "kind": kind, "series": names, "categories": [], "data": {"series": series}}
    cats = [("" if c is None else c) for c in _cache(sers[0].find("c:cat", NS))] if sers else []
    series = [{"name": n, "values": [_num(v) for v in _cache(s.find("c:val", NS))]} for s, n in zip(sers, names)]
    for s in series:  # categories and values line up (a ragged cache would fail validation)
        s["values"] = (s["values"] + [None] * len(cats))[: len(cats)] if cats else s["values"]
    if not cats and series:
        cats = [str(i + 1) for i in range(len(series[0]["values"]))]
    return {"plots": plots, "kind": kind, "series": names, "categories": cats, "data": {"categories": cats, "series": series}}


# ------------------------------------------------------------------ writing
def _col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _ref(col: int, r1: int, r2: int | None = None) -> str:
    return f"Sheet1!${_col(col)}${r1}" + (f":${_col(col)}${r2}" if r2 is not None else "")


def _el(tag: str, **attrs) -> etree._Element:
    e = etree.Element(C + tag)
    for k, v in attrs.items():
        e.set(k, str(v))
    return e


def _sub(parent, tag: str, **attrs):
    e = _el(tag, **attrs)
    parent.append(e)
    return e


def _place(ser, tag: str, new) -> None:
    """Replace ser's `tag` child with `new`, or insert it before the first element that must follow it."""
    old = ser.find(f"c:{tag}", NS)
    if old is not None:
        ser.replace(old, new)
        return
    for child in ser:
        if _local(child) in _AFTER.get(tag, ()):
            child.addprevious(new)
            return
    ser.append(new)


def _str_ref(tag: str, f: str, values: list) -> etree._Element:
    root = _el(tag)
    ref = _sub(root, "strRef")
    _sub(ref, "f").text = f
    cache = _sub(ref, "strCache")
    _sub(cache, "ptCount", val=len(values))
    for i, v in enumerate(values):
        if v is not None:
            _sub(_sub(cache, "pt", idx=i), "v").text = str(v)
    return root


def _num_ref(tag: str, f: str, values: list, fmt: str) -> etree._Element:
    root = _el(tag)
    ref = _sub(root, "numRef")
    _sub(ref, "f").text = f
    cache = _sub(ref, "numCache")
    _sub(cache, "formatCode").text = fmt
    _sub(cache, "ptCount", val=len(values))
    for i, v in enumerate(values):
        if _num(v) is not None:
            _sub(_sub(cache, "pt", idx=i), "v").text = repr(_num(v)) if isinstance(_num(v), float) else str(_num(v))
    return root


def _fmt(ser, tag: str) -> str:
    return ser.findtext(f"c:{tag}//c:formatCode", default="General", namespaces=NS) or "General"


def _set_name(ser, f: str, name: str) -> None:
    tx = _el("tx")
    ref = _sub(tx, "strRef")
    _sub(ref, "f").text = f
    cache = _sub(ref, "strCache")
    _sub(cache, "ptCount", val=1)
    _sub(_sub(cache, "pt", idx=0), "v").text = name
    _place(ser, "tx", tx)


def _fit_series(chart_space, n: int) -> list:
    """Make the chart hold exactly n series: drop trailing ones, or clone the last of each plot for extras."""
    sers = chart_space.findall(".//c:plotArea//c:ser", NS)
    for s in sers[n:]:
        s.getparent().remove(s)
    sers = sers[:n]
    if sers and len(sers) < n:
        last = sers[-1]
        used = [int(e.get("val")) for e in chart_space.iterfind(".//c:ser/c:idx", NS)] + [int(e.get("val")) for e in chart_space.iterfind(".//c:ser/c:order", NS)]
        nxt = max(used, default=0) + 1
        anchor = last
        for _ in range(n - len(sers)):
            clone = copy.deepcopy(last)
            for x in clone.findall("c:extLst", NS) + clone.findall("c:dPt", NS):
                clone.remove(x)
            clone.find("c:idx", NS).set("val", str(nxt))
            clone.find("c:order", NS).set("val", str(nxt))
            nxt += 1
            anchor.addnext(clone)
            anchor = clone
            sers.append(clone)
    return sers


def _workbook(columns: list[list]) -> bytes:
    import xlsxwriter

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("Sheet1")
    for c, col in enumerate(columns):
        for r, v in enumerate(col):
            if v is not None:
                ws.write(r, c, v)
    wb.close()
    return buf.getvalue()


def write_chart(chart_part, kind: str, data: dict) -> int:
    """Write `data` into the chart's series caches and embedded workbook, keeping all formatting.
    Returns how many series the template had (extra series reuse the last one's formatting)."""
    cs = chart_part._element
    template_count = len(cs.findall(".//c:plotArea//c:ser", NS))
    series = data.get("series") or []
    sers = _fit_series(cs, len(series))
    columns: list[list] = []
    if kind in ("xy", "bubble"):
        width = 3 if kind == "bubble" else 2
        for i, (ser, s) in enumerate(zip(sers, series)):
            pts = s.get("points") or []
            base, n = i * width, len(pts)
            xs, ys = [p[0] if len(p) > 0 else None for p in pts], [p[1] if len(p) > 1 else None for p in pts]
            columns += [["X"] + xs, [s.get("name", "")] + ys]
            _set_name(ser, _ref(base + 1, 1), s.get("name", ""))
            _place(ser, "xVal", _num_ref("xVal", _ref(base, 2, n + 1), xs, _fmt(ser, "xVal")))
            _place(ser, "yVal", _num_ref("yVal", _ref(base + 1, 2, n + 1), ys, _fmt(ser, "yVal")))
            if kind == "bubble":
                bs = [p[2] if len(p) > 2 else None for p in pts]
                columns.append(["Size"] + bs)
                _place(ser, "bubbleSize", _num_ref("bubbleSize", _ref(base + 2, 2, n + 1), bs, _fmt(ser, "bubbleSize")))
    else:
        cats = list(data.get("categories") or [])
        n = len(cats)
        columns.append([None] + cats)
        for i, (ser, s) in enumerate(zip(sers, series)):
            vals = list(s.get("values") or [])
            columns.append([s.get("name", "")] + vals)
            _set_name(ser, _ref(i + 1, 1), s.get("name", ""))
            numeric_cats = bool(cats) and all(isinstance(c, (int, float)) for c in cats) and ser.find("c:cat/c:numRef", NS) is not None
            cat_el = (_num_ref("cat", _ref(0, 2, n + 1), cats, _fmt(ser, "cat")) if numeric_cats
                      else _str_ref("cat", _ref(0, 2, n + 1), ["" if c is None else c for c in cats]))
            _place(ser, "cat", cat_el)
            _place(ser, "val", _num_ref("val", _ref(i + 1, 2, n + 1), vals, _fmt(ser, "val")))
    chart_part.chart_workbook.update_from_xlsx_blob(_workbook(columns))
    return template_count


# ------------------------------------------------------------------ waterfalls
# A waterfall is a stacked column (or bar) chart whose first series is invisible: the "base" each visible bar
# floats on. The data sends the steps, one row per bar, as a fact table would hold them:
#     {"rows": [{"label": "Opening value", "value": 100, "kind": "start"},
#               {"label": "Fees", "value": -1, "kind": "change"}, ...,
#               {"label": "Closing value", "value": 108, "kind": "total"}]}
# and the renderer works out where each bar floats (drawing geometry only). Each bar takes the look the template
# gives that kind of bar (start / up / down / total), whatever its position.
WATERFALL_KINDS = ("start", "change", "total")
_LOOKS = ("start", "up", "down", "total")
_EPS = 1e-9


def is_waterfall(chart_space) -> bool:
    plots = plot_kinds(chart_space)
    if plots != ["barChart"]:
        return False
    grouping = chart_space.find(".//c:barChart/c:grouping", NS)
    sers = chart_space.findall(".//c:barChart/c:ser", NS)
    return (grouping is not None and grouping.get("val") == "stacked" and len(sers) == 2
            and sers[0].find("c:spPr/a:noFill", {**NS, "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}) is not None)


def _template_steps(cats: list, base: list, height: list) -> tuple[list[dict], list[str]]:
    """Recover the steps (and each bar's look: start/up/down/total) from a template's base + value series."""
    rows, looks, run = [], [], 0.0
    for i, (c, b, h) in enumerate(zip(cats, base, height)):
        b, h = float(b or 0), float(h or 0)
        if i == 0:
            rows.append({"label": c, "value": _num(h), "kind": "start"}); looks.append("start"); run = h
        elif abs(b) < _EPS and abs(h - run) < 1e-6:
            rows.append({"label": c, "value": _num(h), "kind": "total"}); looks.append("total")
        elif abs(b + h - run) < 1e-6 and abs(b - run) > _EPS:  # the bar hangs down from the running total
            rows.append({"label": c, "value": _num(-h), "kind": "change"}); looks.append("down"); run -= h
        else:
            rows.append({"label": c, "value": _num(h), "kind": "change"}); looks.append("up"); run += h
    return rows, looks


def read_waterfall(chart_space) -> tuple[list[dict], list[str]]:
    sers = chart_space.findall(".//c:barChart/c:ser", NS)
    cats = [("" if c is None else c) for c in _cache(sers[0].find("c:cat", NS))]
    return _template_steps(cats, _cache(sers[0].find("c:val", NS)), _cache(sers[1].find("c:val", NS)))


def waterfall_plan(rows: list[dict]) -> dict:
    """Steps -> what to draw: labels, invisible base, bar heights, each bar's look, and problems to report."""
    labels, base, height, looks, problems = [], [], [], [], []
    run = 0.0
    for i, r in enumerate(rows):
        kind, v = r.get("kind") or ("start" if i == 0 else "change"), r.get("value")
        labels.append(r.get("label", ""))
        if kind not in WATERFALL_KINDS:
            problems.append(f"row {i + 1} ('{r.get('label')}'): kind must be start, change or total, not '{kind}'")
            kind = "change"
        if kind == "total" and v is None:
            v = run
        v = float(v or 0)
        if kind in ("start", "total"):
            if kind == "total" and abs(v - run) > 1e-6 * max(1.0, abs(run)):
                problems.append(f"'{r.get('label')}' is {_num(v)} but the steps before it add up to {_num(round(run, 10))}")
            base.append(0); height.append(_num(v)); looks.append(kind); run = v
        else:
            lo = run + min(v, 0)
            base.append(_num(round(lo, 10))); height.append(_num(abs(v))); looks.append("up" if v >= 0 else "down")
            run += v
        if run < -_EPS or (base[-1] or 0) < -_EPS:
            problems.append(f"'{r.get('label')}' takes the running total below zero, which a stacked waterfall can't draw")
    return {"labels": labels, "base": base, "height": height, "looks": looks, "problems": problems}


def write_waterfall(chart_part, rows: list[dict]) -> list[str]:
    """Write the steps into a waterfall chart, giving each bar its kind's look from the template. Returns problems."""
    cs = chart_part._element
    _, template_looks = read_waterfall(cs)
    sers = cs.findall(".//c:barChart/c:ser", NS)
    names = [s.findtext("c:tx//c:v", namespaces=NS) or n for s, n in zip(sers, ("Base", "Value"))]
    vser = sers[1]
    # each look's formatting in the template: the first bar of that look (its c:dPt and c:dLbl, if any)
    dpts = {int(d.find("c:idx", NS).get("val")): d for d in vser.findall("c:dPt", NS)}
    dlbls_el = vser.find("c:dLbls", NS)
    lbls = {int(d.find("c:idx", NS).get("val")): d for d in (dlbls_el.findall("c:dLbl", NS) if dlbls_el is not None else [])}
    first = {}
    for i, look in enumerate(template_looks):
        first.setdefault(look, i)
    plan = waterfall_plan(rows)
    write_chart(chart_part, "category", {"categories": plan["labels"], "series": [
        {"name": names[0], "values": plan["base"]}, {"name": names[1], "values": plan["height"]}]})
    vser = cs.findall(".//c:barChart/c:ser", NS)[1]
    for d in vser.findall("c:dPt", NS):
        vser.remove(d)
    if dlbls_el is not None:
        for d in dlbls_el.findall("c:dLbl", NS):
            dlbls_el.remove(d)
    anchor = vser.find("c:dLbls", NS)
    if anchor is None:
        anchor = vser.find("c:cat", NS)
    for i, look in enumerate(plan["looks"]):
        src = first.get(look, first.get("up" if look == "down" else None))
        for table, parent_is_ser in ((dpts, True), (lbls, False)):
            tmpl = table.get(src) if src is not None else None
            if tmpl is None:
                continue
            el = copy.deepcopy(tmpl)
            el.find("c:idx", NS).set("val", str(i))
            for x in el.findall("c:extLst", NS):
                el.remove(x)
            if parent_is_ser:
                anchor.addprevious(el)
            else:
                dl = vser.find("c:dLbls", NS)
                others = dl.findall("c:dLbl", NS)
                (others[-1].addnext(el) if others else dl.insert(0, el))
    return plan["problems"]


# ------------------------------------------------------------------ colours by name
# The deck keeps one list, name -> colour (a theme colour such as "accent4", or "#RRGGBB"). A pie slice, a bar of a
# single-series chart, or a whole series named like an entry takes that colour wherever it appears, whatever the
# order of the data. Names match ignoring case and surrounding spaces (Snowflake returns EQUITY as readily as Equity).
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A = "{%s}" % A_NS
_FILLS = {f"{A}{t}" for t in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")}
_POINT_PLOTS = {"pieChart", "pie3DChart", "doughnutChart", "ofPieChart"}
_LINE_PLOTS = {"lineChart", "line3DChart", "scatterChart", "stockChart"}
ACCENTS = [f"accent{i}" for i in range(1, 7)]
# where a c:dPt goes in a series: before the first of these
_DPT_NEXT = {"dLbls", "trendline", "errBars", "cat", "val", "xVal", "yVal", "smooth", "bubbleSize", "bubble3D", "shape", "extLst"}


def norm_name(name: Any) -> str:
    return " ".join(str(name or "").split()).lower()


def _color_el(color: str):
    fill = etree.Element(f"{A}solidFill")
    c = color.lstrip("#")
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        etree.SubElement(fill, f"{A}srgbClr", val=c.upper())
    else:
        etree.SubElement(fill, f"{A}schemeClr", val=color)
    return fill


def _set_fill(sp_pr, color: str) -> None:
    for f in [e for e in sp_pr if e.tag in _FILLS]:
        sp_pr.remove(f)
    pos = sum(1 for e in sp_pr if etree.QName(e).localname in ("xfrm", "custGeom", "prstGeom"))
    sp_pr.insert(pos, _color_el(color))


def _set_line(sp_pr, color: str) -> None:
    ln = sp_pr.find(f"{A}ln")
    if ln is None:
        ln = etree.SubElement(sp_pr, f"{A}ln")
        after = [e for e in sp_pr if e.tag in _FILLS]
        if after:
            after[-1].addnext(ln)
    for f in [e for e in ln if e.tag in _FILLS]:
        ln.remove(f)
    ln.insert(0, _color_el(color))


def _sp_pr(parent, after: tuple[str, ...]):
    sp = parent.find("c:spPr", NS)
    if sp is None:
        sp = _el("spPr")
        prev = [c for c in parent if _local(c) in after]
        (prev[-1].addnext(sp) if prev else parent.insert(0, sp))
    return sp


def point_fill(ser, idx: int, color: str) -> None:
    """Colour one point (slice / bar) of a series, reusing its c:dPt if there is one."""
    dpt = next((d for d in ser.findall("c:dPt", NS) if d.find("c:idx", NS).get("val") == str(idx)), None)
    if dpt is None:
        dpt = _el("dPt")
        dpt.append(_el("idx", val=idx))
        if _local(ser.getparent()) in ("barChart", "bar3DChart"):
            dpt.append(_el("invertIfNegative", val=0))
            dpt.append(_el("bubble3D", val=0))
        nxt = next((c for c in ser if _local(c) in _DPT_NEXT), None)
        (nxt.addprevious(dpt) if nxt is not None else ser.append(dpt))
    _set_fill(_sp_pr(dpt, ("idx", "invertIfNegative", "marker", "bubble3D", "explosion")), color)


def series_color(ser, color: str) -> None:
    """Colour a whole series: its fill, or its line (and markers) for line-like plots."""
    plot = _local(ser.getparent())
    radar_lines = plot == "radarChart" and (ser.getparent().find("c:radarStyle", NS) is None or ser.getparent().find("c:radarStyle", NS).get("val") != "filled")
    sp = _sp_pr(ser, ("idx", "order", "tx"))
    if plot in _LINE_PLOTS or radar_lines:
        _set_line(sp, color)
        mk = ser.find("c:marker", NS)
        if mk is not None and mk.find("c:symbol", NS) is not None and mk.find("c:symbol", NS).get("val") != "none":
            msp = _sp_pr(mk, ("symbol", "size"))
            _set_fill(msp, color)
            _set_line(msp, color)
    else:
        _set_fill(sp, color)


def apply_name_colors(chart_space, colors: dict[str, str]) -> int:
    """Colour slices, bars and series by name. Returns how many got a colour from the list (0: chart untouched)."""
    if not colors:
        return 0
    table = {norm_name(k): v for k, v in colors.items()}
    sers = chart_space.findall(".//c:plotArea//c:ser", NS)
    if not sers:
        return 0
    plots = set(plot_kinds(chart_space))
    cats = [norm_name(c) for c in _cache(sers[0].find("c:cat", NS))]
    point_mode = bool(plots & _POINT_PLOTS) or (len(sers) == 1 and any(c in table for c in cats))
    if point_mode:
        if not any(c in table for c in cats):
            return 0
        free = [a for a in ACCENTS if a not in set(table.values())]  # names not on the list: the next unused theme colours
        n = 0
        for ser in sers:
            k = 0
            for i, c in enumerate(cats):
                if c in table:
                    point_fill(ser, i, table[c]); n += 1
                elif free:
                    point_fill(ser, i, free[k % len(free)]); k += 1
        return n
    n = 0
    for ser in sers:
        name = norm_name(ser.findtext("c:tx//c:v", namespaces=NS))
        if name in table and ser.find("c:spPr/a:noFill", {**NS, "a": A_NS}) is None:
            series_color(ser, table[name]); n += 1
    return n


# ------------------------------------------------------------------ axis, label formats, highlight rules, titles
def title_paragraphs(chart_space) -> list:
    """The a:p paragraphs of the chart title and the axis titles (where {{placeholders}} can go)."""
    return [p for t in chart_space.iterfind(".//c:title", NS) for p in t.iterfind(f".//{A}p")]


def value_axis(chart_space):
    axes = chart_space.findall(".//c:plotArea/c:valAx", NS)
    if len(axes) > 1:  # scatter / bubble: the y axis is the one on the left or right
        return next((a for a in axes if a.find("c:axPos", NS) is not None and a.find("c:axPos", NS).get("val") in ("l", "r")), axes[-1])
    return axes[0] if axes else None


_VALAX_ORDER = ["axId", "scaling", "delete", "axPos", "majorGridlines", "minorGridlines", "title", "numFmt", "majorTickMark",
                "minorTickMark", "tickLblPos", "spPr", "txPr", "crossAx", "crosses", "crossesAt", "crossBetween", "majorUnit", "minorUnit", "dispUnits", "extLst"]


def _put_in_order(parent, el, order: list[str]) -> None:
    name = _local(el)
    old = parent.find(f"c:{name}", NS)
    if old is not None:
        parent.replace(old, el)
        return
    later = set(order[order.index(name) + 1:])
    nxt = next((c for c in parent if _local(c) in later), None)
    (nxt.addprevious(el) if nxt is not None else parent.append(el))


def apply_axis(chart_space, axis: dict) -> None:
    """Fixed axis range / step / number format (None or missing = leave the template's setting)."""
    ax = value_axis(chart_space)
    if ax is None or not axis:
        return
    sc = ax.find("c:scaling", NS)
    for key, tag in (("max", "max"), ("min", "min")):
        if axis.get(key) is not None:
            old = sc.find(f"c:{tag}", NS)
            new = _el(tag, val=_num(axis[key]))
            if old is not None:
                sc.replace(old, new)
            else:  # scaling: logBase, orientation, max, min
                after = sc.find("c:max", NS) if tag == "min" else None
                anchor = after if after is not None else sc.find("c:orientation", NS)
                (anchor.addnext(new) if anchor is not None else sc.append(new))
    if axis.get("major_unit") is not None:
        _put_in_order(ax, _el("majorUnit", val=_num(axis["major_unit"])), _VALAX_ORDER)
    if axis.get("number_format"):
        _put_in_order(ax, _el("numFmt", formatCode=axis["number_format"], sourceLinked=0), _VALAX_ORDER)


def apply_label_format(chart_space, fmt: str) -> None:
    """Number format of the data labels the template shows (labels aren't switched on or off here)."""
    for dl in chart_space.iterfind(".//c:dLbls", NS):
        old = dl.find("c:numFmt", NS)
        new = _el("numFmt", formatCode=fmt, sourceLinked=0)
        if old is not None:
            dl.replace(old, new)
        elif dl.find("c:delete", NS) is None:
            last = dl.findall("c:dLbl", NS)
            (last[-1].addnext(new) if last else dl.insert(0, new))


def rule_points(values: list, rule: dict) -> list[int]:
    """Which points of a series a highlight rule picks (indexes)."""
    nums = [(i, v) for i, v in enumerate(values) if isinstance(v, (int, float)) and not isinstance(v, bool)]
    when, n = rule.get("when"), max(1, int(rule.get("n") or 1))
    if when == "negative":
        return [i for i, v in nums if v < 0]
    if when == "positive":
        return [i for i, v in nums if v > 0]
    if when in ("above", "below") and rule.get("value") is not None:
        t = float(rule["value"])
        return [i for i, v in nums if (v > t if when == "above" else v < t)]
    if when in ("max", "top", "min", "bottom"):
        ordered = sorted(nums, key=lambda x: x[1], reverse=when in ("max", "top"))
        return [i for i, _ in ordered[: (1 if when in ("max", "min") else n)]]
    return []


def apply_rules(chart_space, rules: list[dict], data: dict) -> int:
    """Colour the points each rule picks, e.g. negative returns red, the largest holding highlighted."""
    sers = chart_space.findall(".//c:plotArea//c:ser", NS)
    series = data.get("series") or []
    n = 0
    for rule in rules or []:
        for k, (ser, s) in enumerate(zip(sers, series)):
            if rule.get("series") and norm_name(rule["series"]) != norm_name(s.get("name")):
                continue
            for i in rule_points(s.get("values") or [], rule):
                point_fill(ser, i, rule["color"]); n += 1
    return n


# ------------------------------------------------------------------ plain names for chart types
_PLOT_LABEL = {"barChart": "column", "bar3DChart": "3-D column", "lineChart": "line", "line3DChart": "3-D line", "areaChart": "area",
               "area3DChart": "3-D area", "pieChart": "pie", "pie3DChart": "3-D pie", "doughnutChart": "doughnut", "radarChart": "radar",
               "scatterChart": "scatter", "bubbleChart": "bubble", "stockChart": "stock", "ofPieChart": "pie of pie", "surfaceChart": "surface"}


def describe_chart(chart_space) -> str:
    """'Stacked column', '100% stacked bar', 'Line with markers', 'Combo: column + line', 'Waterfall', ..."""
    if is_waterfall(chart_space):
        return "Waterfall"
    plots = plot_kinds(chart_space)
    labels = []
    for name in plots:
        el = chart_space.find(f".//c:plotArea/c:{name}", NS)
        base = _PLOT_LABEL.get(name, name.replace("Chart", ""))
        if name in ("barChart", "bar3DChart") and el.find("c:barDir", NS) is not None and el.find("c:barDir", NS).get("val") == "bar":
            base = base.replace("column", "bar")
        if name == "ofPieChart" and el.find("c:ofPieType", NS) is not None and el.find("c:ofPieType", NS).get("val") == "bar":
            base = "bar of pie"
        g = el.find("c:grouping", NS)
        grouping = g.get("val") if g is not None else ""
        prefix = {"stacked": "stacked ", "percentStacked": "100% stacked "}.get(grouping, "")
        if name == "barChart" and grouping == "clustered":
            prefix = "clustered "
        if name == "stockChart":
            base = "stock (open-high-low-close)" if len(el.findall("c:ser", NS)) == 4 else "stock (high-low-close)"
        sers = el.findall("c:ser", NS)
        no_markers = bool(sers) and all(s.find("c:marker/c:symbol", NS) is not None and s.find("c:marker/c:symbol", NS).get("val") == "none" for s in sers)
        if name == "scatterChart":
            style = (el.find("c:scatterStyle", NS).get("val") if el.find("c:scatterStyle", NS) is not None else "") or ""
            no_lines = bool(sers) and all(s.find(f"c:spPr/{A}ln/{A}noFill", NS) is not None for s in sers)
            base = "scatter" if no_lines else ("scatter with smooth lines" if "smooth" in style else "scatter with straight lines")
            base += ", no markers" if no_markers and not no_lines else ""
        if name == "radarChart" and el.find("c:radarStyle", NS) is not None and el.find("c:radarStyle", NS).get("val") == "filled":
            base = "filled radar"
        if name in ("pieChart", "doughnutChart") and el.find(".//c:explosion", NS) is not None:
            base = "exploded " + base
        if name == "lineChart" and not no_markers:
            base += " with markers"
        labels.append(prefix + base)
    text = "Combo: " + " + ".join(labels) if len(labels) > 1 else (labels[0] if labels else "Chart")
    return text[0].upper() + text[1:]
