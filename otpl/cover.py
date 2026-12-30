"""A report's own cover: one PowerPoint slide someone uploads takes the place of the report's cover slide.

What a cover looks like is mostly not on the slide: the picture sits on the layout, the colours and fonts come from the
theme, the text sizes from the slide master. So the slide is first made to stand on its own (``read``): everything
it inherits is written onto it, in a small one-slide file. That file is what people see before they accept it, and
``place`` then puts exactly that on the report's cover slide, where it can be edited like any other slide.

Names and dates typed on it would be the same for every client: ``read`` says which lines look like one, and what
each line would become. Nothing is replaced until someone chooses it.

Pure: bytes in, bytes and dicts out."""
from __future__ import annotations

import copy
import io
import re
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part
from pptx.oxml.ns import qn
from pptx.util import Emu

from .ooxml import iter_shapes

NAME = "Own cover"  # the slide's name in the file: a cover someone chose is a cover, whatever is on it
MAX_BYTES = 2_500_000  # after pictures are made lighter; it travels with the report's template
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
SHAPES = {qn(t) for t in ("p:sp", "p:pic", "p:grpSp", "p:cxnSp")}
FILLS = [qn(f"a:{t}") for t in ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")]
FURNITURE = ("dt", "ftr", "sldNum")


class CoverError(ValueError):
    pass


# ---------------------------------------------------------------- what the slide's file says about colours and fonts
class _Look:
    """The theme behind a slide, as plain colours and font names."""

    def __init__(self, slide):
        master = slide.slide_layout.slide_master
        rel = next((r for r in master.part.rels.values() if r.reltype == RT.THEME), None)
        self.part = rel.target_part if rel else None
        root = etree.fromstring(self.part.blob) if self.part is not None else None
        self.colors: dict[str, str] = {}
        self.fonts = {"+mj": {}, "+mn": {}}
        self.fills: dict[int, Any] = {}
        if root is not None:
            for c in root.iterfind(f".//{qn('a:clrScheme')}/*"):
                v = c[0] if len(c) else None
                if v is not None:
                    self.colors[etree.QName(c).localname] = v.get("lastClr") or v.get("val") or "000000"
            for key, tag in (("+mj", "a:majorFont"), ("+mn", "a:minorFont")):
                f = root.find(f".//{qn(tag)}")
                for part, short in (("latin", "lt"), ("ea", "ea"), ("cs", "cs")):
                    el = f.find(qn(f"a:{part}")) if f is not None else None
                    self.fonts[key][short] = el.get("typeface", "") if el is not None else ""
            for start, tag in ((1, "a:fillStyleLst"), (1001, "a:bgFillStyleLst")):
                for i, f in enumerate(root.find(f".//{qn(tag)}") if root.find(f".//{qn(tag)}") is not None else []):
                    self.fills[start + i] = f
        cmap = master._element.find(qn("p:clrMap"))
        self.map = dict(cmap.attrib) if cmap is not None else {}
        for el in (slide.slide_layout._element, slide._element):
            over = el.find(f"{qn('p:clrMapOvr')}/{qn('a:overrideClrMapping')}")
            if over is not None:
                self.map = dict(over.attrib)

    def color(self, name: str) -> str:
        return self.colors.get(self.map.get(name, name), "000000")

    def font(self, face: str) -> str:
        return self.fonts.get(face[:3], {}).get(face[4:], "") if face.startswith("+m") else face

    def fix(self, el) -> None:
        """Theme colours and fonts become the colours and fonts they stand for."""
        for c in list(el.iter(qn("a:schemeClr"))):
            if c.get("val") != "phClr":
                new = etree.SubElement(c.getparent(), qn("a:srgbClr"), val=self.color(c.get("val")))
                new.extend(list(c))
                c.getparent().replace(c, new)
        for tag in ("a:latin", "a:ea", "a:cs", "a:sym", "a:buFont"):
            for f in list(el.iter(qn(tag))):
                face = self.font(f.get("typeface", ""))
                if face:
                    f.set("typeface", face)
                elif f.get("typeface", "").startswith("+"):
                    f.getparent().remove(f)


# ------------------------------------------------------------------------------ pictures and links that come along
def _lighter(blob: bytes) -> bytes:
    """A photo straight from a camera is many times larger than a slide can show."""
    if len(blob) < 700_000:
        return blob
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception:  # noqa: BLE001 - a drawing (EMF, WMF): used as it is
        return blob
    im.thumbnail((2200, 2200))
    clear = im.mode in ("RGBA", "LA", "PA") and im.convert("RGBA").getchannel("A").getextrema()[0] < 255 or "transparency" in im.info
    buf = io.BytesIO()
    if clear:
        im.convert("RGBA").save(buf, "PNG", optimize=True)
    else:
        im.convert("RGB").save(buf, "JPEG", quality=86)
    return min(blob, buf.getvalue(), key=len)


def _picture(dst_part, src_part) -> str:
    try:
        return dst_part.get_or_add_image_part(io.BytesIO(_lighter(src_part.blob)))[1]
    except Exception:  # noqa: BLE001 - a kind python-pptx doesn't draw itself (EMF, WMF, SVG): copied as it is
        pkg = dst_part.package
        return dst_part.relate_to(Part(pkg.next_partname(f"/ppt/media/drawing%d.{src_part.partname.ext}"), src_part.content_type, pkg, src_part.blob), RT.IMAGE)


def _bring(el, src_part, dst_part, look: _Look | None = None):
    """A copy of `el` that works in the other file: its pictures and web links come along."""
    el = copy.deepcopy(el)
    for tag in ("p:custDataLst", "a:videoFile", "a:audioFile", "a:wavAudioFile", "a:quickTimeFile"):  # a video leaves its picture
        for x in list(el.iter(qn(tag))):
            x.getparent().remove(x)
    for ext in [x for t in ("a:ext", "p:ext") for x in el.iter(qn(t)) if x.get("uri")]:
        if any(k.startswith(R) for y in ext.iter() for k in y.attrib):  # newer variants of something the slide also has plainly
            ext.getparent().remove(ext)
    for x in list(el.iter()):
        for k, v in list(x.attrib.items()):
            if not k.startswith(R) or not v:
                continue
            rel = src_part.rels.get(v)
            if rel is not None and rel.is_external:
                x.set(k, dst_part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref))
            elif rel is not None and rel.reltype == RT.IMAGE:
                x.set(k, _picture(dst_part, rel.target_part))
            elif x.tag in (qn("a:hlinkClick"), qn("a:hlinkHover"), qn("a:hlinkMouseOver")):  # a jump to another slide of that file
                if x.getparent() is not None:
                    x.getparent().remove(x)
                break
            else:
                raise CoverError(NOT_CARRIED)
    if look:
        look.fix(el)
    return el


