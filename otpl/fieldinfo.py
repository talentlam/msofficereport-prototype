"""Field metadata: what each data field is for, its type, how to send it, an example, and what depends on it.

Suggested from the template on every call (`suggest`), so suggestions never go stale; what a person writes or
confirms is stored in `manifest.fields` and wins (`effective`). Keys are contract paths: `client.name`, `holdings`,
table columns as `holdings[].weight`, fields of repeated slides as `funds[].fund_name`.
Pure functions over the manifest (and optionally a payload for examples): no I/O.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from .models import ChartSlot, ImageSlot, Manifest, TableSlot, TextSlot, TocSlot

HOW_TO_SEND = {
    "text": "a string",
    "number": "a number (not a string); the template rounds and formats it",
    "currency": "a number in the report currency, unrounded (1234567.8, not \"$1.2m\"); the template formats it",
    "percent": "a ratio: 0.123 for 12.3% (not 12.3, not \"12.3%\")",
    "date": "an ISO date string: \"2026-09-30\"",
    "boolean": "true or false",
    "rich_text": "a string with light Markdown (**bold**, *italic*, [links](https://…), \"- \" bullets), or a list of runs",
    "table": "a table: a list of rows, each row an object whose keys are the columns (what SELECT returns; a spreadsheet's rows); row_type optional",
    "chart": "a table: one row per category with one column per series (or category, series, value); scatter: series, x, y[, size]; waterfall: label, value, kind",
    "image": "a data: URI or base64 PNG/JPEG, or {\"data_uri\", \"fit\"}",
    "list": "a list with one object per repeated slide",
}
FMT_TYPE = {"currency": "currency", "pct": "percent", "signed_pct": "percent", "arrow": "percent", "number": "number",
            "date": "date"}
NAME_HINTS = [  # (pattern on the last path segment, type)
    (r"(^|_)(date|as_of|period_end|period_start|day)($|_)", "date"),
    (r"(pct|percent|rate|weight|share|ratio|return|yield|growth|change|delta)", "percent"),
    (r"(amount|value|price|cost|revenue|income|fee|aum|nav|cash|total|balance|market_value|mv)", "currency"),
    (r"(count|number|num|qty|quantity|units|users|duration|rank|score)", "number"),
    (r"^(is|has)_", "boolean"),
]


ACRONYMS = {"qtd": "QTD", "ytd": "YTD", "mtd": "MTD", "itd": "ITD", "aum": "AUM", "nav": "NAV", "id": "ID", "url": "URL",
            "pct": "%", "fx": "FX", "esg": "ESG", "kpi": "KPI", "usd": "USD", "eur": "EUR", "gbp": "GBP"}


def humanize(path: str) -> str:
    """client.name -> "Client name", summary.qtd_return -> "Summary QTD return", holdings[].weight -> "Weight"."""
    parts = [p for p in re.split(r"[.\[\]]+", path) if p and p != "item"]
    words = " ".join(parts).replace("_", " ").split()
    out = [ACRONYMS.get(w.lower(), w.lower()) for w in words]
    if out and out[0] == out[0].lower():
        out[0] = out[0].capitalize()
    return " ".join(out)


def _type_of(path: str, fmt: str | None) -> str:
    base = (fmt or "").split("|")[0].split(":")[0].strip()
    if base in FMT_TYPE:
        return FMT_TYPE[base]
    last = path.split(".")[-1].lower()
    for pat, t in NAME_HINTS:
        if re.search(pat, last):
            return t
    return "text"


def _get(obj: Any, path: str) -> Any:
    for k in path.split("."):
        if not isinstance(obj, dict) or k not in obj:
            return None
        obj = obj[k]
    return obj


def _trim(v: Any, rows: int = 2) -> Any:
    """A short example: tables and charts cut to a couple of rows, long text cut."""
    if isinstance(v, dict) and isinstance(v.get("rows"), list):
        out = {**v, "rows": v["rows"][:rows]}
        if isinstance(v.get("columns"), list):
            out["columns"] = v["columns"][:3]
        return out
    if isinstance(v, dict) and isinstance(v.get("series"), list):
        cats = (v.get("categories") or [])[:4]
        return {**v, "categories": cats, "series": [{**s, "values": (s.get("values") or [])[:4]} if isinstance(s, dict) else s for s in v["series"][:2]]}
    if isinstance(v, list):  # a table (rows) or a repeated list: the first few
        return [_trim(x) for x in v[:rows if v and isinstance(v[0], dict) and all(not isinstance(x, (dict, list)) for x in v[0].values()) else 1]]
    if isinstance(v, str) and len(v) > 160:
        return v[:160] + "…"
    return v


def _names(xs: list, n: int = 3) -> str:
    xs = [str(x) for x in xs if x is not None]
    return ", ".join(xs) if len(xs) <= n + 1 else ", ".join(xs[:n]) + f", … ({len(xs)} in all)"


def chart_description(slot, human: str) -> str:
    """What the chart needs, in words, from its own data: '4 categories (Category 1, …) x 3 series (Series 1, …)'."""
    sm = slot.sample or {}
    if slot.chart_kind == "waterfall":
        rows = sm.get("rows") or []
        return f"{human if 'waterfall' in human.lower() else human + ' waterfall'}: one row per bar ({_names([r.get('label') for r in rows])}) with label, value and kind (start / change / total)"
    if slot.chart_kind in ("xy", "bubble"):
        ser = sm.get("series") or []
        what = "x, y and size" if slot.chart_kind == "bubble" else "x and y"
        kind = "bubble" if slot.chart_kind == "bubble" else "scatter"
        return f"{human if kind in human.lower() else human + ' ' + kind} chart: {len(ser)} series ({_names([x.get('name') for x in ser])}), one point per row with {what}"
    cats, ser = sm.get("categories") or [], sm.get("series") or []
    if not cats and not ser:
        return f"{human} chart: categories along the axis and one series per line/bar group"
    return (f"{human} chart: {len(cats)} categories ({_names(cats)}) x {len(ser)} series ({_names([x.get('name') for x in ser])}); "
            "one number per category and series")


def _slot_description(slot, human: str) -> str:
    noun = {"table": "table", "chart": "chart", "image": "picture"}.get(slot.type, "")
    if noun and human.lower().endswith(noun):
        human = human[: -len(noun)].strip() or human
    if isinstance(slot, TableSlot):
        cols = ", ".join(" ".join(ACRONYMS.get(w, w) for w in c.split("_")) for c in slot.columns[:8]) + ("…" if len(slot.columns) > 8 else "")
        kinds = [k for k in slot.row_types if k != "detail"]
        rc = slot.repeat_columns
        s = f"{human} table: one row per line of data with {cols}"
        if kinds:
            s += f"; {', '.join(kinds)} rows marked with row_type"
        if rc is not None:
            s += f"; one column per entry in \"columns\" ({', '.join(rc.fields) or 'name'})"
        return s
    if isinstance(slot, ChartSlot):
        return chart_description(slot, human)
    if isinstance(slot, ImageSlot):
        return f"{human} picture"
    if isinstance(slot, TextSlot):
        return f"{human} paragraph" + (" (formatted text)" if slot.type == "rich_text" else "")
    return human


def suggest(m: Manifest, payload: dict | None = None) -> dict[str, dict]:
    """Suggested metadata for every field of the contract (and every table column)."""
    from .contract import _sample_scalar, _sample_slot, contract_summary, repeat_slide_ids

    out: dict[str, dict] = {}
    summary = contract_summary(m)
    repeats = repeat_slide_ids(m)
    for path, info in summary.items():
        kind = info["kind"]
        human = humanize(path)
        if kind == "scalar":
            t = _type_of(path, m.token_formats.get(path))
            real = _get(payload, path) if payload and not path.startswith("item.") else None
            out[path] = {"description": human, "type": t,
                         "example": real if real is not None else _sample_scalar(path, m.token_formats.get(path))}
        elif kind == "list":
            out[path] = {"description": f"{humanize(path.rstrip('[]'))}: one entry per repeated slide", "type": "list", "example": None}
    for slot in m.slots:
        if isinstance(slot, TocSlot) or slot.id == m.shared_slot:
            continue
        key = f"{repeats[slot.locator.slide_id]}[].{slot.id}" if slot.locator.slide_id in repeats else slot.id
        human = humanize(slot.id)
        t = {"table": "table", "chart": "chart", "image": "image", "rich_text": "rich_text", "text": "text"}.get(slot.type, "text")
        real = payload.get(slot.id) if isinstance(payload, dict) and slot.locator.slide_id not in repeats else None
        from .flat import chart_to_flat, table_to_flat, table_to_internal

        flat = (table_to_flat if isinstance(slot, TableSlot) else chart_to_flat if isinstance(slot, ChartSlot) else (lambda _s, x: x))
        out[key] = {"description": slot.description or _slot_description(slot, human), "type": t,
                    "example": _trim(flat(slot, copy.deepcopy(real) if real is not None else _sample_slot(slot)))}
        if isinstance(slot, TableSlot):
            real_t = table_to_internal(slot, real) if isinstance(real, list) else real
            rows = (real_t or {}).get("rows") if isinstance(real_t, dict) else None
            for c in [*slot.columns, *slot.fields]:
                fmt = slot.column_formats.get(c)
                ex = next((r.get("cells", r).get(c) for r in rows or [] if isinstance(r, dict) and isinstance(r.get("cells", r), dict)
                           and r.get("cells", r).get(c) not in (None, "")), None)
                out[f"{key}[].{c}"] = {"description": f"{humanize(c)}, a column of the {humanize(slot.id).lower()} table", "type": _type_of(c, fmt),
                                       "example": ex if ex is not None else _sample_scalar(c, fmt)}
    return out


def effective(m: Manifest, payload: dict | None = None, bindings: str | dict | None = None) -> dict[str, dict]:
    """Suggestions overlaid with what people wrote: {path: {description, type, example, notes, reviewed, how,
    suggested: [names of values still suggested]}}."""
    from .lineage import field_sources

    sources = field_sources(m, bindings) if bindings else {}
    out = {}
    for path, sug in suggest(m, payload).items():
        if sources.get(path):
            sug = {**sug, "source": sources[path]}
        stored = m.fields.get(path)
        mine = stored.model_dump(exclude_none=True) if stored else {}
        merged = {**sug, **{k: v for k, v in mine.items() if v not in (None, "")}}
        merged["reviewed"] = bool(mine.get("reviewed"))
        merged["suggested"] = [k for k in ("description", "type", "example", "source")
                               if mine.get(k) in (None, "", []) and (k != "source" or sug.get("source"))]
        merged["how"] = HOW_TO_SEND.get(merged.get("type") or "text", "")
        out[path] = merged
    return out


def rename(fields: dict, old: str, new: str) -> dict:
    """Move metadata when a field or slot is renamed (its columns follow)."""
    out = {}
    for k, v in fields.items():
        if k == old:
            out[new] = v
        elif k.startswith(f"{old}[]."):
            out[new + k[len(old):]] = v
        else:
            out[k] = v
    return out
