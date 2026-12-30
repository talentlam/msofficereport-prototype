"""Small edits to the template file itself, made from the app instead of PowerPoint.

    {"op": "replace_range", "slide_id": 256, "shape_id": 4, "frame": 0, "para": 0, "start": 6, "end": 15, "text": "{{client.name}}"}
    {"op": "replace_text",  "slide_id": 256, "shape_id": 4, "find": "Acme Corp", "replace": "{{client.name}}"}
    {"op": "set_name",      "slide_id": 256, "shape_id": 4, "name": "slot:summary"}
    {"op": "replace_all",   "find": "Acme Corp", "replace": "{{client.name}}", "shapes": [[256, 6], [257, 4]]}  # whole deck if no shapes
    {"op": "retoken",       "path": "client.name", "to": "client.legal_name"}   # every {{client.name|...}}, filters kept
    {"op": "set_format",    "path": ".market_value", "format": "currency", "shapes": [[258, 15]]}  # every occurrence
    {"op": "make_field",    "slide_id": 256, "shape_id": 9, "field": "slide_number", "before": "Page ", "after": " of {{slide.count}}"}

`frame` is the shape's text frame: 0 for a text box, row-major cell index for a table (as `analyze()` lists
them in each shape's `paragraphs`). Offsets count the characters of the paragraph's runs. A replacement takes
the formatting of the run where it starts, and runs outside the range are untouched, so editing a label or
turning a word into a placeholder keeps the rest of the paragraph's formatting.

Authoring only: this is never called from render().
"""
from __future__ import annotations

import io
import re
from typing import Any

from pptx import Presentation
from pptx.oxml.ns import qn

ROW_MARKER = re.compile(r"\{\{\s*@row\s+[\w-]+\s*\}\}")  # as in render.py

from .ooxml import iter_shapes


def _shape(prs, slide_id: int, shape_id: int):
    slide = prs.slides.get(int(slide_id))
    if slide is None:
        raise ValueError(f"no slide with id {slide_id}")
    for sh in iter_shapes(slide.shapes):
        if sh.shape_id == int(shape_id):
            return sh
    raise ValueError(f"no shape {shape_id} on slide {slide_id}")


def text_frames(sh) -> list:
    """The shape's text frames in the order `analyze()` numbers them."""
    if getattr(sh, "has_table", False) and sh.has_table:
        return [c.text_frame for row in sh.table.rows for c in row.cells]
    if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
        return [sh.text_frame]
    return []


