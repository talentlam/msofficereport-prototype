"""The data map: for every field the template needs, the rule that supplies it and what that rule produces.

    rules (SQL bindings)  +  inputs (test parameters, data file)  ->  output data (the payload the deck is filled with)

Each binding runs on its own, so one bad query is reported against its field instead of failing the whole run.
Fields with no rule are "typed": their value comes from the data form (the payload passed in).
Orchestration only; the engine is not involved.
"""
from __future__ import annotations

import copy
from typing import Any

import yaml

from .params import SQL_PARAM, plain, resolve_params
from .contract import contract_summary, validate_payload
from .data import DuckDBSource, SQLAlchemySource, _put, _resolve
from .models import Manifest

PREVIEW_ROWS = 5


def _get(obj: Any, path: str) -> Any:
    for k in path.split("."):
        if not isinstance(obj, dict) or k not in obj:
            return None
        obj = obj[k]
    return obj


def _has(obj: Any, path: str) -> bool:
    for k in path.split("."):
        if not isinstance(obj, dict) or k not in obj:
            return False
        obj = obj[k]
    return True


def _rule(path: str, fields: dict) -> dict | None:
    """The binding that supplies `path`: the field itself, or a group above it (`client` supplies `client.name`)."""
    head = path.replace("[]", "")
    parts = head.split(".")
    for k in range(len(parts), 0, -1):
        key = ".".join(parts[:k])
        b = fields.get(key)
        if b is None:
            continue
        if not isinstance(b, dict):
            b = {"value": b}
        kind = "value" if "value" in b else "param" if "param" in b else "template" if "template" in b else "sql"
        out = {"field": key, "kind": kind, "exact": key == head}
        if kind == "sql":
            out.update(query=b.get("query", ""), shape=b.get("shape", "rows"), source=b.get("source", "workbook"))
            if b.get("map"):
                out["map"] = b["map"]
        elif kind == "value":
            out["value"] = b["value"]
        elif kind == "param":
            out["param"] = b["param"]
        else:
            out["template"] = b["template"]
        if not out["exact"]:
            out["column"] = ".".join(parts[k:])
        return out
    return None


def preview(kind: str, v: Any) -> Any:
    """A small, JSON-friendly look at a value: tables and charts are summarised, long text cut."""
    if v is None:
        return None
    if kind == "table" and isinstance(v, dict):
        rows = [r for r in v.get("rows") or [] if isinstance(r, dict)]
        flat = [{**({"row_type": r["row_type"]} if r.get("row_type") else {}), **(r.get("cells") if isinstance(r.get("cells"), dict) else
                 {k: x for k, x in r.items() if k not in ("row_type", "style", "styles")})} for r in rows]
        cols = list(dict.fromkeys(k for r in flat[:50] for k in r))
        out = {"rows": len(rows), "columns": cols, "sample": flat[:PREVIEW_ROWS]}
        if isinstance(v.get("columns"), list):  # a transposed table: one column per entry
            out["repeated"] = [next(iter(c.values()), "") if isinstance(c, dict) and c else str(c) for c in v["columns"]]
            out["sample"] = [{k: (", ".join("" if x is None else str(x) for x in val[:4]) + ("…" if len(val) > 4 else "")) if isinstance(val, list) else val
                              for k, val in r.items()} for r in out["sample"]]
        return out
    if kind in ("table", "chart") and isinstance(v, list):  # the flat contract: a list of rows
        rows = [r for r in v if isinstance(r, dict)]
        cols = list(dict.fromkeys(k for r in rows[:50] for k in r))
        out = {"rows": len(rows), "columns": cols, "sample": rows[:PREVIEW_ROWS]}
        if kind == "chart":
            if {"x", "y"} <= set(cols):
                out["series"] = list(dict.fromkeys(str(r.get("series", "Series 1")) for r in rows))
            elif {"label", "kind"} <= set(cols):
                out["categories"] = len(rows)
            else:
                cat = "category" if "category" in cols else (cols[0] if cols else None)
                out["categories"] = len(rows)
                out["series"] = [c for c in cols if c not in (cat, "highlight")]
                out["first"] = [r.get(cat) for r in rows[:4]]
        return out
    if kind == "chart" and isinstance(v, dict):
        series = v.get("series") or []
        return {"categories": len(v.get("categories") or []), "series": [s.get("name") for s in series if isinstance(s, dict)],
                "first": (v.get("categories") or [])[:4]}
    if isinstance(v, str) and len(v) > 240:
        return v[:240] + "…"
    if isinstance(v, list):
        return {"items": len(v), "sample": v[:2]}
    return v


