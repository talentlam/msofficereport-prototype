"""Headers, footers and page numbers: found on slides, layouts and the master; hard-coded text becomes a reference;
page numbers are one deck setting using PowerPoint's slide-number field."""
import copy
import io

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.oxml.ns import qn
from pptx.util import Inches

from otpl.engine import render
from otpl.headerfooter import _as_date, scan, set_page_numbers
from otpl.models import Manifest
from otpl.ooxml import delete_slide
from otpl.qa import structural_check
from otpl.sample import build_template, sample_manifest, sample_payload
from otpl.template_edit import edit_and_analyze


def _deck() -> bytes:
    """Three slides with PowerPoint's own footer, date and slide-number placeholders, and text on the master."""
    prs = Presentation()
    lay, master = prs.slide_layouts[1], prs.slide_masters[0]
    tmp = prs.slides.add_slide(prs.slide_layouts[6])
    tb = tmp.shapes.add_textbox(Inches(0.3), Inches(7.05), Inches(4), Inches(0.3))
    tb.text_frame.text = "Acme Asset Management"
    el = tb._element
    el.getparent().remove(el)
    el.find(".//" + qn("p:cNvPr")).set("id", "99")
    master.shapes._spTree.append(el)
    delete_slide(prs, tmp)
    for i in range(3):
        s = prs.slides.add_slide(lay)
        s.shapes.title.text = f"Slide {i + 1}"
        for ph in lay.placeholders:
            t = ph.placeholder_format.type
            if t in (PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE):
                e = copy.deepcopy(ph._element)
                s.shapes._spTree.append(e)
                e.find(".//" + qn("p:cNvPr")).set("id", str(100 + int(t)))
                s.shapes[-1].text_frame.text = "Confidential – For client use only" if t == PP_PLACEHOLDER.FOOTER else "September 30, 2026"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_scan_finds_footer_placeholders_master_text_and_repeated_footers():
    sc = scan(Presentation(io.BytesIO(_deck())))
    by_kind = {it["kind"]: it for it in sc["items"]}
    assert by_kind["footer"]["slides"] == [1, 2, 3] and by_kind["footer"]["segments"][0] == "Confidential – For client use only"
    assert by_kind["date"]["suggestions"][0] == {"text": "September 30, 2026", "name": "report.date", "format": "date:%B %d, %Y",
                                                 "value": "2026-09-30", "type": "date"}
    master = next(it for it in sc["items"] if it["text"] == "Acme Asset Management")
    assert master["summary"] == "slide master" and master["suggestions"][0]["name"].startswith("brand.")
    assert sc["page_numbers"]["slides"] == []

    sample = scan(Presentation(io.BytesIO(build_template())))  # footers typed as text boxes along the bottom
    assert sample["page_numbers"]["style"] == "n_slash_m" and sample["page_numbers"]["slides"] == list(range(2, 11))
    footer = next(it for it in sample["items"] if "Quarterly investment report" in it["text"])
    assert [s["text"] for s in footer["suggestions"]] == ["Quarterly investment report"]
    assert _as_date("Q3 2026") == ("2026-09-30", "date:Q%Q %Y")


def test_references_and_page_numbers_render_on_every_slide_and_the_master():
    deck = _deck()
    sc = scan(Presentation(io.BytesIO(deck)))
    item = lambda pred: next(it for it in sc["items"] if pred(it))  # noqa: E731
    out = edit_and_analyze(deck, None, [
        {"op": "reference_text", "text": "Confidential – For client use only", "token": "{{footer.note}}", "places": item(lambda i: i["kind"] == "footer")["places"]},
        {"op": "reference_text", "text": "Acme Asset Management", "token": "{{brand.firm}}", "places": item(lambda i: i["text"].startswith("Acme"))["places"]},
        {"op": "reference_text", "text": "September 30, 2026", "token": "{{report.date|date:Q%Q %Y}}", "places": item(lambda i: i["kind"] == "date")["places"]},
        {"op": "page_numbers", "style": "page_n_of_m", "skip_first": True}], "hf")
    m = out["manifest"]
    assert {"footer.note", "brand.firm", "report.date"} <= set(m["tokens"])  # master text joins the contract too
    deckout, rep = render(out["template"], Manifest.model_validate(m),
                          {"footer": {"note": "Internal"}, "brand": {"firm": "Acme"}, "report": {"date": "2026-12-31"}})
    assert rep.ok, [f.message for f in rep.findings if f.level != "info"]
    assert structural_check(deckout) == []
    prs = Presentation(io.BytesIO(deckout))
    texts = [{sh.name: sh.text_frame.text for sh in s.shapes if sh.has_text_frame} for s in prs.slides]
    assert all("Internal" in t.values() and "Q4 2026" in t.values() for t in texts)
    assert not any("Page" in v for v in texts[0].values())  # first slide skipped
    assert "Page 2 of 3" in texts[1].values() and "Page 3 of 3" in texts[2].values()
    assert "Acme" in [sh.text_frame.text for sh in prs.slide_masters[0].shapes if sh.has_text_frame]