NOT_CARRIED = ("This slide holds a table, chart, SmartArt or embedded object, which a cover can't use. "
               "In PowerPoint, cut it and paste it back as a picture, then upload the slide again.")


# -------------------------------------------------------------------- what a shape inherits, written onto the shape
def _group(el) -> str:
    """Children that rule each other out count as one: a fill replaces a fill."""
    t = etree.QName(el).localname
    if el.tag in FILLS:
        return "fill"
    return {"buClrTx": "buClr", "buSzTx": "buSz", "buSzPct": "buSz", "buSzPts": "buSz", "buFontTx": "buFont", "buNone": "bu", "buAutoNum": "bu",
            "buChar": "bu", "buBlip": "bu", "effectDag": "effectLst", "prstGeom": "geom", "custGeom": "geom"}.get(t, t)


ORDER = {"pPr": ["lnSpc", "spcBef", "spcAft", "buClr", "buSz", "buFont", "bu", "tabLst", "defRPr", "extLst"],
         "rPr": ["ln", "fill", "effectLst", "highlight", "uLnTx", "uLn", "uFillTx", "uFill", "latin", "ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst"],
         "spPr": ["xfrm", "geom", "fill", "ln", "effectLst", "scene3d", "sp3d", "extLst"]}


def _under(el, base, order: str, skip: tuple = ()) -> None:
    """Fill in what `el` leaves unsaid from `base`."""
    for k, v in base.attrib.items():
        if k not in el.attrib:
            el.set(k, v)
    have = {_group(c): c for c in el if isinstance(c.tag, str)}
    for c in base:
        if not isinstance(c.tag, str) or _group(c) in skip:
            continue
        g = _group(c)
        if g == "defRPr":
            _under(have[g] if g in have else etree.SubElement(el, c.tag), c, "rPr", skip)
        elif g not in have:
            el.append(copy.deepcopy(c))
    rank = {n: i for i, n in enumerate(ORDER[order])}
    el[:] = sorted(el, key=lambda c: rank.get(_group(c), 98) if isinstance(c.tag, str) else 99)