def paragraphs(sh, limit: int = 400, fonts=None) -> list[dict]:
    """Editable paragraphs of a shape: [{frame, para, text, cell, size, bold}]; text is the join of its runs.

    `size` (pt) and `bold` come from the paragraph's first run when a FontResolver is given, so an editor can draw
    the text roughly as it looks on the slide.
    """
    out = []
    ncols = len(sh.table.columns) if getattr(sh, "has_table", False) and sh.has_table else 0
    for fi, tf in enumerate(text_frames(sh)):
        for pi, p in enumerate(tf.paragraphs):
            item = {"frame": fi, "para": pi, "text": "".join(r.text for r in p.runs),
                    "cell": [fi // ncols, fi % ncols] if ncols else None}
            if fonts is not None:
                try:
                    f = fonts.resolve(p.runs[0]._r if p.runs else None, p._p, tf._txBody)
                    item.update(size=f.size, bold=f.bold)
                except Exception:  # noqa: BLE001 - styling hints only
                    pass
            out.append(item)
            if len(out) >= limit:
                return out
    return out


def splice_paragraph(p, start: int, end: int, text: str) -> None:
    """Replace characters [start, end) of the paragraph's run text with `text`, keeping run formatting."""
    runs = list(p.runs)
    full = "".join(r.text for r in runs)
    if not (0 <= start <= end <= len(full)):
        raise ValueError(f"range {start}-{end} is outside the paragraph ({len(full)} characters)")
    if not runs:
        p.add_run().text = text
        return
    pos, first = 0, None
    for i, r in enumerate(runs):
        n = len(r.text)
        # the run where the range starts; an insertion at a run boundary joins the run before it
        if first is None and (start < pos + n or (start == pos + n and (start == end or i == len(runs) - 1))):
            first = i
            r.text = r.text[: start - pos] + text + r.text[max(0, min(end, pos + n) - pos):]
        elif first is not None and pos < end:
            r.text = r.text[max(0, min(end, pos + n) - pos):]
        pos += n
    if first is None:  # empty runs only
        runs[0].text = text
        first = 0
    for i, r in enumerate(runs):  # drop runs the range swallowed entirely
        if i != first and r.text == "":
            r._r.getparent().remove(r._r)


def _paragraph(sh, frame: int, para: int):
    frames = text_frames(sh)
    if not 0 <= frame < len(frames):
        raise ValueError(f"shape '{sh.name}' has no text frame {frame}")
    ps = frames[frame].paragraphs
    if not 0 <= para < len(ps):
        raise ValueError(f"shape '{sh.name}' has no paragraph {para} in frame {frame}")
    return ps[para]


def _replace_in_shape(sh, find: str, repl: str) -> int:
    hits = 0
    for tf in text_frames(sh):
        for p in tf.paragraphs:
            k = 0
            while True:
                full = "".join(r.text for r in p.runs)
                i = full.find(find, k)
                if i < 0:
                    break
                splice_paragraph(p, i, i + len(find), repl)
                hits += 1
                k = i + len(repl)
    return hits


def _all_shapes(prs, only: list | None):
    keep = {(int(a), int(b)) for a, b in only} if only else None
    for slide in prs.slides:
        for sh in iter_shapes(slide.shapes):
            if keep is None or (slide.slide_id, sh.shape_id) in keep:
                yield sh


def apply_edit(prs, op: dict[str, Any]) -> None:
    if op.get("op") == "reference_text":  # header/footer text -> a placeholder, on slides, layouts and the master
        from .headerfooter import reference_text

        reference_text(prs, str(op.get("text") or ""), str(op.get("token") or ""), list(op.get("places") or []))
        return
    if op.get("op") == "page_numbers":
        from .headerfooter import set_page_numbers

        set_page_numbers(prs, str(op.get("style") or "n_of_m"), bool(op.get("skip_first", True)))
        return
    kind = op.get("op")
    if kind == "make_field":  # a text box -> PowerPoint's own slide number field
        from .headerfooter import make_field

        make_field(_shape(prs, op["slide_id"], op["shape_id"]), str(op.get("field") or "slide_number"),
                   str(op.get("before") or ""), str(op.get("after") or ""))
        return
    if kind == "replace_all":
        find = str(op.get("find") or "")
        if not find:
            raise ValueError("'find' is required")
        if not sum(_replace_in_shape(sh, find, str(op.get("replace", ""))) for sh in _all_shapes(prs, op.get("shapes"))):
            raise ValueError(f"'{find}' not found")
        return
    if kind == "retoken":
        import re

        from .text import TOKEN_RE

        old, new = str(op.get("path") or ""), str(op.get("to") or "")
        if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", new):
            raise ValueError(f"'{new}' is not a valid placeholder name (letters, digits, _ and dots)")
        hits = 0
        for sh in _all_shapes(prs, op.get("shapes")):
            for tf in text_frames(sh):
                for p in tf.paragraphs:
                    full = "".join(r.text for r in p.runs)
                    for m in reversed(list(TOKEN_RE.finditer(full))):  # right to left keeps earlier offsets valid
                        if m.group(1) == old:
                            splice_paragraph(p, m.start(), m.end(), "{{" + new + (m.group(2) or "") + "}}")
                            hits += 1
        if not hits:
            raise ValueError(f"no {{{{{old}}}}} placeholder in the template")
        return
    if kind == "set_format":
        import re

        from .text import KNOWN_FILTERS, TOKEN_RE, parse_filters

        path, fmt = str(op.get("path") or ""), str(op.get("format") or "").strip().lstrip("|")
        for name, _ in parse_filters(fmt):
            if name not in KNOWN_FILTERS:
                raise ValueError(f"unknown format '{name}'")
        keep_default = re.compile(r"\|\s*default:[^|]*")
        hits = 0
        for sh in _all_shapes(prs, op.get("shapes")):
            for tf in text_frames(sh):
                for p in tf.paragraphs:
                    full = "".join(r.text for r in p.runs)
                    for m in reversed(list(TOKEN_RE.finditer(full))):
                        if m.group(1) == path:
                            dflt = "".join(keep_default.findall(m.group(2) or ""))  # a default value stays
                            splice_paragraph(p, m.start(), m.end(), "{{" + path + (f"|{fmt}" if fmt else "") + dflt + "}}")
                            hits += 1
        if not hits:
            raise ValueError(f"no {{{{{path}}}}} placeholder in the template")
        return
    sh = _shape(prs, op["slide_id"], op["shape_id"])
    if kind == "replace_range":
        p = _paragraph(sh, int(op.get("frame", 0)), int(op.get("para", 0)))
        splice_paragraph(p, int(op["start"]), int(op["end"]), str(op.get("text", "")))
    elif kind == "replace_text":
        find, repl = str(op.get("find") or ""), str(op.get("replace", ""))
        if not find:
            raise ValueError("'find' is required")
        if not _replace_in_shape(sh, find, repl):
            raise ValueError(f"'{find}' not found in shape '{sh.name}'")
    elif kind == "set_name":
        name = str(op.get("name") or "").strip()
        if not name:
            raise ValueError("'name' is required")
        sh._element.find(".//" + qn("p:cNvPr")).set("name", name)
    else:
        raise ValueError(f"unknown template edit op '{kind}'")


def edit_template(template: bytes, ops: list[dict[str, Any]]) -> bytes:
    """Apply edits to a .pptx and return the new file. Slide and shape ids are unchanged."""
    prs = Presentation(io.BytesIO(template))
    for op in ops:
        apply_edit(prs, op)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _slugify(s: str) -> str:
    import re

    return re.sub(r"[^0-9a-zA-Z]+", "_", s.strip()).strip("_").lower() or "slot"


def _new_slide_title(prs, src, slide, text: str) -> None:
    """Title a new slide: its layout's title placeholder, else a copy of the source slide's title box (the top-most
    text near the top), else a plain bold text box."""
    if slide.shapes.title is not None:
        slide.shapes.title.text = text
        return
    import copy as _copy

    tops = [sh for sh in src.shapes if getattr(sh, "has_text_frame", False) and sh.has_text_frame and sh.text_frame.text.strip()
            and (sh.top or 0) < prs.slide_height * 0.2 and not sh.name.startswith("slot:")]
    if tops:
        el = _copy.deepcopy(min(tops, key=lambda s: s.top or 0)._element)
        slide.shapes._spTree.append(el)
        sh = slide.shapes[-1]
        ids = [s.shape_id for s in slide.shapes]
        el.find(".//" + qn("p:cNvPr")).set("id", str(max(ids[:-1] or [1]) + 1))
        p = sh.text_frame.paragraphs[0]
        for extra in sh.text_frame.paragraphs[1:]:
            extra._p.getparent().remove(extra._p)
        if p.runs:
            p.runs[0].text = text
            for r in p.runs[1:]:
                r._r.getparent().remove(r._r)
        else:
            p.add_run().text = text
        sh.name = "Title"
        return
    from pptx.util import Inches, Pt

    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.35), prs.slide_width - Inches(1), Inches(0.7))
    r = tb.text_frame.paragraphs[0].add_run()
    r.text, r.font.size, r.font.bold = text, Pt(26), True
    tb.name = "Title"


