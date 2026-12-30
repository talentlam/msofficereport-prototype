"""Inserts: a few pages of one client's own, put into a standard report that otherwise stays the standard one.

An insert is a one-page deck kept with the client, not with the report: ``inserts: {report slug: [insert]}``, each
``{id, title, after, from, ready, deck, manifest}``. `after` is the slide id of the standard report's page it follows,
`deck` the page (.pptx, base64) and `manifest` its parts. It belongs to one client: there is no list of inserts to
manage, and nobody else is touched by a change to it. A page taken from the client's own file still holds what someone
typed in it: its `parts` (otpl/connect.py) are each filled from our data, left as typed or taken off, and until that is
decided for all of them the client's deck is held back.

Pure: bytes and dicts in, bytes and models out."""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
from typing import Any

from .analyze import slugify
from .connect import linked, parts_of
from .models import Manifest, SlideSpec

MAX_BYTES = 1_000_000  # one page; it travels with every request for the client while it lives in the browser
FURNITURE = {"footer", "page_number"}  # our reports' own names; PowerPoint's footer, date and number boxes are found by type


class InsertError(ValueError):
    pass


def inserts_of(client: dict | None, report: str | None) -> list[dict]:
    return list(((client or {}).get("inserts") or {}).get(report or "") or [])


def _furniture(slide) -> list:
    """The footer, date and page number: they belong to the report, so an insert takes the report's."""
    return [sh for sh in slide.shapes if sh.name in FURNITURE or (sh.is_placeholder and sh.placeholder_format.type in (13, 15, 16))]


def _one_page(prs, keep) -> None:
    from .ooxml import delete_slide, remove_shape

    for s in list(prs.slides):
        if s.slide_id != keep.slide_id:
            delete_slide(prs, s)
    for sh in _furniture(keep):
        remove_shape(sh)


def _packed(prs, title: str, source: str, slots: list[dict], spec: dict, tokens: list[str], ready: bool) -> dict[str, Any]:
    buf = io.BytesIO()
    prs.save(buf)
    data = buf.getvalue()
    if len(data) > MAX_BYTES:
        raise InsertError(f"“{title}” is too large to insert ({len(data) / 1e6:.1f} MB; the limit is {MAX_BYTES / 1e6:.0f} MB): use smaller pictures")
    return {"id": hashlib.sha1(data).hexdigest()[:10], "title": title, "from": source, "ready": ready,
            "deck": base64.b64encode(data).decode(), "manifest": {"slides": [spec], "slots": slots, "tokens": tokens}}


def from_report(template: bytes, m: Manifest, slide_id: int, title: str, source: str) -> dict[str, Any]:
    """A page of another of our reports. The client's from then on; its data keeps coming from our connections."""
    from pptx import Presentation

    from .shared import _tokens, fixed_pages

    prs = Presentation(io.BytesIO(template))
    page = next((s for s in prs.slides if s.slide_id == slide_id), None)
    if page is None or slide_id in fixed_pages(m):
        raise InsertError("that page can't be inserted")
    _one_page(prs, page)
    slots = []
    for s in m.slots:
        if s.locator.slide_id == slide_id:
            d = s.model_dump(mode="json")
            if m.style_map and "style_map" in d:  # styles the whole report shares have to come along
                d["style_map"] = {**{k: v.model_dump(mode="json") for k, v in m.style_map.items()}, **(d["style_map"] or {})}
            slots.append(d)
    spec = next(x for x in m.slides if x.slide_id == slide_id).model_dump(mode="json")
    return _packed(prs, title, source, slots, {**spec, "section": title}, sorted(t for t in _tokens(page) if not t.startswith("slide.")), True)


def from_file(data: bytes, index: int, title: str, source: str) -> dict[str, Any]:
    """A page of the client's own file, exactly as they sent it. What is typed in it isn't connected to any data."""
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    slides = list(prs.slides)
    if not 0 <= index < len(slides):
        raise InsertError(f"the file has no page {index + 1}")
    page = slides[index]
    if any(sh.is_placeholder for sh in page.shapes):
        _pin(page)
    _one_page(prs, page)
    out = _packed(prs, title, source, [], {"slide_id": page.slide_id, "section": title}, [], False)
    parts = parts_of(base64.b64decode(out["deck"]), title, f"{slugify(title)[:40]}_{out['id'][:4]}")
    return {**out, "parts": parts, "ready": not parts}


def page_manifest(ins: dict) -> Manifest:
    """The insert's page as it will be filled: its own parts, or those connected to our data."""
    return Manifest.model_validate({**ins["manifest"], "slots": [*(ins["manifest"].get("slots") or []), *(p["slot"] for p in linked(ins))]})


def _pin(slide) -> None:
    """Write down positions a placeholder only inherits from its layout: that layout doesn't come along."""
    for sh in slide.placeholders:
        box = sh.left, sh.top, sh.width, sh.height  # its own, or the layout's
        if None not in box:
            sh.left, sh.top, sh.width, sh.height = box


