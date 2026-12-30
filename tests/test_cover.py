"""A report's own cover: an uploaded slide looks the same in the report, wherever its look came from."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Inches

from otpl import cover as C
from otpl import inventory as I
from otpl import qa
from otpl import shared as S
from otpl.api import app
from otpl.models import Manifest

SIZE = (12192000, 6858000)
http = TestClient(app)


def png(w=60, h=40, color=(20, 90, 160)):
    f = io.BytesIO()
    Image.new("RGB", (w, h), color).save(f, "PNG")
    return f.getvalue()


def house_style(w=13.333, h=7.5, slides=1, client="Prepared for Contoso Pension Fund") -> bytes:
    """A cover as companies make them: picture and band on the layout, colours and fonts in the theme, sizes on the master."""
    p = Presentation()
    p.slide_width, p.slide_height = Inches(w), Inches(h)
    theme = next(r.target_part for r in p.slide_masters[0].part.rels.values() if r.reltype == RT.THEME)
    theme._blob = theme.blob.replace(b"4F81BD", b"7A1FA2").replace(b'typeface="Calibri"', b'typeface="Georgia"')
    layout = p.slide_layouts[0]
    s = p.slides.add_slide(layout)
    pic = s.shapes.add_picture(io.BytesIO(png()), Inches(w * 0.7), 0, Inches(w * 0.3), Inches(h))
    pic._element.blipFill.find(qn("a:blip")).set(qn("r:embed"), layout.part.get_or_add_image_part(io.BytesIO(png()))[1])
    band = s.shapes.add_shape(1, 0, Inches(h * 0.9), Inches(w * 0.7), Inches(h * 0.1))
    band.name, band.text_frame.text = "band", "Example Asset Management"
    band.fill.solid()
    band.fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_1
    for sh in (pic, band):
        layout.shapes._spTree.append(sh._element)
    s.shapes.title.text = "Growth Portfolio"
    s.placeholders[1].text = f"{client}\nFor the quarter ended 30 September 2026"
    for _ in range(slides - 1):
        p.slides.add_slide(p.slide_layouts[1]).shapes.title.text = "Another page"
    return save(p)


def save(p) -> bytes:
    f = io.BytesIO()
    p.save(f)
    return f.getvalue()


def shape(deck, name):
    return next(s for s in Presentation(io.BytesIO(deck)).slides[0].shapes if s.name == name)


def use(deck, slug="accounting-pack", fill=True):
    rep = I.report(slug)
    r = http.post("/api/shared/cover/read", files={"cover": ("c.pptx", deck)}, data={"size": "%d,%d" % SIZE})
    assert r.status_code == 200, r.text
    import base64

    got, m = r.json(), Manifest.model_validate(rep["manifest"])
    ops = [{"op": "own_cover"}] + [{"op": "replace_range", "slide_id": m.shared.cover.slide_id, **{k: x[k] for k in ("shape_id", "frame", "para")},
                                    **x["choices"][x["looks_like"]]} for x in got["lines"] if fill and x["looks_like"]]
    out = http.post("/api/template/edit", files={"template": ("t.pptx", rep["template"]), "cover": ("c.pptx", base64.b64decode(got["file_b64"]))},
                    data={"manifest": json.dumps(rep["manifest"]), "ops": json.dumps(ops)})
    assert out.status_code == 200, out.text
    return base64.b64decode(out.json()["template_b64"]), Manifest.model_validate(out.json()["manifest"]), m


def test_what_the_slide_took_from_its_layout_and_theme_comes_along():
    deck = C.read(house_style(), 0, SIZE)["deck"]
    slide = Presentation(io.BytesIO(deck)).slides[0]
    assert [s.name for s in slide.shapes if s.shape_type == 13], "the layout's picture"
    band = shape(deck, "band")
    assert band.fill.fore_color.rgb == RGBColor.from_string("7A1FA2")  # the theme's colour, not the report's
    assert not band._element.txBody.findall(f"{qn('a:lstStyle')}//{qn('a:solidFill')}")  # its white text stays white
    xml = slide._element.xml
    assert "schemeClr" not in xml and "+mj" not in xml and "<p:ph" not in xml and 'typeface="Georgia"' in xml
    title = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text == "Growth Portfolio")
    lvl1 = title._element.txBody.find(f"{qn('a:lstStyle')}/{qn('a:lvl1pPr')}")
    assert lvl1.get("algn") == "ctr" and lvl1.find(qn("a:defRPr")).get("sz") == "4400" and title.width
    assert qa.structural_check(deck) == [] and qa.ooxml_validate(deck)["valid"]


def test_a_smaller_slide_of_the_same_shape_is_scaled_and_another_shape_is_refused_with_what_to_do():
    r = C.read(house_style(10, 5.625, slides=3), 0, SIZE)
    assert tuple(r["size"]) == SIZE and r["slides"] == 3 and "same size" in r["notes"][0]
    assert shape(r["deck"], "band").width == pytest.approx(Inches(13.333 * 0.7), abs=2000)
    with pytest.raises(C.CoverError, match="Slide Size"):
        C.read(house_style(10, 7.5), 0, SIZE)


@pytest.mark.parametrize("bad,says", [("text", "can't be opened"), ("none", "no slides"), ("empty", "is empty"), ("table", "paste it back as a picture"), ("page", "no slide 4")])
def test_what_cannot_be_used_says_what_to_do(bad, says):
    p = Presentation()
    p.slide_width, p.slide_height = SIZE
    if bad != "none":
        s = p.slides.add_slide(p.slide_layouts[6])
        if bad == "table":
            s.shapes.add_table(2, 2, 0, 0, Inches(3), Inches(1))
    data = b"hello" if bad == "text" else save(p)
    r = http.post("/api/shared/cover/read", files={"cover": ("c.pptx", data)}, data={"slide": "4" if bad == "page" else "1"})
    assert r.status_code == 400 and says in r.json()["detail"]


def test_a_large_photo_is_made_lighter():
    import os

    p = Presentation()
    p.slide_width, p.slide_height = SIZE
    im = Image.frombytes("RGB", (300, 200), os.urandom(180000)).resize((3600, 2400), Image.BICUBIC)
    f = io.BytesIO()
    im.save(f, "PNG")
    p.slides.add_slide(p.slide_layouts[6]).shapes.add_picture(io.BytesIO(f.getvalue()), 0, 0, *SIZE)
    assert len(f.getvalue()) > 5_000_000 and len(C.read(save(p), 0, SIZE)["deck"]) < C.MAX_BYTES


@pytest.mark.parametrize("text,kind,becomes", [
    ("Prepared for Contoso Pension Fund", "client", "Prepared for {{client.name}}"),
    ("As of September 30, 2026", "date", "As of {{period.end|date:%B %d, %Y}}"),
    ("Quarterly report, Q3 2026", "date", "Quarterly report, {{period.end|date:Q%Q %Y}}"),
    ("For the quarter ended 30 September 2026", "date", "For the quarter ended {{period.end|date:%d %B %Y}}"),
    ("For the period", None, None), ("Growth Portfolio", None, None), ("{{client.name}}", None, None)])
def test_lines_that_look_like_a_name_or_a_date(text, kind, becomes):
    guess, can = C.choices(text)
    assert guess == kind
    if kind:
        c = can[kind]
        assert text[:c["start"]] + c["text"] + text[c["end"]:] == becomes


def test_the_upload_replaces_the_cover_and_fills_in_for_each_client():
    from otpl.engine import render

    tpl, m, before = use(house_style())
    assert m.shared.cover is None and m.shared.disclosures == before.shared.disclosures
    assert [s.slide_id for s in m.slides] == [s.slide_id for s in before.slides] and {s.id for s in m.slots} == {s.id for s in before.slots}
    found = S.detect(tpl, m, {"pages": []}, "2027-01-04")["cover"]
    assert found["uploaded"] and found["fields"]["client"] == "Prepared for {{client.name}}"  # both in one text box
    assert found["fields"]["date"] == "For the quarter ended {{period.end|date:%d %B %Y}}"
    assert qa.structural_check(tpl) == []
    deck, _ = render(tpl, m, {"client": {"name": "Woodgrove Foundation"}, "period": {"end": "2026-12-31"}, "portfolio": {"name": "P"}}, validate=False)
    words = " ".join(s.text_frame.text for s in Presentation(io.BytesIO(deck)).slides[0].shapes if s.has_text_frame)
    assert "Prepared for Woodgrove Foundation" in words and "31 December 2026" in words and "Contoso" not in words


def test_a_shared_cover_can_be_chosen_again_and_nothing_of_the_upload_shows_through():
    p = Presentation(io.BytesIO(house_style()))
    p.slides[0].background.fill.solid()
    p.slides[0].background.fill.fore_color.rgb = RGBColor(0, 0, 0)
    tpl, m, _ = use(save(p))
    prs = Presentation(io.BytesIO(tpl))
    S.draw_cover(prs, prs.slides[0], {"design": "light", "color": "#0F766E"}, {"title": "T"})
    s = prs.slides[0]
    assert s.background.fill.fore_color.rgb == RGBColor.from_string("FFFFFF") and s._element.get("showMasterSp") == "0"
    assert not C.is_own(s) and all(x.shape_type != 13 for x in s.shapes) and not [r for r in s.part.rels.values() if r.reltype == RT.IMAGE]


def test_a_cover_that_is_only_a_picture_is_still_the_cover():
    p = Presentation()
    p.slide_width, p.slide_height = SIZE
    p.slides.add_slide(p.slide_layouts[6]).shapes.add_picture(io.BytesIO(png()), 0, 0, *SIZE)
    tpl, m, _ = use(save(p))
    assert S.detect(tpl, m, {"pages": []}, "2027-01-04")["cover"]["uploaded"]


def test_only_a_slide_that_was_read_can_be_placed():
    rep = I.report("accounting-pack")
    r = http.post("/api/template/edit", files={"template": ("t.pptx", rep["template"]), "cover": ("c.pptx", house_style())},
                  data={"manifest": json.dumps(rep["manifest"]), "ops": '[{"op": "own_cover"}]'})
    assert r.status_code == 400 and "read first" in r.json()["detail"]
