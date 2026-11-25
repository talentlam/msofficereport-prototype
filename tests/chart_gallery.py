"""The chart fidelity gallery: one slide per chart family the renderer must reproduce exactly.

Generated in code (no customer files in the repo). Each entry is (name, builder data); `build()` returns the .pptx
bytes and the data each chart was drawn with, which is what a round trip must give back.
Stock and pie-of-pie can't be created with python-pptx, so they are made from a line / pie chart by rewriting the
plot element into the real OOXML structure PowerPoint writes.
"""
from __future__ import annotations

import copy
import io

from lxml import etree
from pptx import Presentation
from pptx.chart.data import BubbleChartData, CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.util import Inches, Pt

C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
CATS = ["Equity", "Fixed income", "Cash", "Real estate"]
SER3 = {"Portfolio": [4.3, 2.5, 3.5, 4.5], "Benchmark": [2.4, 4.4, 1.8, 2.8], "Peer group": [2.0, 2.0, 3.0, 5.0]}

GALLERY: list[tuple[str, object, dict]] = [
    ("column_clustered", XL_CHART_TYPE.COLUMN_CLUSTERED, {"categories": CATS, "series": SER3}),
    ("bar_stacked_100", XL_CHART_TYPE.BAR_STACKED_100, {"categories": CATS, "series": SER3}),
    ("line_markers", XL_CHART_TYPE.LINE_MARKERS, {"categories": CATS, "series": SER3}),
    ("area_stacked", XL_CHART_TYPE.AREA_STACKED, {"categories": CATS, "series": SER3}),
    ("pie_exploded", XL_CHART_TYPE.PIE_EXPLODED, {"categories": CATS, "series": {"Weight": [30, 25, 10, 35]}}),
    ("doughnut", XL_CHART_TYPE.DOUGHNUT, {"categories": CATS, "series": {"Weight": [30, 25, 10, 35]}}),
    ("scatter_lines", XL_CHART_TYPE.XY_SCATTER_LINES, {"series": {"Fund A": [[1, 2], [2, 3.1], [3, 2.6], [4, 4.2]], "Fund B": [[1, 1.2], [2, 1.9], [3, 3.3], [4, 2.7]]}}),
    ("bubble", XL_CHART_TYPE.BUBBLE, {"series": {"Region A": [[1, 2, 3], [2, 3.1, 5], [4, 4.2, 8]], "Region B": [[1.5, 1.2, 4], [2.5, 1.9, 2], [4.5, 2.7, 6]]}}),
    ("radar_filled", XL_CHART_TYPE.RADAR_FILLED, {"categories": CATS + ["Alternatives"], "series": {k: v + [3.0] for k, v in SER3.items()}}),
    ("combo_column_line", "combo", {"categories": CATS, "series": SER3}),
    ("waterfall", "waterfall", {"categories": ["Start", "Income", "Fees", "Growth", "End"], "series": {"Base": [0, 10, 13, 13, 0], "Value": [10, 4, 1, 5, 18]}}),
    ("stock_ohlc", "stock", {"categories": ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5"],
                             "series": {"Open": [10, 12, 13, 12, 14], "High": [12, 14, 14, 13, 16], "Low": [9, 11, 10, 10, 13], "Close": [11, 13, 11, 11, 15]}}),
    ("bar_of_pie", "bar_of_pie", {"categories": CATS + ["Alternatives", "Other"], "series": {"Weight": [4.3, 2.5, 3.5, 4.5, 1.8, 1.2]}}),
]


WATERFALL_STEPS = [{"label": "Start", "value": 10, "kind": "start"}, {"label": "Income", "value": 4, "kind": "change"},
                   {"label": "Fees", "value": -1, "kind": "change"}, {"label": "Growth", "value": 5, "kind": "change"},
                   {"label": "End", "value": 18, "kind": "total"}]


def _payload(data: dict, kind=None) -> dict:
    if kind == "waterfall":  # the steps the stacked base + value series encode
        return {"rows": [dict(r) for r in WATERFALL_STEPS]}
    if "categories" in data:
        return {"categories": list(data["categories"]), "series": [{"name": k, "values": list(v)} for k, v in data["series"].items()]}
    return {"series": [{"name": k, "points": [list(p) for p in v]} for k, v in data["series"].items()]}


def _chart_data(kind, data: dict):
    if kind == XL_CHART_TYPE.BUBBLE:
        cd = BubbleChartData()
        for name, pts in data["series"].items():
            s = cd.add_series(name)
            for x, y, z in pts:
                s.add_data_point(x, y, z)
        return cd
    if "categories" not in data:
        cd = XyChartData()
        for name, pts in data["series"].items():
            s = cd.add_series(name)
            for x, y in pts:
                s.add_data_point(x, y)
        return cd
    cd = CategoryChartData()
    cd.categories = data["categories"]
    for name, vals in data["series"].items():
        cd.add_series(name, vals)
    return cd