def _place(ids: list[int], m: Manifest, after: Any) -> tuple[int, bool]:
    """(where it goes, whether its place still exists). Without its page it goes last, before the disclosures at the back
    (a disclaimer at the front is not the end of the report)."""
    from .shared import fixed_pages

    if after in ids:
        return ids.index(after) + 1, True
    fixed = fixed_pages(m)
    at = len(ids)
    while at > 0 and fixed.get(ids[at - 1]) == "disclosures":
        at -= 1
    return at, False


def lost_places(m: Manifest, inserts: list[dict]) -> list[str]:
    ids = [s.slide_id for s in m.slides]
    return [i["title"] for i in inserts if i.get("after") not in ids]


def manifest_with(m: Manifest, inserts: list[dict]) -> Manifest:
    """What the report shows with the inserts, without making the deck (for deciding which disclosures apply)."""
    if not inserts:
        return m
    out = m.model_copy(deep=True)
    for i in inserts:
        im = page_manifest(i)
        out.slides += im.slides
        out.slots += im.slots
        out.tokens = sorted({*out.tokens, *im.tokens})
    return out


def put_in(template: bytes, m: Manifest, inserts: list[dict]) -> tuple[bytes, Manifest, dict[str, str], list[str]]:
    """The standard report with the client's inserts, before anything is filled in: (template, manifest, renamed parts
    {new id: the insert's own id}, titles whose place in the report is gone)."""
    from pptx import Presentation

    from .ooxml import import_slide, remove_shape
    from .shared import fixed_pages

    if not inserts:
        return template, m, {}, []
    prs = Presentation(io.BytesIO(template))
    out = m.model_copy(deep=True)
    fixed, renamed, moved = fixed_pages(m), {}, []
    model = next((s for s in prs.slides if s.slide_id not in fixed), None) or next((s for s in prs.slides if fixed.get(s.slide_id) == "contents"), None)
    taken = {s.id for s in out.slots}
    after_last: dict[Any, int] = {}  # two inserts after the same page keep their order
    for ins in inserts:
        try:
            src = Presentation(io.BytesIO(base64.b64decode(ins["deck"], validate=True)))
            im = page_manifest(ins)
            page = src.slides[0]
        except (binascii.Error, KeyError, IndexError, ValueError, OSError) as exc:
            raise InsertError(f"the insert “{ins.get('title', '?')}” can't be read") from exc
        if abs(src.slide_width - prs.slide_width) > 12700 or abs(src.slide_height - prs.slide_height) > 12700:
            raise InsertError(f"“{ins['title']}” has another page size than the report")
        ids = [s.slide_id for s in out.slides]
        at, found = _place(ids, m, after_last.get(ins.get("after"), ins.get("after")))
        if not found:
            moved.append(ins["title"])
        new = import_slide(prs, page, at)
        gone = {p["shape_id"] for p in ins.get("parts") or [] if p.get("use") == "off"}
        for sh in [sh for sh in new.shapes if sh.shape_id in gone]:
            remove_shape(sh)
        if model is not None:
            _add_furniture(new, model)
        if found:
            after_last[ins.get("after")] = new.slide_id
        spec = im.slides[0].model_copy(update={"slide_id": new.slide_id, "section": ins["title"]}) if im.slides else SlideSpec(slide_id=new.slide_id, section=ins["title"])
        out.slides.insert(at, spec)
        for s in im.slots:
            s = s.model_copy(deep=True)
            s.locator.slide_id = new.slide_id
            if s.id in taken:
                n = next(f"{s.id}_{k}" for k in range(2, 99) if f"{s.id}_{k}" not in taken)
                renamed[n], s.id = s.id, n
            taken.add(s.id)
            out.slots.append(s)
        out.tokens = sorted({*out.tokens, *im.tokens})
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), Manifest.model_validate(out.model_dump(mode="json")), renamed, moved


def with_insert_data(payload: dict, extra: dict, inserts: list[dict], renamed: dict[str, str]) -> dict:
    """The report's data plus what only the inserts show. The report's own values win where both have one."""
    slots = {s["id"] for i in inserts for s in [*(i["manifest"].get("slots") or []), *linked(i)]}
    roots = {t.split(".")[0] for i in inserts for t in i["manifest"].get("tokens") or []}
    out = dict(payload)
    for k in (slots | roots) & set(extra):
        if k not in out:
            out[k] = extra[k]
        elif isinstance(out[k], dict) and isinstance(extra[k], dict):
            out[k] = {**extra[k], **out[k]}
    for new, was in renamed.items():
        value = extra.get(was, payload.get(was))
        if value is not None:
            out[new] = value
    return out


def _add_furniture(slide, model) -> None:
    import copy

    top = max((sh.shape_id for sh in slide.shapes), default=1)
    for sh in _furniture(model):
        el = copy.deepcopy(sh._element)
        top += 1
        el.xpath(".//p:cNvPr")[0].set("id", str(top))
        slide.shapes._spTree.append(el)
