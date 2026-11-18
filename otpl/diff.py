"""Regression harness: render a baseline and a candidate template version against the same payloads.

Four layers: contract diff, payload validation, layout diff (the pass/fail gate) and visual diff (for
human review only: pixel diffs are too noisy to gate on). Visual diff needs LibreOffice.
"""
from __future__ import annotations

import base64
import html
import io
from typing import Any

from pptx import Presentation
from pptx.oxml.ns import qn

from .analyze import _row_signature
from .contract import diff_contracts, migrate_payload, validate_payload
from .engine import render
from .models import EMU_PER_INCH, Manifest, RenderReport, TableSlot
from .ooxml import find_shape


def _slot_geometry(template: bytes, m: Manifest) -> dict[str, dict]:
    prs = Presentation(io.BytesIO(template))
    by_id = {s.slide_id: s for s in prs.slides}
    out = {}
    for slot in m.slots:
        slide = by_id.get(slot.locator.slide_id)
        sh = find_shape(slide, slot.locator.shape_id, slot.locator.shape_name) if slide else None
        if sh is None:
            continue
        g = {k: round((getattr(sh, k) or 0) / EMU_PER_INCH, 2) for k in ("left", "top", "width", "height")}
        if isinstance(slot, TableSlot) and getattr(sh, "has_table", False):
            trs = sh.table._tbl.tr_lst
            g["row_formats"] = {rt: _fmt_sig(_row_signature(trs[spec.proto_row])) for rt, spec in slot.row_types.items() if spec.proto_row < len(trs)}
            g["columns_in"] = [round(c.width / EMU_PER_INCH, 2) for c in sh.table.columns]
        out[slot.id] = g
    return out


def _fmt_sig(sig: tuple) -> str:
    fill, bold, color, span, size = sig
    parts = [f"fill {fill}" if fill else "no fill", "bold" if bold in ("1", "true") else "regular"]
    if color:
        parts.append(f"text {color}")
    if span:
        parts.append("merged")
    if size:
        parts.append(f"{int(size) / 100:g}pt")
    return ", ".join(parts)


def layout_diff(base_rep: RenderReport, cand_rep: RenderReport, base_geo: dict, cand_geo: dict, renames: dict[str, str]) -> list[dict]:
    changes: list[dict] = []

    def add(kind, slot, before, after, gate=True):
        changes.append({"kind": kind, "slot": slot, "before": before, "after": after, "gate": gate})

    if base_rep.slides_out != cand_rep.slides_out:
        add("slide_count", None, base_rep.slides_out, cand_rep.slides_out)
    bp = {s.slot: [len(p) for p in s.pages] for s in base_rep.slots if s.pages}
    cp = {s.slot: [len(p) for p in s.pages] for s in cand_rep.slots if s.pages}
    for sid, pages in bp.items():
        new = renames.get(sid, sid)
        if new in cp and cp[new] != pages:
            add("pagination", new, pages, cp[new])
    bs = {(s.slot, s.font_scale) for s in base_rep.slots if s.font_scale}
    cs = {(s.slot, s.font_scale) for s in cand_rep.slots if s.font_scale}
    if bs != cs:
        add("font_scale", None, sorted(bs, key=str), sorted(cs, key=str))
    bf = {(f.code, renames.get(f.slot, f.slot)) for f in base_rep.findings if f.level != "info"}
    cf = {(f.code, f.slot) for f in cand_rep.findings if f.level != "info"}
    for code, slot in sorted(cf - bf, key=str):
        add("new_finding", slot, None, code)
    for code, slot in sorted(bf - cf, key=str):
        add("resolved_finding", slot, code, None, gate=False)
    for sid, g in base_geo.items():
        new = renames.get(sid, sid)
        if new not in cand_geo:
            continue
        cg = cand_geo[new]
        for k in ("left", "top", "width", "height"):
            if abs(g[k] - cg[k]) > 0.01:
                add("geometry", new, f"{k} {g[k]}in", f"{k} {cg[k]}in", gate=False)
        if g.get("columns_in") != cg.get("columns_in") and cg.get("columns_in"):
            add("column_widths", new, g.get("columns_in"), cg.get("columns_in"), gate=False)
        for rt, f in (g.get("row_formats") or {}).items():
            cf_ = (cg.get("row_formats") or {}).get(rt)
            if cf_ and cf_ != f:
                add("row_format", f"{new}.{rt}", f, cf_, gate=False)
    return changes