def edit_and_analyze(template: bytes, manifest, ops: list[dict[str, Any]], name: str = "template", cover: bytes | None = None) -> dict[str, Any]:
    """Apply file edits and fixed/component switches, then re-analyze with the current settings carried over.

    Besides the file ops above:
        {"op": "make_fixed", "slide_id": 256, "shape_id": 7}       # no longer a component (remembered on re-upload)
        {"op": "make_component", "slide_id": 256, "shape_id": 7, "slot_id": "summary"}
        {"op": "reference_text", "text": "Confidential", "token": "{{footer.note}}", "places": [{where, slide_id|index, shape_id}]}
        {"op": "page_numbers", "style": "n_of_m", "skip_first": true}   # n | n_of_m | page_n | page_n_of_m | off
        {"op": "header_footer", "spec": {"footer": "...", "date": "...", "page_numbers": "n_of_m", "header": "..."} | null,
         "include": {"256": false}, "adopt": {"footer": [places from scan]}}   # stored in the manifest; null removes it
        {"op": "add_component", "slide_id": 256, "component": "top_holdings", "slot_id": "top_holdings",
         "box": [left, top, width, height] (EMU, optional), "options": {"color": "accent2", ...}, "new_slide": false}
        {"op": "move_slide", "slide_id": 265, "to": 1}   # 0 is the cover's place and is refused; past the end means last
        {"op": "remove_slide", "slide_id": 257}
        {"op": "remove_shape", "slide_id": 257, "shape_id": 4}
        {"op": "make_contents", "slide_id": 257, "shape_id": 4}   # a typed contents table: from now on made from the sections
        {"op": "own_cover"}   # `cover`, a slide made ready by otpl/cover.py read(), replaces what is on the cover slide;
                              # its shape ids stay, so replace_range ops may follow for the lines that should fill in

    Returns analyze()'s result plus `template` (the new file's bytes).
    """
    from .analyze import analyze
    from .models import Locator, Manifest

    base: Manifest | None = manifest.model_copy(deep=True) if manifest is not None else None
    prs = Presentation(io.BytesIO(template))
    added: dict[str, dict] = {}
    for op in ops:
        kind = op.get("op")
        if kind == "header_footer":  # the deck's header & footer: stored in the manifest, written onto the slides
            from .headerfooter import apply_header_footer
            from .models import HeaderFooterSpec

            if base is None:
                raise ValueError("'header_footer' needs the current manifest")
            spec = op.get("spec")
            include = {int(k): bool(v) for k, v in (op.get("include") or {}).items()}
            base.header_footer = HeaderFooterSpec.model_validate(spec) if spec else None
            for sp in base.slides:
                if sp.slide_id in include:
                    sp.header_footer = include[sp.slide_id]
            apply_header_footer(prs, base.header_footer.model_dump() if base.header_footer else None,
                                {sp.slide_id: sp.header_footer for sp in base.slides}, op.get("adopt"))
            continue
        if kind in ("move_slide", "remove_slide"):
            from .ooxml import delete_slide, move_slide, slide_index

            slide = next((s for s in prs.slides if s.slide_id == int(op["slide_id"])), None)
            if slide is None:
                raise ValueError(f"no slide {op['slide_id']}")
            if slide_index(prs, slide) == 0 or kind == "move_slide" and int(op["to"]) < 1:
                raise ValueError("the cover stays the first slide")
            if kind == "move_slide":
                move_slide(prs, slide, min(int(op["to"]), len(prs.slides) - 1))
            else:
                delete_slide(prs, slide)
            if base is not None:  # settings are carried over by position, so they follow
                at = {s.slide_id: k for k, s in enumerate(prs.slides)}
                base.slides = sorted((x for x in base.slides if x.slide_id in at), key=lambda x: at[x.slide_id])
                base.slots = [x for x in base.slots if x.locator.slide_id in at]
                base.static_shapes = [x for x in base.static_shapes if x.slide_id in at]
            continue
        if kind == "remove_shape":
            from .ooxml import remove_shape

            at = (int(op["slide_id"]), int(op["shape_id"]))
            remove_shape(_shape(prs, *at))
            if base is not None:
                base.slots = [s for s in base.slots if (s.locator.slide_id, s.locator.shape_id) != at]
            continue
        if kind == "make_contents":
            sh = _shape(prs, int(op["slide_id"]), int(op["shape_id"]))
            rows = list(sh.table.rows) if getattr(sh, "has_table", False) and sh.has_table else []
            if len(rows) < 2:
                raise ValueError("that isn't a contents table")
            for k, cell in enumerate(rows[1].cells):  # the first line is the example every line is made from
                ps = cell.text_frame.paragraphs
                splice_paragraph(ps[0], 0, len("".join(r.text for r in ps[0].runs)), "{{.title}}" if k == 0 else "{{.pages}}" if k == len(rows[1].cells) - 1 else "")
            for row in rows[2:]:
                row._tr.getparent().remove(row._tr)
            sh._element.find(".//" + qn("p:cNvPr")).set("name", "slot:toc")
            if base is not None:
                at = (int(op["slide_id"]), int(op["shape_id"]))
                base.slots = [s for s in base.slots if (s.locator.slide_id, s.locator.shape_id) != at]
            continue
        if kind == "own_cover":
            from .cover import place

            if base is None or cover is None:
                raise ValueError("'own_cover' needs the current manifest and the cover")
            sp = base.shared
            at = place(prs, cover, sp.cover.slide_id if sp and sp.cover else None).slide_id
            base.slots = [s for s in base.slots if s.locator.slide_id != at]
            base.static_shapes = [x for x in base.static_shapes if x.slide_id != at]
            for x in base.slides:
                if x.slide_id == at:
                    x.header_footer = False
            if sp and sp.cover:
                base.shared = sp.model_copy(update={"cover": None}) if sp.disclosures else None
            continue
        if kind == "add_component":
            from .components import add_component, settings_for
            from .ooxml import add_slide_after

            slide = next((s for s in prs.slides if s.slide_id == int(op["slide_id"])), None)
            if slide is None:
                raise ValueError(f"no slide {op['slide_id']}")
            if op.get("new_slide"):
                src = slide
                slide = add_slide_after(prs, slide)
                if op.get("title"):
                    _new_slide_title(prs, src, slide, str(op["title"]))
            sid = str(op.get("slot_id") or op["component"])
            add_component(prs, slide, str(op["component"]), sid, op.get("box"), op.get("options"))
            added[sid] = settings_for(str(op["component"]), sid)
            continue
        if kind in ("make_fixed", "make_component"):
            if base is None:
                raise ValueError(f"'{kind}' needs the current manifest")
            sid_, shid = int(op["slide_id"]), int(op["shape_id"])
            sh = _shape(prs, sid_, shid)
            base.static_shapes = [l for l in base.static_shapes if (l.slide_id, l.shape_id) != (sid_, shid)]
            if kind == "make_fixed":
                base.static_shapes.append(Locator(slide_id=sid_, shape_id=shid, shape_name=sh.name))
                base.slots = [s for s in base.slots if (s.locator.slide_id, s.locator.shape_id) != (sid_, shid)]
            else:
                is_frame = getattr(sh, "has_table", False) and sh.has_table or getattr(sh, "has_chart", False) and sh.has_chart
                if not is_frame:  # text boxes and pictures become components by their name
                    slot_id = _slugify(str(op.get("slot_id") or sh.name.removeprefix("slot:")))
                    sh._element.find(".//" + qn("p:cNvPr")).set("name", f"slot:{slot_id}")
        else:
            apply_edit(prs, op)
            if kind == "make_field" and base is not None:  # the box is PowerPoint's now, not a data component
                at = (int(op["slide_id"]), int(op["shape_id"]))
                base.slots = [s for s in base.slots if (s.locator.slide_id, s.locator.shape_id) != at]
            if op.get("op") == "retoken" and base is not None and op.get("to"):
                from .fieldinfo import rename

                base.fields = rename(base.fields, str(op["path"]), str(op["to"]))
    if base is not None and base.header_footer is not None and any(o.get("op") == "add_component" and o.get("new_slide") for o in ops):
        from .headerfooter import apply_header_footer  # a new slide gets the deck's header & footer like the others

        apply_header_footer(prs, base.header_footer.model_dump(), {sp.slide_id: sp.header_footer for sp in base.slides})
    buf = io.BytesIO()
    prs.save(buf)
    data = buf.getvalue()
    out = analyze(data, base.template if base else name, base)
    if base is not None:
        out["manifest"]["version"] = base.version  # an in-place edit is not a new version
    for slot in out["manifest"]["slots"]:  # added components: their rules, styles and description
        extra = added.get(slot["id"])
        if not extra:
            continue
        for k, v in extra.items():
            if isinstance(v, dict) and isinstance(slot.get(k), dict):
                slot[k] = {**slot[k], **v}
            elif v is not None or k in slot:
                slot[k] = v
    out["added"] = list(added)
    out["template"] = data
    return out


