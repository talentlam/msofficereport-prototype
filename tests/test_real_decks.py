"""Things real decks contain that sample decks don't: charts linked to outside workbooks, headers spanning two
merged rows, two shapes sharing an id. Each used to fail a render or leave a deck PowerPoint wants to repair."""
import io

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.oxml.ns import qn
from pptx.util import Inches

from otpl.analyze import analyze
from otpl.engine import render
from otpl.models import Manifest
from otpl.qa import structural_check

C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def _save(prs) -> bytes:
    b = io.BytesIO()
    prs.save(b)
    return b.getvalue()


def test_chart_linked_to_an_outside_workbook_is_refilled_with_embedded_data():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    cd = CategoryChartData()
    cd.categories = ["a", "b"]
    cd.add_series("S", [1, 2])
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(4), Inches(3), cd)
    gf.name = "slot:linked"
    cp = gf.chart_part
    xd = cp._element.find(f"{C}externalData")
    cp.drop_rel(xd.get(qn("r:id")))
    xd.set(qn("r:id"), cp.relate_to("file:///C:/data.xlsx", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/oleObject", is_external=True))
    deck = _save(prs)
    m = Manifest.model_validate(analyze(deck, "x")["manifest"])
    m.slides[0].repeat = None
    out, rep = render(deck, m, {"linked": {"categories": ["x", "y", "z"], "series": [{"name": "S", "values": [1, 2, 3]}]}})
    assert rep.ok and any(f.code == "chart_unlinked" for f in rep.findings)
    assert structural_check(out) == []
    chart = next(sh for sh in Presentation(io.BytesIO(out)).slides[0].shapes if sh.has_chart).chart
    assert list(chart.plots[0].categories) == ["x", "y", "z"]


def test_two_row_merged_header_stays_a_header_and_repeats_on_continuation_slides():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    t = s.shapes.add_table(3, 3, Inches(1), Inches(1), Inches(6), Inches(1.2))
    t.name = "slot:returns"
    tb = t.table
    tb.cell(0, 0).merge(tb.cell(1, 0))
    tb.cell(0, 1).merge(tb.cell(0, 2))
    for (r, c), text in {(0, 0): "Fund", (0, 1): "Return", (1, 1): "1 yr", (1, 2): "3 yr",
                         (2, 0): "{{.fund}}", (2, 1): "{{.r1|pct:1}}", (2, 2): "{{.r3|pct:1}}"}.items():
        tb.cell(r, c).text = text
    deck = _save(prs)
    slot = analyze(deck, "x")["manifest"]["slots"][0]
    assert slot["header_rows"] == 2 and slot["columns"] == ["fund", "r1", "r3"] and slot["row_types"]["detail"]["proto_row"] == 2
    rows = [{"cells": {"fund": f"F{i}", "r1": 0.01, "r3": 0.02}} for i in range(40)]
    out, rep = render(deck, Manifest.model_validate(analyze(deck, "x")["manifest"]), {"returns": {"rows": rows}})
    assert rep.ok and rep.slides_out > 1 and structural_check(out) == []
    for sl in Presentation(io.BytesIO(out)).slides:  # every continuation slide starts with both header rows
        tbl = next(sh for sh in sl.shapes if sh.has_table).table
        assert [c.text for c in tbl.rows[0].cells][:2] == ["Fund", "Return"] and [c.text for c in tbl.rows[1].cells][1:] == ["1 yr", "3 yr"]


def test_shapes_sharing_an_id_get_their_own_in_the_output():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    a = s.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(0.5))
    a.text_frame.text = "{{client.name}}"
    b = s.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(0.5))
    b.text_frame.text = "note"
    b._element.find(".//" + qn("p:cNvPr")).set("id", str(a.shape_id))
    deck = _save(prs)
    out, rep = render(deck, Manifest.model_validate(analyze(deck, "x")["manifest"]), {"client": {"name": "Acme"}})
    assert rep.ok and structural_check(out) == [] and any(f.code == "shape_ids" for f in rep.findings)