def test_page_numbers_follow_pagination_and_can_be_turned_off():
    m = sample_manifest()
    prs = Presentation(io.BytesIO(build_template()))
    assert set_page_numbers(prs, "n_of_m", skip_first=True) == len(prs.slides) - 1
    buf = io.BytesIO()
    prs.save(buf)
    deck, rep = render(buf.getvalue(), m, sample_payload())
    out = Presentation(io.BytesIO(deck))
    n = len(out.slides)
    nums = [next((sh.text_frame.text for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.endswith(f"of {n}")), None) for s in out.slides]
    assert nums[0] is None and nums[1:] == [f"{i} of {n}" for i in range(2, n + 1)]  # continuation slides included
    assert set_page_numbers(prs, "off") == 0
    assert scan(prs)["page_numbers"]["slides"] == []


def test_one_header_footer_definition_with_opt_outs_and_drift_check():
    """The deck's header & footer: defined once (manifest), written onto every slide that doesn't opt out, identical
    everywhere; new slides get it; edits made outside the app are reported."""
    from otpl.analyze import analyze

    m = sample_manifest()
    sc = scan(Presentation(io.BytesIO(build_template())))
    foot = next(it for it in sc["items"] if "Quarterly investment report" in it["text"])
    pages = next(it for it in sc["items"] if it["kind"] == "page_number")
    cover, s7 = m.slides[0].slide_id, m.slides[6].slide_id
    spec = {"footer": "{{portfolio.name}} · Quarterly investment report", "page_numbers": "page_n_of_m", "header": "Confidential"}
    out = edit_and_analyze(build_template(), m, [{"op": "header_footer", "spec": spec, "include": {str(cover): False, str(s7): False},
                                                  "adopt": {"footer": foot["places"], "page_number": pages["places"]}}])
    man = out["manifest"]
    assert man["header_footer"]["header"] == "Confidential" and out["header_footer"]["check"] == []
    assert [s["header_footer"] for s in man["slides"]] == [False, True, True, True, True, True, False, True, True, True]
    prs = Presentation(io.BytesIO(out["template"]))
    boxes = [{sh.name: (sh.left, sh.top) for sh in s.shapes if sh.name in ("Footer", "Header", "Page number")} for s in prs.slides]
    assert boxes[0] == {} and boxes[6] == {}
    assert all(b == boxes[1] and len(b) == 3 for i, b in enumerate(boxes) if i not in (0, 6))  # same place on every slide
    assert boxes[1]["Footer"] == (457200, 6400800)  # adopted from the deck's own footer box

    # rendered: footer filled, page numbers counted after pagination, opted-out slides clean
    deck, rep = render(out["template"], Manifest.model_validate(man), sample_payload())
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    rendered = Presentation(io.BytesIO(deck))
    n = len(rendered.slides)
    texts = [[sh.text_frame.text for sh in s.shapes if sh.has_text_frame] for s in rendered.slides]
    assert not any(t.startswith("Page ") for t in texts[0])
    assert f"Page 2 of {n}" in texts[1] and "Confidential" in texts[1]

    # someone deletes a slide's footer in PowerPoint: the re-upload reports it
    p2 = Presentation(io.BytesIO(out["template"]))
    victim = next(sh for sh in p2.slides[3].shapes if sh.name == "Footer")
    victim._element.getparent().remove(victim._element)
    buf = io.BytesIO()
    p2.save(buf)
    again = analyze(buf.getvalue(), "x", Manifest.model_validate(man))
    assert again["header_footer"]["check"] == [{"slide": 4, "slide_id": man["slides"][3]["slide_id"], "issues": ["no footer"]}]

    # a new slide gets the header & footer automatically
    out2 = edit_and_analyze(out["template"], Manifest.model_validate(man),
                            [{"op": "add_component", "slide_id": man["slides"][2]["slide_id"], "component": "kpi_row", "slot_id": "kpis", "new_slide": True}])
    assert out2["header_footer"]["check"] == [] and len(out2["manifest"]["slides"]) == 11


def test_a_text_box_becomes_a_slide_number_field():
    """Any text box, even a data component, can be turned into PowerPoint's own slide-number field."""
    import pytest

    tpl, m = build_template(), sample_manifest()
    outlook = m.slot("outlook")
    out = edit_and_analyze(tpl, m, [{"op": "make_field", "slide_id": outlook.locator.slide_id, "shape_id": outlook.locator.shape_id,
                                     "field": "slide_number", "before": "Page ", "after": " of {{slide.count}}"}])
    m2 = Manifest.model_validate(out["manifest"])
    assert m2.slot("outlook") is None  # no longer filled from the data
    p = sample_payload()
    p.pop("outlook")
    deck, rep = render(out["template"], m2, p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    assert structural_check(deck) == []
    prs = Presentation(io.BytesIO(deck))
    for i, s in enumerate(prs.slides, start=1):
        for sh in s.shapes:
            flds = list(sh._element.iter(qn("a:fld")))
            if sh.name == "Page number" and flds:
                assert flds[0].get("type") == "slidenum"
                assert sh.text_frame.text == f"Page {i} of {len(prs.slides)}"
                break
        else:
            continue
        break
    else:
        raise AssertionError("no page number field in the deck")
    with pytest.raises(ValueError):
        edit_and_analyze(tpl, m, [{"op": "make_field", "slide_id": outlook.locator.slide_id, "shape_id": outlook.locator.shape_id, "field": "nope"}])
