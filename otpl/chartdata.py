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