def _like(shapes, kind: str, idx: str | None):
    """The placeholder a placeholder follows: the same number on the layout, the same kind on the master."""
    phs = [(e, e.find(f".//{qn('p:ph')}")) for e in shapes if e.find(f".//{qn('p:ph')}") is not None]
    if idx is not None:
        return next((e for e, p in phs if p.get("idx", "0") == idx), None)
    same = {"ctrTitle": "title", "subTitle": "body", "obj": "body"}.get(kind, kind)
    return next((e for e, p in phs if p.get("type", "obj") == same), None)


def _own_text(sp, chain: list, base, look: _Look, styled: bool) -> None:
    """The text's size, colour, font, alignment and margins, from wherever they were set."""
    tx = sp.find(qn("p:txBody"))
    if tx is None:
        return
    body = tx.find(qn("a:bodyPr"))
    lst = tx.find(qn("a:lstStyle"))
    if lst is None:
        lst = etree.Element(qn("a:lstStyle"))
        body.addnext(lst)
    levels = [(x.find(f"{qn('p:txBody')}/{qn('a:lstStyle')}"), ()) for x in chain] + [(base, ("fill",) if styled else ())]
    for n in range(1, 10):
        tag = qn(f"a:lvl{n}pPr")
        mine = lst.find(tag)
        if mine is None:
            mine = etree.SubElement(lst, tag)
        for src, skip in levels:
            theirs = src.find(tag) if src is not None else None
            if theirs is not None:
                _under(mine, theirs, "pPr", skip)
        d = mine.find(qn("a:defRPr"))
        if d is None:
            d = etree.SubElement(mine, qn("a:defRPr"))
        extra = etree.Element(qn("a:defRPr"), sz="1800")
        if look.font("+mn-lt"):
            etree.SubElement(extra, qn("a:latin"), typeface=look.font("+mn-lt"))
        _under(d, extra, "rPr")
        _under(mine, etree.Element("x"), "pPr")  # in the order the format asks for
    dflt = lst.find(qn("a:defPPr"))
    lst[:] = ([dflt] if dflt is not None else []) + [lst.find(qn(f"a:lvl{n}pPr")) for n in range(1, 10)]
    for x in chain:
        theirs = x.find(f"{qn('p:txBody')}/{qn('a:bodyPr')}")
        if theirs is not None:
            for k, v in theirs.attrib.items():  # not "shrink to fit": PowerPoint has already written how far it shrank
                if k not in body.attrib:
                    body.set(k, v)


def _stand_alone(sh, slide, src_part, dst_part, look: _Look):
    """One shape of the slide with everything it took from its layout and master."""
    el = _bring(sh._element, src_part, dst_part)
    layout, master = slide.slide_layout, slide.slide_layout.slide_master
    chain, base = [], None
    ph = el.find(f".//{qn('p:nvPr')}/{qn('p:ph')}")
    if ph is not None:
        kind = ph.get("type", "obj")
        on_layout = _like(layout.shapes._spTree, kind, ph.get("idx", "0"))
        lk = on_layout.find(f".//{qn('p:ph')}").get("type", "obj") if on_layout is not None else kind
        on_master = _like(master.shapes._spTree, lk, None)
        chain = [_bring(x, p.part, dst_part) for x, p in ((on_layout, layout), (on_master, master)) if x is not None]
        style = "p:titleStyle" if lk in ("title", "ctrTitle") else "p:bodyStyle"
        base = master._element.find(f"{qn('p:txStyles')}/{qn(style)}")
        box = sh.left, sh.top, sh.width, sh.height
        spPr = el.find(qn("p:spPr"))
        for x in chain:
            theirs = x.find(qn("p:spPr"))
            if spPr is not None and theirs is not None:
                _under(spPr, theirs, "spPr", ("xfrm",) if el.tag == qn("p:sp") else ("xfrm", "geom", "fill"))
        ph.getparent().remove(ph)
        locks = el.find(f".//{qn('a:spLocks')}")
        if locks is not None:
            locks.attrib.pop("noGrp", None)
        if spPr is not None and spPr.find(qn("a:xfrm")) is None and None not in box:
            xf = etree.Element(qn("a:xfrm"))
            etree.SubElement(xf, qn("a:off"), x=str(box[0]), y=str(box[1]))
            etree.SubElement(xf, qn("a:ext"), cx=str(box[2]), cy=str(box[3]))
            spPr.insert(0, xf)
        if spPr is not None and el.tag == qn("p:sp") and not any(_group(c) == "geom" for c in spPr):
            g = etree.Element(qn("a:prstGeom"), prst="rect")
            etree.SubElement(g, qn("a:avLst"))
            _under(spPr, _wrap(g), "spPr")
    default = slide.part.package.presentation_part.presentation._element.find(qn("p:defaultTextStyle"))
    for sp in el.iter(qn("p:sp")):
        _own_text(sp, chain if sp is el else [], base if sp is el and base is not None else default, look, sp.find(qn("p:style")) is not None)
    look.fix(el)
    return el


