"""Data contract: JSON Schema derived from the manifest, payload validation, sample payloads and contract diffs."""
from __future__ import annotations

import copy
import re
from typing import Any

from jsonschema import Draft202012Validator

from .models import ChartSlot, ImageSlot, Manifest, TableSlot, TextSlot, TocSlot

SCALAR = {"type": ["string", "number", "integer", "boolean", "null"]}
RUN = {
    "type": "object", "required": ["text"], "additionalProperties": False,
    "properties": {"text": {"type": "string"}, "bold": {"type": "boolean"}, "italic": {"type": "boolean"},
                   "underline": {"type": "boolean"}, "strike": {"type": "boolean"}, "link": {"type": "string"},
                   "style": {"type": "string"},
                   "color": {"type": "string", "description": "#RRGGBB, #RGB, rgb(r,g,b), a CSS name or a theme name (accent1, tx1, ...)"},
                   "highlight": {"type": "string", "description": "background colour behind the text, as for color"},
                   "size": {"type": ["number", "string"], "description": "font size in points"},
                   "font": {"type": "string", "description": "typeface name"},
                   "superscript": {"type": "boolean"}, "subscript": {"type": "boolean"}},
}
PARA_MARKS = {"align": {"enum": ["left", "center", "centre", "right", "justify"]}, "bullet": {"type": "boolean"},
              "numbered": {"type": "boolean"}, "level": {"type": "integer", "minimum": 0, "maximum": 4}}
PARAGRAPH = {"anyOf": [{"type": ["string", "number"]}, {"type": "array", "items": RUN},
                       {"type": "object", "required": ["runs"], "additionalProperties": False,
                        "properties": {"runs": {"type": "array", "items": RUN}, **PARA_MARKS}},
                       {"type": "object", "required": ["text"], "additionalProperties": False,
                        "properties": {**RUN["properties"], **PARA_MARKS}}]}
# text with styling: a string (plain, Markdown-lite or HTML), a list of runs, or paragraphs with their own alignment
RICH_TEXT = {"anyOf": [{"type": ["string", "number"]}, {"type": "array", "items": RUN},
                       {"type": "object", "required": ["paragraphs"], "properties": {"paragraphs": {"type": "array", "items": PARAGRAPH}}},
                       PARAGRAPH["anyOf"][2], PARAGRAPH["anyOf"][3]]}


def repeat_slide_ids(m: Manifest) -> dict[int, str]:
    return {s.slide_id: s.repeat for s in m.slides if s.repeat}


