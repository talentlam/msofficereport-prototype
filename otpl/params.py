"""The parameter step: before any SQL runs, turn what the run was configured with into every parameter it needs.

Three kinds, defined under `params:` in the SQL bindings (YAML):

    params:
      portfolio_id: GBP                                   # configured; a bare value is its example
      as_of:     {input: date, example: 2026-09-30}       # configured by the run (config screen, scheduler)
      frequency: {input: [monthly, quarterly, annual], example: quarterly}
      benchmark_id:                                       # looked up at run time
        lookup: {table: portfolio_benchmarks, match: {portfolio_id: portfolio_id}, in_force_on: as_of,
                    column: benchmark_id}
      start_date: {formula: "PRIOR_PERIOD_END(as_of, frequency)"}    # computed (otpl/formula.py)

    fields:
      period.start: {param: start_date}                  # a parameter shown in the report

They are worked out in dependency order (a lookup may use a computed value and the other way round); a loop is
refused. Every value is recorded in a trace (what, which kind, from what), which the Parameters page shows and
each run keeps. SQL reads parameters as `:name`; the report only sees those that a `fields:` rule names.

Configured values come from the run; when the run doesn't give one, the `example` is used and the trace says so.
The run may not set a looked-up or computed parameter: those are owned by their rule. The exception is a lookup with
`choose_from: {table, value, label}`: the lookup gives what is on record, and a run for a client may choose another
(the choice wins; the trace says so). Two optional keys say how a parameter reads to people: `label`, and `set_by`
(client: the same in all their reports; report: per client and report; run: the schedule).

This module is outside the pure engine: lookups query a data source. Formulas themselves are pure.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import yaml

from . import formula as fx

NAME = re.compile(r"^[A-Za-z_]\w*$")
SQL_PARAM = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
INPUT_TYPES = ("text", "date", "number", "bool")
KIND_LABEL = {"configured": "configured", "looked_up": "looked up", "computed": "computed"}


class ParamError(ValueError):
    """A parameter that can't be defined or worked out; the message names it."""


@dataclass
class Param:
    name: str
    kind: str  # configured | looked_up | computed
    spec: dict
    depends: list[str] = field(default_factory=list)
    description: str = ""
    formula: fx.Formula | None = None
    sql: str | None = None
    error: str | None = None  # a definition problem, found before anything runs

    @property
    def set_by(self) -> str | None:
        """Who decides it: client, report (one client's copy of one report) or run. None: worked out by its rule."""
        return self.spec.get("set_by") or ("run" if self.kind == "configured" else "client" if "choose_from" in self.spec else None)

    @property
    def how(self) -> str:
        if self.kind == "computed":
            return str(self.spec.get("formula", ""))
        if self.kind == "looked_up":
            lk = self.spec.get("lookup") or {}
            if "api" in lk:
                return f"API {lk['api']}"
            if "table" in lk:  # in words; the SQL it runs is in `sql`
                match = " and ".join(f"{c} = {p}" for c, p in (lk.get("match") or {}).items())
                on = lk.get("in_force_on", lk.get("on", lk.get(True)))
                return f"{lk.get('column')} from {lk.get('table')} where {match}" + (f", in force on {on}" if on else "")
            return self.sql or ""
        t = self.spec.get("input", "text")
        return f"choice of {', '.join(map(str, t))}" if isinstance(t, list) else t


def load_spec(bindings: str | dict | None) -> dict:
    spec = (yaml.safe_load(bindings) or {}) if isinstance(bindings, str) else (bindings or {})
    if not isinstance(spec, dict):
        raise ParamError("the bindings must be a YAML mapping (params, fields, ...)")
    return spec


# ------------------------------------------------------------------ definitions
def _ident(v: Any, what: str) -> str:
    if not isinstance(v, str) or not NAME.match(v):
        raise ParamError(f"{what} must be a plain name (letters, digits, _), got {v!r}")
    return v


def table_sql(lk: dict) -> tuple[str, list[str]]:
    """The query an effective-dated table lookup runs, and the parameters it reads.

    {table, match: {column: param}, column, in_force_on: date param, valid: [from column, to column]} becomes
    SELECT column FROM table WHERE match... AND valid_from <= :date AND (valid_to IS NULL OR :date <= valid_to).
    A blank `valid_to` means "still in force". Identifiers are checked and quoted; values are always parameters.
    """
    table = _ident(lk.get("table"), "lookup table")
    col = _ident(lk.get("column"), "lookup column")
    where, reads = [], []
    for c, p in (lk.get("match") or {}).items():
        where.append(f'"{_ident(c, "lookup match column")}" = :{_ident(p, "lookup match parameter")}')
        reads.append(p)
    on = lk.get("in_force_on", lk.get("on", lk.get(True)))  # YAML 1.1 reads a bare `on:` key as True
    if on is not None:
        on = _ident(on, "lookup `in_force_on` parameter")
        vf, vt = lk.get("valid") or ["valid_from", "valid_to"]
        vf, vt = _ident(vf, "lookup valid-from column"), _ident(vt, "lookup valid-to column")
        where.append(f'"{vf}" <= :{on} AND ("{vt}" IS NULL OR :{on} <= "{vt}")')
        reads.append(on)
    if not where:
        raise ParamError("a table lookup needs `match` (which row) and usually `in_force_on` (on which date)")
    return f'SELECT "{col}" FROM "{table}" WHERE ' + " AND ".join(where), reads


