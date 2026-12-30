"""A client's settings beside the pages they decide.

A report's parameters (otpl/params.py) are the same for every client; their values aren't. For one client this lays out
each value a person can read (which portfolio, which benchmark, how often), where it comes from, the pages that use it,
and, when something other than what is on record was chosen, what that changes on each page. The same steps as the data
journey (otpl/pipeline.py), seen from the client. Reads the demo estate (otpl/estate.py); renders nothing.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import estate as E
from .params import SQL_PARAM, Param, choices, define, load_spec, plain, resolve_params


def _empty(v: Any) -> bool:
    if isinstance(v, list):
        return not any((r.get("row_type") or "detail") not in ("total", "subtotal") for r in v if isinstance(r, dict))
    return v in (None, "", {})


def _words(v: Any) -> str:
    if isinstance(v, (dt.date, dt.datetime)):
        return f"{v.day} {v:%B %Y}"
    return "" if v is None else str(v)


def _rule_of(field: str, fields: dict) -> str | None:
    """The data connection behind a page's field: `summary.income` is filled by `summary` unless it has its own."""
    while field:
        if field in fields:
            return field
        field = field.rpartition(".")[0]
    return None


def _reads(rule: dict) -> set[str]:
    return set(SQL_PARAM.findall(str(rule.get("query", "")))) | ({rule["param"]} if "param" in rule else set())


def _leaf(v: Any, path: str) -> Any:
    for k in path.split(".") if path else []:
        v = v.get(k) if isinstance(v, dict) else None
    return v


def difference(was: Any, now: Any) -> str | None:
    """What changed in one part of a page, in a few words; None when nothing did."""
    if was == now:
        return None
    if _empty(now):
        return "no data"
    if _empty(was):
        return "filled in"
    if isinstance(was, list) and isinstance(now, list):
        a, b = ([r for r in x if (r.get("row_type") or "detail") == "detail"] for x in (was, now))
        if len(a) != len(b):
            return f"{len(b)} row{'' if len(b) == 1 else 's'}, was {len(a)}"
        n = sum(x.get(k) != y.get(k) for x, y in zip(was, now) for k in {**x, **y})
        return f"{n} figure{'' if n == 1 else 's'}"
    return f"{_words(now)}, was {_words(was)}" if isinstance(now, str) else "1 figure"


class _Run:
    """One report's parameters and data connections, worked out for a client (each part once, only when asked)."""

    def __init__(self, spec: dict, params: dict, src: Any):
        self.fields, self.src = spec.get("fields") or {}, src
        self.values, trace = resolve_params(spec, params, {"workbook": src}, strict=False)
        self.trace = {t["name"]: t for t in trace}
        self._got: dict[str, Any] = {}

    def get(self, key: str) -> Any:
        from .data import _resolve

        if key not in self._got:
            try:
                self._got[key] = _resolve(key, self.fields[key], self.values, {"workbook": self.src}, [], None)
            except Exception:  # noqa: BLE001 - a parameter that couldn't be found, or a query without its table: no data
                self._got[key] = None
        return self._got[key]