def _slot_schema(slot, m: Manifest) -> dict:
    if isinstance(slot, TextSlot):
        schema = {"type": ["string", "number"]} if slot.type == "text" else RICH_TEXT
        if slot.optional:  # optional: the data may also say "nothing" (null), like leaving the key out
            schema = {"anyOf": [schema, {"type": "null"}]}
        return schema
    if isinstance(slot, TableSlot):
        # a table: a list of rows, each row's keys are the columns (what SELECT ... returns; a spreadsheet's rows)
        style_keys = sorted({*slot.style_map, *m.style_map})
        cols = {c: dict(SCALAR) for c in [*slot.columns, *slot.fields]}
        rc = slot.repeat_columns
        if rc is not None:  # transposed: one row per cell -- labels, the column's fields (e.g. fund) and its value
            cols.update({f: dict(SCALAR) for f in (rc.fields or ["name"])})
        props = {"row_type": {"enum": list(slot.row_types), "description": "which kind of row (detail, subtotal, total, ...); default the first"},
                 **cols}
        if rc is None:
            props["style"] = ({"anyOf": [{"enum": style_keys}, {"type": "object", "additionalProperties": {"enum": style_keys}}]} if style_keys
                              else {"type": ["string", "object"]})
            props["raw_style"] = {"type": "object"}
        return {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": props}}
    if isinstance(slot, ChartSlot):
        if slot.chart_kind == "waterfall":
            return {"type": "array", "items": {"type": "object", "required": ["label", "value"], "additionalProperties": False, "properties": {
                "label": {"type": ["string", "number"]}, "value": {"type": ["number", "null"]},
                "kind": {"enum": ["start", "change", "total"], "description": "start: the opening bar; change: a rise (+) or fall (-); total: a (sub)total bar"}}}}
        if slot.chart_kind in ("xy", "bubble"):
            props = {"series": {"type": ["string", "number"]}, "x": {"type": ["number", "null"]}, "y": {"type": ["number", "null"]}}
            if slot.chart_kind == "bubble":
                props["size"] = {"type": ["number", "null"]}
            return {"type": "array", "items": {"type": "object", "required": ["x", "y"], "additionalProperties": False, "properties": props}}
        names = [str(x.get("name")) for x in ((slot.sample or {}).get("series") or [])]
        props = {"category": {"type": ["string", "number"], "description": "the axis label of this row"},
                 **{n: {"type": ["number", "null"], "description": f"series '{n}'"} for n in names},
                 "highlight": {"type": "string", "description": "a style name to highlight this category's point (optional)"},
                 "series": {"type": ["string", "number"], "description": "long form only: the series of this row"},
                 "value": {"type": ["number", "null"], "description": "long form only: the value of this row"}}
        return {"type": "array", "description": "one row per category with one column per series (or long form: category, series, value)",
                "items": {"type": "object", "properties": props, "additionalProperties": {"type": ["number", "null"]}}}
    if isinstance(slot, ImageSlot):
        return {"anyOf": [{"type": "string"}, {"type": "object", "properties": {
            "data_uri": {"type": "string"}, "base64": {"type": "string"}, "fit": {"enum": ["contain", "cover", "stretch"]}}}]}
    return {}


def _put(tree: dict, path: str, schema: dict, required: bool) -> None:
    parts = [p for p in path.replace("]", "").replace("[", ".").split(".") if p]
    node = tree
    for k, part in enumerate(parts):
        last = k == len(parts) - 1
        if part.isdigit():  # list index: treat parent as array of objects
            continue
        node.setdefault("type", "object")
        props = node.setdefault("properties", {})
        if last:
            props[part] = copy.deepcopy(schema) if schema is SCALAR else schema
        else:
            props.setdefault(part, {"type": "object"})
        if required:
            req = node.setdefault("required", [])
            if part not in req:
                req.append(part)
        node = props[part]


def contract_schema(m: Manifest) -> dict:
    root: dict[str, Any] = {"$schema": "https://json-schema.org/draft/2020-12/schema", "title": f"{m.template} v{m.version} payload",
                            "type": "object", "properties": {}, "required": []}
    repeats = repeat_slide_ids(m)
    conditional = {s.slide_id for s in m.slides if s.include_if}
    items: dict[str, dict] = {r: {"type": "object", "properties": {}, "required": []} for r in set(repeats.values())}
    for path in m.tokens:
        if path.startswith("item."):
            for it in items.values():
                _put(it, path[5:], SCALAR, path not in m.optional_tokens)
        else:
            _put(root, path, SCALAR, path not in m.optional_tokens)
    for slot in m.slots:
        if isinstance(slot, TocSlot):
            continue  # filled by the engine after pagination, not from the payload
        if slot.id == m.shared_slot:
            continue  # filled from the shared pages
        sch = copy.deepcopy(_slot_schema(slot, m))
        if slot.description:
            sch = {**sch, "description": slot.description}
        if slot.locator.slide_id in repeats:
            it = items[repeats[slot.locator.slide_id]]
            it["properties"][slot.id] = sch
            if not slot.optional:
                it["required"].append(slot.id)
        else:
            root["properties"][slot.id] = sch
            if not slot.optional and slot.locator.slide_id not in conditional:
                root["required"].append(slot.id)
    for path, it in items.items():
        _put(root, path, {"type": "array", "items": it}, True)
    _annotate(root, m)
    for s in m.slides:
        if s.include_if and s.include_if.split(".")[0] not in root["properties"]:
            _put(root, s.include_if, {"description": "slide is included when this is truthy / non-empty"}, False)
    return root


def _annotate(root: dict, m: Manifest) -> None:
    """Field metadata (descriptions, types, examples) as JSON Schema annotations: they don't change validation."""
    from .fieldinfo import effective

    def node(path: str) -> dict | None:
        cur = root
        for part in [p for p in re.split(r"\.|\[\]", path) if p]:
            if cur.get("type") == "array" or "items" in cur and "properties" not in cur:
                cur = cur.get("items", {})
            if part in (cur.get("properties") or {}):
                cur = cur["properties"][part]
            elif cur.get("type") == "array" and part in ((cur.get("items") or {}).get("properties") or {}):  # a table column
                cur = cur["items"]["properties"][part]
            else:
                return None
        return cur

    for path, info in effective(m).items():
        n = node(path)
        if n is None:
            continue
        desc = info.get("description") or ""
        if info.get("how"):
            desc = f"{desc}. Send {info['how']}." if desc else f"Send {info['how']}."
        n["description"] = desc
        n["x-otpl-type"] = info.get("type")
        if info.get("example") is not None and info.get("type") not in ("table", "chart", "image", "list"):
            n["examples"] = [info["example"]]
        if info.get("type") == "date":
            n["format"] = "date"
        if info.get("notes"):
            n["x-otpl-notes"] = info["notes"]


def validate_payload(m: Manifest, payload: Any) -> list[dict]:
    """Check a payload against the (flat) contract. An older nested payload is read as its flat equivalent first."""
    from .flat import to_flat

    payload = to_flat(m, payload)
    v = Draft202012Validator(contract_schema(m))
    out = []
    for e in sorted(v.iter_errors(payload), key=lambda e: list(e.absolute_path)):
        path = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in e.absolute_path).lstrip(".") or "(root)"
        out.append({"path": path, "message": e.message})
    return out


