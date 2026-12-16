"""Data layer.

Push mode: the caller sends the payload as JSON, or as an Excel workbook following the payload convention.
Pull mode: bindings (SQL per field) run against a source. In the prototype the source is an uploaded
workbook loaded into DuckDB; a SQLAlchemy source (Snowflake, Postgres, ...) uses the same queries.
"""
from __future__ import annotations

import csv
import datetime as dt
import decimal
import io
import os
import re
import string
import tempfile
from pathlib import Path
from typing import Any, Protocol

import yaml

from .analyze import slugify
from .contract import repeat_slide_ids, sample_payload
from .models import ChartSlot, Manifest, TableSlot, TextSlot


def _clean(v: Any) -> Any:
    if isinstance(v, decimal.Decimal):
        return int(v) if v == int(v) else float(v)
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if v.time() == dt.time(0) else v.isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def _put(d: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


# ================================================================== Excel payload convention
def payload_from_excel(xlsx: bytes, manifest: Manifest) -> dict:
    """Sheet 'fields' (path | value) for scalars and text slots; one sheet per table/chart slot; one per repeat list."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(xlsx), data_only=True)
    sheets = {ws.title.lower(): ws for ws in wb.worksheets}
    out: dict[str, Any] = {}

    def rows_of(ws):
        it = ws.iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(it, [])]
        for r in it:
            if r is None or all(v is None for v in r):
                continue
            yield {h: _clean(v) for h, v in zip(header, r) if h}

    if "fields" in sheets:
        for r in rows_of(sheets["fields"]):
            if r.get("path"):
                _put(out, str(r["path"]), r.get("value"))
    repeats = repeat_slide_ids(manifest)
    for slot in manifest.slots:
        if slot.locator.slide_id in repeats:
            continue
        ws = sheets.get(slot.id.lower()[:31])
        if ws is None:
            continue
        if isinstance(slot, TableSlot):
            rows = []
            for r in rows_of(ws):
                row = {"cells": {c: r[c] for c in slot.columns if c in r and r[c] is not None}}
                if r.get("row_type"):
                    row["row_type"] = r["row_type"]
                if r.get("style"):
                    row["style"] = r["style"]
                rows.append(row)
            out[slot.id] = {"rows": rows}
        elif isinstance(slot, ChartSlot) and slot.chart_kind in ("xy", "bubble"):  # one row per point: series | x | y [| size]
            it = ws.iter_rows(values_only=True)
            header = [str(h or "").strip().lower() for h in next(it, [])]
            rows = [dict(zip(header, (_clean(v) for v in r))) for r in it if any(v is not None for v in r)]
            out[slot.id] = _shape_points(rows, {})
        elif isinstance(slot, ChartSlot) and slot.chart_kind == "waterfall":  # one row per bar: label | value | kind
            it = ws.iter_rows(values_only=True)
            header = [str(h or "").strip().lower() for h in next(it, [])]
            rows = [dict(zip(header, (_clean(v) for v in r))) for r in it if any(v is not None for v in r)]
            out[slot.id] = {"rows": _shape_steps(rows, {})}
        elif isinstance(slot, ChartSlot):
            it = ws.iter_rows(values_only=True)
            header = list(next(it, []))
            cats, series = [], {str(h): [] for h in header[1:] if h is not None}
            for r in it:
                if r[0] is None:
                    continue
                cats.append(_clean(r[0]))
                for h, v in zip(header[1:], r[1:]):
                    if h is not None:
                        series[str(h)].append(_clean(v))
            out[slot.id] = {"categories": cats, "series": [
                {"name": n, "values": v, **({"style": slugify(n)} if slugify(n) in slot.series_styles else {})} for n, v in series.items()]}
    for sid, rpath in repeats.items():
        ws = sheets.get(rpath.lower()[:31])
        if ws is None:
            continue
        items = list(rows_of(ws))
        for slot in manifest.slots:
            if slot.locator.slide_id != sid:
                continue
            sub = sheets.get(f"{rpath}.{slot.id}".lower()[:31])
            if sub is None:
                continue
            groups: dict[Any, list[dict]] = {}
            for r in rows_of(sub):
                groups.setdefault(r.get("item"), []).append(r)
            for k, item in enumerate(items, start=1):
                first = next(iter(item.values()), None)
                rows = groups.get(k) or groups.get(str(k)) or groups.get(first) or []
                if isinstance(slot, ChartSlot):
                    names = [h for h in (rows[0].keys() if rows else []) if h not in ("item", "category")]
                    item[slot.id] = {"categories": [r.get("category") for r in rows],
                                     "series": [{"name": n, "values": [r.get(n) for r in rows]} for n in names]}
                elif isinstance(slot, TableSlot):
                    item[slot.id] = {"rows": [{"cells": {c: r[c] for c in slot.columns if r.get(c) is not None},
                                               **({"row_type": r["row_type"]} if r.get("row_type") else {})} for r in rows]}
        _put(out, rpath, items)
    from .flat import to_flat

    return to_flat(manifest, out)  # the flat contract: tables and charts as rows


def excel_payload_template(manifest: Manifest) -> bytes:
    """A workbook laid out in the payload convention, pre-filled with sample values."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    from .flat import to_internal

    sample = to_internal(manifest, sample_payload(manifest))  # the sheets below lay out each table and chart
    wb = Workbook()
    ws = wb.active
    ws.title = "fields"
    ws.append(["path", "value"])
    repeats = repeat_slide_ids(manifest)

    def flat(prefix, v):
        if isinstance(v, dict) and not any(isinstance(x, (dict, list)) for x in v.values()) and prefix:
            for k, x in v.items():
                ws.append([f"{prefix}.{k}", x])
        elif isinstance(v, dict):
            for k, x in v.items():
                flat(f"{prefix}.{k}" if prefix else k, x)
        else:
            ws.append([prefix, v])

    slot_ids = {s.id for s in manifest.slots}
    for k, v in sample.items():
        if k in slot_ids and not isinstance(manifest.slot(k), TextSlot):
            continue
        if k in set(repeats.values()):
            continue
        flat(k, v)
    for slot in manifest.slots:
        if slot.locator.slide_id in repeats:
            continue
        if isinstance(slot, TableSlot):
            t = wb.create_sheet(slot.id[:31])
            t.append(["row_type", *slot.columns, "style"])
            for r in sample[slot.id]["rows"]:
                t.append([r["row_type"], *[r["cells"].get(c) for c in slot.columns], None])
        elif isinstance(slot, ChartSlot) and slot.chart_kind in ("xy", "bubble"):
            t = wb.create_sheet(slot.id[:31])
            bubble = slot.chart_kind == "bubble"
            t.append(["series", "x", "y", *(["size"] if bubble else [])])
            for ser in sample[slot.id]["series"]:
                for p in ser["points"]:
                    t.append([ser["name"], *p[: 3 if bubble else 2]])
        elif isinstance(slot, ChartSlot) and slot.chart_kind == "waterfall":
            t = wb.create_sheet(slot.id[:31])
            t.append(["label", "value", "kind"])
            for r in sample[slot.id]["rows"]:
                t.append([r.get("label"), r.get("value"), r.get("kind")])
        elif isinstance(slot, ChartSlot) and slot.chart_kind == "category":
            t = wb.create_sheet(slot.id[:31])
            ch = sample[slot.id]
            t.append(["category", *[s["name"] for s in ch["series"]]])
            for i, c in enumerate(ch["categories"]):
                t.append([c, *[s["values"][i] for s in ch["series"]]])
    for sid, rpath in repeats.items():
        t = wb.create_sheet(rpath[:31])
        fields = sorted({p[5:] for p in manifest.tokens if p.startswith("item.")} |
                        {s.id for s in manifest.slots if s.locator.slide_id == sid and isinstance(s, TextSlot)})
        t.append(fields)
        t.append([f"<{f}> 1" for f in fields])
        t.append([f"<{f}> 2" for f in fields])
        for slot in manifest.slots:
            if slot.locator.slide_id != sid:
                continue
            if isinstance(slot, ChartSlot) and slot.chart_kind == "category":
                c = wb.create_sheet(f"{rpath}.{slot.id}"[:31])
                c.append(["item", "category", "Series 1"])
                for item in (1, 2):
                    for cat, v in (("A", 10), ("B", 20), ("C", 30)):
                        c.append([item, cat, v])
            elif isinstance(slot, TableSlot):
                c = wb.create_sheet(f"{rpath}.{slot.id}"[:31])
                c.append(["item", "row_type", *slot.columns])
                for item in (1, 2):
                    c.append([item, next(iter(slot.row_types)), *[f"<{col}>" for col in slot.columns]])
    for sheet in wb.worksheets:
        for c in sheet[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3A5F")
        sheet.column_dimensions["A"].width = 28
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ================================================================== sources
class Source(Protocol):
    def run(self, sql: str, params: dict) -> list[dict]: ...


_PARAM = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")


class DuckDBSource:
    """Each sheet of an uploaded workbook becomes a SQL table (sheet name, slugified)."""

    def __init__(self, workbook: bytes | None = None):
        import duckdb

        self.con = duckdb.connect()
        self.tables: list[str] = []
        if workbook:
            self.load_workbook(workbook)

    def load_workbook(self, xlsx: bytes) -> None:
        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(xlsx), data_only=True, read_only=True)
        with tempfile.TemporaryDirectory() as d:
            for ws in wb.worksheets:
                name = slugify(ws.title)
                path = Path(d) / f"{name}.csv"
                with open(path, "w", newline="") as f:
                    w = csv.writer(f)
                    n = 0
                    for row in ws.iter_rows(values_only=True):
                        if row and any(v is not None for v in row):
                            w.writerow(["" if v is None else _clean(v) for v in row])
                            n += 1
                if n:
                    self.con.execute(f'CREATE OR REPLACE TABLE "{name}" AS SELECT * FROM read_csv_auto(?, header=true)', [str(path)])
                    self.tables.append(name)

    def run(self, sql: str, params: dict) -> list[dict]:
        used = {m.group(1) for m in _PARAM.finditer(sql)}
        missing = used - set(params)
        if missing:
            raise ValueError(f"query uses parameters with no value: {', '.join(sorted(missing))}")
        q = _PARAM.sub(lambda m: "$" + m.group(1), sql)
        cur = self.con.execute(q, {k: params[k] for k in used})
        cols = [c[0] for c in cur.description]
        self.last_columns = cols  # the query's columns, even when it returns no rows (the mapping view uses them)
        return [{c: _clean(v) for c, v in zip(cols, row)} for row in cur.fetchall()]


class SQLAlchemySource:
    """Warehouse source (Snowflake, Postgres, SQL Server...). URL comes from an environment variable, never the spec."""

    def __init__(self, url_env: str):
        url = os.environ.get(url_env)
        if not url:
            raise ValueError(f"environment variable {url_env} is not set")
        from sqlalchemy import create_engine  # optional dependency

        self.engine = create_engine(url)

    def run(self, sql: str, params: dict) -> list[dict]:
        from sqlalchemy import text

        used = {m.group(1) for m in _PARAM.finditer(sql)}
        with self.engine.connect() as c:
            res = c.execute(text(sql), {k: params[k] for k in used})
            self.last_columns = list(res.keys())
            return [{k: _clean(v) for k, v in r._mapping.items()} for r in res]


# ================================================================== bindings
class _SafeFormatter(string.Formatter):
    def get_field(self, field_name, args, kwargs):
        if not re.fullmatch(r"[A-Za-z_]\w*", field_name):
            raise ValueError(f"template field '{field_name}' must be a plain name")
        return kwargs.get(field_name, ""), field_name


def resolve_bindings(spec: dict | str, workbook: bytes | None = None, params: dict | None = None,
                     sources: dict[str, Source] | None = None, *, trace: list | None = None,
                     apis: dict | None = None) -> tuple[dict, list[dict]]:
    """Run every binding and assemble the payload. Returns (payload, log).

    `params` is what the run is configured with; the parameter step (otpl/params.py) first works out every
    parameter the queries need (looked up and computed ones too). Pass a list as `trace` to receive its record."""
    from .params import needed_by_queries, resolve_params

    if isinstance(spec, str):
        spec = yaml.safe_load(spec) or {}
    srcs: dict[str, Source] = dict(sources or {})
    if "workbook" not in srcs:
        srcs["workbook"] = DuckDBSource(workbook)
    for name, cfg in (spec.get("sources") or {}).items():
        if name not in srcs and cfg.get("type") == "sqlalchemy":
            srcs[name] = SQLAlchemySource(cfg["url_env"])
    params, tr = resolve_params(spec, params, srcs, apis=apis, only=needed_by_queries(spec))
    if trace is not None:
        trace.extend(tr)
    log: list[dict] = []
    payload: dict[str, Any] = {}
    for path, b in (spec.get("fields") or {}).items():
        _put(payload, path, _resolve(path, b, params, srcs, log, None))
    return payload, log


def _resolve(path: str, b: dict, params: dict, srcs: dict, log: list, item: dict | None) -> Any:
    if "value" in b:
        return b["value"]
    if "param" in b:  # a parameter shown in the report (dates as YYYY-MM-DD)
        from .params import plain

        if b["param"] not in params:
            raise ValueError(f"{path}: the parameter {b['param']} has no value")
        return plain(params[b["param"]])
    if "template" in b:
        return _SafeFormatter().format(b["template"], **(item or {}))
    src = srcs.get(b.get("source", "workbook"))
    if src is None:
        raise ValueError(f"{path}: unknown source '{b.get('source')}'")
    rows = src.run(b["query"], params)
    cols = list(rows[0]) if rows else list(getattr(src, "last_columns", None) or [])
    log.append({"field": path, "rows": len(rows), "source": b.get("source", "workbook"), "columns": cols})
    shape = b.get("shape", "rows")
    if shape == "value":
        return next(iter(rows[0].values())) if rows else None
    if shape == "row":
        # each column fills the field of the same name; `map: {field: column}` fills a field from another column
        row = dict(rows[0]) if rows else {}
        if rows and isinstance(b.get("map"), dict):
            row.update({k: _col(rows[0], v) for k, v in b["map"].items()})
        return row
    if shape == "rows":
        if "each" in b:
            for it in rows:
                p2 = {**params, **{f"item_{k}": v for k, v in it.items()}}
                for sub, sb in b["each"].items():
                    it[sub] = _resolve(f"{path}[].{sub}", sb, p2, srcs, log, it)
        return rows
    # tables and charts come out flat (the data contract): one object per row, its keys the columns
    from .flat import chart_flat, rows_flat

    if shape == "table":
        return rows_flat({"rows": _shape_table(rows, b.get("map") or {})})
    if shape == "chart":
        return chart_flat(_shape_chart(rows, b))
    if shape == "points":
        return chart_flat(_shape_points(rows, b.get("map") or {}))
    if shape == "steps":
        return _shape_steps(rows, b.get("map") or {})
    if shape == "matrix":
        return rows_flat(_shape_matrix(rows, b.get("map") or {}))
    raise ValueError(f"{path}: unknown shape '{shape}'")


def _shape_table(rows: list[dict], m: dict) -> list[dict]:
    rt_cfg = m.get("row_type")
    cells_map = m.get("cells")
    gh = m.get("group_header")
    out, last = [], object()
    for r in rows:
        rt = None
        if isinstance(rt_cfg, dict):
            raw = r.get(rt_cfg["from"])
            rt = (rt_cfg.get("values") or {}).get(str(raw), raw)
        elif isinstance(rt_cfg, str):
            rt = r.get(rt_cfg)
        if gh and rt not in set(gh.get("skip", ["total"])):
            by = gh.get("by") or gh.get("on") or gh.get(True)  # YAML 1.1 reads a bare `on` key as True
            key = r.get(by)
            if key != last:
                out.append({"row_type": gh.get("row_type", "group0"), "cells": {k: r.get(v) for k, v in gh.get("cells", {by: by}).items()}})
                last = key
        cmap = (m.get("cells_by_type") or {}).get(rt, cells_map)
        cells = {k: r.get(v) for k, v in cmap.items()} if cmap else {k: v for k, v in r.items() if not (isinstance(rt_cfg, str) and k == rt_cfg)}
        row = {"cells": {k: v for k, v in cells.items() if v is not None}}
        if rt:
            row["row_type"] = rt
        if m.get("style") and r.get(m["style"]):
            row["style"] = r[m["style"]]
        out.append(row)
    return out


def _shape_matrix(rows: list[dict], m: dict) -> dict:
    """Long rows (one per row x column) -> a transposed table: {"columns": [...], "rows": [...]}.

        map: {column: fund, row: statistic, value: value, row_type: kind}

    One table column per distinct `column` value and one table row per distinct `row` value, both in the
    order the query returns them; each row's `value` field is a list with one entry per column (None where the
    query has no value). The row's `row_type` picks its example row, and with it its number format.
    """
    col_f, row_f, val_f = m.get("column", "column"), m.get("row", "row"), m.get("value", "value")
    rt_f = m.get("row_type")
    cols: list = []
    order: list = []
    table: dict = {}
    kinds: dict = {}
    for r in rows:
        c, k = r.get(col_f), r.get(row_f)
        if c not in cols:
            cols.append(c)
        if k not in table:
            order.append(k)
            table[k] = {}
            kinds[k] = r.get(rt_f) if rt_f else None
        table[k][c] = r.get(val_f)
    out_rows = []
    for k in order:
        row: dict = {"cells": {row_f: k, val_f: [table[k].get(c) for c in cols]}}
        if kinds[k]:
            row["row_type"] = kinds[k]
        out_rows.append(row)
    return {"columns": [{col_f: c} for c in cols], "rows": out_rows}


def _shape_points(rows: list[dict], m: dict) -> dict:
    """Scatter / bubble charts from one row per point: series, x, y[, size] (names matched whatever their case, or
    wired with `map`: {series: FUND, x: RISK, y: RETURN, size: AUM}). No series column: one series."""
    col = lambda f: m.get(f, f)  # noqa: E731
    series: dict[str, list] = {}
    for r in rows:
        name = _col(r, col("series"))
        pt = [_col(r, col("x")), _col(r, col("y"))]
        size = _col(r, col("size"))
        if size is not None or "size" in m:
            pt.append(size)
        series.setdefault(str(name) if name is not None else m.get("name", "Series 1"), []).append(pt)
    return {"series": [{"name": n, "points": p} for n, p in series.items()]}


def _shape_steps(rows: list[dict], m: dict) -> list[dict]:
    """Waterfall steps from one row per bar: label, value, kind. Column names match whatever their case (Snowflake
    returns unquoted names upper-case); `map` renames, e.g. {label: STEP_NAME, value: AMOUNT, kind: STEP_KIND}."""
    out = []
    for r in rows:
        low = {str(k).lower(): v for k, v in r.items()}
        get = lambda f: r[m[f]] if f in m and m[f] in r else low.get(str(m.get(f, f)).lower())  # noqa: E731
        step = {"label": get("label"), "value": get("value")}
        if get("kind") is not None:
            step["kind"] = str(get("kind")).lower()
        out.append(step)
    return out


def _col(row: dict, name: str):
    """A column by name, whatever its case (Snowflake returns unquoted names upper-case)."""
    if name in row:
        return row[name]
    low = str(name).lower()
    return next((v for k, v in row.items() if str(k).lower() == low), None)


def _shape_chart(rows: list[dict], b: dict) -> dict:
    """Category charts. Default is by position: first column = categories, each other column a series named after
    it. `map` wires columns to the chart instead: {category: COL, series: {"Open": "OP", "Close": "CL"}} -- each
    series of the chart (by its name in the template) <- a query column; the series come out in the map's order."""
    styles = b.get("series_styles") or {}
    if not rows:
        return {"categories": [], "series": []}
    m = b.get("map") or {}
    if m.get("series"):
        cat = m.get("category") or next(iter(rows[0]))
        return {"categories": [_col(r, cat) for r in rows],
                "series": [{"name": name, "values": [_col(r, col) for r in rows], **({"style": styles[name]} if name in styles else {})}
                           for name, col in m["series"].items()]}
    pv = b.get("pivot")
    if pv:
        cats: list = []
        series: dict[str, dict] = {}
        for r in rows:
            c, s, v = r[pv["index"]], str(r[pv["columns"]]), r[pv["values"]]
            if c not in cats:
                cats.append(c)
            series.setdefault(s, {})[c] = v
        out_series = [{"name": s, "values": [vals.get(c) for c in cats], **({"style": styles[s]} if s in styles else {})} for s, vals in series.items()]
        return {"categories": cats, "series": out_series}
    cols = list(rows[0].keys())
    return {"categories": [r[cols[0]] for r in rows],
            "series": [{"name": c, "values": [r[c] for r in rows], **({"style": styles[c]} if c in styles else {})} for c in cols[1:]]}
