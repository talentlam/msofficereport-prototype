"""Optional components and placeholders with no data: the deck is still made, nothing from the template shows through."""
import io

from pptx import Presentation

from otpl.engine import render
from otpl.qa import structural_check
from otpl.sample import build_template, sample_manifest, sample_payload

ABSENT = ("returns", "allocation_chart", "outlook")


def test_optional_absent_components_are_cleared_not_left_as_examples():
    m = sample_manifest()
    for s in m.slots:
        if s.id in ABSENT:
            s.optional = True
    m.optional_tokens = [*m.optional_tokens, "client.name"]
    p = sample_payload()
    for k in ABSENT:
        p.pop(k)
    p["client"].pop("name")
    out, rep = render(build_template(), m, p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    how = {f.slot: f.message for f in rep.findings if f.code == "slot_absent"}
    assert how == {"returns": "optional, no data: header only", "allocation_chart": "optional, no data: removed",
                   "outlook": "optional, no data: emptied"}
    assert any(f.code == "optional_token_blank" for f in rep.findings)
    prs = Presentation(io.BytesIO(out))
    names = [sh.name for sl in prs.slides for sh in sl.shapes]
    assert "slot:allocation_chart" not in names
    for sl in prs.slides:
        for sh in sl.shapes:
            if sh.has_text_frame:
                assert "{{" not in sh.text_frame.text, sh.name
            if sh.has_table:
                assert not any("{{" in c.text for r in sh.table.rows for c in r.cells), sh.name
            if sh.name == "slot:returns":
                assert len(sh.table.rows) == 1
            if sh.name == "slot:outlook":
                assert sh.text_frame.text == ""
    assert structural_check(out) == []


def test_required_absent_is_still_an_error():
    m = sample_manifest()
    p = sample_payload()
    p.pop("returns")
    _, rep = render(build_template(), m, p)
    assert any(f.code == "slot_missing" and f.slot == "returns" for f in rep.findings)


def test_row_looks_and_theme_colours_in_the_analysis():
    """Each table row's look (the example each row type copies) and the deck's theme colours, for the row-style UI."""
    from otpl.analyze import analyze

    a = analyze(build_template(), "x")
    assert a["theme_colors"]["accent1"].startswith("#") and a["theme_colors"]["tx1"] == a["theme_colors"]["dk1"]
    holdings = next(sh for s in a["slides"] for sh in s["shapes"] if sh.get("slot_id") == "holdings")
    header, detail, total = holdings["row_looks"]
    assert header["bold"] and header["font_color"] == "#FFFFFF" and header["fill"]
    assert not detail["bold"] and detail["fill"] is None and detail["font"] == "Calibri"
    assert total["bold"] and total["sample"] == "Top 10 total"


def test_a_style_named_after_a_row_type_restyles_those_rows():
    from pptx.oxml.ns import qn

    from otpl.models import Manifest

    d = sample_manifest().model_dump(mode="json")
    for s in d["slots"]:
        if s["id"] == "holdings":
            s["style_map"] = {**s["style_map"], "total": {"fill": "#FFCC00", "font_color": "#C00000"}}
    out, _ = render(build_template(), Manifest.model_validate(d), sample_payload())
    sh = next(sh for sl in Presentation(io.BytesIO(out)).slides for sh in sl.shapes if sh.name == "slot:holdings")
    tc = sh.table._tbl.tr_lst[-1].findall(qn("a:tc"))[3]
    assert tc.find(qn("a:tcPr")).find(qn("a:solidFill"))[0].get("val") == "FFCC00"
    assert str(sh.table.cell(len(sh.table.rows) - 1, 3).text_frame.paragraphs[0].runs[0].font.color.rgb) == "C00000"
