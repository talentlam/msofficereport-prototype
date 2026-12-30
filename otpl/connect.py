"""Connecting a page of a client's own file to our data, for inserts (otpl/inserts.py).

Each thing on the page that can change is a *part*: a table, a chart, a text box or a picture. Someone decides each one:

- ``use: "data"``   filled from `link`: ``{source, columns: {their column: our column | None}, where?, total?, first?}``, `total` being the
  columns their total row shows, `first` how many rows they show ("ten largest")
- ``use: "stays"``  it never changes, so what is typed stays
- ``use: "off"``    it comes off the page (a "Quarter ended …" line our footer already has, say)

A page is ready when every part is decided; a link that is only our guess (`guess`) isn't a decision. `link` holds names only: the query is written here, never sent in, and runs
like every other data connection (otpl/data.py). `source` is ``table:<name>`` (rows of a table of ours), ``field:<name>``
(what already fills a part of our reports, its worked-out columns and totals included) or ``text:<key>`` (a commentary).

Pure: the rows come from the caller."""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import text as T
from .compare import concept, words

_NUM = re.compile(r"^\(?[-+−]?\s*([$€£¥])?\s*[-+−]?\s*([\d,]*\.?\d+)\s*(k|m|bn|b)?\s*(%)?\)?$", re.I)
_SCALE = {"": 1, "k": 1e3, "m": 1e6, "b": 1e9, "bn": 1e9}
_CODE = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}
_DATES = [("%Y-%m-%d",) * 2, ("%d %b %Y",) * 2, ("%d %B %Y",) * 2, ("%b %d, %Y",) * 2, ("%B %d, %Y",) * 2, ("%b %Y",) * 2, ("%B %Y",) * 2]
_BLANK = {"", "-", "–", "—", "n/a", "N/A"}


# ------------------------------------------------------------------ what is typed on the page
def number(typed: str) -> float | None:
    """What a typed figure is worth: "$20.1m", "(1,200)", "47.6%"."""
    m = _NUM.match(typed.strip())
    if not m:
        return None
    v = float(m[2].replace(",", "")) * _SCALE[(m[3] or "").lower()] / (100 if m[4] else 1)
    return -v if re.search(r"[-−(]", typed) else v