def board(c: dict, slugs: list[str], before: dict | None = None) -> dict:
    """{settings: [...], reports: [{slug, name, cadence, settings: [...], pages: [...]}]} for one client.

    A setting: {key, name, label, by (client | report | run), value, shown, record, record_shown, options, leads_to}.
    A page: {id, title, uses: [setting names], changes: [{part, how}], missing: [parts], stays: [setting labels]}, where
    `changes` compare with the settings in `before` (none: what is on record);
    `stays` are settings the page shows figures of but doesn't follow, because our data has only one set of them."""
    from .inventory import REPORTS, bindings, pages

    src = E._tables()[0]
    shared: dict[str, dict] = {}
    out = []
    with E._LOCK:
        for spec in (r for r in REPORTS if r["slug"] in slugs):
            slug = spec["slug"]
            b = load_spec(bindings(slug))
            params = define(b)
            now, was, record = (_Run(b, E.run_params({**c, "settings": s or {}}, slug), src) for s in (c.get("settings"), before, None))
            up = _ancestors(params)
            asked = {n: p for n, p in params.items() if p.set_by}
            rows, used = [], set()
            for page in pages(slug):
                rules = {f: k for f in page["fields"] if (k := _rule_of(f, now.fields))}
                reads = {f: _reads(now.fields[k]) for f, k in rules.items()}
                uses = {a for r in reads.values() for n in r for a in up.get(n, ())}
                used |= uses
                changes, missing = [], []
                for f, k in rules.items():
                    rest = f[len(k) + 1:]
                    new = _leaf(now.get(k), rest)
                    if _empty(new):
                        missing.append(_part(f))
                    if any(now.values.get(n) != was.values.get(n) for n in reads[f]) and (how := difference(_leaf(was.get(k), rest), new)):
                        changes.append({"part": _part(f), "how": how})
                stays = [p.spec.get("label") or n for n, p in asked.items() if n in now.values and now.values.get(n) != record.values.get(n) and (col := (p.spec.get("choose_from") or {}).get("shows"))
                         and any(n not in reads[f] and re.search(rf"\b{re.escape(col)}\b", str(now.fields[k].get("query", ""))) for f, k in rules.items() if "query" in now.fields[k])]
                rows.append({"id": page["id"], "title": page["title"], "fixed": page["fixed"], "uses": [n for n in asked if n in uses],
                             "changes": changes, "missing": list(dict.fromkeys(missing)), "stays": stays})
            own = []
            for n, p in asked.items():
                if n not in used:
                    continue
                s = _setting(c, slug, n, p, params, up, used, now, record, src)
                if s["by"] == "report":
                    own.append(s)
                else:
                    shared.setdefault(n, s)
            out.append({"slug": slug, "name": spec["name"], "cadence": spec["cadence"], "settings": own, "pages": rows})
    rank = {"client": 0, "run": 1}
    return {"settings": sorted(shared.values(), key=lambda s: rank.get(s["by"], 2)), "reports": sorted(out, key=lambda r: slugs.index(r["slug"]))}


def _part(field: str) -> str:
    return field.replace("_", " ").replace(".", " ").replace("esg", "ESG")


def _ancestors(params: dict[str, Param]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}

    def of(n: str, seen: tuple = ()) -> set[str]:
        if n not in out and n in params and n not in seen:
            out[n] = {n}.union(*(of(d, (*seen, n)) for d in params[n].depends))
        return out.get(n, set())

    for n in params:
        of(n)
    return out


def _setting(c: dict, slug: str, n: str, p: Param, params: dict, up: dict, used: set, now: _Run, was: _Run, src: Any) -> dict:
    opts = choices(p, {"workbook": src})
    name_of = {str(o["value"]): o["label"] for o in opts}

    def shown(v: Any) -> str:
        if n == "portfolio_id":
            rows = src.run("SELECT name FROM portfolios WHERE portfolio_id = :v", {"v": v})
            return rows[0]["name"] if rows else str(v)
        return name_of.get(str(v), _words(v))

    value, record, by = now.values.get(n), was.values.get(n), p.set_by
    mine = shown(value)
    # what is worked out from it, unless that only says its name again; a date is said once, by the setting closest to the client
    leads = [{"label": q.spec.get("label") or m, "value": _words(now.values.get(m))} for m, q in params.items()
             if m != n and n in up[m] and not q.set_by and m in used and m in now.values and _words(now.values[m]) != mine and by != "run" and n != "portfolio_id"]
    return {"key": f"{slug}:{n}" if by == "report" else n, "name": n, "label": p.spec.get("label") or n, "by": by, "about": p.description,
            "value": plain(value), "shown": mine, "record": plain(record), "record_shown": shown(record) if record is not None else "",
            "options": opts if by != "run" else [], "leads_to": leads}
