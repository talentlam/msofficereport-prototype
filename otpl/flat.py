"""The data contract is flat: every field is a single value (a name, a date, an amount) or a table -- a list of rows,
each row one object whose keys are the columns. That is what `SELECT a, b, c FROM t` returns and what a spreadsheet
pastes as, so any query, upload or form can fill it without reshaping.

    table            [{"row_type": "detail", "security": "Contoso", "weight": 0.12}, ...]   (row_type, style optional)
    transposed table [{"statistic": "Return", "fund": "A", "value": 0.05}, ...]              (one row per cell, long form)
    category chart   [{"category": "Equity", "Portfolio": 4.3, "Benchmark": 2.4}, ...]       (or long: category, series, value)
    scatter / bubble [{"series": "Fund A", "x": 1, "y": 2, "size": 5}, ...]
    waterfall        [{"label": "Fees", "value": -1, "kind": "change"}, ...]

The renderer still draws from its own internal shapes ({"rows": [{"cells": ...}]}, {"categories", "series"}, ...);
`to_internal` converts at the door, and `to_flat` turns an older nested payload into the flat contract (both accepted).
Pure functions: no I/O.
"""
from __future__ import annotations

import copy
from typing import Any

from .models import ChartSlot, Manifest, TableSlot

ROW_KEYS = ("row_type", "style", "raw_style")  # table columns with a meaning of their own
CHART_KEYS = ("category", "highlight")


# ------------------------------------------------------------------ column names, whatever their case
def _known(slot) -> list[str]:
    """The column names a slot's rows use, in the contract's spelling."""
    if isinstance(slot, TableSlot):
        rc = slot.repeat_columns
        return [*ROW_KEYS, *slot.columns, *slot.fields, *((rc.fields or ["name"]) if rc else [])]
    if isinstance(slot, ChartSlot):
        if slot.chart_kind == "waterfall":
            return ["label", "value", "kind"]
        if slot.chart_kind in ("xy", "bubble"):
            return ["series", "x", "y", "size"]
        names = [str(x.get("name")) for x in ((slot.sample or {}).get("series") or [])]
        return ["category", "highlight", "series", "value", *names]
    return []


def canon_rows(slot, rows: list) -> list:
    """Rename keys that match a known column ignoring case (Snowflake returns unquoted names upper-case), and
    lower-case the row_type values, and the kind of a waterfall's steps. Unknown keys are kept as they are."""
    known = {k.lower(): k for k in _known(slot)}
    steps = isinstance(slot, ChartSlot) and slot.chart_kind == "waterfall"
    if not known:
        return rows
    out = []
    for r in rows:
        if not isinstance(r, dict):
            out.append(r)
            continue
        row = {known.get(str(k).lower(), k): v for k, v in r.items()}
        if steps and isinstance(row.get("kind"), str):  # START -> start; a table's own "kind" column is just text
            row["kind"] = row["kind"].lower()
        types = getattr(slot, "row_types", None) or {}
        if isinstance(row.get("row_type"), str) and row["row_type"] not in types:  # DETAIL -> detail
            row["row_type"] = next((t for t in types if t.lower() == row["row_type"].lower()), row["row_type"])
        out.append(row)
    return out


# ------------------------------------------------------------------ tables
def _rep(slot: TableSlot) -> tuple[str | None, list[str]]:
    rc = slot.repeat_columns
    if rc is None:
        return None, []
    col = slot.columns[rc.proto_col] if rc.proto_col < len(slot.columns) else None
    return col, list(rc.fields) or ["name"]


def table_to_internal(slot: TableSlot, v: Any) -> Any:
    if not isinstance(v, list):
        return v  # already internal ({"rows": [...]}) or not a table at all
    v = canon_rows(slot, v)
    rep, fields = _rep(slot)
    if rep is None:
        rows = []
        for r in v:
            if not isinstance(r, dict):
                continue
            if "cells" in r:  # an older nested row inside a flat list
                rows.append(r)
                continue
            row: dict = {"cells": {k: x for k, x in r.items() if k not in ROW_KEYS}}
            for k in ROW_KEYS:
                if r.get(k) is not None:
                    row[k] = r[k]
            rows.append(row)
        return {"rows": rows}
    # transposed: one row per (statistic, fund) cell -> one table row per statistic, one column per fund
    labels = [c for c in slot.columns if c != rep]
    cols: list[tuple] = []
    out: dict[tuple, dict] = {}
    for r in v:
        if not isinstance(r, dict):
            continue
        ck = tuple(r.get(f) for f in fields)
        if ck not in cols:
            cols.append(ck)
        rk = (r.get("row_type"), *[r.get(c) for c in labels])
        row = out.setdefault(rk, {**({"row_type": r["row_type"]} if r.get("row_type") else {}),
                                  "cells": {**{c: r.get(c) for c in labels}, rep: {}}})
        row["cells"][rep][ck] = r.get(rep)
    for row in out.values():
        vals = row["cells"][rep]
        row["cells"][rep] = [vals.get(ck) for ck in cols]
    return {"columns": [dict(zip(fields, ck)) for ck in cols], "rows": list(out.values())}


