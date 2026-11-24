"""A simple data catalog: every data point the reports use, and what each one impacts.

    data model column (holdings.market_value)
      -> report fields (holdings[].market_value)            via field sources: SQL rules or what people recorded
        -> template versions (live / draft / open in editor)
          -> slides and components, and how each uses it     shown, formatted, highlighting rule, merge, slide condition

Answers "xyz is changing: which templates, reports and components does it touch?". Built on demand from the
template library (every live and latest draft version) plus the template open in the editor. Orchestration only.
"""
from __future__ import annotations

import re
from typing import Any

from .fieldinfo import effective
from .models import Manifest

_TOKEN = re.compile(r"\{\{\s*([^}|]+?)\s*(\|[^}]*)?\}\}")


def _slide_no(analysis: dict | None, manifest: Manifest, slide_id: int) -> int | None:
    for s in (analysis or {}).get("slides", []):
        if s["slide_id"] == slide_id:
            return s["index"] + 1
    for k, s in enumerate(manifest.slides):
        if s.slide_id == slide_id:
            return k + 1
    return None


def field_uses(m: Manifest, analysis: dict | None, path: str) -> list[dict]:
    """How one field is used in one template: [{slide, component, how, detail, level}].
    level: 'breaking' (shown and required), 'shown', 'visual' (format, rule, merge), 'structure' (slide condition)."""
    out: list[dict] = []
    req_tokens = set(m.tokens) - set(m.optional_tokens)
    col = re.match(r"^(?:(.+)\[\]\.)?([^.\[\]]+)\[\]\.([^.\[\]]+)$", path)
    slot_id, column = (col.group(2), col.group(3)) if col else (path.split("[].")[-1], None)
    slot = m.slot(slot_id)

    if slot is not None:
        where = {"slide": _slide_no(analysis, m, slot.locator.slide_id), "component": slot.id}
        req = not slot.optional
        if column is None:
            out.append({**where, "how": f"{slot.type.replace('_', ' ')} component", "level": "breaking" if req else "shown",
                        "detail": "required" if req else "optional"})
        else:
            cols = list(getattr(slot, "columns", []) or []) + list(getattr(slot, "fields", []) or [])
            if column in cols:
                fmt = (getattr(slot, "column_formats", {}) or {}).get(column)
                out.append({**where, "how": "table column", "level": "breaking" if req else "shown", "detail": f"shown as {fmt}" if fmt else ""})
            for i, r in enumerate(getattr(slot, "rules", []) or []):
                rd = r.model_dump() if hasattr(r, "model_dump") else dict(r)
                refs = {rd.get("cell"), rd.get("by"), *(rd.get("cells") or []), *re.findall(r"[A-Za-z_]\w*", str(rd.get("when") or ""))}
                if column in refs:
                    out.append({**where, "how": "highlighting rule", "level": "visual",
                                "detail": f"rule {i + 1}" + (f" → style “{rd['style']}”" if rd.get("style") else " (colour scale)" if rd.get("scale") else "")})
            mg = getattr(slot, "merge", None)
            if mg is not None and column in (mg.columns or []):
                out.append({**where, "how": "merged repeats", "level": "visual", "detail": ""})
            if mg is not None and column in (mg.within or []):
                out.append({**where, "how": "merge boundary", "level": "visual", "detail": ""})
            rc = getattr(slot, "repeat_columns", None)
            if rc is not None and column in (rc.fields or []):
                out.append({**where, "how": "repeated column heading", "level": "breaking" if req else "shown", "detail": ""})
    else:
        shown = []
        for s in (analysis or {}).get("slides", []):
            for sh in s.get("shapes", []):
                fmts = [(mm.group(2) or "").strip("| ") for p in sh.get("paragraphs") or [] for mm in _TOKEN.finditer(p.get("text", ""))
                        if mm.group(1).strip() == path]
                if fmts:
                    shown.append({"slide": s["index"] + 1, "component": sh["name"].removeprefix("slot:"), "how": "placeholder",
                                  "level": "breaking" if path in req_tokens else "shown",
                                  "detail": ", ".join(sorted({f"shown as {f}" if f else "shown unchanged" for f in fmts}))})
        if not shown and path in m.tokens:  # no slide analysis at hand: still say it's used
            shown.append({"slide": None, "component": "text", "how": "placeholder", "level": "breaking" if path in req_tokens else "shown", "detail": ""})
        out.extend(shown)
    base = path.removesuffix("[]")
    for k, s in enumerate(m.slides):
        if s.include_if and (s.include_if == base or s.include_if.startswith(f"{base}.")):
            out.append({"slide": k + 1, "component": "(whole slide)", "how": "slide condition", "level": "structure",
                        "detail": f"slide only appears when {s.include_if} has data"})
        if s.repeat and s.repeat == base:
            out.append({"slide": k + 1, "component": "(whole slide)", "how": "slide repeats", "level": "structure",
                        "detail": "one slide per entry"})
    return out


