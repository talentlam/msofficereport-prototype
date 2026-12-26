"""The render pipeline. `render()` is pure: (template bytes, manifest, payload) -> (output bytes, report).

Stages: validate -> expand structure (conditionals, repeats) -> fill tokens + slots -> measure -> paginate -> (QA).
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
from collections import defaultdict
from typing import Any

from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER

from . import text as T
from .contract import validate_payload
from .fonts import FontResolver, row_heights_pt
from .layout import plan_pages
from .models import (EMU_PER_INCH, EMU_PER_PT, ChartSlot, ImageSlot, Manifest, RenderReport, RowTypeSpec, SlotReport, TableOptions,
                     TableSlot, TextSlot, TocSlot)
from .ooxml import clone_slide, delete_slide, find_shape, iter_shapes, remove_shape, renumber_slide_parts, slide_index
from .render import apply_font_scale, apply_merges, clear_optional_slot, normalize_chart_ids, fill_chart, fill_image, fill_table, fill_text_slot, table_font_bases


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def render(template: bytes, manifest: Manifest, payload: dict, *, validate: bool = True, qa: bool = False,
           validate_ooxml: bool = False) -> tuple[bytes, RenderReport]:
    report = RenderReport(template_sha256=_sha(template), manifest_version=manifest.version,
                          payload_sha256=_sha(json.dumps(payload, sort_keys=True, default=str).encode()))
    if validate:
        for err in validate_payload(manifest, payload):
            report.add("error", "contract", f"{err['path']}: {err['message']}")
    from .flat import to_flat, to_internal

    flat_payload = to_flat(manifest, payload)  # conditions read the data as rows: an empty table is an empty list
    payload = to_internal(manifest, payload)  # the flat contract (rows and columns) -> the shapes the renderer draws from
    prs = Presentation(io.BytesIO(template))
    resolver = FontResolver(prs)
    report.slides_in = len(prs.slides)
    slot_by_slide: dict[int, list] = defaultdict(list)
    for s in manifest.slots:
        slot_by_slide[s.locator.slide_id].append(s)
    known_slides = {s.slide_id for s in prs.slides}
    for s in manifest.slots:
        if s.locator.slide_id not in known_slides:
            report.add("error", "slot_slide_missing", f"slot's slide {s.locator.slide_id} is not in this template", s.id)

    # ---- 1. structure: conditionals and repeats
    spec_by_id = {s.slide_id: s for s in manifest.slides}
    work: list[tuple[Any, int, dict]] = []
    for slide in list(prs.slides):
        spec = spec_by_id.get(slide.slide_id)
        sid = slide.slide_id
        if spec and spec.include_if:
            # checked on the data as sent: an empty table is an empty list (an older "x.rows" path still works)
            path = spec.include_if
            v = T.lookup(flat_payload, path, None)
            if v is None and path.endswith(".rows"):
                v = T.lookup(flat_payload, path[: -len(".rows")], None)
            if not v:
                report.add("info", "slide_dropped", f"slide dropped: '{spec.include_if}' is empty", slide=sid)
                delete_slide(prs, slide)
                continue
        if spec and spec.repeat:
            items = T.lookup(payload, spec.repeat, None)
            if not isinstance(items, list) or not items:
                report.add("warning", "repeat_empty", f"repeat list '{spec.repeat}' is empty; slide dropped", slide=sid)
                delete_slide(prs, slide)
                continue
            base_idx = slide_index(prs, slide)
            instances = [slide] + [clone_slide(prs, slide, insert_at=base_idx + k) for k in range(1, len(items))]
            for k, (inst, item) in enumerate(zip(instances, items)):
                work.append((inst, sid, {**payload, "item": item, "item_index": k + 1}))
            report.add("info", "repeat", f"slide repeated {len(items)}x for '{spec.repeat}'", slide=sid)
            continue
        work.append((slide, sid, payload))

    # ---- 1b. transposed tables with more columns than fit: one slide per slice of the columns
    work = _split_wide_tables(prs, work, slot_by_slide, report)

    # ---- 2. fill
    global_styles = manifest.style_map
    table_jobs = []
    missing_tokens: set[str] = set()
    defaulted_tokens: set[str] = set()
    for slide, src_id, scope in work:
        ctx = T.FillContext(scope, manifest.locale, defaults=manifest.token_defaults)
        for _sh, tf in T.iter_text_frames(slide.shapes):
            for p in tf.paragraphs:
                T.replace_tokens_in_paragraph(p, ctx.resolve)
        for gf in slide.shapes:  # {{placeholders}} in chart and axis titles
            if getattr(gf, "has_chart", False) and gf.has_chart:
                from pptx.text.text import _Paragraph

                from .chartdata import title_paragraphs

                for p in title_paragraphs(gf.chart_part._element):
                    T.replace_tokens_in_paragraph(_Paragraph(p, None), ctx.resolve)
        missing_tokens.update(ctx.missing)
        defaulted_tokens.update(ctx.defaulted)
        for e in ctx.errors:
            report.add("warning", "format_error", e, slide=src_id)
        overrides = scope.get(_OVERRIDES) or {}
        for slot in slot_by_slide.get(src_id, []):
            if isinstance(slot, TocSlot):
                continue  # filled after pagination, once page numbers are known
            sh = find_shape(slide, slot.locator.shape_id, slot.locator.shape_name)
            if sh is None:
                report.add("error", "shape_missing", f"shape {slot.locator.shape_id} ('{slot.locator.shape_name}') not found", slot.id, src_id)
                continue
            if slot.id in overrides.get("skip", ()):  # a column-continuation slide keeps only the wide table
                remove_shape(sh)
                continue
            if slot.id in overrides.get("values", {}):
                value = overrides["values"][slot.id]
            else:
                value = _slot_value(scope, slot)
            if (isinstance(slot, TextSlot) and slot.optional and slot.missing_text is not None
                    and (value is T.MISSING or value is None or value == "")):
                value = slot.missing_text  # no value in the data: the set text, filled (and fitted) like any other
                report.add("info", "slot_default_text", f"no data: shows its set text “{slot.missing_text}”", slot.id, src_id)
            if value is T.MISSING and slot.id == manifest.shared_slot:
                clear_optional_slot(sh, slot)  # the caller didn't put the shared pages in: never send the deck without saying so
                report.add("error", "shared_missing", "the shared disclosures were not filled in", slot.id, src_id)
                continue
            if value is T.MISSING:
                if not slot.optional:
                    report.add("error", "slot_missing", "no data for required slot", slot.id, src_id)
                else:  # optional and absent: never let the template's example content or {{tokens}} show
                    how = clear_optional_slot(sh, slot)
                    report.add("info", "slot_absent", f"optional, no data: {how}", slot.id, src_id)
                report.slots.append(SlotReport(slot=slot.id, type=slot.type, status="skipped"))
                continue
            try:
                if isinstance(slot, TextSlot):
                    sr = fill_text_slot(sh, slot, value, global_styles, resolver, report)
                elif isinstance(slot, TableSlot):
                    sr, types = fill_table(sh, slot, value, global_styles, manifest.locale, report)
                    table_jobs.append((slide, src_id, sh, slot, types, sr))
                elif isinstance(slot, ChartSlot):
                    sr = fill_chart(sh, slot, value, {**global_styles}, report, colors=manifest.name_colors)
                elif isinstance(slot, ImageSlot):
                    sr = fill_image(sh, slot, value, report)
                else:  # pragma: no cover
                    continue
            except Exception as exc:  # noqa: BLE001 - report, keep rendering the rest
                report.add("error", "slot_failed", f"{type(exc).__name__}: {exc}", slot.id, src_id)
                sr = SlotReport(slot=slot.id, type=slot.type, status="error")
            report.slots.append(sr)
    for path in sorted(defaulted_tokens):
        report.add("info", "token_default_used", f"no value for {{{{{path}}}}}: shows its set text “{manifest.token_defaults[path]}”")
    optional_tokens = set(manifest.optional_tokens)
    for path in sorted(missing_tokens):
        if path in optional_tokens:  # optional: shown blank, by design
            report.add("info", "optional_token_blank", f"no value for optional {{{{{path}}}}}: left blank")
        else:
            report.add("error" if validate else "warning", "missing_token", f"no value for {{{{{path}}}}}")

    for slide in prs.slides:
        for shp in iter_shapes(slide.shapes):
            if getattr(shp, "has_chart", False) and shp.has_chart:
                normalize_chart_ids(shp.chart)

    # ---- 3. measure + paginate
    paginated: set[int] = set()
    for slide, src_id, sh, slot, types, sr in table_jobs:
        _layout_table(prs, slide, src_id, sh, slot, types, sr, resolver, report, slot_by_slide, paginated)
        if slot.merge and slot.merge.columns:
            # ---- 4. merges: per page, after pagination, so spans never cross a slide
            pages = sr.pages or [list(range(len(types)))]
            shapes = _page_shapes(prs, slide, sh, slot, len(pages))
            n = 0
            for tsh, rows in zip(shapes, pages):
                page_types = [types[i] for i in rows if i < len(types)]
                if sr.details.get("hidden_rows"):
                    page_types = page_types[:sr.rows] + (["__note__"] if sr.rows else [])
                n += apply_merges(tsh, slot, page_types)
            sr.details["merged_spans"] = n

    # ---- 5. navigation: table of contents and {{slide.number}} / {{slide.count}}, now that the slide order is final
    _finalize_navigation(prs, manifest, {inst.slide_id: sid for inst, sid, _ in work}, report)
    from .headerfooter import fill_master_tokens, refresh_slide_numbers

    refresh_slide_numbers(prs)  # PowerPoint slide-number fields: cached text = the final slide number
    for problem in fill_master_tokens(prs, payload, manifest.locale, len(prs.slides), manifest.token_defaults):
        report.add("warning", "master_text", problem)

    from .ooxml import fix_duplicate_shape_ids

    if fix_duplicate_shape_ids(prs):
        report.add("info", "shape_ids", "some slides had two shapes with the same id (PowerPoint would 'repair' them): renumbered")
    renumber_slide_parts(prs)
    out = io.BytesIO()
    prs.save(out)
    data = out.getvalue()
    report.slides_out = len(prs.slides)
    from .qa import structural_check

    for problem in structural_check(data):
        report.add("error", "package_structure", problem)
    if validate_ooxml:
        from .qa import ooxml_validate

        res = ooxml_validate(data)
        report.ooxml_validation = res
        if res is None:
            report.add("info", "ooxml_validator_missing", "install openxml-audit to validate the package against the Open XML schemas")
        elif not res["valid"]:
            parts = sorted({e["part"] for e in res["errors"]})
            report.add("warning", "ooxml_invalid",
                       f"{len(res['errors'])}{'+' if res['truncated'] else ''} Open XML validation issue(s) in {', '.join(parts[:5])}"
                       f"{' …' if len(parts) > 5 else ''}; PowerPoint may offer to repair the file")
    if qa:
        from .qa import qa_check

        report.qa = qa_check(data, report)
    return data, report


def section_pages(slide_origins: list[int | None], sections: dict[int, str]) -> list[dict]:
    """Pure: where each section landed. slide_origins[i] = template slide id of output slide i+1.

    A section's entry spans every output slide that came from its template slides (repeats and
    continuation slides included); sections whose slides were all dropped don't appear.
    """
    found: dict[str, list[int]] = {}
    for i, src in enumerate(slide_origins, start=1):
        title = sections.get(src) if src is not None else None
        if title:
            found.setdefault(title, []).append(i)
    return [{"title": t, "page": p[0], "last_page": p[-1], "pages": str(p[0]) if p[0] == p[-1] else f"{p[0]}–{p[-1]}",
             "slides": len(p)} for t, p in found.items()]


def _finalize_navigation(prs, manifest: Manifest, origin: dict[int, int], report: RenderReport) -> None:
    slides = list(prs.slides)
    # continuation slides are inserted right after the slide they continue: they inherit its origin
    src_of: list[int | None] = []
    cur = None
    for s in slides:
        cur = origin.get(s.slide_id, cur)
        src_of.append(cur)
    report.slide_sources = list(src_of)
    sections = {sp.slide_id: sp.section for sp in manifest.slides if sp.section}
    entries = section_pages(src_of, sections)
    for slot in manifest.slots:
        if not isinstance(slot, TocSlot):
            continue
        targets = [s for s, src in zip(slides, src_of) if src == slot.locator.slide_id]
        if not targets:
            report.slots.append(SlotReport(slot=slot.id, type="toc", status="skipped"))
            continue
        as_table = TableSlot(id=slot.id, locator=slot.locator, columns=slot.columns, header_rows=slot.header_rows,
                             row_types={"detail": RowTypeSpec(proto_row=slot.proto_row)}, options=TableOptions(overflow="none"))
        for s in targets:
            sh = find_shape(s, slot.locator.shape_id, slot.locator.shape_name)
            if sh is None or not getattr(sh, "has_table", False) or not sh.has_table:
                report.add("error", "toc_shape", "the table of contents must be a table", slot.id, slot.locator.slide_id)
                continue
            fill_table(sh, as_table, {"rows": [{"row_type": "detail", "cells": e} for e in entries]}, {}, manifest.locale, report)
        if not entries:
            report.add("warning", "toc_empty", "no slide has a section title: set `section` on the slides to list", slot.id)
        report.slots.append(SlotReport(slot=slot.id, type="toc", rows=len(entries), details={"sections": entries}))
    n = len(slides)
    for i, (s, src) in enumerate(zip(slides, src_of), start=1):
        ctx = T.FillContext({"slide": {"number": i, "count": n, "section": sections.get(src, "") if src else ""}},
                            manifest.locale, defer_reserved=False)
        for _sh, tf in T.iter_text_frames(s.shapes):
            for p in tf.paragraphs:
                T.replace_tokens_in_paragraph(p, ctx.resolve)


def _page_shapes(prs, slide, sh, slot, n_pages: int) -> list:
    """The table shape on the first slide and on each continuation slide that follows it."""
    if n_pages <= 1:
        return [sh]
    start = slide_index(prs, slide)
    out = [sh]
    for k in range(1, n_pages):
        out.append(find_shape(prs.slides[start + k], slot.locator.shape_id, slot.locator.shape_name))
    return out


# ------------------------------------------------------------------ tables: overflow policies
def _title_shape(slide, name: str | None):
    for sh in iter_shapes(slide.shapes):
        if name and sh.name == name:
            return sh
    if name:
        return None
    for sh in slide.shapes:
        if sh.is_placeholder:
            try:
                if sh.placeholder_format.type in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE):
                    return sh
            except ValueError:
                pass
    for sh in iter_shapes(slide.shapes):
        if sh.name.lower() == "title" and getattr(sh, "has_text_frame", False):
            return sh
    return None


_OVERRIDES = "__overrides__"


def _slot_value(scope: dict, slot) -> Any:
    item = scope.get("item")
    if isinstance(item, dict) and slot.id in item:
        return item[slot.id]
    return T.lookup(scope, slot.id)


def _split_wide_tables(prs, work: list, slot_by_slide: dict, report) -> list:
    """A transposed table with more columns than `max_per_slide`: clone its slide once per slice of the columns.

    Each copy gets its slice of `columns` and of every list-valued cell; copies after the first keep only the
    table (and `continuation_keep`). The title says which columns the slide shows. One wide table per slide.
    """
    out = []
    for inst, sid, scope in work:
        wide = None
        for slot in slot_by_slide.get(sid, []):
            rc = getattr(slot, "repeat_columns", None)
            if rc is None:
                continue
            value = _slot_value(scope, slot)
            cols = value.get("columns") if isinstance(value, dict) else None
            if isinstance(cols, list) and len(cols) > rc.max_per_slide:
                wide = (slot, value, cols)
                break
        if wide is None:
            out.append((inst, sid, scope))
            continue
        slot, value, cols = wide
        rc, k = slot.repeat_columns, slot.repeat_columns.max_per_slide
        slices = [(a, min(a + k, len(cols))) for a in range(0, len(cols), k)]
        base_idx = slide_index(prs, inst)
        instances = [inst] + [clone_slide(prs, inst, insert_at=base_idx + i) for i in range(1, len(slices))]
        keep = {slot.id, *slot.options.continuation_keep}
        for i, (target, (a, b)) in enumerate(zip(instances, slices)):
            rows = []
            for row in value.get("rows") or []:
                if isinstance(row, dict) and isinstance(row.get("cells"), dict):
                    cells = {f: (v[a:b] if isinstance(v, list) else v) for f, v in row["cells"].items()}
                    row = {**row, "cells": cells}
                rows.append(row)
            part = {**value, "columns": cols[a:b], "rows": rows}
            skip = [] if i == 0 else [o.id for o in slot_by_slide.get(sid, []) if o.id not in keep]
            if rc.continuation_title:
                title = _title_shape(target, slot.options.title_shape)
                if title is not None and title.has_text_frame and title.text_frame.paragraphs:
                    p = title.text_frame.paragraphs[0]
                    suffix = rc.continuation_title.format(first=a + 1, last=b, total=len(cols), page=i + 1, pages=len(slices))
                    (p.runs[-1] if p.runs else p.add_run()).text = (p.runs[-1].text if p.runs else "") + suffix
            out.append((target, sid, {**scope, _OVERRIDES: {"values": {slot.id: part}, "skip": skip}}))
        report.add("info", "columns_split", f"{len(cols)} columns over {len(slices)} slides ({k} per slide)", slot.id, sid)
    return out


def _layout_table(prs, slide, src_id, sh, slot: TableSlot, types, sr: SlotReport, resolver, report, slot_by_slide, paginated):
    o = slot.options
    H = slot.header_rows
    slide_h = prs.slide_height / EMU_PER_PT
    max_bottom = o.max_bottom_in * 72 if o.max_bottom_in else slide_h - 36
    top = sh.top / EMU_PER_PT
    margin = 1 - o.safety_margin

    def measure():
        hs = row_heights_pt(sh, resolver)
        return hs[:H], hs[H:]

    hdr, data = measure()
    first_cap = (max_bottom - top) * margin - sum(hdr)
    if sum(data) <= first_cap:
        sr.pages = [list(range(len(data)))]
        return
    overflow_pt = sum(data) - first_cap
    policy = o.overflow
    if policy == "none":
        report.add("warning", "table_overflow", f"table overflows by {overflow_pt:.0f}pt (overflow policy: none)", slot.id, src_id)
        return
    if policy == "error":
        report.add("error", "table_overflow", f"table overflows by {overflow_pt:.0f}pt", slot.id, src_id)
        return
    if policy == "shrink":
        bases = table_font_bases(sh, resolver)
        smallest = min((s for _, s in bases), default=12)
        scale = 1.0
        while sum(data) > first_cap:
            nxt = round(scale - 0.05, 3)
            if smallest * nxt < o.min_font_pt:
                break
            scale = nxt
            apply_font_scale(bases, scale)
            hdr, data = measure()
            first_cap = (max_bottom - top) * margin - sum(hdr)
        sr.font_scale = scale
        if sum(data) <= first_cap:
            report.add("info", "table_shrunk", f"fonts scaled to {scale:.0%} to fit", slot.id, src_id)
            sr.pages = [list(range(len(data)))]
            return
        report.add("warning", "table_shrink_insufficient", f"still overflows at {scale:.0%}; paginating", slot.id, src_id)
        policy = "paginate"
    if policy == "paginate" and slide.slide_id in paginated:
        report.add("warning", "second_paginating_table", "only one table per slide can paginate; truncating this one", slot.id, src_id)
        policy = "truncate"
    if policy == "truncate":
        _truncate(sh, H, data, first_cap, sr)
        report.add("warning", "table_truncated", f"showing {sr.rows} of {len(data)} rows", slot.id, src_id)
        return
    # paginate
    paginated.add(slide.slide_id)
    cont_top = o.continuation_top_in * 72 if o.continuation_top_in is not None else top
    cont_cap = (max_bottom - cont_top) * margin - (sum(hdr) if o.repeat_header else 0)
    pages, warns = plan_pages(data, types, first_cap, cont_cap, set(o.keep_with_next), o.min_rows_last_page)
    for w in warns:
        report.add("warning", "row_too_tall", w, slot.id, src_id)
    sr.pages = pages
    if len(pages) == 1:
        return
    _apply_pages(prs, slide, src_id, sh, slot, pages, slot_by_slide, report)
    report.add("info", "paginated", f"{len(data)} rows over {len(pages)} slides ({', '.join(str(len(p)) for p in pages)} rows)", slot.id, src_id)


def _truncate(sh, H, heights, cap, sr):
    tbl = sh.table._tbl
    trs = list(tbl.tr_lst)
    data_trs = trs[H:]
    keep, used = 0, 0.0
    note_h = heights[-1] if heights else 0
    for h in heights:
        if used + h + note_h > cap:
            break
        used += h
        keep += 1
    hidden = len(data_trs) - keep
    for tr in data_trs[keep:]:
        tbl.remove(tr)
    if hidden and keep:
        note = copy.deepcopy(data_trs[keep - 1])
        from pptx.oxml.ns import qn

        for k, tc in enumerate(note.findall(qn("a:tc"))):
            ts = list(tc.iter(qn("a:t")))
            for j, t in enumerate(ts):
                t.text = (f"+ {hidden} more rows" if k == 0 and j == 0 else "")
        tbl.append(note)
    sr.rows = keep
    sr.details["hidden_rows"] = hidden


def _apply_pages(prs, slide, src_id, sh, slot: TableSlot, pages, slot_by_slide, report):
    o = slot.options
    H = slot.header_rows
    tbl = sh.table._tbl
    trs = list(tbl.tr_lst)
    data_copies = [copy.deepcopy(tr) for tr in trs[H:]]
    base_idx = slide_index(prs, slide)
    clones = [clone_slide(prs, slide, insert_at=base_idx + k) for k in range(1, len(pages))]
    for k, (target, rows) in enumerate(zip([slide] + clones, pages)):
        tsh = sh if k == 0 else find_shape(target, slot.locator.shape_id, slot.locator.shape_name)
        ttbl = tsh.table._tbl
        all_trs = list(ttbl.tr_lst)
        for tr in all_trs[H:]:
            ttbl.remove(tr)
        if k > 0 and not o.repeat_header:
            for tr in all_trs[:H]:
                ttbl.remove(tr)
        for i in rows:
            ttbl.append(copy.deepcopy(data_copies[i]))
        if k == 0:
            continue
        keep = {slot.id, *o.continuation_keep}
        for other in slot_by_slide.get(src_id, []):
            if other.id in keep:
                continue
            osh = find_shape(target, other.locator.shape_id, other.locator.shape_name)
            if osh is not None:
                remove_shape(osh)
        if o.continuation_top_in is not None:
            tsh.top = int(o.continuation_top_in * EMU_PER_INCH)
        if o.continuation_title:
            title = _title_shape(target, o.title_shape)
            if title is not None and title.has_text_frame and title.text_frame.paragraphs:
                p = title.text_frame.paragraphs[0]
                suffix = o.continuation_title.format(page=k + 1, pages=len(pages))
                if p.runs:
                    p.runs[-1].text = p.runs[-1].text + suffix
                else:
                    p.add_run().text = suffix
            elif title is None:
                report.add("info", "no_title_shape", "continuation slides have no title shape to label", slot.id, src_id)
