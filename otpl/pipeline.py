"""The data journey: the steps every run goes through, and where each value comes from.

    1 run settings  ->  2 enrichment (looked up and computed parameters, in rounds)  ->  3 queries (SQL -> tables
    and values)  ->  4 report data (the JSON the deck is filled with)  ->  5 render

A parameter can be found from another parameter: the benchmark is looked up from the portfolio, then the benchmark's
name from the benchmark. Each such hop is a *round* of enrichment: round 1 uses only run settings, round 2 also uses
what round 1 found, and so on. Queries then read any parameter as `:name`, and report fields take their values from
a query, a parameter, a fixed value, or the data form.

`journey()` lays this out as nodes and edges for the Data journey page, with lineage: for every value, the run
settings it ultimately comes from. `run()` is the same pipeline for real (strict: the first problem stops it), and
hands the report data to the pure engine. Orchestration only; `engine.render()` stays pure.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from .contract import contract_summary
from .datamap import data_map
from .models import Manifest
from .params import SQL_PARAM, flow, load_spec, plain

_EXC = re.compile(r"^(?:[A-Z]\w*(?:Error|Exception)): ")


def _plain_error(msg: str | None) -> str | None:
    """An error as a person reads it: without the exception's class name."""
    return _EXC.sub("", msg) if msg else msg


SOURCE_OF = {"sql": "query", "param": "parameter", "value": "fixed", "template": "template"}


def _lookup_type(spec: dict, name: str) -> str | None:
    d = (spec.get("params") or {}).get(name)
    lk = d.get("lookup") if isinstance(d, dict) else None
    if not isinstance(lk, dict):
        return None
    return "api" if "api" in lk else "sql" if "query" in lk else "table"


def _reads(b: dict) -> list[str]:
    """The parameters a field's query (and its per-row `each` queries) read."""
    out: list[str] = []

    def walk(x: Any) -> None:
        if not isinstance(x, dict):
            return
        out.extend(m.group(1) for m in SQL_PARAM.finditer(str(x.get("query", ""))))
        for sub in (x.get("each") or {}).values():
            walk(sub)

    walk(b)
    return [n for n in dict.fromkeys(out) if not n.startswith("item_")]