def _entry_rows(e: dict) -> list[dict]:
    m = e["manifest"] if isinstance(e["manifest"], Manifest) else Manifest.model_validate(e["manifest"])
    eff = effective(m, None, e.get("bindings"))
    rows = []
    for path, info in eff.items():
        uses = field_uses(m, e.get("analysis"), path)
        if not uses:
            continue
        rows.append({"field": path, "template": e["template"], "name": e.get("name") or e["template"], "version": e.get("version"),
                     "status": e["status"], "type": info.get("type"), "description": info.get("description"),
                     "sources": info.get("source") or [], "source_suggested": "source" in (info.get("suggested") or []),
                     "uses": uses})
    return rows


LEVELS = ["breaking", "shown", "structure", "visual"]


def build(entries: list[dict]) -> dict[str, Any]:
    """The catalog over template entries ({template, name, version, status, manifest, analysis?, bindings?})."""
    rows = [r for e in entries for r in _entry_rows(e)]
    by_source: dict[str, list[dict]] = {}
    for r in rows:
        for s in r["sources"]:
            by_source.setdefault(s, []).append(r)

    def point(key: str, kind: str, rs: list[dict]) -> dict:
        levels = {u["level"] for r in rs for u in r["uses"]}
        return {"key": key, "kind": kind, "templates": sorted({r["template"] for r in rs}),
                "fields": sorted({r["field"] for r in rs}), "components": sum(len(r["uses"]) for r in rs),
                "level": next((lv for lv in LEVELS if lv in levels), "shown"),
                "description": next((r["description"] for r in rs if r["description"]), ""),
                "type": next((r["type"] for r in rs if r["type"]), None), "used_by": rs}

    sources = sorted((point(k, "source", v) for k, v in by_source.items()), key=lambda p: p["key"])
    by_field: dict[str, list[dict]] = {}
    for r in rows:
        by_field.setdefault(r["field"], []).append(r)
    fields = sorted((point(k, "field", v) for k, v in by_field.items()), key=lambda p: p["key"])
    return {
        "sources": sources,
        "fields": fields,
        "templates": [{k: e.get(k) for k in ("template", "name", "version", "status")} for e in entries],
        "unmapped": sorted({r["field"] for r in rows if not r["sources"]}),
    }


def rows_csv(cat: dict) -> str:
    """One line per (data point, template, component use): the catalog as a spreadsheet."""
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["data model column", "report field", "type", "description", "template", "version", "status", "slide",
                "component", "how it's used", "detail", "impact"])
    seen = set()
    for p in cat["sources"] + [f for f in cat["fields"] if not any(r["sources"] for r in f["used_by"])]:
        for r in p["used_by"]:
            for u in r["uses"]:
                row = (p["key"] if p["kind"] == "source" else "", r["field"], r["type"] or "", r["description"] or "", r["name"],
                       r["version"] or "", r["status"], u["slide"] or "", u["component"], u["how"], u["detail"], u["level"])
                if row not in seen:
                    seen.add(row)
                    w.writerow(row)
    return buf.getvalue()