def table_to_flat(slot: TableSlot, v: Any) -> Any:
    if isinstance(v, list):
        return canon_rows(slot, v)
    if not isinstance(v, dict) or not isinstance(v.get("rows"), list):
        return v
    rep, fields = _rep(slot)
    out = []
    for r in v["rows"]:
        if not isinstance(r, dict):
            continue
        cells = r.get("cells", {k: x for k, x in r.items() if k not in ROW_KEYS})
        extra = {k: r[k] for k in ROW_KEYS if r.get(k) is not None}
        if rep is not None and isinstance(cells.get(rep), list):
            for j, col in enumerate(v.get("columns") or []):
                vals = cells[rep]
                out.append({**{k: x for k, x in extra.items() if k == "row_type"}, **{c: x for c, x in cells.items() if c != rep},
                            **{f: (col or {}).get(f) for f in fields}, rep: vals[j] if j < len(vals) else None})
        else:
            out.append({**({"row_type": extra["row_type"]} if "row_type" in extra else {}), **cells,
                        **{k: x for k, x in extra.items() if k != "row_type"}})
    return out


# ------------------------------------------------------------------ charts
def chart_to_internal(slot: ChartSlot, v: Any) -> Any:
    if not isinstance(v, list):
        return v
    rows = [r for r in canon_rows(slot, v) if isinstance(r, dict)]
    if slot.chart_kind == "waterfall":
        return {"rows": rows}
    if slot.chart_kind in ("xy", "bubble"):
        series: dict[str, list] = {}
        for r in rows:
            pt = [r.get("x"), r.get("y")] + ([r.get("size")] if slot.chart_kind == "bubble" else [])
            series.setdefault(str(r.get("series") if r.get("series") is not None else "Series 1"), []).append(pt)
        return {"series": [{"name": n, "points": p} for n, p in series.items()]}
    if not rows:
        return {"categories": [], "series": []}
    keys = {k for r in rows for k in r}
    if {"series", "value"} <= keys and keys <= {"category", "series", "value", "highlight"}:  # long form
        cats: list = []
        vals: dict[str, dict] = {}
        for r in rows:
            c = r.get("category")
            if c not in cats:
                cats.append(c)
            vals.setdefault(str(r.get("series")), {})[c] = r.get("value")
        series_out = [{"name": n, "values": [d.get(c) for c in cats]} for n, d in vals.items()]
    else:  # wide: one row per category, one column per series
        cat_key = "category" if "category" in rows[0] else next(iter(rows[0]))
        names: list[str] = []
        for r in rows:
            names += [k for k in r if k not in (cat_key, "highlight") and k not in names]
        cats = [r.get(cat_key) for r in rows]
        series_out = [{"name": n, "values": [r.get(n) for r in rows]} for n in names]
    out: dict = {"categories": cats, "series": series_out}
    hl = [{"category": r.get("category", cats[i] if i < len(cats) else None), "style": r["highlight"]} for i, r in enumerate(rows) if r.get("highlight")]
    if hl:
        out["highlight"] = hl
    return out


def chart_to_flat(slot: ChartSlot, v: Any) -> Any:
    if isinstance(v, list):
        return canon_rows(slot, v)
    if not isinstance(v, dict):
        return v
    if slot.chart_kind == "waterfall":
        return copy.deepcopy(v.get("rows") or [])
    if slot.chart_kind in ("xy", "bubble"):
        out = []
        for s in v.get("series") or []:
            for p in s.get("points") or []:
                out.append({"series": s.get("name"), "x": p[0] if len(p) > 0 else None, "y": p[1] if len(p) > 1 else None,
                            **({"size": p[2] if len(p) > 2 else None} if slot.chart_kind == "bubble" else {})})
        return out
    cats, series = v.get("categories") or [], v.get("series") or []
    hl = {h.get("category"): h.get("style", "highlight") for h in v.get("highlight") or [] if isinstance(h, dict)}
    out = []
    for i, c in enumerate(cats):
        row = {"category": c, **{str(s.get("name")): (s.get("values") or [None] * len(cats))[i] if i < len(s.get("values") or []) else None for s in series}}
        if c in hl:
            row["highlight"] = hl[c]
        out.append(row)
    return out


