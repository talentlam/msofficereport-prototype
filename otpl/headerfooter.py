"""Headers, footers and page numbers.

PowerPoint keeps these in several places, and decks mix them:
  - footer / date / slide-number / header placeholders on each slide (Insert → Header & Footer)
  - text on the slide master or a layout, shown on every slide that uses it ("Confidential", a logo line)
  - ordinary text boxes repeated along the bottom (or top) edge of many slides

`scan(prs)` finds them all and groups identical items, so the app can offer to turn hard-coded text into a
reference: one placeholder (with a fixed-value rule) instead of the same words typed on every slide.

Page numbers are a deck setting (`page_numbers` edit op), not something to type per slide: each slide gets PowerPoint's
own slide-number field, which keeps counting correctly in the rendered deck (continuation and repeated slides
included) and after anyone adds slides in PowerPoint; "of N" uses {{slide.count}}, filled after pagination.
Template edits and analysis only; the engine uses `fill_master_tokens` and `refresh_slide_numbers`.
"""
from __future__ import annotations

import re
import uuid
from copy import deepcopy
from typing import Any

from lxml import etree
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from . import text as T

KINDS = {PP_PLACEHOLDER.FOOTER: "footer", PP_PLACEHOLDER.DATE: "date", PP_PLACEHOLDER.SLIDE_NUMBER: "page_number",
         PP_PLACEHOLDER.HEADER: "header"}
_SEP = re.compile(r"\s*[·•|–—]\s*|\s{2,}")
_TOKEN = re.compile(r"\{\{[^}]*\}\}")
_PAGE_ONLY = re.compile(r"^\s*(page\s*)?(\{\{\s*slide\.number[^}]*\}\}|‹#›|#)\s*((/|of)\s*\{\{\s*slide\.count[^}]*\}\})?\s*$", re.I)
PAGE_SHAPE = "Page number"
STYLES = ("off", "n", "n_slash_m", "n_of_m", "page_n", "page_n_of_m")


def _ph_type(sh):
    try:
        return sh.placeholder_format.type if sh.is_placeholder else None
    except (ValueError, AttributeError):
        return None


def _shape_text(sh) -> tuple[str, list[str]]:
    """Visible text of a shape with fields shown as markers, and the field types it contains."""
    if not getattr(sh, "has_text_frame", False) or not sh.has_text_frame:
        return "", []
    fields, paras = [], []
    for p in sh.text_frame.paragraphs:
        parts = []
        for el in p._p:
            if el.tag == qn("a:r"):
                parts.append(el.findtext(qn("a:t")) or "")
            elif el.tag == qn("a:fld"):
                ft = el.get("type", "")
                fields.append(ft)
                parts.append("‹#›" if ft == "slidenum" else "‹date›" if ft.startswith("datetime") else el.findtext(qn("a:t")) or "")
        paras.append("".join(parts))
    return "\n".join(paras).strip(), fields


def _kind(ph, text: str, fields: list[str]) -> str:
    if ph in KINDS:
        return KINDS[ph]
    if "slidenum" in fields or "slide.number" in text:
        return "page_number"
    if any(f.startswith("datetime") for f in fields):
        return "date"
    return "text"


def _segments(text: str) -> list[str]:
    """Hard-coded pieces of a footer worth a reference: "‹client› · Quarterly report · ‹date›" -> ["Quarterly report"]."""
    out = []
    for seg in _SEP.split(_TOKEN.sub("\x00", text.replace("‹#›", "\x00").replace("‹date›", "\x00"))):
        for piece in seg.split("\x00"):
            piece = piece.strip(" -/,:")
            if len(re.findall(r"[A-Za-z]", piece)) >= 3 and piece not in out:
                out.append(piece)
    return out


_QWORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}
_QEND = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}


def _as_date(text: str) -> tuple[str, str] | None:
    """(ISO date, date format) when the text is a date or period, e.g. "September 30, 2026", "Q3 2026"."""
    import datetime as dt

    t = text.strip()
    m = re.fullmatch(r"(first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter(\s+of)?\s+(\d{4})", t, re.I)
    if m:
        q = _QWORDS[m.group(1).lower()]
        code = "%O" if m.group(1)[0].isdigit() else "%K" if m.group(1)[0].isupper() else "%k"
        return f"{m.group(3)}-{_QEND[q][0]:02d}-{_QEND[q][1]}", f"date:{code} quarter{' of' if m.group(2) else ''} %Y"
    m = re.fullmatch(r"Q([1-4])\s+(\d{4})", t, re.I)
    if m:
        q = int(m.group(1))
        return f"{m.group(2)}-{_QEND[q][0]:02d}-{_QEND[q][1]}", "date:Q%Q %Y"
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%Y-%m-%d", "%m/%d/%Y", "%B %Y", "%b %Y"):
        try:
            d = dt.datetime.strptime(t, fmt).date()
        except ValueError:
            continue
        return d.isoformat(), f"date:{fmt}"
    return None


