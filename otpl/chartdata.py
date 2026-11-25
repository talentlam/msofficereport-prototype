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