def format_of(cells: list[str]) -> str | None:
    """The formatter that writes values the way these were typed. Thousands and millions are written out in full."""
    cells = [c.strip() for c in cells if c.strip() not in _BLANK]
    if not cells:
        return None
    ms = [_NUM.match(c) for c in cells]
    if all(ms):
        places = max(len(m[2].partition(".")[2]) for m in ms)  # type: ignore[index]
        if all(m[4] for m in ms):  # type: ignore[index]
            return f"{'signed_pct' if any(c.startswith('+') for c in cells) else 'pct'}:{places}"
        sym = next((m[1] for m in ms if m[1]), None)  # type: ignore[index]
        if sym:
            return f"currency:{_CODE[sym]}"
        if all(re.fullmatch(r"(19|20)\d\d", c) for c in cells):
            return None  # a year
        return f"number:{places}"
    for read, write in _DATES:
        if all(_is(c, read) for c in cells):
            return f"date:{write}"
    if all(re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", c) for c in cells):
        firsts, seconds = zip(*(map(int, c.split("/")[:2]) for c in cells))
        if max(firsts) > 12 >= max(seconds):
            return "date:%d/%m/%Y"
        if max(seconds) > 12 >= max(firsts):
            return "date:%m/%d/%Y"
        return "date:%d %b %Y"  # 01/02/2024 can be read two ways: write the month out
    return None


def _is(s: str, fmt: str) -> bool:
    try:
        dt.datetime.strptime(s, fmt)
        return True
    except ValueError:
        return False


def total_in(cells: dict, columns: list[str]) -> str | None:
    """The column where a row says it is the total: the first one with anything in it ("", "Top 10 total", ...)."""
    c = next((c for c in columns if str(cells.get(c) or "").strip()), None)
    return c if c and "total" in str(cells[c]).lower() else None


def _total(rows: list[dict], columns: list[str]) -> dict | None:
    """Their own total row: its words and the column they are in, and the columns that really add up to it. {label, column (when not the first), adds, row_type}"""
    k = next((i for i in range(len(rows) - 1, 0, -1) if total_in(rows[i]["cells"], columns)), None)
    if k is None:
        return None
    says = total_in(rows[k]["cells"], columns)
    adds = []
    for c in (c for c in columns if c != says):
        want = number(rows[k]["cells"].get(c, ""))
        got = [number(r["cells"].get(c, "")) for r in rows[:k]]
        if want is not None and got and None not in got and abs(sum(got) - want) <= max(abs(want) * .02, 1e-9):  # type: ignore[arg-type]
            adds.append(c)
    return {"label": rows[k]["cells"][says], **({"column": says} if says != columns[0] else {}), "adds": adds, "row_type": rows[k]["row_type"]}


def parts_of(deck: bytes, title: str, key: str) -> list[dict[str, Any]]:
    """The parts of a one-page deck that can change: {id, kind, name, columns: [{name, label, typed}], total, slot, use, link}.
    Without a `slot` it can't be filled (a picture, a grouped or unusual shape): it stays as it is or comes off."""
    import io

    from pptx import Presentation

    from .analyze import analyze

    a = analyze(deck, "insert")
    slots = {s["locator"]["shape_id"]: s for s in a["manifest"]["slots"]}
    page = Presentation(io.BytesIO(deck)).slides[0]
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for sh in page.shapes:
        kind = _kind(sh, title)
        if not kind:
            continue
        slot = slots.get(sh.shape_id)
        seen[kind] = seen.get(kind, 0) + 1
        part: dict[str, Any] = {"id": f"{key}_{kind}{seen[kind]}", "shape_id": sh.shape_id, "kind": kind, "columns": [], "total": None, "slot": None, "use": None, "link": None}
        name = {"table": "Table", "chart": "Chart", "picture": "Picture", "text": "Text", "group": "Grouped shapes"}[kind]
        if d := described(sh, slot):
            part.update(d)
        elif kind == "text":
            typed = " ".join(sh.text_frame.text.split())
            name = f"Text “{typed[:60]}{'…' if len(typed) > 60 else ''}”"
            part["slot"] = {"type": "rich_text", "locator": {"slide_id": page.slide_id, "shape_id": sh.shape_id, "shape_name": sh.name}, "sample": sh.text_frame.text}
        if part["slot"]:
            part["slot"] = {**part["slot"], "id": part["id"], "description": f"{title}: {name.lower() if kind != 'text' else 'text'}"}
        part["name"] = name
        out.append(part)
    for p in out:
        if seen[p["kind"]] > 1 and p["kind"] != "text":
            p["name"] += f" {p['id'].rsplit(p['kind'], 1)[1]}"
    return out


def described(sh, slot: dict | None) -> dict[str, Any] | None:
    """A table or chart as a part: {columns, total, slot}, the slot with the formats its cells were typed in. None when
    there is nothing typed to go by."""
    if slot and slot["type"] == "table" and slot.get("sample") and not slot.get("repeat_columns"):
        rows = slot["sample"]["rows"]
        body = body_rows(slot)
        labels = [" ".join(c.text.split()) for c in sh.table.rows[slot["header_rows"] - 1].cells] if slot["header_rows"] else []
        return {"total": _total(rows, slot["columns"]),
                "columns": [{"name": c, "label": (labels[i] if i < len(labels) else "") or c, "typed": body[0]["cells"].get(c, "")} for i, c in enumerate(slot["columns"])],
                "slot": {**slot, "column_formats": {c: f for c in slot["columns"] if (f := format_of([r["cells"].get(c, "") for r in body]))}}}
    if slot and slot["type"] == "chart" and slot.get("chart_kind") == "category" and (slot.get("sample") or {}).get("series"):
        s = slot["sample"]
        return {"total": None, "slot": slot, "columns": [{"name": "category", "label": "Labels", "typed": str((s["categories"] or [""])[0])},
                                                          *({"name": x["name"], "label": x["name"], "typed": str((x["values"] or [""])[0])} for x in s["series"])]}
    return None


def body_rows(slot: dict) -> list[dict]:
    """The typed rows of a table without its total."""
    rows = slot["sample"]["rows"]
    return [r for r in rows if r["row_type"] == "detail" and not total_in(r["cells"], slot["columns"])] or rows


def _kind(sh, title: str) -> str | None:
    if getattr(sh, "has_table", False) and sh.has_table:
        return "table"
    if getattr(sh, "has_chart", False) and sh.has_chart:
        return "chart"
    if sh.shape_type is not None and sh.shape_type == 6:
        return "group"
    if sh._element.tag.endswith("}pic"):
        return "picture"
    t = " ".join(sh.text_frame.text.split()) if getattr(sh, "has_text_frame", False) and sh.has_text_frame else ""
    if t and t != " ".join(title.split()) and (len(t) > 60 or re.search(r"\d", t)):  # a heading or a label isn't data
        return "text"
    return None


# ------------------------------------------------------------------ decided or not
def settled(p: dict) -> bool:
    if p.get("use") in ("stays", "off"):
        return True
    link = p.get("link") or {}
    if p.get("use") != "data" or not p.get("slot") or not link.get("source") or link.get("guess"):  # a guess waits for someone to look at it
        return False
    cols = link.get("columns") or {}
    return p["kind"] == "text" or (all(c["name"] in cols for c in p["columns"]) and any(cols.values()))


def ready(ins: dict) -> bool:
    """Nothing on the page still shows a typed value nobody decided about."""
    return all(settled(p) for p in ins["parts"]) if ins.get("parts") else bool(ins.get("ready"))


def linked(ins: dict) -> list[dict]:
    return [p for p in ins.get("parts") or [] if p.get("use") == "data" and settled(p)]


# ------------------------------------------------------------------ the values
def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _s(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _filled(part: dict, link: dict, base: str, col, order: str, is_total: str | None) -> dict:
    """The query that fills a part from the rows of `base` (a WITH list ending in d, in the order of its "_n").
    `col`: our column's name in d. Every column of theirs is there, NULL where it is left blank: a column the data
    doesn't mention would keep what was typed. `is_total`: which rows of d are our own total row."""
    where, cols = link.get("where") or {}, {c["name"]: (link.get("columns") or {}).get(c["name"]) for c in part["columns"]}
    only = [f"CAST({_q(col(where['column']))} AS VARCHAR) = {_s(where['value'])}"] if where else []
    total = part.get("total") if link.get("total") and part["kind"] == "table" else None
    first = (total or {}).get("column") or part["columns"][0]["name"]  # where the total row says so
    if is_total and (where or not total):  # their page has no total row, or ours is over other rows
        only.append(f"NOT ({is_total})")
        is_total = None
    limit = f" LIMIT {int(link['first'])}" if link.get("first") else ""
    cond = f" WHERE {' AND '.join(only)}" if only else ""
    val = {k: _q(col(v)) if v else "NULL" for k, v in cols.items()}
    if not total:
        kind = "'detail' AS row_type, " if part["kind"] == "table" else ""
        return {"query": f"{base} SELECT {kind}{', '.join(f'{v} AS {_q(k)}' for k, v in val.items())} FROM d{cond} ORDER BY {order}{limit}", "shape": "rows"}
    val[first] = f"CAST({val[first]} AS VARCHAR)"  # the total's label goes in this column
    if is_total:
        cells = [f"CASE WHEN {is_total} THEN {_s(total['label']) if k == first else v if k in link['total'] else 'NULL'} ELSE {v} END AS {_q(k)}" for k, v in val.items()]
        return {"query": f"{base} SELECT CASE WHEN {is_total} THEN {_s(total['row_type'])} ELSE 'detail' END AS row_type, {', '.join(cells)} FROM d{cond} ORDER BY {order}", "shape": "rows"}
    sums = [_s(total["label"]) if k == first else f"SUM({v})" if k in link["total"] and v != "NULL" else "NULL" for k, v in val.items()]
    return {"query": f"{base}, r AS (SELECT 'detail' AS row_type, {', '.join(f'{v} AS {_q(k)}' for k, v in val.items())}, {order} AS \"_o\" FROM d{cond}"
                     f" UNION ALL SELECT {_s(total['row_type'])}, {', '.join(sums)}, 1000000000 FROM d{cond} HAVING COUNT(*) > 0)"
                     f" SELECT row_type, {', '.join(map(_q, val))} FROM r ORDER BY \"_o\"", "shape": "rows"}


def _used(link: dict) -> list[str]:
    return [*(v for v in (link.get("columns") or {}).values() if v), *([link["where"]["column"]] if link.get("where") else [])]


def rule(part: dict, link: dict, has: list[str]) -> dict:
    """The data connection of a part filled from one of our tables (`has`: the table's columns), as otpl/data.py runs it."""
    if link["source"].startswith("text:"):
        return {"query": f"SELECT text FROM commentary WHERE portfolio_id = :portfolio_id AND key = {_s(link['source'][5:])}", "shape": "value"}
    table = link["source"].partition(":")[2]
    if unknown := [v for v in _used(link) if v not in has]:
        raise ValueError(f"{table} has no column {', '.join(unknown)}")
    order = next((f"ORDER BY {_q(c)}" for c in ("sort", "rank") if c in has), "")
    base = f"WITH d AS (SELECT *, ROW_NUMBER() OVER ({order}) AS \"_n\" FROM {_q(table)} WHERE {theirs(has)})"
    return _filled(part, link, base, lambda c: c, '"_n"', None)


def theirs(has: list[str]) -> str:
    """The rows of a table that are this client's; where it holds several benchmarks, only those of theirs."""
    return "portfolio_id = :portfolio_id" + (" AND (benchmark_id IS NULL OR benchmark_id = :benchmark_id)" if "benchmark_id" in has else "")


def usable(field: dict) -> bool:
    """Whether another part can be filled from what fills this one: rows with one column per value."""
    return "query" in field and field.get("shape", "rows") in ("rows", "table", "chart")


def field_rule(part: dict, link: dict, field: dict, has: list[str]) -> dict:
    """The same from a data connection our reports already have (`has`: the columns it shows): their query, with only
    the names, the rows and the total row changed to suit this page."""
    if not usable(field):
        raise ValueError(f"{link['source'].partition(':')[2]} can't fill another page")
    if unknown := [v for v in _used(link) if v not in has]:
        raise ValueError(f"{link['source'].partition(':')[2]} has no column {', '.join(unknown)}")
    m, query = field.get("map") or {}, field["query"]
    if field.get("shape") == "chart":
        if p := field.get("pivot"):
            series = ", ".join(f"MAX(CASE WHEN CAST({_q(p['columns'])} AS VARCHAR) = {_s(c)} THEN {_q(p['values'])} END) AS {_q(c)}" for c in dict.fromkeys(_used(link)) if c != "category")
            base = f"WITH o AS (SELECT *, ROW_NUMBER() OVER () AS \"_n\" FROM ({query}) AS q), d AS (SELECT {_q(p['index'])} AS category{', ' + series if series else ''}, MIN(\"_n\") AS \"_n\" FROM o GROUP BY {_q(p['index'])})"
        else:  # its first column is the labels
            base = f"WITH d AS (SELECT *, ROW_NUMBER() OVER () AS \"_n\" FROM ({query}) AS q(category))"
        return _filled(part, link, base, lambda c: c, '"_n"', None)
    cells = {**((m.get("group_header") or {}).get("cells") or {}), **((m.get("cells_by_type") or {}).get("detail") or {}), **(m.get("cells") or {})}
    kind = m.get("row_type") if isinstance(m.get("row_type"), str) else None
    keep = f" WHERE {_q(kind)} IN ('detail', 'total')" if kind else ""
    base = f"WITH d AS (SELECT * FROM (SELECT *, ROW_NUMBER() OVER () AS \"_n\" FROM ({query}) AS q) AS o{keep})"
    return _filled(part, link, base, lambda c: cells.get(c, c), '"_n"', f"{_q(kind)} = 'total'" if kind else None)


def every_cell(part: dict, value: Any) -> Any:
    """Every cell said, empty ones too: a cell the data doesn't mention keeps what was typed in it."""
    return [{**{c["name"]: None for c in part["columns"]}, **r} for r in value] if isinstance(value, list) else value


# ------------------------------------------------------------------ help with choosing
def columns_of(rows: list[dict]) -> list[str]:
    return list(dict.fromkeys(k for r in rows for k in r if k != "row_type"))


def match(part: dict, title: str, source: dict) -> dict[str, str]:
    """{their column: ours} for the columns that say the same."""
    out: dict[str, str] = {}
    have = {}
    for c in source["columns"]:
        have.setdefault(concept(c), c)
    for c in part["columns"]:
        same = have.get(concept(c["label"]))
        if same and same not in out.values():
            out[c["name"]] = same
    if part["kind"] == "chart" and "category" not in out and source["columns"] and len(out) > 0:
        left = next((c for c in source["columns"] if c not in out.values()), None)
        if left:
            out = {"category": "category" if "category" in source["columns"] else left, **out}
    return out


def totals(part: dict, source: dict) -> list[str]:
    """The columns to show in their total row, to start with: those our own total has, or those that add up on their page."""
    if not part.get("total"):
        return []
    has = source.get("total")
    first = part["total"].get("column") or part["columns"][0]["name"]
    return [k for k, v in match(part, "", source).items() if k != first and (v in has if has else k in part["total"]["adds"])]


def ranked(part: dict, title: str, sources: list[dict]) -> list[dict]:
    """The sources with how well each fits (`fit`, 0 to 1), best first. More than half the columns, or the same subject, is a guess worth making."""
    about = words(title)
    out = []
    for s in sources:
        if (part["kind"] == "text") != s["id"].startswith("text:"):
            continue
        near = len(about & words(s["name"])) / max(len(about), 1)
        cols = len(match(part, title, s)) / max(len(part["columns"]), 1) if part["kind"] != "text" else 0
        out.append({**s, "fit": round(near if part["kind"] == "text" else cols * .85 + near * .15 if cols else 0, 3)})
    return sorted(out, key=lambda s: (-s["fit"], s["name"]))


def suggested(part: dict, title: str, sources: list[dict]) -> dict | None:
    best = next(iter(ranked(part, title, sources)), None)
    if not best or best["fit"] < (.5 if part["kind"] != "text" else .01):
        return None
    return {"source": best["id"], "columns": match(part, title, best) if part["kind"] != "text" else {}, "total": totals(part, best), "guess": True}


def check(part: dict, value: Any) -> tuple[dict[str, str], list[str]]:
    """(the first value of each column as the page will show it, what is wrong with the choice)."""
    if part["kind"] == "text":
        return {"text": str(value or "")[:160]}, []
    rows = value or []
    formats = part["slot"].get("column_formats") or {}
    shows, wrong = {}, []
    for c in part["columns"]:
        k = c["name"]
        vals = [r[k] for r in rows if r.get(k) is not None]
        if not vals:
            continue
        if part["kind"] == "chart":
            shows[k] = str(vals[0])
            if k != "category" and not all(isinstance(v, (int, float)) for v in vals):
                wrong.append(f"{c['label']} needs numbers, and this column has “{next(v for v in vals if not isinstance(v, (int, float)))}”")
            continue
        fl = T.parse_filters("|" + formats[k]) if formats.get(k) else []
        own = [v for r in rows if (v := r.get(k)) is not None and not ("total" in str(v).lower() and k == ((part.get("total") or {}).get("column") or part["columns"][0]["name"]))]
        for v in own:
            try:
                shown = T.apply_filters(v, fl)
            except (ValueError, TypeError):
                wrong.append(f"{c['label']} shows {'dates' if formats[k].startswith('date') else 'numbers'} on their page, and this column has “{v}”")
                break
            shows.setdefault(k, shown)
    return shows, wrong