def suggest_reference(segment: str, kind: str, place: str) -> dict:
    """A placeholder for hard-coded header/footer text: name, format and the value its fixed rule holds."""
    d = _as_date(segment)
    if d:
        return {"text": segment, "name": "report.date", "format": d[1], "value": d[0], "type": "date"}
    words = re.findall(r"[A-Za-z0-9]+", segment.lower())[:3]
    group = "header" if kind == "header" else "brand" if place in ("master", "layout") else "footer"
    return {"text": segment, "name": f"{group}.{'_'.join(words) or 'text'}", "format": "", "value": segment, "type": "text"}


def scan(prs) -> dict[str, Any]:
    """Header/footer items in a deck, grouped by text: [{kind, text, places, segments, fields, tokens}], page numbers."""
    H, W = prs.slide_height, prs.slide_width
    found: dict[tuple[str, str], dict] = {}

    def add(sh, where: str, label: str, loc: dict, ph):
        text, fields = _shape_text(sh)
        if not text and not fields:
            return
        kind = _kind(ph, text, fields)
        key = (kind if kind == "page_number" else "text", text)
        it = found.setdefault(key, {"kind": kind, "text": text, "fields": sorted(set(fields)), "places": [],
                                    "tokens": sorted({m.strip("{} ").split("|")[0].strip() for m in _TOKEN.findall(text)})})
        if kind != "text" and it["kind"] == "text":
            it["kind"] = kind
        it["places"].append({"where": where, "label": label, "shape_id": sh.shape_id, "shape_name": sh.name, **loc})

    edge_text: dict[str, list] = {}
    for i, slide in enumerate(prs.slides):
        for sh in slide.shapes:
            ph = _ph_type(sh)
            if ph in KINDS:
                add(sh, "slide", f"slide {i + 1}", {"slide_id": slide.slide_id, "index": i}, ph)
                continue
            if ph is not None or not getattr(sh, "has_text_frame", False) or not sh.has_text_frame or sh.name.startswith("slot:"):
                continue
            top, bottom = sh.top or 0, (sh.top or 0) + (sh.height or 0)
            if bottom >= H * 0.88 or top <= H * 0.06 or sh.name == PAGE_SHAPE:  # along the bottom or top edge
                text, _ = _shape_text(sh)
                if text:
                    edge_text.setdefault(text, []).append((sh, slide, i))
    for text, hits in edge_text.items():
        if len({i for _, _, i in hits}) >= 2 or _PAGE_ONLY.match(text) or any(sh.name == PAGE_SHAPE for sh, _, _ in hits):
            for sh, slide, i in hits:
                add(sh, "slide", f"slide {i + 1}", {"slide_id": slide.slide_id, "index": i}, None)
    for mi, master in enumerate(prs.slide_masters):
        for sh in master.shapes:
            if _ph_type(sh) is None:
                add(sh, "master", "slide master", {"index": mi}, None)
        for li, layout in enumerate(master.slide_layouts):
            for sh in layout.shapes:
                if _ph_type(sh) is None:
                    add(sh, "layout", f"layout “{layout.name}”", {"index": li, "master": mi}, None)

    items = []
    for it in found.values():
        slides = sorted({p["index"] for p in it["places"] if p["where"] == "slide"})
        it["slides"] = [s + 1 for s in slides]
        it["summary"] = ", ".join(filter(None, [
            f"{len(slides)} slide{'s' if len(slides) != 1 else ''}" if slides else "",
            *sorted({p["label"] for p in it["places"] if p["where"] != "slide"})]))
        plain = not it["tokens"] and not it["fields"]
        it["segments"] = ([] if it["kind"] == "page_number" else  # all typed text: the whole thing first, then its parts
                          list(dict.fromkeys(([it["text"]] if plain and re.search(r"[A-Za-z]", it["text"]) else []) + _segments(it["text"]))))
        where = "master" if any(p["where"] != "slide" for p in it["places"]) else "slide"
        it["suggestions"] = [suggest_reference(seg, it["kind"], where) for seg in it["segments"]]
        items.append(it)
    items.sort(key=lambda x: (x["kind"] != "page_number", -len(x["places"]), x["text"]))
    pages = [it for it in items if it["kind"] == "page_number"]
    numbered = sorted({p["index"] + 1 for it in pages for p in it["places"] if p["where"] == "slide"})
    style = None
    if pages:
        t = pages[0]["text"].lower()
        style = ("page_n_of_m" if t.startswith("page") and "count" in t else "n_slash_m" if "count" in t and "/" in t
                 else "n_of_m" if "count" in t else "page_n" if t.startswith("page") else "n")
    return {"items": items, "page_numbers": {"slides": numbered, "of": len(prs.slides), "style": style,
                                             "native": any("slidenum" in it["fields"] for it in pages)}}