# ------------------------------------------------------------------ whole payloads
def _convert(m: Manifest, payload: Any, table_fn, chart_fn) -> Any:
    if not isinstance(payload, dict):
        return payload
    from .contract import repeat_slide_ids

    out = dict(payload)
    repeats = repeat_slide_ids(m)
    for slot in m.slots:
        fn = table_fn if isinstance(slot, TableSlot) else chart_fn if isinstance(slot, ChartSlot) else None
        if fn is None:
            continue
        if slot.locator.slide_id in repeats:
            lst = out.get(repeats[slot.locator.slide_id])
            if isinstance(lst, list):
                out[repeats[slot.locator.slide_id]] = lst = [dict(it) if isinstance(it, dict) else it for it in lst]
                for it in lst:
                    if isinstance(it, dict) and slot.id in it:
                        it[slot.id] = fn(slot, it[slot.id])
        elif slot.id in out:
            out[slot.id] = fn(slot, out[slot.id])
    return out


def to_internal(m: Manifest, payload: Any) -> Any:
    """Flat contract (or an older nested payload) -> the shapes the renderer draws from."""
    return _convert(m, payload, table_to_internal, chart_to_internal)


def to_flat(m: Manifest, payload: Any) -> Any:
    """Any accepted payload -> the flat contract (rows and columns, or single values)."""
    return _convert(m, payload, table_to_flat, chart_to_flat)


# ------------------------------------------------------------------ slot-free flattening (for SQL rule results)
def rows_flat(v: Any) -> Any:
    """{"rows": [{row_type, cells, style}]} (or {"columns", "rows"} of a transposed table) -> flat rows, no slot needed:
    a transposed table's repeated column is the one whose cells hold lists."""
    if not isinstance(v, dict) or not isinstance(v.get("rows"), list):
        return v
    cols = v.get("columns") or []
    out = []
    for r in v["rows"]:
        if not isinstance(r, dict):
            continue
        cells = r.get("cells") if isinstance(r.get("cells"), dict) else {k: x for k, x in r.items() if k not in ROW_KEYS}
        head = {"row_type": r["row_type"]} if r.get("row_type") else {}
        rep = next((c for c, x in cells.items() if isinstance(x, list)), None)
        if rep is not None and cols:
            for j, col in enumerate(cols):
                out.append({**head, **{c: x for c, x in cells.items() if c != rep}, **(col or {}), rep: cells[rep][j] if j < len(cells[rep]) else None})
        else:
            out.append({**head, **cells, **{k: r[k] for k in ("style", "raw_style") if r.get(k) is not None}})
    return out


def chart_flat(v: Any) -> Any:
    """{"categories", "series"} -> one row per category; {"series": [{name, points}]} -> one row per point;
    {"rows": [...]} (waterfall steps) -> the rows."""
    if not isinstance(v, dict):
        return v
    if "categories" in v:
        return chart_to_flat(ChartSlot.model_construct(chart_kind="category"), v)
    if isinstance(v.get("series"), list):
        bubble = any(len(p) > 2 for s in v["series"] for p in (s.get("points") or []))
        return chart_to_flat(ChartSlot.model_construct(chart_kind="bubble" if bubble else "xy"), v)
    if isinstance(v.get("rows"), list):
        return v["rows"]
    return v


def auto_flat(payload: Any) -> Any:
    """Flatten a payload without its manifest: a value with "rows" is a table (or waterfall), one with "categories" or
    "series" a chart; values inside repeated-slide lists too. Scalars and groups of scalars are left alone."""
    def one(v: Any) -> Any:
        if isinstance(v, dict) and isinstance(v.get("rows"), list):
            return rows_flat(v)
        if isinstance(v, dict) and ("categories" in v or isinstance(v.get("series"), list)):
            return chart_flat(v)
        return v
    if not isinstance(payload, dict):
        return payload
    out = {}
    for k, v in payload.items():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and any(isinstance(y, dict) and ("rows" in y or "series" in y) for x in v for y in x.values()):
            out[k] = [{kk: one(vv) for kk, vv in x.items()} for x in v]  # a repeated-slide list: its items' tables
        else:
            out[k] = one(v)
    return out