def _plain_deep(x: Any) -> Any:
    """A YAML definition as JSON: dates as ISO text, keys as text."""
    if isinstance(x, dict):
        return {str(k): _plain_deep(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_plain_deep(v) for v in x]
    return plain(x)


def _low(x: Any) -> str:
    return str(x).lower()


def _taken(mp: dict) -> list[str]:
    """The query columns a field's mapping uses."""
    out = [mp["column"]] if mp.get("column") else []
    return out + [c["column"] for c in mp.get("columns") or [] if c.get("column")]


def _mapping(row: dict, rule: dict | None, fields: dict, q: dict | None, info: dict) -> dict:
    """How a contract field gets its value, name by name. The contract's names lead: a column fills the field of
    the same name (ignoring case), or the one a `map:` points it at. A field no column fills is a configuration
    issue, named here; the Data journey offers the query's columns to fix it (bindings_edit.set_mapping)."""
    if not rule:
        return {"from": "form", "how": "typed in the Form"}
    if rule["kind"] == "param":
        return {"from": "parameter", "param": rule["param"], "how": "parameter"}
    if rule["kind"] in ("value", "template"):
        return {"from": SOURCE_OF[rule["kind"]], "how": SOURCE_OF[rule["kind"]]}
    b = fields.get(rule["field"]) or {}
    m = b.get("map") if isinstance(b.get("map"), dict) else {}
    qcols = (q or {}).get("columns") or []
    low = {_low(c): c for c in qcols}
    out: dict[str, Any] = {"from": "query", "query": rule["field"]}
    if not qcols:  # the query didn't run (or returned no columns): nothing to compare
        return {**out, "how": "not run"}
    if not rule["exact"]:  # a value under a group query: summary.income <- column income of `summary`
        leaf = rule["column"]
        if leaf in m:
            col = m[leaf]
            ok = _low(col) in low
            return {**out, "column": low.get(_low(col), col), "how": "mapped",
                    **({} if ok else {"issue": f"the map points {row['path']} at column '{col}', which the {rule['field']} query doesn't return"})}
        if _low(leaf) in low:
            return {**out, "column": low[_low(leaf)], "how": "same name"}
        return {**out, "column": None, "how": "missing",
                "issue": f"no column '{leaf}' in the {rule['field']} query (it returns {', '.join(qcols)})"}
    shape = b.get("shape", "rows")
    if row["kind"] == "scalar" or shape == "value":
        return {**out, "column": qcols[0], "how": "first column"}
    if row["kind"] == "table" and shape in ("table", "rows") and info.get("columns") and "repeat_columns" not in info:
        cells = m.get("cells") if isinstance(m.get("cells"), dict) else None
        by_type = m.get("cells_by_type") if isinstance(m.get("cells_by_type"), dict) else {}
        cols = []
        for c in info["columns"]:
            src = next((t[c] for t in [cells or {}, *by_type.values()] if isinstance(t, dict) and c in t), None)
            if src is not None:
                ok = _low(src) in low
                cols.append({"name": c, "column": low.get(_low(src), src), "how": "same name" if _low(src) == _low(c) else "mapped",
                             **({} if ok else {"issue": f"mapped to '{src}', which the query doesn't return"})})
            elif cells is None and not by_type and _low(c) in low:
                cols.append({"name": c, "column": low[_low(c)], "how": "same name"})
            else:
                cols.append({"name": c, "column": None, "how": "missing", "issue": f"no column '{c}' in the query"})
        return {**out, "how": "columns", "columns": cols}
    return {**out, "how": "shaped", "shape": shape}  # charts and other shapes: the binding arranges the columns


def journey(manifest: Manifest, bindings: str | dict | None, workbook: bytes | None = None,
            params: dict | None = None, payload: dict | None = None) -> dict[str, Any]:
    """Every node of the pipeline for these run settings, the edges between them, and the plan in words."""
    spec = load_spec(bindings)
    dm = data_map(manifest, spec, workbook, params, payload)
    info = {p["name"]: p for p in flow(spec)["params"]}
    trace = {t["name"]: t for t in dm["param_trace"]}
    fields = spec.get("fields") or {}
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    # ---- parameters: round 0 is the run settings; round n uses something found in round n-1
    rounds: dict[str, int] = {}

    def round_of(n: str, seen: tuple = ()) -> int:
        if n in rounds:
            return rounds[n]
        t = trace.get(n)
        if not t or t["kind"] == "configured" or n in seen:
            rounds[n] = 0
            return 0
        rounds[n] = 1 + max([round_of(d, seen + (n,)) for d in t["depends"] if d in trace] or [0])
        return rounds[n]

    for n, t in trace.items():
        r = round_of(n)
        p = info.get(n, {})
        node = {"id": f"p:{n}", "type": "param", "name": n, "kind": t["kind"], "round": r,
                "stage": "settings" if r == 0 else "enrich", "value": t.get("value"), "origin": t.get("origin"),
                "how": t.get("how"), "description": t.get("description", ""), "status": t["status"],
                "error": t.get("error"), "note": t.get("note"), "depends": t.get("depends", []),
                "lookup": _lookup_type(spec, n)}
        node.update({k: t[k] for k in ("sql", "label", "set_by", "options") if t.get(k)})
        d = (spec.get("params") or {}).get(n)
        node["definition"] = _plain_deep(d if isinstance(d, dict) else {"input": "text", "example": d})
        if "input" in p:
            node.update(input=p["input"], example=p["example"])
        nodes[node["id"]] = node
        for d in t.get("depends", []):
            edges.append({"from": f"p:{d}", "to": node["id"]})

    def need_param(n: str) -> str:
        """The node of a parameter a query or field reads; one nobody defines is shown as a missing setting."""
        pid = f"p:{n}"
        if pid not in nodes:
            nodes[pid] = {"id": pid, "type": "param", "name": n, "kind": "configured", "round": 0, "stage": "settings",
                          "value": None, "origin": "missing", "how": "", "description": "", "status": "error",
                          "error": f"{n} is used but isn't a parameter: define it under params, or the run must supply it",
                          "depends": [], "lookup": None}
        return pid

    for e in list(edges):  # a formula or lookup that uses a name nothing defines: shown as a missing setting
        if e["from"] not in nodes:
            need_param(e["from"][2:])

    # ---- queries: SQL that returns the report's tables and values
    for key, b in fields.items():
        if not isinstance(b, dict) or "query" not in b:
            continue
        res = dm["rules"].get(key) or {}
        qid = f"q:{key}"
        nodes[qid] = {"id": qid, "type": "query", "name": key, "sql": b["query"], "shape": b.get("shape", "rows"),
                      "source": b.get("source", "workbook"), "reads": _reads(b),
                      "status": "ok" if res.get("ok") else "error" if res else "not_run",
                      "rows": res.get("rows"), "error": _plain_error(res.get("error")), "feeds": [],
                      "columns": res.get("columns") or []}
        for n in nodes[qid]["reads"]:
            edges.append({"from": need_param(n), "to": qid})

    # ---- report data: one node per field of the contract, with how the data's names meet the contract's
    contract = contract_summary(manifest)
    for row in dm["fields"]:
        rule = row.get("rule")
        fid = f"f:{row['path']}"
        source = SOURCE_OF.get(rule["kind"], rule["kind"]) if rule else "form"
        error = _plain_error(row.get("error"))
        q = nodes.get(f"q:{rule['field']}") if rule and rule["kind"] == "sql" else None
        if q and q["status"] == "ok" and q.get("rows") == 0 and row["status"] in ("empty", "missing"):
            error = f"the {rule['field']} query found no rows for these settings"
        mapping = _mapping(row, rule, fields, q, contract.get(row["path"], {}))
        if mapping.get("issue") and q and q.get("rows"):
            error = mapping["issue"]  # a name that doesn't match says more than "returned no value"
        node = {"id": fid, "type": "field", "name": row["path"], "kind": row["kind"], "required": row["required"],
                "source": source, "status": row["status"], "output": row.get("output"), "error": error,
                "format": row.get("format"), "rule": rule, "mapping": mapping}
        nodes[fid] = node
        if rule and rule["kind"] == "sql" and f"q:{rule['field']}" in nodes:
            edges.append({"from": f"q:{rule['field']}", "to": fid})
            nodes[f"q:{rule['field']}"]["feeds"].append(row["path"])
        elif rule and rule["kind"] == "param":
            edges.append({"from": need_param(rule["param"]), "to": fid})

    # ---- query columns nothing in the contract takes (information, not a problem)
    for q in (n for n in nodes.values() if n["type"] == "query"):
        if q["shape"] in ("row", "table", "rows") and q["columns"]:
            taken = {_low(c) for f in nodes.values() if f["type"] == "field" and (f["rule"] or {}).get("field") == q["name"]
                     for c in _taken(f["mapping"])}
            b = fields.get(q["name"]) or {}
            m = b.get("map") if isinstance(b.get("map"), dict) else {}
            rt = m.get("row_type")
            taken |= {_low(x) for x in (rt.get("from") if isinstance(rt, dict) else rt, m.get("style"),
                                        (m.get("group_header") or {}).get("by"), "row_type") if x}
            q["unused"] = [c for c in q["columns"] if _low(c) not in taken]
        q["mapping"] = [{"field": f["name"], **{k: v for k, v in f["mapping"].items() if k in ("column", "how", "issue", "columns")}}
                        for f in nodes.values() if f["type"] == "field" and (f["rule"] or {}).get("field") == q["name"]]

    # ---- lineage: for every node, the run settings it ultimately comes from
    ups: dict[str, list[str]] = {}
    for e in edges:
        ups.setdefault(e["to"], []).append(e["from"])
    memo: dict[str, list[str]] = {}

    def roots(i: str, seen: frozenset = frozenset()) -> list[str]:
        if i in memo:
            return memo[i]
        n = nodes.get(i)
        if n is None or i in seen:
            return []
        if n["type"] == "param" and n["round"] == 0:
            out = [n["name"]]
        else:
            out = list(dict.fromkeys(r for u in ups.get(i, []) for r in roots(u, seen | {i})))
        memo[i] = out
        return out

    for i, n in nodes.items():
        n["from_settings"] = roots(i)
    # what each node ends up in (downstream report fields)
    downs: dict[str, list[str]] = {}
    for e in edges:
        downs.setdefault(e["from"], []).append(e["to"])

    def reaches(i: str, seen: set) -> set[str]:
        out: set[str] = set()
        for d in downs.get(i, []):
            if d in seen:
                continue
            seen.add(d)
            if nodes.get(d, {}).get("type") == "field":
                out.add(nodes[d]["name"])
            out |= reaches(d, seen)
        return out

    for i, n in nodes.items():
        if n["type"] != "field":
            n["reaches"] = sorted(reaches(i, set()))

    n_rounds = max([n["round"] for n in nodes.values() if n["type"] == "param"] or [0])
    plist = [n for n in nodes.values() if n["type"] == "param"]
    qlist = [n for n in nodes.values() if n["type"] == "query"]
    flist = [n for n in nodes.values() if n["type"] == "field"]
    counts = {s: sum(1 for f in flist if f["source"] == s) for s in ("query", "parameter", "fixed", "template", "form")}
    bad = lambda xs: sum(1 for x in xs if x["status"] in ("error", "skipped", "missing", "empty"))  # noqa: E731
    steps = [{"id": "settings", "title": "Run settings",
              "text": "The run is configured with " + (", ".join(f"{n['name']} = {n['value']}" for n in plist if n["round"] == 0) or "nothing") + ".",
              "count": sum(1 for n in plist if n["round"] == 0), "problems": bad([n for n in plist if n["round"] == 0])}]
    for r in range(1, n_rounds + 1):
        here = [n for n in plist if n["round"] == r]
        steps.append({"id": f"enrich-{r}", "title": f"Enrichment, round {r}",
                      "text": "; ".join(f"{'look up' if n['kind'] == 'looked_up' else 'compute'} {n['name']}" for n in here) + ".",
                      "count": len(here), "problems": bad(here)})
    steps.append({"id": "queries", "title": "Queries", "text": f"Run {len(qlist)} SQL quer{'y' if len(qlist) == 1 else 'ies'} with those parameters.",
                  "count": len(qlist), "problems": bad(qlist)})
    errs = dm["errors"]
    issues = [f for f in flist if f["mapping"].get("issue") or any(c.get("issue") for c in f["mapping"].get("columns") or [])]
    steps.append({"id": "report", "title": "Data contract (JSON)", "issues": len(issues),
                  "text": f"Assemble {len(flist)} fields ({counts['query']} from queries, {counts['parameter']} from parameters, "
                          f"{counts['fixed']} fixed, {counts['form']} typed in the form) and check them against the template's contract"
                          + (f": {len(errs)} problem{'s' if len(errs) != 1 else ''}." if errs else ": all good.")
                          + (f" {len(issues)} field{'s' if len(issues) != 1 else ''} with names that don't match the data (a configuration issue)." if issues else ""),
                  "count": len(flist), "problems": max(bad(flist) + len(errs), len(issues))})
    steps.append({"id": "render", "title": "Render", "text": "Fill the template with the report data and produce the deck.",
                  "count": None, "problems": 0})
    return {"nodes": list(nodes.values()), "edges": edges, "rounds": n_rounds, "steps": steps, "counts": counts,
            "catalog": catalog(workbook),
            "payload": dm["payload"], "errors": errs, "params": dm["params"], "unused": dm["unused"],
            "ok": all(s["problems"] == 0 for s in steps)}


def catalog(workbook: bytes | None) -> dict[str, Any]:
    """What a new step can be built from: the tables a query can read (with their columns) and the functions a
    formula can use. The Data journey uses it to offer ready-made steps ("look benchmark_id up in
    portfolio_benchmarks"); the tables are the uploaded workbook's sheets (a warehouse source lists its own)."""
    from .data import DuckDBSource
    from .formula import catalog as functions

    tables = []
    if workbook:
        try:
            src = DuckDBSource(workbook)
            for t in src.tables:
                cols = [r[0] for r in src.con.execute(f'DESCRIBE "{t}"').fetchall()]
                tables.append({"name": t, "columns": cols})
        except Exception:  # noqa: BLE001 - an unreadable workbook already shows up as failed queries
            tables = []
    return {"tables": tables, "functions": [{k: f[k] for k in ("name", "signature", "doc", "example", "group")} for f in functions()]}


def run(template: bytes, manifest: Manifest, bindings: str | dict, workbook: bytes | None = None,
        params: dict | None = None, payload: dict | None = None, *, apis: dict | None = None, qa: bool = False, pages=None):
    """One report, the whole pipeline for real: run settings -> parameters -> queries -> report data -> render.

    Strict: a parameter that can't be worked out or a query that fails stops the run with an error naming it.
    `payload` holds values typed in the data form; fields with a rule replace them. `pages` (shared.Pages) fills the
    report's shared cover and disclosures. Returns (deck, report, record)
    where the record has the parameter trace, the query log and the report data that was rendered."""
    from .contract import validate_payload
    from .data import _put, resolve_bindings
    from .shared import render_with

    trace: list[dict] = []
    produced, log = resolve_bindings(bindings, workbook, params, trace=trace, apis=apis)
    data = copy.deepcopy(payload or {})
    for k, v in _leaves(produced):
        _put(data, k, v)
    errors = validate_payload(manifest, data)
    deck, rep = render_with(pages, template, manifest, data, qa=qa, validate_ooxml=True)
    return deck, rep, {"params": [{**t, "value": plain(t.get("value"))} for t in trace], "log": log, "payload": data, "errors": errors}


def _leaves(produced: dict) -> list[tuple[str, Any]]:
    """Paths of what the rules produced, a row of values split into its fields, so a rule for `client.name`
    doesn't wipe a `client.code` typed in the form."""
    out: list[tuple[str, Any]] = []
    for k, v in produced.items():
        if isinstance(v, dict) and v and all(not isinstance(x, (dict, list)) for x in v.values()):
            out.extend((f"{k}.{kk}", vv) for kk, vv in v.items())
        else:
            out.append((k, v))
    return out