# ------------------------------------------------------------------ edits
def _shapes_at(prs, places: list[dict]):
    masters = list(prs.slide_masters)
    for pl in places:
        where = pl.get("where", "slide")
        if where == "slide":
            slide = next((s for s in prs.slides if s.slide_id == int(pl["slide_id"])), None)
            shapes = slide.shapes if slide is not None else []
        elif where == "master":
            shapes = masters[int(pl.get("index", 0))].shapes
        else:
            shapes = masters[int(pl.get("master", 0))].slide_layouts[int(pl["index"])].shapes
        sh = next((s for s in shapes if s.shape_id == int(pl["shape_id"])), None)
        if sh is not None:
            yield sh


def reference_text(prs, text: str, token: str, places: list[dict]) -> int:
    """Replace hard-coded `text` with `token` in the given slide / layout / master shapes. Returns the count."""
    from .template_edit import _replace_in_shape

    if not text or not token:
        raise ValueError("reference_text needs the text and the placeholder")
    n = sum(_replace_in_shape(sh, text, token) for sh in _shapes_at(prs, places))
    if not n:
        raise ValueError(f"'{text}' not found in those headers/footers")
    return n


def _fld(rpr, kind: str = "slidenum") -> etree._Element:
    f = etree.Element(qn("a:fld"), id="{" + str(uuid.uuid4()).upper() + "}", type=kind)
    if rpr is not None:
        f.append(deepcopy(rpr))
    etree.SubElement(f, qn("a:t")).text = "‹#›"
    return f


def _run(text: str, rpr) -> etree._Element:
    r = etree.Element(qn("a:r"))
    if rpr is not None:
        r.append(deepcopy(rpr))
    etree.SubElement(r, qn("a:t")).text = text
    return r


def _write_page_number(sh, style: str) -> None:
    """One paragraph: [Page ]<slide-number field>[ of {{slide.count}}], in the shape's existing text style."""
    tf = sh.text_frame
    p = tf.paragraphs[0]._p
    rpr = None
    for el in p:
        if el.tag in (qn("a:r"), qn("a:fld")) and el.find(qn("a:rPr")) is not None:
            rpr = el.find(qn("a:rPr"))
            break
    rpr = deepcopy(rpr) if rpr is not None else None
    if rpr is not None:
        rpr.tag = qn("a:rPr")
    for extra in tf.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    for el in list(p):
        if el.tag in (qn("a:r"), qn("a:fld"), qn("a:br")):
            p.remove(el)
    end = p.find(qn("a:endParaRPr"))
    parts = []
    if style.startswith("page"):
        parts.append(_run("Page ", rpr))
    parts.append(_fld(rpr))
    if style.endswith("of_m"):
        parts.append(_run(" of {{slide.count}}", rpr))
    elif style == "n_slash_m":
        parts.append(_run(" / {{slide.count}}", rpr))
    for el in parts:
        if end is not None:
            end.addprevious(el)
        else:
            p.append(el)