def _el(tag: str, **attrs):
    e = etree.Element(C + tag)
    for k, v in attrs.items():
        e.set(k, str(v))
    return e


def _to_stock(cs) -> None:
    """lineChart -> stockChart (open-high-low-close): no lines, high-low lines, up/down bars."""
    lc = cs.find(f".//{C}lineChart")
    lc.tag = C + "stockChart"
    for tag in ("grouping", "varyColors", "marker", "smooth"):  # plot-level only; series keep theirs
        for e in lc.findall(C + tag):
            lc.remove(e)
    for ser in lc.findall(C + "ser"):
        sp = ser.find(C + "spPr")
        if sp is None:
            sp = _el("spPr")
            ser.find(C + "tx").addnext(sp)
        ln = etree.SubElement(sp, A + "ln", w="19050")
        etree.SubElement(ln, A + "noFill")
        mk = ser.find(C + "marker")
        if mk is None:
            mk = _el("marker")
            sp.addnext(mk)
        for e in list(mk):
            mk.remove(e)
        mk.append(_el("symbol", val="none"))
    first_ax = lc.find(C + "axId")
    first_ax.addprevious(_el("hiLowLines"))
    udb = _el("upDownBars")
    udb.append(_el("gapWidth", val=150))
    udb.append(_el("upBars"))
    udb.append(_el("downBars"))
    first_ax.addprevious(udb)


def _to_bar_of_pie(cs) -> None:
    pc = cs.find(f".//{C}pieChart")
    pc.tag = C + "ofPieChart"
    for e in pc.findall(C + "firstSliceAng"):
        pc.remove(e)
    pc.insert(0, _el("ofPieType", val="bar"))
    for tag, attrs in (("gapWidth", {"val": 100}), ("splitType", {"val": "pos"}), ("splitPos", {"val": 2}), ("secondPieSize", {"val": 75}), ("serLines", {})):
        pc.append(_el(tag, **attrs))


def build() -> tuple[bytes, dict[str, dict]]:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    expected: dict[str, dict] = {}
    for name, kind, data in GALLERY:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = name.replace("_", " ").title()
        base = {"combo": XL_CHART_TYPE.COLUMN_CLUSTERED, "waterfall": XL_CHART_TYPE.COLUMN_STACKED,
                "stock": XL_CHART_TYPE.LINE_MARKERS, "bar_of_pie": XL_CHART_TYPE.PIE}.get(kind, kind)
        gf = slide.shapes.add_chart(base, Inches(0.7), Inches(1.5), Inches(11.9), Inches(5.6), _chart_data(base, data))
        gf.name = f"slot:{name}"
        ch = gf.chart
        ch.has_legend = True
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.font.size = Pt(12)
        cs = ch._chartSpace
        if kind == "combo":  # last series moves to a line plot on the same axes
            bar = cs.find(f".//{C}barChart")
            ser = bar.findall(C + "ser")[-1]
            line = _el("lineChart")
            line.append(_el("grouping", val="standard"))
            line.append(_el("varyColors", val=0))
            bar.remove(ser)
            for e in ser.findall(C + "invertIfNegative"):
                ser.remove(e)
            line.append(ser)
            line.append(_el("marker", val=1))
            for ax in bar.findall(C + "axId"):
                line.append(copy.deepcopy(ax))
            bar.addnext(line)
        elif kind == "waterfall":  # invisible base series; start/total bars accent1, falls accent3, rises the series colour
            ser = cs.find(f".//{C}ser")
            sp = _el("spPr")
            etree.SubElement(sp, A + "noFill")
            ser.find(C + "tx").addnext(sp)
            vser = cs.findall(f".//{C}ser")[1]
            anchor = vser.find(C + "cat")
            for idx, accent in ((0, "accent1"), (2, "accent3"), (4, "accent1")):
                dpt = _el("dPt")
                dpt.append(_el("idx", val=idx))
                dpt.append(_el("invertIfNegative", val=0))
                dpt.append(_el("bubble3D", val=0))
                dsp = _el("spPr")
                etree.SubElement(etree.SubElement(dsp, A + "solidFill"), A + "schemeClr", val=accent)
                dpt.append(dsp)
                anchor.addprevious(dpt)
            gw = cs.find(f".//{C}gapWidth")
            if gw is not None:
                gw.set("val", "60")
        elif kind == XL_CHART_TYPE.RADAR_FILLED:  # python-pptx writes c:smooth in radar series; the schema has none
            for e in cs.iterfind(f".//{C}radarChart/{C}ser/{C}smooth"):
                e.getparent().remove(e)
        elif kind == "stock":
            _to_stock(cs)
        elif kind == "bar_of_pie":
            _to_bar_of_pie(cs)
        expected[name] = _payload(data, kind)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), expected