def visual_diff(base_pptx: bytes, cand_pptx: bytes, threshold: int = 32) -> dict:
    from .qa import soffice, thumbnails, to_pdf

    if not soffice():
        return {"available": False, "reason": "LibreOffice not installed here; run `otpl diff` locally or in CI for the visual layer"}
    from PIL import Image, ImageChops

    a = thumbnails(to_pdf(base_pptx), 60)
    b = thumbnails(to_pdf(cand_pptx), 60)
    slides = []
    for i in range(max(len(a), len(b))):
        if i >= len(a) or i >= len(b):
            slides.append({"slide": i + 1, "changed_pct": 100.0, "note": "slide only in " + ("candidate" if i >= len(a) else "baseline")})
            continue
        ia, ib = Image.open(io.BytesIO(a[i])).convert("RGB"), Image.open(io.BytesIO(b[i])).convert("RGB")
        if ia.size != ib.size:
            ib = ib.resize(ia.size)
        d = ImageChops.difference(ia, ib).convert("L").point(lambda v: 255 if v > threshold else 0)
        pct = sum(d.histogram()[255:]) / (ia.width * ia.height) * 100
        entry: dict[str, Any] = {"slide": i + 1, "changed_pct": round(pct, 2)}
        if pct > 0:
            overlay = ib.copy()
            overlay.paste((230, 30, 30), mask=d)
            sheet = Image.new("RGB", (ia.width * 3 + 20, ia.height), "white")
            for k, im in enumerate((ia, ib, overlay)):
                sheet.paste(im, (k * (ia.width + 10), 0))
            buf = io.BytesIO()
            sheet.save(buf, "PNG")
            entry["image_png_b64"] = base64.b64encode(buf.getvalue()).decode()
        slides.append(entry)
    return {"available": True, "slides": slides}


def regress(base_template: bytes, base_manifest: Manifest, cand_template: bytes, cand_manifest: Manifest,
            payloads: list[dict], renames: dict[str, str] | None = None, visual: bool = False,
            acknowledged: list[dict] | None = None) -> dict:
    renames = renames or {}
    contract = diff_contracts(base_manifest, cand_manifest, renames)
    base_geo, cand_geo = _slot_geometry(base_template, base_manifest), _slot_geometry(cand_template, cand_manifest)
    ack = {(a.get("kind"), a.get("slot")) for a in (acknowledged or [])}
    runs = []
    for i, payload in enumerate(payloads):
        migrated = migrate_payload(payload, renames)
        validation = validate_payload(cand_manifest, migrated)
        b_out, b_rep = render(base_template, base_manifest, payload, validate=False)
        c_out, c_rep = render(cand_template, cand_manifest, migrated, validate=False, validate_ooxml=True)
        changes = layout_diff(b_rep, c_rep, base_geo, cand_geo, renames)
        for c in changes:
            c["acknowledged"] = (c["kind"], c["slot"]) in ack
        run: dict[str, Any] = {"payload": i, "validation_errors": validation, "changes": changes,
                               "base": {"slides": b_rep.slides_out, "ok": b_rep.ok}, "candidate": {"slides": c_rep.slides_out, "ok": c_rep.ok},
                               "ooxml": c_rep.ooxml_validation}
        if visual:
            run["visual"] = visual_diff(b_out, c_out)
        runs.append(run)
    blocking = [c for r in runs for c in r["changes"] if c["gate"] and not c["acknowledged"]]
    invalid = any(r["validation_errors"] for r in runs)
    # The candidate's output must pass Open XML validation (predicts PowerPoint's repair prompt)
    broken = [r for r in runs if r.get("ooxml") and not r["ooxml"]["valid"]]
    only_renames = contract["level"] == "breaking" and all(c["change"] == "renamed" for c in contract["changes"] if c["level"] == "breaking")
    if (contract["level"] == "breaking" and not only_renames) or invalid or broken:
        verdict = "fail"
    elif only_renames:
        verdict = "review"
    elif blocking:
        verdict = "review"
    else:
        verdict = "pass"
    reasons = []
    if only_renames:
        reasons.append("renamed slot(s): approve the migration map and update bindings / payload producers")
    elif contract["level"] == "breaking":
        reasons.append("breaking contract change")
    if invalid:
        reasons.append("existing payloads no longer validate")
    if broken:
        reasons.append("candidate output fails Open XML validation (PowerPoint may offer to repair it)")
    if blocking:
        reasons.append(f"{len(blocking)} unacknowledged layout change(s)")
    return {"verdict": verdict, "reasons": reasons, "contract": contract, "renames": renames, "runs": runs,
            "cosmetic_note": "Colour and font changes only appear as row_format changes and in the visual diff; they never block publishing."}