def set_page_numbers(prs, style: str = "n_of_m", skip_first: bool = True) -> int:
    """Number every slide (optionally not the first) with PowerPoint's slide-number field; 'off' removes them.
    Reuses each slide's slide-number placeholder or existing page-number box (keeping its position and style), else
    adds the layout's slide-number placeholder, else a small box at the bottom right. Returns slides numbered."""
    if style not in STYLES:
        raise ValueError(f"page number style must be one of {', '.join(STYLES)}")
    W, H = prs.slide_width, prs.slide_height
    count = 0
    for i, slide in enumerate(prs.slides):
        existing = [sh for sh in slide.shapes if _ph_type(sh) == PP_PLACEHOLDER.SLIDE_NUMBER or sh.name == PAGE_SHAPE
                    or (getattr(sh, "has_text_frame", False) and sh.has_text_frame and _PAGE_ONLY.match(_shape_text(sh)[0] or "x"))]
        if style == "off" or (skip_first and i == 0):
            for sh in existing:
                sh._element.getparent().remove(sh._element)
            continue
        if existing:
            target = existing[0]
            for sh in existing[1:]:
                sh._element.getparent().remove(sh._element)
            if _ph_type(target) is None:
                target.name = PAGE_SHAPE  # so the next change (or "off") finds it by name
        else:
            lay = next((s for s in slide.slide_layout.placeholders if s.placeholder_format.type == PP_PLACEHOLDER.SLIDE_NUMBER), None)
            if lay is not None:
                tree = slide.shapes._spTree
                next_id = max([int(c.get("id", "0")) for c in tree.iter(qn("p:cNvPr"))] or [1]) + 1
                el = deepcopy(lay._element)
                el.find(".//" + qn("p:cNvPr")).set("id", str(next_id))
                for t in el.iter(qn("a:t")):
                    t.text = ""
                tree.append(el)
                target = next(sh for sh in slide.shapes if sh._element is el)
            else:
                w, h = Inches(1.6), Inches(0.3)
                target = slide.shapes.add_textbox(Emu(W - w - Inches(0.4)), Emu(H - h - Inches(0.25)), w, h)
                r = target.text_frame.paragraphs[0].add_run()
                r.text, r.font.size = " ", Pt(10)
                target.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
            target.name = PAGE_SHAPE
        _write_page_number(target, style)
        count += 1
    return count


FIELDS = {"slide_number": "slidenum"}  # PowerPoint's own text fields this app can write (more can be added here)


def make_field(sh, field: str = "slide_number", before: str = "", after: str = "") -> None:
    """Turn a text box into a PowerPoint field: one paragraph `before` + <field> + `after`, in the box's existing
    text style. PowerPoint keeps the field up to date (a slide number stays right when slides move); the engine
    also refreshes its cached text for previews. `before` / `after` may hold {{placeholders}} ({{slide.count}})."""
    if field not in FIELDS:
        raise ValueError(f"unknown field '{field}' (one of: {', '.join(FIELDS)})")
    if not (getattr(sh, "has_text_frame", False) and sh.has_text_frame):
        raise ValueError(f"shape '{sh.name}' has no text to turn into a field")
    tf = sh.text_frame
    p = tf.paragraphs[0]._p
    rpr = next((el.find(qn("a:rPr")) for el in p.iter(qn("a:r"), qn("a:fld")) if el.find(qn("a:rPr")) is not None), None)
    if rpr is None:
        rpr = p.find(qn("a:endParaRPr"))
    rpr = deepcopy(rpr) if rpr is not None else None
    if rpr is not None:
        rpr.tag = qn("a:rPr")
    for extra in tf.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    for el in list(p):
        if el.tag in (qn("a:r"), qn("a:fld"), qn("a:br")):
            p.remove(el)
    parts = ([_run(before, rpr)] if before else []) + [_fld(rpr, FIELDS[field])] + ([_run(after, rpr)] if after else [])
    end = p.find(qn("a:endParaRPr"))
    for el in parts:
        if end is not None:
            end.addprevious(el)
        else:
            p.append(el)
    if sh.name.startswith("slot:"):  # no longer filled from the data
        sh._element.find(".//" + qn("p:cNvPr")).set("name", "Page number" if field == "slide_number" else field)


# ------------------------------------------------------------------ engine helpers (render time)
def refresh_slide_numbers(prs) -> None:
    """Set each slide-number field's cached text to its slide's number: PowerPoint recalculates it anyway, but
    previews and PDF converters that show the cached text then agree."""
    for i, slide in enumerate(prs.slides, start=1):
        for el in slide.shapes._spTree.iter(qn("a:fld")):
            if el.get("type") == "slidenum":
                t = el.find(qn("a:t"))
                if t is not None:
                    t.text = str(i)