def define(spec: dict) -> dict[str, Param]:
    """Every parameter in the bindings, with what it depends on. Problems are kept on the parameter, not raised."""
    raw = spec.get("params") or {}
    if not isinstance(raw, dict):
        raise ParamError("`params` must be a mapping of name: definition")
    out: dict[str, Param] = {}
    for name, d in raw.items():
        name = str(name)
        if not NAME.match(name):
            out[name] = Param(name, "configured", {}, error="a parameter name is letters, digits and _ (SQL reads it as :name)")
            continue
        if not isinstance(d, dict) or not ({"input", "formula", "lookup"} & set(d)):
            # a bare value, or a mapping without a rule: configured, with that as its example (the original format)
            out[name] = Param(name, "configured", {"input": "text", "example": d}, description="")
            continue
        p = Param(name, "configured", d, description=str(d.get("description") or ""))
        try:
            rules = [k for k in ("input", "formula", "lookup") if k in d]
            if len(rules) > 1:
                raise ParamError(f"has both {rules[0]} and {rules[1]}; a parameter is configured, looked up or computed")
            if "formula" in d:
                p.kind = "computed"
                p.formula = fx.parse(d["formula"])
                p.depends = p.formula.names
            elif "lookup" in d:
                p.kind = "looked_up"
                lk = d["lookup"]
                if not isinstance(lk, dict):
                    raise ParamError("`lookup` must say where to look: {table, match, on, column}, {query} or {api}")
                if "api" in lk:
                    p.depends = [str(v) for v in (lk.get("with") or {}).values()]
                elif "query" in lk:
                    p.sql = str(lk["query"])
                    p.depends = list(dict.fromkeys(m.group(1) for m in SQL_PARAM.finditer(p.sql)))
                else:
                    p.sql, p.depends = table_sql(lk)
                if d.get("on_missing", "error") not in ("error", "blank", "default"):
                    raise ParamError("`on_missing` is error, blank or default")
            else:
                t = d.get("input")
                if not (isinstance(t, list) and t) and t not in INPUT_TYPES:
                    raise ParamError(f"`input` is one of {', '.join(INPUT_TYPES)}, or a list of choices")
        except (ParamError, fx.FormulaError) as exc:
            p.error = str(exc)
        out[name] = p
    for p in out.values():
        if p.error:
            continue
        unknown = [n for n in p.depends if n not in out]
        if unknown:
            near = difflib.get_close_matches(unknown[0], out, n=1)
            p.error = f"uses {unknown[0]}, which isn't a parameter" + (f" (did you mean {near[0]}?)" if near else "")
    return out


def order(params: dict[str, Param]) -> list[str]:
    """Names in an order where everything a parameter uses comes before it. A loop is an error that names it."""
    done: list[str] = []
    state: dict[str, int] = {}

    def visit(n: str, path: list[str]) -> None:
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            loop = path[path.index(n):] + [n]
            raise ParamError("these parameters depend on each other in a loop: " + " → ".join(loop))
        state[n] = 1
        for d in params[n].depends:
            if d in params:
                visit(d, path + [n])
        state[n] = 2
        done.append(n)

    for n in params:
        visit(n, [])
    return done


# ------------------------------------------------------------------ values
def coerce_input(p: Param, v: Any) -> Any:
    t = p.spec.get("input", "text")
    if v is None or v == "":
        return None
    if isinstance(t, list):
        for opt in t:
            if str(opt).strip().lower() == str(v).strip().lower():
                return opt
        raise ParamError(f"{p.name} must be one of {', '.join(map(str, t))}, got {v!r}")
    if t == "date":
        try:
            return fx.to_date(v, p.name)
        except fx.FormulaError as exc:
            raise ParamError(str(exc)) from exc
    if t == "number":
        try:
            return fx.to_number(v, p.name)
        except fx.FormulaError as exc:
            raise ParamError(str(exc)) from exc
    if t == "bool":
        return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")
    return v


def plain(v: Any) -> Any:
    """A value as JSON carries it: dates as YYYY-MM-DD (the data contract's date format)."""
    if isinstance(v, dt.datetime):
        return v.isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return v