def _wrap(child):
    x = etree.Element("x")
    x.append(child)
    return x


def _background(slide, dst_part, look: _Look):
    """What is behind everything: the slide's, else the layout's, else the master's background, else white."""
    bg = etree.Element(qn("p:bg"))
    pr = etree.SubElement(bg, qn("p:bgPr"))
    fill = None
    for owner in (slide, slide.slide_layout, slide.slide_layout.slide_master):
        theirs = owner._element.cSld.find(qn("p:bg"))
        if theirs is None:
            continue
        own, ref = theirs.find(qn("p:bgPr")), theirs.find(qn("p:bgRef"))
        if own is not None:
            fill = next((_bring(c, owner.part, dst_part, look) for c in own if c.tag in FILLS), None)
        elif ref is not None and int(ref.get("idx", 0)) in look.fills and look.part is not None:
            holder = _wrap(_bring(look.fills[int(ref.get("idx"))], look.part, dst_part))
            tint = _wrap(copy.deepcopy(ref[0])) if len(ref) else None
            if tint is not None:
                look.fix(tint)
                for c in list(holder.iter(qn("a:schemeClr"))):
                    if c.get("val") == "phClr":
                        new = copy.deepcopy(tint[0])
                        new.extend(list(c))
                        c.getparent().replace(c, new)
            look.fix(holder)
            fill = holder[0]
        break
    if fill is None or fill.tag == qn("a:noFill"):
        fill = etree.Element(qn("a:solidFill"))
        etree.SubElement(fill, qn("a:srgbClr"), val=look.color("bg1") if look.colors else "FFFFFF")
    pr.append(fill)
    etree.SubElement(pr, qn("a:effectLst"))
    return bg