# ------------------------------------------------------------------ sample payloads
def _sample_scalar(path: str, fmt: str | None = None) -> Any:
    fmt = (fmt or "").split("|")[0].split(":")[0].strip()
    last = path.split(".")[-1].lower()
    if fmt == "date" or any(k in last for k in ("date", "period_end", "as_of")):
        return "2026-10-31"
    if fmt in ("pct", "signed_pct", "arrow"):
        return 0.12
    if fmt in ("currency", "number") or any(k in last for k in ("revenue", "amount", "total", "count", "units", "users")):
        return 1234
    if any(k in last for k in ("pct", "rate", "delta", "mom")):
        return 0.12
    return f"Sample {last.replace('_', ' ')}"


def _sample_slot(slot) -> Any:
    if isinstance(slot, TextSlot) and slot.sample:  # the template's own text: the preview looks like the design
        return slot.sample
    if isinstance(slot, TableSlot) and slot.sample and slot.repeat_columns is None:
        return copy.deepcopy(slot.sample)
    if isinstance(slot, TextSlot):
        return "Revenue grew **12%** month over month. Questions: ops@example.com" if slot.type == "rich_text" else "Sample text"
    if isinstance(slot, TableSlot):
        rc = slot.repeat_columns
        rows = []
        for rt in slot.row_types:
            cells = {}
            for k, c in enumerate(slot.columns):
                fmt = slot.column_formats.get(c)
                cells[c] = _sample_scalar(c, fmt) if fmt else (f"{rt} {c}" if k == 0 else f"Sample {c}")
                if rc is not None and k == rc.proto_col:
                    cells[c] = [cells[c]] * 3
            rows.append({"row_type": rt, "cells": cells})
        if rc is not None:
            return {"columns": [{f: f"{f.replace('_', ' ').title()} {i}" for f in (rc.fields or ["name"])} for i in (1, 2, 3)], "rows": rows}
        return {"rows": rows}
    if isinstance(slot, ChartSlot):
        if slot.sample and (slot.sample.get("series") or slot.sample.get("rows")):  # the template's own data: the preview looks like the design
            out = copy.deepcopy(slot.sample)
            keys = list(slot.series_styles)
            for k, ser in enumerate(out.get("series", [])):
                if k < len(keys):
                    ser["style"] = keys[k]
            return out
        if slot.chart_kind == "waterfall":
            return {"rows": [{"label": "Opening value", "value": 100, "kind": "start"}, {"label": "Income", "value": 4, "kind": "change"},
                             {"label": "Fees", "value": -1, "kind": "change"}, {"label": "Closing value", "value": 103, "kind": "total"}]}
        if slot.chart_kind == "bubble":
            return {"series": [{"name": "Series 1", "points": [[1, 2, 3], [2, 3, 5], [3, 5, 4]]}]}
        if slot.chart_kind == "xy":
            return {"series": [{"name": "Series 1", "points": [[1, 2], [2, 3], [3, 5]]}]}
        names = list(slot.series_styles) or ["series_1"]
        return {"categories": ["Aug", "Sep", "Oct"], "series": [{"name": n.replace("_", " ").title(), "values": [10 + k, 12 + k, 13 + k], **({"style": n} if slot.series_styles else {})} for k, n in enumerate(names)]}
    if isinstance(slot, ImageSlot):
        # 1x1 transparent PNG
        return {"data_uri": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "fit": "contain"}
    return None


