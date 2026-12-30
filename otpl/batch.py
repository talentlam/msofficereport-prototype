"""Production-style runs: one template + SQL bindings + a data source, rendered once per client/portfolio.

In production a scheduler runs the bindings against the warehouse for every client and renders each deck.
Here an Excel workbook stands in for the warehouse (each sheet is a SQL table, via DuckDB), so the whole
flow can be tried with a file. The engine stays pure: this module only orchestrates resolve -> validate -> render.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

import yaml

from .data import DuckDBSource, resolve_bindings
from .models import Manifest

_PARAM = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
MAX_RUNS = 50


def _spec(bindings: str | dict) -> dict:
    return (yaml.safe_load(bindings) or {}) if isinstance(bindings, str) else bindings


def _queries(spec: dict) -> list[str]:
    out: list[str] = []

    def walk(b: Any) -> None:
        if isinstance(b, dict):
            if isinstance(b.get("query"), str):
                out.append(b["query"])
            for v in b.values():
                walk(v)

    walk(spec.get("fields") or {})
    return out


def discover_params(bindings: str | dict, workbook: bytes | None) -> list[dict]:
    """The :parameters the bindings use, with their default and the values found in the workbook.

    A parameter's values come from a sheet with a column of the same name. A sheet where each value appears
    once (a "master" list such as portfolios or clients) is preferred, and its `name` column, if any, labels them.
    """
    from .params import define

    spec = _spec(bindings)
    defined = define(spec)
    # only what a run is configured with: looked-up and computed parameters follow from these
    defaults = {n: p.spec.get("example") for n, p in defined.items() if p.kind == "configured"}
    names = list(dict.fromkeys([*defaults, *(m.group(1) for q in _queries(spec) for m in _PARAM.finditer(q) if m.group(1) not in defined)]))
    names = [n for n in names if not n.startswith("item_")]  # per-item params of `each` bindings
    src = DuckDBSource(workbook) if workbook else None
    out = []
    for name in names:
        best: dict | None = None
        for table in (src.tables if src else []):
            cols = [r[0] for r in src.con.execute(f'DESCRIBE "{table}"').fetchall()]
            col = next((c for c in cols if c.lower() == name.lower()), None)
            if col is None:
                continue
            label_col = next((c for c in cols if c.lower() in ("name", "label", "title")), None)
            rows, distinct = src.con.execute(f'SELECT COUNT(*), COUNT(DISTINCT "{col}") FROM "{table}"').fetchone()
            sel = f'"{col}", ' + (f'MIN("{label_col}")' if label_col else "NULL")
            vals = src.con.execute(f'SELECT {sel} FROM "{table}" WHERE "{col}" IS NOT NULL GROUP BY "{col}" ORDER BY MIN(rowid)').fetchall()
            cand = {"source": f"{table}.{col}", "master": rows == distinct,
                    "values": [{"value": v, "label": str(lbl) if lbl is not None else str(v)} for v, lbl in vals]}
            if best is None or (cand["master"] and not best["master"]):
                best = cand
        out.append({"name": name, "default": defaults.get(name), "source": best["source"] if best else None,
                    "values": best["values"] if best else ([{"value": defaults[name], "label": str(defaults[name])}] if name in defaults else [])})
    return out


def _cap(items: list[str], n: int = 8) -> list[str]:
    return items if len(items) <= n else [*items[:n], f"... and {len(items) - n} more"]


def _safe(v: Any) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(v)).strip("-")[:60] or "run"


def batch_render(template: bytes, manifest: Manifest, bindings: str | dict, workbook: bytes | None, param: str,
                 values: list[Any], *, validate_ooxml: bool = True, pages=None) -> tuple[bytes, list[dict]]:
    """Render one deck per value of `param`. Returns (zip of decks + report.json, per-run summaries).

    `pages` (shared.Pages) fills the report's shared cover and disclosures, each deck for its own client.

    A run that fails (bad query, invalid data) is reported and the others still render.
    """
    from .params import define
    from .portfolios import empty_pages
    from .shared import pages_off, render_with, without

    if not values:
        raise ValueError("choose at least one value to render")
    if len(values) > MAX_RUNS:
        raise ValueError(f"at most {MAX_RUNS} decks per run here")
    spec = _spec(bindings)
    src = DuckDBSource(workbook)  # load the workbook once, query it per run
    runs: list[dict] = []
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for v in values:
            filename = f"{_safe(manifest.template)}-{_safe(v)}.pptx"
            run: dict[str, Any] = {"value": v, "filename": filename}
            try:
                mine = pages.for_client(v) if pages else None
                asked = {}
                if mine and param == "portfolio_id" and mine.params and mine.client.get("reports") is not None:  # one we know: with what was chosen for them
                    known = set(define(spec)) | {param}
                    asked = {k: x for k, x in mine.params(mine.client, mine.report or "").items() if k in known}
                payload, log = resolve_bindings(spec, None, {**asked, param: v}, sources={"workbook": src})
                run["queries"] = len(log)
                run["rows"] = {e["field"]: e["rows"] for e in log}
                data, rep = render_with(mine, template, manifest, payload, validate_ooxml=validate_ooxml)  # validates the contract too
                errors = list(dict.fromkeys(f.message for f in rep.findings if f.level == "error"))
                off = pages_off(mine.client, mine.report, manifest) if mine else ()
                bare = empty_pages(without(manifest, off), payload)
                errors += [f"there is no data for the page '{t}'" for t in bare]
                run.update(ok=rep.ok and not bare, slides=rep.slides_out, errors=_cap(errors),
                           warnings=_cap(list(dict.fromkeys(f.message for f in rep.findings if f.level == "warning"))),
                           notes=[f.message for f in rep.findings if f.level == "info"],
                           ooxml_valid=(rep.ooxml_validation or {}).get("valid"))
                # a deck with errors must not go out with the good ones: keep it apart for inspection
                z.writestr(filename if run["ok"] else f"failed/{filename}", data)
            except Exception as exc:  # noqa: BLE001 - one client's bad data must not stop the batch
                run.update(ok=False, slides=0, errors=[f"{type(exc).__name__}: {exc}"], warnings=[], notes=[])
            runs.append(run)
        z.writestr("report.json", json.dumps({"template": manifest.template, "version": manifest.version, "param": param,
                                              "runs": runs}, indent=2, default=str))
    return buf.getvalue(), runs