Resolver = Callable[[dict, dict], Any]  # (lookup spec, parameter values) -> value; for API lookups


def resolve_params(spec: dict | str | None, config: dict | None = None, sources: dict | None = None, *,
                   apis: dict[str, Resolver] | None = None, strict: bool = True,
                   only: set[str] | None = None) -> tuple[dict[str, Any], list[dict]]:
    """Work out every parameter. Returns (values for SQL, trace).

    `config` is what the run supplies (inputs, plus any names the bindings don't declare, kept as given).
    `sources` are the data sources lookups query ({"workbook": DuckDBSource, ...}); `apis` the API resolvers
    the platform provides. strict=True raises at the first problem (a real run); strict=False records problems
    in the trace and carries on with what doesn't depend on them (the dry run). `only` limits the work to these
    parameters and what they need (a run only looks up what its queries use).
    """
    spec = load_spec(spec)
    config = dict(config or {})
    params = define(spec)
    trace: list[dict] = []
    values: dict[str, Any] = {}
    failed: set[str] = set()

    def fail(entry: dict, msg: str) -> None:
        entry.update(status="error", error=msg)
        failed.add(entry["name"])
        if strict:
            raise ParamError(f"{entry['name']}: {msg}")

    # names the run supplies but the bindings don't declare are configured as given (older bindings, batch runs)
    for k, v in config.items():
        if k not in params and NAME.match(str(k)):
            values[k] = v
            trace.append({"name": k, "kind": "configured", "value": plain(v), "origin": "run", "how": "supplied by the run",
                          "depends": [], "description": "", "status": "ok"})
    try:
        names = order(params)
    except ParamError as exc:
        if strict:
            raise
        loop = str(exc)
        names = list(params)
        for p in params.values():
            if not p.error and p.depends:
                p.error = loop
    if only is not None:
        need: set[str] = set()

        def add(n: str) -> None:
            if n in params and n not in need:
                need.add(n)
                for d in params[n].depends:
                    add(d)

        for n in only:
            add(n)
        for n, p in params.items():
            if p.kind == "configured":
                need.add(n)
        names = [n for n in names if n in need]

    srcs = sources or {}
    for n in names:
        p = params[n]
        entry: dict[str, Any] = {"name": n, "kind": p.kind, "how": p.how, "depends": list(p.depends),
                                 "description": p.description, "value": None, "status": "ok"}
        if p.sql:
            entry["sql"] = p.sql
        if not strict:  # for people: what it is called, who sets it, what else it could be
            entry.update({k: v for k, v in (("label", p.spec.get("label")), ("set_by", p.set_by)) if v})
            if "choose_from" in p.spec:
                entry["options"] = choices(p, srcs)
        trace.append(entry)
        if p.error:
            fail(entry, p.error)
            continue
        blocked = [d for d in p.depends if d in failed]
        if blocked:
            entry.update(status="skipped", error=f"needs {', '.join(blocked)}, which failed")
            failed.add(n)
            if strict:
                raise ParamError(f"{n}: needs {', '.join(blocked)}")
            continue
        try:
            if p.kind == "configured":
                if n in config:
                    v, origin = coerce_input(p, config[n]), "run"
                elif "example" in p.spec:
                    v, origin = coerce_input(p, p.spec["example"]), "example"
                else:
                    v, origin = None, "missing"
                if v is None and p.spec.get("required", origin == "missing"):
                    raise ParamError("no value: the run must supply it" + (" (it has no example)" if origin == "missing" else ""))
                entry["origin"] = origin
            elif "choose_from" in p.spec and config.get(n) not in (None, ""):
                v = config[n]
                entry["origin"] = "chosen"
            elif n in config and "choose_from" not in p.spec:
                raise ParamError(f"is {KIND_LABEL[p.kind]} by its rule; the run can't set it")
            elif p.kind == "computed":
                v = p.formula.evaluate(values)
                entry["origin"] = "formula"
            else:
                v = _lookup(p, values, srcs, apis or {})
                entry["origin"] = "lookup"
                if v is None:
                    how = p.spec.get("on_missing", "error")
                    if how == "default":
                        v = p.spec.get("default")
                        entry["note"] = "nothing found; the default was used"
                    elif how == "blank":
                        entry["note"] = "nothing found; left blank"
                    else:
                        raise ParamError("the lookup found nothing" + _for(p, values))
        except (ParamError, fx.FormulaError) as exc:
            fail(entry, str(exc))
            continue
        except Exception as exc:  # noqa: BLE001 - a source error (bad table, connection) is this parameter's problem
            fail(entry, f"{type(exc).__name__}: {exc}")
            continue
        values[n] = v
        entry["value"] = plain(v)
    return values, trace