def html_report(result: dict) -> str:
    esc = html.escape
    color = {"pass": "#0B6E4F", "review": "#B26B00", "fail": "#B00020"}[result["verdict"]]
    out = [f"<!doctype html><meta charset=utf-8><title>Template regression report</title>",
           "<style>body{font:14px system-ui;margin:32px;max-width:1100px}table{border-collapse:collapse;margin:8px 0 20px}"
           "td,th{border:1px solid #ddd;padding:4px 8px;text-align:left}th{background:#f4f6f8}img{max-width:100%;border:1px solid #ddd}</style>",
           f"<h1>Template regression: <span style='color:{color}'>{result['verdict'].upper()}</span></h1>",
           f"<p>{esc('; '.join(result['reasons']) or 'no blocking changes')}</p>",
           f"<h2>Contract: {esc(result['contract']['level'])}</h2><table><tr><th>Path</th><th>Change</th><th>Level</th><th>Detail</th></tr>"]
    for c in result["contract"]["changes"]:
        out.append(f"<tr><td>{esc(c['path'])}</td><td>{esc(c['change'])}</td><td>{esc(c['level'])}</td><td>{esc(c['detail'])}</td></tr>")
    out.append("</table>")
    for r in result["runs"]:
        out.append(f"<h2>Payload {r['payload'] + 1}</h2><p>Slides: {r['base']['slides']} → {r['candidate']['slides']}</p>")
        ox = r.get("ooxml")
        if ox:
            out.append(f"<p>Open XML validation ({esc(ox['validator'])}): <b>{'valid' if ox['valid'] else 'INVALID'}</b></p>")
            if not ox["valid"]:
                out.append("<ul>" + "".join(f"<li>{esc(e['part'])} {esc(e['path'] or '')}: {esc(e['message'])}</li>" for e in ox["errors"][:20]) + "</ul>")
        if r["validation_errors"]:
            out.append("<p><b>Validation errors against the candidate contract:</b></p><ul>" + "".join(f"<li>{esc(e['path'])}: {esc(e['message'])}</li>" for e in r["validation_errors"]) + "</ul>")
        out.append("<table><tr><th>Kind</th><th>Slot</th><th>Before</th><th>After</th><th>Gates publish?</th></tr>")
        for c in r["changes"]:
            out.append(f"<tr><td>{esc(c['kind'])}</td><td>{esc(str(c['slot']))}</td><td>{esc(str(c['before']))}</td><td>{esc(str(c['after']))}</td>"
                       f"<td>{'acknowledged' if c['acknowledged'] else ('yes' if c['gate'] else 'no')}</td></tr>")
        out.append("</table>")
        v = r.get("visual")
        if v and v.get("available"):
            for s in v["slides"]:
                out.append(f"<h3>Slide {s['slide']}: {s['changed_pct']}% pixels changed</h3>")
                if s.get("image_png_b64"):
                    out.append(f"<p>baseline · candidate · changes in red</p><img src='data:image/png;base64,{s['image_png_b64']}'>")
        elif v:
            out.append(f"<p><i>{esc(v.get('reason', ''))}</i></p>")
    return "\n".join(out)