def sample_payload(m: Manifest) -> dict:
    out: dict[str, Any] = {}

    def put(d, path, val):
        parts = path.split(".")
        for p in parts[:-1]:
            d = d.setdefault(p, {})
        d[parts[-1]] = val

    repeats = repeat_slide_ids(m)
    for path in m.tokens:
        if not path.startswith("item."):
            put(out, path, _sample_scalar(path, m.token_formats.get(path)))
    for slot in m.slots:
        if slot.locator.slide_id not in repeats and not isinstance(slot, TocSlot) and slot.id != m.shared_slot:
            out[slot.id] = _sample_slot(slot)
    for sid, rpath in repeats.items():
        item = {}
        for path in m.tokens:
            if path.startswith("item."):
                put(item, path[5:], _sample_scalar(path[5:], m.token_formats.get(path)))
        for slot in m.slots:
            if slot.locator.slide_id == sid and not isinstance(slot, TocSlot):
                item[slot.id] = _sample_slot(slot)
        put(out, rpath, [item, item])
    from .flat import to_flat

    return to_flat(m, out)  # the contract is flat: single values, or tables as lists of rows


# ------------------------------------------------------------------ contract diff
def contract_summary(m: Manifest) -> dict[str, dict]:
    repeats = repeat_slide_ids(m)
    conditional = {s.slide_id for s in m.slides if s.include_if}
    out: dict[str, dict] = {}
    for path in m.tokens:
        out[path] = {"kind": "scalar", "required": path not in m.optional_tokens}
    for s in m.slots:
        if isinstance(s, TocSlot) or s.id == m.shared_slot:
            continue
        key = f"{repeats[s.locator.slide_id]}[].{s.id}" if s.locator.slide_id in repeats else s.id
        info: dict[str, Any] = {"kind": s.type, "required": not s.optional and s.locator.slide_id not in conditional}
        if isinstance(s, TableSlot):
            info["row_types"] = sorted(s.row_types)
            info["columns"] = list(s.columns)
            info["style_keys"] = sorted({*s.style_map, *m.style_map})
            if s.repeat_columns is not None:
                info["repeat_columns"] = {"column": s.columns[s.repeat_columns.proto_col] if s.repeat_columns.proto_col < len(s.columns) else None,
                                          "fields": list(s.repeat_columns.fields)}
        if isinstance(s, ChartSlot):
            info["chart_kind"] = s.chart_kind
            info["series_styles"] = sorted(s.series_styles)
        out[key] = info
    for path in set(repeats.values()):
        out[f"{path}[]"] = {"kind": "list", "required": True}
    return out