def fill_master_tokens(prs, payload: dict, locale: str, n_slides: int, defaults: dict[str, str] | None = None) -> list[str]:
    """Fill {{tokens}} in text on the slide masters and layouts (shown on every slide using them) with deck-level
    values: the payload's top-level fields and {{slide.count}}. {{slide.number}} can't vary there: it's left as is and
    reported (use page numbers instead). Returns problems to report."""
    problems: list[str] = []
    ctx = T.FillContext({**payload, "slide": {"count": n_slides}}, locale, defer_reserved=False, defaults=dict(defaults or {}))
    for master in prs.slide_masters:
        layers = [master] + list(master.slide_layouts)
        for layer in layers:
            for sh in layer.shapes:
                if _ph_type(sh) is not None or not getattr(sh, "has_text_frame", False) or not sh.has_text_frame:
                    continue
                if "slide.number" in sh.text_frame.text:
                    problems.append(f"{{{{slide.number}}}} in the master/layout text “{sh.name}” shows the same number on every slide: use page numbers instead")
                    continue
                for p in sh.text_frame.paragraphs:
                    T.replace_tokens_in_paragraph(p, ctx.resolve)
    problems += [f"no value for {{{{{m}}}}} (slide master or layout)" for m in ctx.missing]
    return problems


def master_tokens(prs) -> dict[str, str]:
    """Tokens in master/layout text (non-placeholder shapes): path -> first formatter. For the contract."""
    out: dict[str, str] = {}
    for master in prs.slide_masters:
        for layer in [master] + list(master.slide_layouts):
            for sh in layer.shapes:
                if _ph_type(sh) is None and getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                    for path, filters in T.find_tokens(sh.text_frame.text):
                        if not path.startswith((".", "@")) and not T.is_reserved(path):
                            out.setdefault(path, filters.strip("| "))
    return out


# ------------------------------------------------------------------ the deck's header & footer (one definition)
ELEMENTS = {  # kind -> (PowerPoint placeholder type, name of our shape when there's no placeholder)
    "footer": (PP_PLACEHOLDER.FOOTER, "Footer"),
    "date": (PP_PLACEHOLDER.DATE, "Date"),
    "page_number": (PP_PLACEHOLDER.SLIDE_NUMBER, PAGE_SHAPE),
    "header": (None, "Header"),
}


def _find(slide, kind: str, adopt: set) -> list:
    ph, name = ELEMENTS[kind]
    out = []
    for sh in slide.shapes:
        if (ph is not None and _ph_type(sh) == ph) or sh.name == name or (slide.slide_id, sh.shape_id) in adopt:
            out.append(sh)
        elif kind == "page_number" and _ph_type(sh) is None and getattr(sh, "has_text_frame", False) and sh.has_text_frame \
                and _PAGE_ONLY.match(_shape_text(sh)[0] or "x"):
            out.append(sh)
    return out


def _freeze_geometry(sh) -> None:
    """Give a placeholder an explicit position, so copies land in the same place whatever their slide's layout."""
    spPr = sh._element.find(qn("p:spPr"))
    if spPr is None or spPr.find(qn("a:xfrm")) is not None:
        return
    left, top, width, height = sh.left, sh.top, sh.width, sh.height
    if None in (left, top, width, height):
        return
    xfrm = etree.Element(qn("a:xfrm"))
    etree.SubElement(xfrm, qn("a:off"), x=str(left), y=str(top))
    etree.SubElement(xfrm, qn("a:ext"), cx=str(width), cy=str(height))
    spPr.insert(0, xfrm)


def _append_copy(slide, el):
    tree = slide.shapes._spTree
    new = deepcopy(el)
    new.find(".//" + qn("p:cNvPr")).set("id", str(max([int(c.get("id", "0")) for c in tree.iter(qn("p:cNvPr"))] or [1]) + 1))
    tree.append(new)
    return next(sh for sh in slide.shapes if sh._element is new)


def _default_shape(prs, slide, kind: str):
    """Where an element goes when the deck has none yet: the layout's placeholder, else a small box on the edge."""
    ph, name = ELEMENTS[kind]
    W, H = prs.slide_width, prs.slide_height
    lay = next((s for s in slide.slide_layout.placeholders if ph is not None and s.placeholder_format.type == ph), None)
    if lay is not None and lay.left is not None and lay.left + lay.width <= W and lay.top + lay.height <= H:
        sh = _append_copy(slide, lay._element)
        _freeze_geometry(sh)
        return sh
    box = {"footer": (Inches(0.5), H - Inches(0.45), int(W * 0.5), Inches(0.3)),
           "date": (int(W * 0.56), H - Inches(0.45), int(W * 0.22), Inches(0.3)),
           "page_number": (W - Inches(2.0), H - Inches(0.45), Inches(1.5), Inches(0.3)),
           "header": (int(W * 0.5), Inches(0.15), int(W * 0.5) - Inches(0.5), Inches(0.3))}[kind]
    sh = slide.shapes.add_textbox(Emu(box[0]), Emu(box[1]), Emu(box[2]), Emu(box[3]))
    r = sh.text_frame.paragraphs[0].add_run()
    r.text, r.font.size = " ", Pt(9)
    if kind in ("page_number", "header"):
        sh.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    sh.name = name
    return sh


