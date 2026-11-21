"""Slide-level OOXML operations python-pptx lacks: clone, delete, move, find/remove shapes.

This module is the main source of 'PowerPoint found a problem with content' risk, so every
operation keeps relationships consistent: charts are deep-copied with their embedded workbook,
images and layouts are shared, notes are not copied.
"""
from __future__ import annotations

import copy

from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.packuri import PackURI
from pptx.oxml.ns import qn
from pptx.parts.chart import ChartPart

R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
C_NS = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def iter_shapes(shapes):
    for sh in shapes:
        yield sh
        if sh.shape_type == 6:  # group
            yield from iter_shapes(sh.shapes)


def find_shape(slide, shape_id: int, name: str | None = None):
    for sh in iter_shapes(slide.shapes):
        if sh.shape_id == shape_id:
            return sh
    if name:
        for sh in iter_shapes(slide.shapes):
            if sh.name == name:
                return sh
    return None


def remove_shape(shape) -> None:
    el = shape._element
    el.getparent().remove(el)


def slide_index(prs, slide) -> int:
    for i, s in enumerate(prs.slides):
        if s.slide_id == slide.slide_id:
            return i
    raise ValueError("slide not in presentation")


def _copy_chart_part(prs, src_part):
    package = prs.part.package
    pn = package.next_partname(ChartPart.partname_template)
    new = ChartPart.load(pn, src_part.content_type, package, src_part.blob)
    xd = new._element.find(f"{C_NS}externalData")
    if xd is not None:
        new._element.remove(xd)
    wb = src_part.chart_workbook.xlsx_part
    if wb is not None:
        new.chart_workbook.update_from_xlsx_blob(wb.blob)
    return new


def clone_slide(prs, src, insert_at: int | None = None):
    """Duplicate `src` (same layout), returning the new slide placed at insert_at (default: right after src)."""
    dst = prs.slides.add_slide(src.slide_layout)
    _ensure_unique_partname(prs, dst)
    for shp in list(dst.shapes):
        remove_shape(shp)
    rid_map: dict[str, str] = {}
    for rel in list(src.part.rels.values()):
        if rel.reltype in (RT.SLIDE_LAYOUT, RT.NOTES_SLIDE):
            continue
        if rel.is_external:
            rid_map[rel.rId] = dst.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref)
            continue
        target = rel.target_part
        if rel.reltype == RT.CHART:
            target = _copy_chart_part(prs, target)
        rid_map[rel.rId] = dst.part.relate_to(target, rel.reltype)
    src_tree = src.shapes._spTree
    for el in src_tree.iterchildren():
        if el.tag in (qn("p:nvGrpSpPr"), qn("p:grpSpPr")):
            continue
        dst.shapes._spTree.append(copy.deepcopy(el))
    # background, if the slide overrides it
    src_bg = src._element.cSld.find(qn("p:bg"))
    if src_bg is not None:
        dst._element.cSld.insert(0, copy.deepcopy(src_bg))
    for el in dst._element.iter():
        for k, v in list(el.attrib.items()):
            if k.startswith(R_NS) and v in rid_map:
                el.set(k, rid_map[v])
    move_slide(prs, dst, (slide_index(prs, src) + 1) if insert_at is None else insert_at)
    return dst


def _ensure_unique_partname(prs, new_slide) -> None:
    """python-pptx names a new slide slide{N+1}.xml from the slide *count*, which collides after a delete."""
    taken = {str(p.partname) for p in prs.part.package.iter_parts() if p is not new_slide.part}
    if str(new_slide.part.partname) not in taken:
        return
    n = 1
    while f"/ppt/slides/slide{n}.xml" in taken:
        n += 1
    new_slide.part.partname = PackURI(f"/ppt/slides/slide{n}.xml")


def renumber_slide_parts(prs) -> None:
    """Name slide parts slide1.xml, slide2.xml, ... in presentation order, as PowerPoint does on save.

    Clones get the next free number, so after repeats and pagination the names drift from the order
    (e.g. slide7.xml shown second). That's valid OOXML, but some consumers (e.g. the in-browser
    PptxViewJS preview) assume the names follow the order and attach charts to the wrong slides.
    """
    prs.part.rename_slide_parts([el.get(qn("r:id")) for el in prs.slides._sldIdLst])


def move_slide(prs, slide, new_index: int) -> None:
    lst = prs.slides._sldIdLst
    el = next(e for e in lst if int(e.get("id")) == slide.slide_id)
    lst.remove(el)
    lst.insert(new_index, el)


def delete_slide(prs, slide) -> None:
    lst = prs.slides._sldIdLst
    for e in list(lst):
        if int(e.get("id")) == slide.slide_id:
            rid = e.get(qn("r:id"))
            lst.remove(e)
            prs.part.drop_rel(rid)
            return


def add_slide_after(prs, after, layout=None):
    """A new slide right after `after`, on its layout (or `layout`), keeping only title placeholders."""
    dst = prs.slides.add_slide(layout or after.slide_layout)
    _ensure_unique_partname(prs, dst)
    for ph in list(dst.placeholders):
        if ph.placeholder_format.type not in (1, 3):  # TITLE, CENTER_TITLE
            ph._element.getparent().remove(ph._element)
    move_slide(prs, dst, slide_index(prs, after) + 1)
    return dst