def diff_contracts(base: Manifest, cand: Manifest, renames: dict[str, str] | None = None) -> dict:
    """Classify a template change: none / cosmetic-compatible ('none'), additive, or breaking."""
    renames = renames or {}
    a, b = contract_summary(base), contract_summary(cand)
    changes = []

    def add(path, change, level, detail=""):
        changes.append({"path": path, "change": change, "level": level, "detail": detail})

    for path, info in a.items():
        new_path = renames.get(path, path)
        if new_path not in b and new_path == cand.shared_slot:
            add(path, "now_shared", "none", "filled from the shared pages: the data can stop sending it")
            continue
        if new_path not in b:
            add(path, "removed", "breaking", f"{info['kind']} no longer in the template")
            continue
        if new_path != path:
            add(path, "renamed", "breaking", f"renamed to '{new_path}'; migrate payloads/bindings with the rename map")
        nb = b[new_path]
        if nb["kind"] != info["kind"]:
            add(new_path, "type_changed", "breaking", f"{info['kind']} -> {nb['kind']}")
            continue
        if nb["required"] and not info["required"]:
            add(new_path, "now_required", "breaking")
        if info["kind"] == "table":
            gone = set(info["row_types"]) - set(nb["row_types"])
            added = set(nb["row_types"]) - set(info["row_types"])
            if gone:
                add(new_path, "row_types_removed", "breaking", ", ".join(sorted(gone)))
            if added:
                add(new_path, "row_types_added", "additive", ", ".join(sorted(added)))
            cg = [c for c in info["columns"] if c not in nb["columns"]]
            ca = [c for c in nb["columns"] if c not in info["columns"]]
            if cg:
                add(new_path, "columns_removed", "breaking", ", ".join(cg))
            if ca:
                add(new_path, "columns_added", "additive", ", ".join(ca))
            sk = set(info["style_keys"]) - set(nb["style_keys"])
            if sk:
                add(new_path, "style_keys_removed", "breaking", ", ".join(sorted(sk)))
        if info["kind"] == "chart" and set(info["series_styles"]) - set(nb["series_styles"]):
            add(new_path, "series_styles_removed", "breaking", ", ".join(sorted(set(info["series_styles"]) - set(nb["series_styles"]))))
    inverse = {v: k for k, v in renames.items()}
    for path, info in b.items():
        if path not in a and path not in inverse:
            add(path, "added", "breaking" if info["required"] else "additive",
                "new required field: existing payloads will fail" if info["required"] else "new optional field")
    level = "breaking" if any(c["level"] == "breaking" for c in changes) else "additive" if any(c["level"] != "none" for c in changes) else "none"
    return {"level": level, "changes": changes}


def guess_renames(base: Manifest, cand: Manifest) -> dict[str, str]:
    """Pair a field that disappeared with one that appeared when the pairing is unambiguous (same kind, and for
    tables the same columns): an in-app rename shows as a rename, not a removal plus an addition."""
    a, b = contract_summary(base), contract_summary(cand)
    gone = [p for p in a if p not in b]
    new = [p for p in b if p not in a]
    out: dict[str, str] = {}
    for p in gone:
        same = [q for q in new if b[q]["kind"] == a[p]["kind"] and b[q].get("columns") == a[p].get("columns") and q not in out.values()]
        rivals = [g for g in gone if a[g]["kind"] == a[p]["kind"] and a[g].get("columns") == a[p].get("columns")]
        if len(same) == 1 and len(rivals) == 1:
            out[p] = same[0]
    return out


def migrate_payload(payload: dict, renames: dict[str, str]) -> dict:
    out = dict(payload)
    for old, new in renames.items():
        if old in out and new not in out:
            out[new] = out.pop(old)
    return out
