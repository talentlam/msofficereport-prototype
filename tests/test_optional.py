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


def test_text_box_and_placeholder_with_a_set_text_for_missing_data():
    """Missing data in a text box or a {{placeholder}}: required (error), optional (blank) or a set text such as 'n/a'."""
    from otpl.contract import validate_payload
    from otpl.manifest_ops import apply_op
    from otpl.models import Manifest

    d = sample_manifest().model_dump(mode="json")
    d, _ = apply_op(d, {"op": "set", "slot": "outlook", "path": "optional", "value": True})
    d, _ = apply_op(d, {"op": "set", "slot": "outlook", "path": "missing_text", "value": "No outlook this quarter."})
    d, _ = apply_op(d, {"op": "set_token_default", "path": "client.name", "text": "n/a"})
    m = Manifest.model_validate(d)
    assert "client.name" in m.optional_tokens  # a set text makes the placeholder optional
    p = sample_payload()
    p.pop("outlook")
    p["client"].pop("name")
    assert not [e for e in validate_payload(m, p)]
    out, rep = render(build_template(), m, p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    codes = {f.code for f in rep.findings}
    assert {"slot_default_text", "token_default_used"} <= codes and "optional_token_blank" not in codes
    texts = {sh.name: sh.text_frame.text for sl in Presentation(io.BytesIO(out)).slides for sh in sl.shapes if sh.has_text_frame}
    assert texts["slot:outlook"] == "No outlook this quarter."
    assert any("n/a" in t for t in texts.values())
    # null counts as "no value" too, and is valid for an optional box
    p["outlook"] = None
    assert not validate_payload(m, p)
    out, rep = render(build_template(), m, p)
    assert any(f.code == "slot_default_text" for f in rep.findings)
    # removing the set text: back to blank (optional) or required
    d, _ = apply_op(d, {"op": "set_token_default", "path": "client.name", "text": None, "optional": False})
    assert "client.name" not in d["token_defaults"] and "client.name" not in d["optional_tokens"]
    import pytest
    with pytest.raises(ValueError):
        apply_op(d, {"op": "set_token_default", "path": "no.such", "text": "x"})


def test_styling_from_the_data_reaches_the_slide():
    """Rich text in the data: HTML or run objects carry colour, size, font, strike, superscript, highlight, alignment."""
    from pptx.oxml.ns import qn

    m = sample_manifest()
    p = sample_payload()
    p["outlook"] = ('<p style="text-align:center"><b>Up</b> <span style="color:#C00000;font-size:20pt;font-family:Georgia">3.2%</span>'
                    ' <s>old</s> x<sup>2</sup> <mark>key</mark></p><ol><li>first</li><li>second</li></ol>')
    out, rep = render(build_template(), m, p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    sh = next(sh for sl in Presentation(io.BytesIO(out)).slides for sh in sl.shapes if sh.name == "slot:outlook")
    p0, p1, p2 = sh.text_frame.paragraphs
    assert p0._p.find(qn("a:pPr")).get("algn") == "ctr"
    runs = {r.text: r for r in p0.runs}
    assert runs["Up"].font.bold and str(runs["3.2%"].font.color.rgb) == "C00000" and runs["3.2%"].font.name == "Georgia"
    assert runs["3.2%"].font.size.pt <= 20  # may be shrunk to fit, never larger
    assert runs["old"]._r.find(qn("a:rPr")).get("strike") == "sngStrike"
    assert runs["2"]._r.find(qn("a:rPr")).get("baseline") == "30000"
    assert runs["key"]._r.find(qn("a:rPr")).find(qn("a:highlight")) is not None
    assert p1._p.find(qn("a:pPr")).find(qn("a:buAutoNum")) is not None and p1.text == "first"
    assert structural_check(out) == []
    # run objects in JSON; a colour that isn't one is reported, not fatal
    p["outlook"] = {"paragraphs": [{"runs": [{"text": "Note", "color": "accent2", "size": 12}, {"text": " bad", "color": "blurple"}],
                                    "align": "right"}]}
    out, rep = render(build_template(), m, p)
    assert rep.ok and any(f.code == "text_style" and "blurple" in f.message for f in rep.findings)