# ----------------------------------------------------------------------------------------------- reading the upload
def read(data: bytes, index: int = 0, size: tuple[int, int] | None = None) -> dict[str, Any]:
    """One slide of a file, able to stand on its own: {deck, size, slides, slide, lines, notes}. With `size` (the
    report's page size) a slide of the same shape is scaled to it and one of another shape is refused, with what to do."""
    try:
        src = Presentation(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - not a presentation, or a damaged or protected one
        raise CoverError("This file can't be opened. Upload a PowerPoint file (.pptx) without a password.") from exc
    slides = list(src.slides)
    if not slides:
        raise CoverError("This file has no slides. Upload a PowerPoint file with your cover on one slide.")
    if not 0 <= index < len(slides):
        raise CoverError(f"This file has {len(slides)} slide{'s' if len(slides) != 1 else ''}; there is no slide {index + 1}.")
    slide, W, H = slides[index], src.slide_width, src.slide_height
    if size and abs(W / H - size[0] / size[1]) > 0.01 * size[0] / size[1]:
        inch = lambda v: f"{v / 914400:.2f}".rstrip("0").rstrip(".")  # noqa: E731
        raise CoverError(f"This slide has another shape than the report: {inch(W)} × {inch(H)} in, and the report is {inch(size[0])} × {inch(size[1])} in. "
                         "In PowerPoint, choose Design, Slide Size, set the report's size, check the cover and upload it again.")
    out = Presentation()
    out.slide_width, out.slide_height = W, H
    dst = out.slides.add_slide(out.slide_layouts[6])
    look = _Look(slide)
    tree = dst.shapes._spTree
    layout, master = slide.slide_layout, slide.slide_layout.slide_master
    shows = slide._element.get("showMasterSp", "1") not in ("0", "false")
    behind = []
    if shows and layout._element.get("showMasterSp", "1") not in ("0", "false"):
        behind.append(master)
    if shows:
        behind.append(layout)
    notes: list[str] = []
    for owner in behind:
        for sh in _drawn(owner):
            if sh.find(f".//{qn('p:nvPr')}/{qn('p:ph')}") is None:
                tree.append(_layer(sh, owner, slide, dst.part, look))
    by_id = {id(s._element): s for s in slide.shapes}
    for el in _drawn(slide):
        ph = el.find(f".//{qn('p:nvPr')}/{qn('p:ph')}")
        if ph is not None and ph.get("type") in FURNITURE:
            continue  # the report's own footer and page number
        if ph is not None and el.tag == qn("p:sp") and not "".join(el.itertext()).strip() and el.find(f"{qn('p:spPr')}/{qn('a:blipFill')}") is None:
            continue  # "Click to add title": never shown
        sh = by_id.get(id(el))
        tree.append(_stand_alone(sh, slide, slide.part, dst.part, look) if sh is not None else _layer(el, slide, slide, dst.part, look))
    if not list(dst.shapes) and dst.background is not None and not any(s._element.cSld.find(qn("p:bg")) is not None for s in (slide, layout)):
        raise CoverError(f"Slide {index + 1} is empty. Upload a file with your cover on it.")
    old = dst._element.cSld.find(qn("p:bg"))
    if old is not None:
        dst._element.cSld.remove(old)
    dst._element.cSld.insert(0, _background(slide, dst.part, look))
    dst._element.cSld.set("name", NAME)
    for n, e in enumerate(tree.iter(qn("p:cNvPr")), 1):
        e.set("id", str(n))
    if size and abs(W - size[0]) > 12700:
        _scale(dst, size[0] / W)
        out.slide_width, out.slide_height = Emu(size[0]), Emu(size[1])
        notes.append("The slide was made the same size as the report.")
    if len(slides) > 1:
        notes.append(f"The file has {len(slides)} slides. Only one is used.")
    buf = io.BytesIO()
    out.save(buf)
    if len(buf.getvalue()) > MAX_BYTES:
        raise CoverError(f"The pictures on this slide are too large ({len(buf.getvalue()) / 1e6:.1f} MB; the limit is {MAX_BYTES / 1e6:.1f} MB). "
                         "In PowerPoint, select a picture, choose Picture Format, Compress Pictures, and upload the slide again.")
    return {"deck": buf.getvalue(), "size": [out.slide_width, out.slide_height], "slides": len(slides), "slide": index + 1,
            "lines": lines_of(dst), "notes": notes}


def _drawn(owner) -> list:
    """The drawable things of a slide, layout or master, back to front; newer kinds by the plain version they carry."""
    out = []
    for el in owner.shapes._spTree:
        if el.tag in SHAPES:
            out.append(el)
        elif el.tag == qn("p:graphicFrame"):
            raise CoverError(NOT_CARRIED)
        elif isinstance(el.tag, str) and etree.QName(el).localname == "AlternateContent":
            plain = next((c for c in el if etree.QName(c).localname == "Fallback"), None)
            out += [c for c in (plain if plain is not None else []) if c.tag in SHAPES]
    return out


def _layer(el, owner, slide, dst_part, look: _Look):
    """A shape that is not a placeholder (a layout's logo, a band of colour)."""
    if any(True for _ in el.iter(qn("p:graphicFrame"))):
        raise CoverError(NOT_CARRIED)
    new = _bring(el, owner.part, dst_part)
    default = slide.part.package.presentation_part.presentation._element.find(qn("p:defaultTextStyle"))
    for sp in new.iter(qn("p:sp")):
        _own_text(sp, [], default, look, sp.find(qn("p:style")) is not None)
    look.fix(new)
    return new


def _scale(slide, k: float) -> None:
    def times(el, *names):
        for n in names:
            if el.get(n) is not None:
                el.set(n, str(round(int(el.get(n)) * k)))

    for el in slide.shapes._spTree:
        xf = next((x for x in (el.find(f"{qn('p:spPr')}/{qn('a:xfrm')}"), el.find(f"{qn('p:grpSpPr')}/{qn('a:xfrm')}")) if x is not None), None)
        if xf is not None:  # what is inside a group follows the group
            times(xf.find(qn("a:off")), "x", "y")
            times(xf.find(qn("a:ext")), "cx", "cy")
    for el in slide.shapes._spTree.iter():
        t = etree.QName(el).localname if isinstance(el.tag, str) else ""
        if t in ("rPr", "defRPr", "endParaRPr") and el.get("sz"):
            el.set("sz", str(max(100, round(int(el.get("sz")) * k / 50) * 50)))
        elif t == "ln":
            times(el, "w")
        elif t == "spcPts":
            times(el, "val")
        elif t == "bodyPr":
            for n, v in (("lIns", 91440), ("rIns", 91440), ("tIns", 45720), ("bIns", 45720)):
                el.set(n, str(round(int(el.get(n, v)) * k)))
        elif t == "pPr" or re.fullmatch(r"lvl\dpPr", t):
            times(el, "marL", "indent")


# ---------------------------------------------------------------------------- names and dates typed on the cover
_MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
_DATES = [(rf"\d{{1,2}} {_MONTH} \d{{4}}", "%d %B %Y"), (rf"{_MONTH} \d{{1,2}}, \d{{4}}", "%B %d, %Y"), (rf"{_MONTH} \d{{4}}", "%B %Y"),
          (r"Q[1-4] \d{4}", "Q%Q %Y"), (r"(?:First|Second|Third|Fourth) quarter(?: of)? \d{4}", "%K quarter %Y")]
_FOR = re.compile(r"(prepared (?:exclusively )?for|presented to|for)\b(?!\s*the (?:period|quarter|month|year)\b)[:\s]*", re.I)


def choices(text: str) -> tuple[str | None, dict[str, dict]]:
    """(what the line looks like, {what it could show: the part of the line to replace, and with what})."""
    whole = {"start": 0, "end": len(text)}
    who = _FOR.match(text)
    out = {"client": {**whole, "start": who.end() if who and who.end() < len(text) else 0, "text": "{{client.name}}"},
           "portfolio": {**whole, "text": "{{portfolio.name}}"}, "date": {**whole, "text": "{{period.end|date:%B %d, %Y}}"}}
    when = next(((m, f) for p, f in _DATES if (m := re.search(p, text, re.I))), None)
    if when:
        out["date"] = {"start": when[0].start(), "end": when[0].end(), "text": "{{period.end|date:" + when[1] + "}}"}
    if "{{" in text:
        return None, {}
    return ("date" if when and len(text) < 80 else "client" if names_someone(text) else None), out


def names_someone(text: str) -> bool:
    """"Prepared for ...": typed or filled in."""
    who = _FOR.match(text)
    return bool(who and who.end() < len(text) < 80)


def lines_of(slide) -> list[dict]:
    from .template_edit import paragraphs

    out = []
    for sh in iter_shapes(slide.shapes):
        for p in paragraphs(sh):
            if p["text"].strip():
                guess, can = choices(p["text"])
                out.append({"shape_id": sh.shape_id, "frame": p["frame"], "para": p["para"], "text": p["text"],
                            "looks_like": guess, "choices": can, "fills_in": "{{" in p["text"]})
    return out


# ------------------------------------------------------------------------------------------ putting it in the report
def place(prs, deck: bytes, slide_id: int | None = None):
    """The slide `read` made takes the place of what is on the report's cover slide. Returns that slide."""
    try:
        src = Presentation(io.BytesIO(deck))
        page = src.slides[0]
    except Exception as exc:  # noqa: BLE001
        raise CoverError("the cover can't be read") from exc
    if page._element.cSld.get("name") != NAME:
        raise CoverError("the cover has to be read first (/api/shared/cover/read)")
    if abs(src.slide_width - prs.slide_width) > 12700 or abs(src.slide_height - prs.slide_height) > 12700:
        raise CoverError("the cover has another page size than the report")
    dst = next((s for s in prs.slides if s.slide_id == slide_id), None) or prs.slides[0]
    clear(dst)
    for el in _drawn(page):
        dst.shapes._spTree.append(_bring(el, page.part, dst.part))
    dst._element.cSld.insert(0, _bring(page._element.cSld.find(qn("p:bg")), page.part, dst.part))
    dst._element.cSld.set("name", NAME)
    return dst


def clear(slide) -> None:
    """An empty slide that shows nothing of its layout: shapes, background, animations and pictures nobody uses go."""
    el = slide._element
    for sh in list(slide.shapes._spTree)[2:]:
        slide.shapes._spTree.remove(sh)
    for x in (el.cSld.find(qn("p:bg")), el.find(qn("p:timing"))):
        if x is not None:
            x.getparent().remove(x)
    el.cSld.attrib.pop("name", None)
    el.set("showMasterSp", "0")
    used = {v for x in el.iter() for k, v in x.attrib.items() if k.startswith(R)}
    for rid, rel in list(slide.part.rels.items()):
        if rid not in used and rel.reltype not in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            slide.part.rels.pop(rid)


def is_own(slide) -> bool:
    return slide._element.cSld.get("name") == NAME
