import io

from pptx import Presentation

from otpl.engine import render
from otpl.qa import structural_check


def _texts(prs, slide_idx):
    out = []
    for sh in prs.slides[slide_idx].shapes:
        if sh.has_text_frame:
            out.append(sh.text_frame.text)
        if getattr(sh, "has_table", False) and sh.has_table:
            out += [c.text for r in sh.table.rows for c in r.cells]
    return out


def test_sample_renders_clean(t1, m1, payload):
    data, rep = render(t1, m1, payload)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    assert structural_check(data) == []
    prs = Presentation(io.BytesIO(data))
    # 4 template slides: overview, table (3 pages), spotlight x3, incidents
    assert rep.slides_out == len(prs.slides) == 8
    table = next(s for s in rep.slots if s.slot == "sales_table")
    assert len(table.pages) == 3 and len(table.pages[-1]) >= 3
    title = _texts(prs, 0)[0]
    assert title == "Acme Corp — Monthly Review, October 2026"
    assert any("(cont. 2/3)" in t for t in _texts(prs, 2))


def test_static_label_and_negative_style(t1, m1, payload):
    data, _ = render(t1, m1, payload)
    prs = Presentation(io.BytesIO(data))
    cells = [c for s in list(prs.slides)[1:4] for sh in s.shapes if getattr(sh, "has_table", False) and sh.has_table
             for r in sh.table.rows for c in r.cells]
    assert any(c.text == "Total" for c in cells), "static 'Total' label from the prototype row must survive"
    neg = next(c for c in cells if c.text == "-$1,200")
    assert str(neg.text_frame.paragraphs[0].runs[0].font.color.rgb) == "C00000"


def test_conditional_slide_dropped_and_repeat_count(t1, m1, payload):
    payload = {**payload, "incidents": {"rows": []}, "regions": payload["regions"][:2]}
    data, rep = render(t1, m1, payload)
    assert rep.ok
    assert rep.slides_out == 6  # overview + 3 table pages + 2 spotlights
    assert any(f.code == "slide_dropped" for f in rep.findings)
    assert structural_check(data) == []


def test_contract_errors_are_reported(t1, m1, payload):
    bad = {**payload, "sales_table": {"rows": [{"row_type": "nope", "cells": {"units": 1}}]}}
    del bad["summary"]
    _, rep = render(t1, m1, bad)
    codes = {f.code for f in rep.findings if f.level == "error"}
    assert not rep.ok and "contract" in codes and "unknown_row_type" in codes


def test_text_shrinks_to_fit(t1, m1, payload):
    long = " ".join(["Revenue grew strongly across every region this month."] * 12)
    _, rep = render(t1, m1, {**payload, "summary": long})
    s = next(s for s in rep.slots if s.slot == "summary")
    assert s.font_scale is not None and s.font_scale < 1


def test_render_is_deterministic(t1, m1, payload):
    a, _ = render(t1, m1, payload)
    b, _ = render(t1, m1, payload)
    pa, pb = Presentation(io.BytesIO(a)), Presentation(io.BytesIO(b))
    assert [ _texts(pa, i) for i in range(len(pa.slides))] == [_texts(pb, i) for i in range(len(pb.slides))]


def test_slide_parts_follow_presentation_order(t1, m1, payload):
    """Repeats and pagination clone slides; part names must still run slide1..slideN in order."""
    import re
    import zipfile

    data, rep = render(t1, m1, payload)
    z = zipfile.ZipFile(io.BytesIO(data))
    pres = z.read("ppt/presentation.xml").decode()
    rels = z.read("ppt/_rels/presentation.xml.rels").decode()
    targets = {m.group(1): m.group(2) for m in re.finditer(r'Id="(rId\d+)"[^>]*Target="([^"]+)"', rels)}
    targets.update({m.group(2): m.group(1) for m in re.finditer(r'Target="([^"]+)"[^>]*Id="(rId\d+)"', rels)})
    order = [targets[r] for r in re.findall(r'<p:sldId [^>]*r:id="(rId\d+)"', pres)]
    assert order == [f"slides/slide{i}.xml" for i in range(1, rep.slides_out + 1)]
    assert structural_check(data) == []
