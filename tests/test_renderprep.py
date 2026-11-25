"""Previews draw what PowerPoint would: automatic chart choices are written into the copy LibreOffice lays out."""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from otpl.chartdata import NS
from otpl.fidelity import score
from otpl.renderprep import nice_scale, prepare, risks


@pytest.mark.parametrize("lo,hi,want", [
    (1, 5, (0, 6, 1)),            # scatter x 1..5: PowerPoint shows 0..6, so the last point isn't cut off
    (1.2, 4.6, (0, 5, 0.5)),
    (8.3, 12.3, (0, 14, 2)),      # stacked column totals
    (-3, 7, (-4, 8, 2)),
    (95, 105, (94, 106, 2)),      # narrow range: doesn't start at 0
    (-5, -1, (-6, 0, 1)),
    (0, 0.034, (0, 0.04, 0.005)),
])
def test_axis_scaling_follows_powerpoint(lo, hi, want):
    assert nice_scale(lo, hi) == want


def test_a_fixed_bound_is_kept():
    assert nice_scale(9, 16, fixed_min=8) == (8, 17, 1)


def _deck() -> bytes:
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    xy = XyChartData()
    for name, pts in {"A": [(1, 2), (2, 3.1), (3, 2.6), (4, 4.2), (5, 3.8)], "B": [(1, 1.2), (2, 1.9), (3, 3.3), (4, 2.7), (5, 4.6)]}.items():
        ser = xy.add_series(name)
        for x, y in pts:
            ser.add_data_point(x, y)
    s.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(1), Inches(6), Inches(4), xy)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    cd = CategoryChartData()
    cd.categories = ["Q1", "Q2", "Q3"]
    cd.add_series("Fund", (4.3, 2.5, 3.5))
    s.shapes.add_chart(XL_CHART_TYPE.PIE, Inches(1), Inches(1), Inches(4), Inches(4), cd)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_chart(XL_CHART_TYPE.BUBBLE, Inches(1), Inches(1), Inches(4), Inches(4), _bubbles())
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _bubbles():
    from pptx.chart.data import BubbleChartData

    d = BubbleChartData()
    d.add_series("R").add_data_point(1, 2, 3)
    return d


def _charts(pptx: bytes):
    prs = Presentation(io.BytesIO(pptx))
    return [sh.chart_part._element for sl in prs.slides for sh in sl.shapes if sh.has_chart]


def test_scatter_gets_powerpoints_axis_markers_and_colours():
    out, notes = prepare(_deck())
    scatter = _charts(out)[0]
    x_axis = next(a for a in scatter.iterfind(".//c:valAx", NS) if a.find("c:axPos", NS).get("val") == "b")
    sc = x_axis.find("c:scaling", NS)
    assert (sc.find("c:min", NS).get("val"), sc.find("c:max", NS).get("val")) == ("0", "6")
    symbols = [s.find("c:marker/c:symbol", NS).get("val") for s in scatter.iterfind(".//c:ser", NS)]
    assert symbols == ["diamond", "square"]
    fills = [s.find("c:marker/c:spPr//{*}schemeClr", NS).get("val") for s in scatter.iterfind(".//c:ser", NS)]
    assert fills == ["accent1", "accent2"]
    assert any(n["slide"] == 1 and "x axis 0–6" in n["what"] for n in notes)


def test_pie_slices_get_theme_colours_and_the_bubble_axes_are_left_alone():
    out, notes = prepare(_deck())
    pie, bubble = _charts(out)[1:]
    assert [d.find(".//{*}schemeClr").get("val") for d in pie.iterfind(".//c:dPt", NS)] == ["accent1", "accent2", "accent3"]
    assert all(a.find("c:scaling/c:max", NS) is None for a in bubble.iterfind(".//c:valAx", NS))


def test_prepare_is_idempotent_and_leaves_the_input_alone():
    deck = _deck()
    once, _ = prepare(deck)
    twice, notes = prepare(once)
    assert notes == []
    assert _charts(deck)[0].find(".//c:marker", NS) is None  # the delivered deck isn't touched


def test_risks_name_the_slides_that_may_differ():
    assert [r["slide"] for r in risks(_deck())] == [3]


def test_fidelity_score_counts_drawn_pixels_only():
    a = Image.new("RGB", (200, 100), "white")
    ImageDraw.Draw(a).rectangle([20, 20, 60, 80], fill=(200, 30, 30))
    b = a.copy()
    assert score(a, b) == 1.0
    ImageDraw.Draw(b).rectangle([20, 20, 60, 80], fill=(30, 30, 200))  # same shape, wrong colour
    assert score(a, b) < 0.05
    c = Image.new("RGB", (200, 100), "white")
    ImageDraw.Draw(c).rectangle([21, 20, 61, 80], fill=(200, 30, 30))  # one pixel to the right: still the same
    assert score(a, c) == 1.0


def test_slide_numbers_are_not_flagged_as_hard_coded_data():
    from lxml import etree

    from otpl.analyze import analyze

    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    num = s.shapes.add_textbox(Inches(9), Inches(7), Inches(1), Inches(0.4))
    num.text_frame.text = ""
    p = num.text_frame.paragraphs[0]._p
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    fld = etree.SubElement(p, f"{{{a}}}fld", id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}", type="slidenum")
    etree.SubElement(fld, f"{{{a}}}t").text = "2"
    box = s.shapes.add_textbox(Inches(1), Inches(5), Inches(4), Inches(1))
    box.text_frame.text = "Funded at 107% in Q1 2026"
    out = io.BytesIO()
    prs.save(out)
    flagged = [c["name"] for c in analyze(out.getvalue(), "t")["candidates"] if c["kind"] == "text"]
    assert box.name in flagged and num.name not in flagged