PLACEHOLDER_RGB = "3B82F6"  # readable on light and dark slides


def _isolate(p, start: int, end: int):
    """Split runs so characters [start, end) of the paragraph sit in one run of their own; return it."""
    import copy

    pos = 0
    for r in list(p.runs):
        n = len(r.text)
        if pos <= start < pos + n and end <= pos + n:
            text, a, b = r.text, start - pos, end - pos
            if a:
                before = copy.deepcopy(r._r)
                r._r.addprevious(before)
                before.find(qn("a:t")).text = text[:a]
            if b < len(text):
                after = copy.deepcopy(r._r)
                r._r.addnext(after)
                after.find(qn("a:t")).text = text[b:]
            r.text = text[a:b]
            return r
        pos += n
    return None


def _fill_components(prs, manifest, payload: dict, locale: str) -> set[tuple[int, int]]:
    """Values preview of components: a table's example rows show the first data row of their kind (no extra rows,
    so the layout stays the template's), charts get their data, text and picture components their content.
    Returns the (slide_id, shape_id) of the components filled. Best effort: a component that fails stays as is."""
    from . import render as R
    from .fonts import FontResolver
    from .models import ChartSlot, ImageSlot, RenderReport, TableSlot, TextSlot

    from .flat import to_internal

    payload = to_internal(manifest, payload)  # flat contract in, the renderer's shapes out
    shapes = {(s.slide_id, sh.shape_id): sh for s in prs.slides for sh in iter_shapes(s.shapes)}
    resolver = FontResolver(prs)
    done: set[tuple[int, int]] = set()
    for slot in manifest.slots:
        key = (slot.locator.slide_id, slot.locator.shape_id)
        sh, value = shapes.get(key), payload.get(slot.id)
        if sh is None or value in (None, "", [], {}):
            continue
        rep = RenderReport()
        try:
            if isinstance(slot, TableSlot):
                rows = value.get("rows", []) if isinstance(value, dict) else value
                rc = slot.repeat_columns
                cols = (value.get("columns") or [])[: rc.max_per_slide] if rc is not None and isinstance(value, dict) else []
                n = R.expand_columns(sh.table._tbl, slot, cols, locale) if rc is not None else 1
                trs = list(sh.table._tbl.tr_lst)
                default_rt = "detail" if "detail" in slot.row_types else next(iter(slot.row_types), None)
                for rt, spec in slot.row_types.items():
                    row = next((r for r in rows if isinstance(r, dict) and (r.get("row_type") or default_rt) == rt), None)
                    if row is None or spec.proto_row >= len(trs):
                        continue
                    cells = row.get("cells") if isinstance(row.get("cells"), dict) else row
                    if rc is not None:
                        cells = {**cells, **{f"__c{j}": R.column_cells(cells, cols, j) for j in range(n)}}
                    for tc in trs[spec.proto_row].findall(qn("a:tc")):
                        R._replace_dot_tokens(tc, cells, locale, [])
            elif isinstance(slot, ChartSlot) and isinstance(value, dict):
                R.fill_chart(sh, slot, value, manifest.style_map, rep, colors=manifest.name_colors)
            elif isinstance(slot, TextSlot):
                R.fill_text_slot(sh, slot, value, manifest.style_map, resolver, rep)
            elif isinstance(slot, ImageSlot):
                R.fill_image(sh, slot, value, rep)
            else:
                continue
            done.add(key)
        except Exception:  # noqa: BLE001 - a preview never fails because of one component
            continue
    return done