def choices(p: Param, srcs: dict) -> list[dict]:
    """What may be chosen for a parameter: [{value, label}], from its list or its `choose_from` table."""
    if isinstance(p.spec.get("input"), list):
        return [{"value": v, "label": str(v).capitalize()} for v in p.spec["input"]]
    cf = p.spec.get("choose_from")
    if not isinstance(cf, dict):
        return []
    try:
        table, value, label = (_ident(cf.get(k), f"choose_from {k}") for k in ("table", "value", "label"))
        rows = srcs[cf.get("source", "workbook")].run(f'SELECT DISTINCT "{value}" AS v, "{label}" AS l FROM "{table}" ORDER BY l', {})
    except Exception:  # noqa: BLE001 - without the table there is nothing to offer; the lookup itself still says what is wrong
        return []
    return [{"value": plain(r["v"]), "label": str(r["l"])} for r in rows]


def _for(p: Param, values: dict) -> str:
    used = [f"{d} = {fx.to_text(values.get(d))}" for d in p.depends]
    return f" for {', '.join(used)}" if used else ""


def _lookup(p: Param, values: dict, srcs: dict, apis: dict) -> Any:
    lk = p.spec["lookup"]
    if "api" in lk:
        api = apis.get(lk["api"])
        if api is None:
            raise ParamError(f"API lookups need the '{lk['api']}' connection, which isn't set up here "
                             "(the platform team adds it; see docs/PARAMETERS.md)")
        return api(lk, {k: values.get(v) for k, v in (lk.get("with") or {}).items()})
    src = srcs.get(lk.get("source", "workbook"))
    if src is None:
        raise ParamError(f"unknown data source '{lk.get('source', 'workbook')}'")
    rows = src.run(p.sql, values)
    if len(rows) > 1:
        raise ParamError(f"the lookup found {len(rows)} rows{_for(p, values)}; it must find one "
                         "(do validity dates overlap?)")
    if not rows:
        return None
    return next(iter(rows[0].values()))


# ------------------------------------------------------------------ where parameters go
def queries(spec: dict) -> list[tuple[str, str]]:
    """(field, SQL) for every query in `fields:`, including per-row `each` queries."""
    out: list[tuple[str, str]] = []

    def walk(path: str, b: Any) -> None:
        if not isinstance(b, dict):
            return
        if isinstance(b.get("query"), str):
            out.append((path, b["query"]))
        for sub, sb in (b.get("each") or {}).items():
            walk(f"{path}[].{sub}", sb)

    for k, b in (spec.get("fields") or {}).items():
        walk(str(k), b)
    return out


def flow(spec: dict | str | None) -> dict:
    """Where each parameter goes (SQL fields, report fields, other parameters) and what doesn't add up:
    SQL that reads a parameter nobody defines, report fields naming a missing parameter, parameters nothing uses."""
    spec = load_spec(spec)
    params = define(spec)
    sql = queries(spec)
    report = {str(k): b["param"] for k, b in (spec.get("fields") or {}).items() if isinstance(b, dict) and "param" in b}
    used_by: dict[str, dict[str, list[str]]] = {n: {"sql": [], "report": [], "params": []} for n in params}
    problems: list[dict] = []
    for f, q in sql:
        for name in dict.fromkeys(m.group(1) for m in SQL_PARAM.finditer(q)):
            if name.startswith("item_") and "[]" in f:
                continue  # per-row values of an `each` query
            if name in used_by:
                used_by[name]["sql"].append(f)
            else:
                problems.append({"level": "error", "where": f, "message": f"the query for {f} uses :{name}, but no parameter "
                                 f"{name} is defined (a run must supply it)"})
    for f, name in report.items():
        if name in used_by:
            used_by[name]["report"].append(f)
        else:
            problems.append({"level": "error", "where": f, "message": f"{f} shows the parameter {name}, which isn't defined"})
    for n, p in params.items():
        for d in p.depends:
            if d in used_by:
                used_by[d]["params"].append(n)
        if p.error:
            problems.append({"level": "error", "where": n, "message": f"{n}: {p.error}"})
    for n, u in used_by.items():
        if not any(u.values()):
            problems.append({"level": "info", "where": n, "message": f"{n} isn't used by any query, report field or other parameter"})
    return {"params": [{"name": n, "kind": p.kind, "how": p.how, "depends": p.depends, "description": p.description,
                        "used_by": used_by[n], "error": p.error,
                        **({"input": p.spec.get("input", "text"), "example": plain(p.spec.get("example"))} if p.kind == "configured" else {})}
                       for n, p in params.items()],
            "problems": problems}


def needed_by_queries(spec: dict) -> set[str]:
    """Parameters the SQL fields and report fields read (what a run must work out)."""
    out = {m.group(1) for _, q in queries(spec) for m in SQL_PARAM.finditer(q)}
    out |= {b["param"] for b in (spec.get("fields") or {}).values() if isinstance(b, dict) and "param" in b}
    return out
