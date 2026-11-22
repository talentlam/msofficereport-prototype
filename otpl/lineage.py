"""Where report fields come from in the data model: the source columns behind each SQL rule's output columns.

    sql_sources("SELECT h.security, SUM(h.mv) AS market_value FROM holdings h GROUP BY 1")
      -> {"security": ["holdings.security"], "market_value": ["holdings.mv"]}

    field_sources(manifest, bindings) -> {"holdings[].market_value": ["holdings.mv"], "client.name": ["clients.name"], ...}

Parsing is done with sqlglot (no database needed): aliases, table aliases, expressions (SUM(a) / b), CASE, UNION ALL
branches (sources are merged per output position) and CTEs / subqueries (followed back to their base tables).
Columns it can't attribute to a table are reported as `?.column`. Orchestration only; the engine never calls this.
"""
from __future__ import annotations

from typing import Any

import yaml

try:  # optional dependency: without it, SQL lineage is simply not suggested
    import sqlglot
    from sqlglot import exp
except ImportError:  # pragma: no cover
    sqlglot = None
    exp = None


def _select_outputs(sel, scopes: dict[str, dict[str, list[str]]]) -> list[tuple[str, list[str]]]:
    """[(output name, [source columns])] for one SELECT, resolving table aliases, CTEs and subqueries in `scopes`."""
    aliases: dict[str, str] = {}  # alias -> table name (or CTE/subquery name)
    local = dict(scopes)
    from_ = sel.args.get("from") or sel.args.get("from_")
    sources = ([from_.this] if from_ is not None else []) + [j.this for j in sel.args.get("joins") or []]
    for src in sources:
        if isinstance(src, exp.Table):
            aliases[src.alias_or_name] = src.name
        elif isinstance(src, exp.Subquery):
            inner = _query_outputs(src.this, local)
            local[src.alias_or_name] = dict(inner)
            aliases[src.alias_or_name] = src.alias_or_name
    tables = list(dict.fromkeys(aliases.values()))

    def col_sources(c) -> list[str]:
        t = aliases.get(c.table, c.table) if c.table else (tables[0] if len(tables) == 1 else "")
        if t in local:  # a CTE or subquery: follow it back to its base columns
            d = local[t]
            if c.name in d:
                return d[c.name]
            if "*" in d:  # SELECT * from a base table inside it
                return [s[:-1] + c.name for s in d["*"]]
            return [f"{t}.{c.name}"]
        return [f"{t or '?'}.{c.name}"]

    out = []
    for e in sel.expressions:
        if isinstance(e, exp.Star):
            for t in tables:
                if t in local:
                    out.extend(local[t].items())
                else:
                    out.append(("*", [f"{t}.*"]))
            continue
        name = e.alias_or_name
        srcs: list[str] = []
        for c in e.find_all(exp.Column):
            for s in col_sources(c):
                if s not in srcs:
                    srcs.append(s)
        out.append((name, srcs))
    return out


def _query_outputs(q, scopes: dict[str, dict[str, list[str]]]) -> list[tuple[str, list[str]]]:
    scopes = dict(scopes)
    with_ = q.args.get("with") or q.args.get("with_")
    if with_ is not None:
        for cte in with_.expressions:
            scopes[cte.alias_or_name] = dict(_query_outputs(cte.this, scopes))
    if isinstance(q, exp.Union):  # UNION [ALL]: names from the left branch, sources merged by position
        left, right = _query_outputs(q.left, scopes), _query_outputs(q.right, scopes)
        return [(n, list(dict.fromkeys(s + (right[i][1] if i < len(right) else [])))) for i, (n, s) in enumerate(left)]
    if isinstance(q, exp.Select):
        return _select_outputs(q, scopes)
    if isinstance(q, exp.Subquery):
        return _query_outputs(q.this, scopes)
    return []


def sql_sources(query: str) -> dict[str, list[str]]:
    """Output column -> source columns (`table.column`) of one SQL query. {} when it can't be parsed."""
    if sqlglot is None or not (query or "").strip():
        return {}
    try:
        tree = sqlglot.parse_one(query, read="duckdb")
    except Exception:  # noqa: BLE001 - lineage is a suggestion; a query we can't parse just has none
        return {}
    return {name: [s for s in srcs if not s.endswith(".*")] for name, srcs in _query_outputs(tree, {}) if name and name != "*"}


def field_sources(manifest, bindings: str | dict | None) -> dict[str, list[str]]:
    """Report field (contract path, columns as `slot[].column`) -> data model columns, from the SQL rules."""
    spec = (yaml.safe_load(bindings) or {}) if isinstance(bindings, str) else (bindings or {})
    fields: dict[str, Any] = (spec or {}).get("fields") or {}
    out: dict[str, list[str]] = {}

    def add(path: str, srcs: list[str]) -> None:
        if srcs:
            out[path] = list(dict.fromkeys(out.get(path, []) + srcs))

    for key, b in fields.items():
        if not isinstance(b, dict) or "query" not in b:
            continue
        cols = sql_sources(str(b["query"]))
        allsrc = list(dict.fromkeys(s for v in cols.values() for s in v))
        shape = b.get("shape", "rows")
        m = b.get("map") or {}
        if shape in ("value",):
            add(key, next(iter(cols.values()), []))
        elif shape == "row":  # one row: each column is a sub-field (client -> client.name)
            for c, srcs in cols.items():
                add(f"{key}.{c}", srcs)
            add(key, allsrc)
        elif shape == "table":
            cells = m.get("cells") or {}
            rt = m.get("row_type")
            rt_col = rt if isinstance(rt, str) else (rt or {}).get("from")
            for field, col in (cells.items() if cells else ((c, c) for c in cols if c != rt_col)):
                add(f"{key}[].{field}", cols.get(col, []))
            add(key, allsrc)
        else:  # chart, matrix, rows: the component as a whole
            add(key, allsrc)
    return out