def display_copy(template: bytes, payload: dict | None = None, locale: str = "en-US", manifest=None) -> bytes:
    """A copy of the template for previews: every {{path|format}} shows as ‹path› in the run's own style, with a
    dotted underline, so placeholders stand out from fixed text. With `payload`, a placeholder that has a value shows
    that value instead, formatted as on the slide (unmarked), and with `manifest` too, components show their data: a table's example rows show
    the first data row of their kind, charts their series, text boxes their text. Page numbers stay as names.
    Geometry, slide and shape ids are unchanged. Never rendered or saved as a template."""
    from pptx.enum.text import MSO_UNDERLINE

    from .text import TOKEN_RE, apply_filters, is_reserved, parse_filters

    def value_of(path: str, filters: str) -> str | None:
        if payload is None or path.startswith((".", "@")) or is_reserved(path):
            return None
        v: Any = payload
        for k in path.split("."):
            if not isinstance(v, dict) or k not in v:
                v = None
                break
            v = v[k]
        if v is None or isinstance(v, (dict, list)):
            return None
        try:
            return apply_filters(v, parse_filters(filters or ""), locale)
        except Exception:  # noqa: BLE001 - a value that doesn't fit its format shows raw
            return str(v)

    prs = Presentation(io.BytesIO(template))
    if payload is not None and manifest is not None:
        _fill_components(prs, manifest, payload, locale)
    layers = list(prs.slides) + [x for m in prs.slide_masters for x in [m, *m.slide_layouts]]  # masters/layouts too
    for slide in layers:
        for sh in iter_shapes(slide.shapes):
            for tf in text_frames(sh):
                for p in tf.paragraphs:
                    full = "".join(r.text for r in p.runs)
                    for m in reversed(list(ROW_MARKER.finditer(full))):  # {{@row kind}} markers never show
                        splice_paragraph(p, m.start(), m.end(), "")
                    full = "".join(r.text for r in p.runs)
                    for m in reversed(list(TOKEN_RE.finditer(full))):
                        path = m.group(1)
                        label = value_of(path, m.group(2) or "") or f"‹{path[1:] if path.startswith('.') else path}›"
                        splice_paragraph(p, m.start(), m.end(), label)
                        run = _isolate(p, m.start(), m.start() + len(label))
                        if run is not None and label.startswith("‹"):
                            # keep the run's own font and colour (what the deck will look like); mark it with a dotted
                            # underline, which no report text uses, so placeholders still stand out from fixed text
                            run.font.underline = MSO_UNDERLINE.DOTTED_LINE
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