def data_map(manifest: Manifest, bindings: str | dict | None, workbook: bytes | None = None,
             params: dict | None = None, payload: dict | None = None, run: bool = True) -> dict[str, Any]:
    spec = (yaml.safe_load(bindings) or {}) if isinstance(bindings, str) else (bindings or {})
    if not isinstance(spec, dict):
        raise ValueError("the SQL bindings must be a YAML mapping")
    fields: dict = spec.get("fields") or {}
    typed = payload or {}
    param_trace: list[dict] = []

    # 1. the parameter step (looked-up and computed values), then every rule on its own
    results: dict[str, dict] = {}
    produced: dict[str, Any] = {}
    srcs: dict[str, Any] = {}
    if run:
        srcs["workbook"] = DuckDBSource(workbook)
        for name, cfg in (spec.get("sources") or {}).items():
            if cfg.get("type") == "sqlalchemy":
                try:
                    srcs[name] = SQLAlchemySource(cfg["url_env"])
                except Exception as exc:  # noqa: BLE001 - reported per field below
                    srcs[name] = exc
    test_params, param_trace = resolve_params(spec, params, {k: v for k, v in srcs.items() if not isinstance(v, Exception)},
                                              strict=False, only=None if run else set())
    failed = {t["name"]: t.get("error", "") for t in param_trace if t["status"] != "ok"}
    if run and fields:
        for key, b in fields.items():
            log: list[dict] = []
            b = b if isinstance(b, dict) else {"value": b}
            src = srcs.get(b.get("source", "workbook"))
            try:
                if isinstance(src, Exception):
                    raise src
                bad = [n for n in [*SQL_PARAM.findall(str(b.get("query", ""))), b.get("param")] if n in failed]
                if bad:
                    raise ValueError(f"needs the parameter {bad[0]}: {failed[bad[0]]}")
                v = _resolve(key, b, test_params, srcs, log, None)
                _put(produced, key, copy.deepcopy(v))
                results[key] = {"ok": True, "rows": sum(e["rows"] for e in log) if log else None,
                                "columns": next((e.get("columns") for e in log if e["field"] == key), None)}
            except Exception as exc:  # noqa: BLE001 - one bad rule must not hide the others
                results[key] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    # 2. one row per field of the contract
    rows = []
    used: set[str] = set()
    out_payload = copy.deepcopy(typed)
    for path, info in contract_summary(manifest).items():
        kind = info.get("kind", "scalar")
        if kind == "list" or path.startswith("item."):
            continue
        rule = _rule(path, fields)
        row: dict[str, Any] = {"path": path, "kind": kind, "required": bool(info.get("required")),
                               "format": manifest.token_formats.get(path) if kind == "scalar" else None, "rule": rule}
        if kind == "chart":  # the rule editor offers the right query shape and column map for the chart type
            slot = next((s for s in manifest.slots if s.id == path), None)
            row["chart_kind"] = info.get("chart_kind")
            row["chart_series"] = [x.get("name") for x in ((slot.sample or {}).get("series") or [])] if slot else []
        if rule:
            used.add(rule["field"])
            res = results.get(rule["field"])
            if res and not res["ok"]:
                row.update(status="error", error=res["error"])
            elif res:
                if "[]" in path or _has(produced, path):
                    v = _get(produced, path)
                    row.update(status="ok" if v not in (None, "") or not row["required"] else "empty", output=preview(kind, v),
                               rows=res.get("rows"))
                    if "[]" not in path:
                        _put(out_payload, path, copy.deepcopy(v))
                else:
                    row.update(status="empty" if row["required"] else "ok", output=None,
                               error=f"the {rule['field']} rule returned no '{rule.get('column') or path}'")
            else:
                row.update(status="not_run")
        else:
            v = _get(typed, path)
            row.update(status="typed" if v not in (None, "") else ("missing" if row["required"] else "typed"), output=preview(kind, v))
        rows.append(row)

    unused = [{"field": k, "kind": _rule(k, fields)["kind"], **(results.get(k) or {})} for k in fields if k not in used]
    return {
        "fields": rows,
        "unused": unused,
        "params": {k: plain(v) for k, v in test_params.items()},
        "param_trace": param_trace,
        "rules": results,
        "payload": out_payload,
        "errors": validate_payload(manifest, out_payload) if run else [],
        "counts": {k: sum(1 for r in rows if (r["rule"] or {}).get("kind", "typed") == k) for k in ("sql", "value", "param", "template", "typed")},
    }