def _set_text(sh, text: str) -> None:
    """Replace the shape's text with one paragraph of `text`, in the shape's first run's formatting."""
    tf = sh.text_frame
    p = tf.paragraphs[0]._p
    rpr = next((el.find(qn("a:rPr")) for el in p if el.tag in (qn("a:r"), qn("a:fld")) and el.find(qn("a:rPr")) is not None), None)
    rpr = deepcopy(rpr) if rpr is not None else None
    if rpr is not None:
        rpr.tag = qn("a:rPr")
    for extra in tf.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    for el in list(p):
        if el.tag in (qn("a:r"), qn("a:fld"), qn("a:br")):
            p.remove(el)
    end = p.find(qn("a:endParaRPr"))
    r = _run(text, rpr)
    if end is not None:
        end.addprevious(r)
    else:
        p.append(r)


def apply_header_footer(prs, spec: dict | None, include: dict[int, bool], adopt: dict[str, list[dict]] | None = None) -> dict:
    """Put the deck's header & footer on every slide that doesn't opt out, identical everywhere: each element is copied
    from one reference (the first slide that already has it, or the layout's placeholder) and written with the
    definition's text; opted-out slides lose them. `adopt` maps a kind to existing shapes (typed footers found by
    `scan`) that become those elements. `spec=None` removes the header & footer from every slide."""
    spec = spec or {}
    adopt_ids = {k: {(int(p["slide_id"]), int(p["shape_id"])) for p in v if p.get("where", "slide") == "slide"} for k, v in (adopt or {}).items()}
    wanted = {"footer": spec.get("footer"), "date": spec.get("date"), "header": spec.get("header"),
              "page_number": spec.get("page_numbers") if spec.get("page_numbers") not in (None, "off") else None}
    slides = list(prs.slides)
    refs: dict[str, Any] = {}
    for kind in ELEMENTS:
        if not wanted[kind]:
            continue
        on_first = sorted(slides, key=lambda s: not include.get(s.slide_id, True))
        ref = next((sh for s in on_first for sh in _find(s, kind, adopt_ids.get(kind, set()))), None)
        if ref is not None:
            _freeze_geometry(ref)
            refs[kind] = deepcopy(ref._element)
    shown = {k: 0 for k in ELEMENTS}
    for slide in slides:
        on = include.get(slide.slide_id, True)
        for kind, (ph, name) in ELEMENTS.items():
            existing = _find(slide, kind, adopt_ids.get(kind, set()))
            for sh in existing:
                sh._element.getparent().remove(sh._element)
            if not on or not wanted[kind]:
                continue
            if kind in refs:
                sh = _append_copy(slide, refs[kind])
            else:
                sh = _default_shape(prs, slide, kind)
                _freeze_geometry(sh)
                refs[kind] = deepcopy(sh._element)
            if ph is None or _ph_type(sh) is None:
                sh.name = name
            if kind == "page_number":
                _write_page_number(sh, wanted[kind])
            else:
                _set_text(sh, str(wanted[kind]))
            shown[kind] += 1
    return shown


def check(prs, spec: dict | None, include: dict[int, bool]) -> list[dict]:
    """Slides whose header & footer differ from the definition (after someone edited the deck in PowerPoint)."""
    if not spec:
        return []
    wanted = {"footer": spec.get("footer"), "date": spec.get("date"), "header": spec.get("header"),
              "page_number": spec.get("page_numbers") if spec.get("page_numbers") not in (None, "off") else None}
    label = {"footer": "footer", "date": "date", "header": "header", "page_number": "page number"}
    out = []
    for i, slide in enumerate(prs.slides, start=1):
        on = include.get(slide.slide_id, True)
        issues = []
        for kind in ELEMENTS:
            found = _find(slide, kind, set())
            if on and wanted[kind] and not found:
                issues.append(f"no {label[kind]}")
            elif on and wanted[kind] and kind != "page_number" and _shape_text(found[0])[0] != wanted[kind]:
                issues.append(f"{label[kind]} reads “{_shape_text(found[0])[0][:40]}”")
            elif not on and found and wanted[kind]:
                issues.append(f"has a {label[kind]} but is opted out")
        if issues:
            out.append({"slide": i, "slide_id": slide.slide_id, "issues": issues})
    return out
