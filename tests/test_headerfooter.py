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
