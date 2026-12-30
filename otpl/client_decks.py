"""The decks of a client with several portfolios: what each portfolio's reports still miss, and making them all.

Reads the demo estate (otpl/estate.py). A deck goes out only when it is right: a page with something missing on it holds
the deck back until the data is there, the page is left out for that portfolio, or someone says it may go as it is."""
from __future__ import annotations

import io
import json
import re
import zipfile
from typing import Any

from . import estate as E, shared as S
from .client_settings import _empty, _leaf, _part, _rule_of, _Run
from .connect import linked, ready
from .inserts import inserts_of, manifest_with
from .params import SQL_PARAM, load_spec
from .portfolios import for_portfolio, portfolios

MAX_DECKS = 20  # about a second each: the browser asks for a few at a time


def _missing(c: dict, slug: str, spec: dict, src: Any, boxes: set[str]) -> tuple[list[dict], dict]:
    """The pages of one report with something missing for this portfolio, before anything is left out; and its settings.
    `boxes`: the report's charts, tables and texts. A page where all of those are empty has nothing to show."""
    from .inventory import TABLES, _FROM, pages

    run = _Run(spec, E.run_params(c, slug), src)
    out = []
    for page in pages(slug):
        if page["fixed"]:
            continue
        bad, tables, setting = [], set(), False
        full = 0
        for f in page["fields"]:
            k = _rule_of(f, run.fields)
            if k is None:
                continue
            if not _empty(_leaf(run.get(k), f[len(k) + 1:])):
                full += f in boxes
                continue
            bad.append(_part(f))
            query = str(run.fields[k].get("query", ""))
            unset = "benchmark_id" in run.values or "benchmark_id" in run.trace  # the only setting a page can wait for today
            if unset and run.values.get("benchmark_id") in (None, "") and ("benchmark" in str(run.fields[k].get("param", "")) or "benchmark_id" in SQL_PARAM.findall(query)):
                setting = True
            tables |= {t for t in _FROM.findall(query) if t in TABLES and not _any(src, t, c["like"])}
        if bad:
            out.append({"page": page["id"], "title": page["title"], "parts": list(dict.fromkeys(bad)), "all": not full and any(f in boxes for f in page["fields"]),
                        "fix": (["benchmark"] if setting else []) + sorted(tables)})
    return out, run.values


def _any(src: Any, table: str, pid: str) -> bool:
    if table not in E._tables()[1]:
        return True
    return bool(src.run(f'SELECT COUNT(*) AS n FROM "{table}" WHERE portfolio_id = :p', {"p": pid})[0]["n"])


def _inserts(c: dict, slug: str) -> list[dict]:
    """Inserts filled from our data that have none for this portfolio (`insert`: its id)."""
    out = []
    for i in inserts_of(c, slug):
        bad = [p["name"] for p in linked(i) if not E.link_value(c, p, p["link"])]
        if bad:
            out.append({"insert": i["id"], "page": None, "title": i["title"], "parts": bad, "all": True, "fix": []})
    return out


def grid(c: dict, slugs: list[str], doc: dict, on: str) -> dict:
    """{portfolios: [{id, name, kind, holds, benchmark}], reports: [{slug, name, cadence}], cells: {portfolio: {report: cell}}}.

    A cell: {usual, ready, missing: [{page | insert, title, parts, all, fix, choice}], waiting: [insert titles], off: [page titles],
    disclosures: [names], unknown: [names], setting}. `choice` is what was decided about a page with something missing: "out"
    (left out for this portfolio), "fine" (goes out as it is) or None, which holds the deck back. `usual`: a report portfolios of this kind get."""
    from .inventory import bindings, offered
    from .packs import SUITS

    src = E._tables()[0]
    by = {r["slug"]: r for r in offered() if r["slug"] in slugs}
    specs = {s: load_spec(bindings(s)) for s in by}
    models = {r["slug"]: r["manifest"] for r in E.reports() if r["slug"] in by}
    out: dict[str, Any] = {"portfolios": [], "reports": [{k: by[s][k] for k in ("slug", "name", "cadence", "purpose")} for s in dict.fromkeys(slugs) if s in by], "cells": {}}
    whole = {**c, "each": {k: {**v, "off": {}, "without": {}} for k, v in (c.get("each") or {}).items()}}  # to see also what was left out
    for p in portfolios(c):
        w, full = for_portfolio(c, p["id"]), for_portfolio(whole, p["id"])
        mine = (c.get("each") or {}).get(p["id"]) or {}
        cells, values = {}, {}
        for slug in by:
            m = models[slug]
            with E._LOCK:
                missing, values = _missing(w, slug, specs[slug], src, {s.id for s in m.slots})
            always = set((c.get("off") or {}).get(slug) or [])  # pages no portfolio of theirs gets
            missing = [x for x in missing if x["page"] not in always] + _inserts(full, slug)
            left, gone, fine = ((mine.get(k) or {}).get(slug) or [] for k in ("off", "without", "fine"))
            for x in missing:
                x["choice"] = "out" if x["page"] in left or x.get("insert") in gone else "fine" if x["page"] in fine and not x["all"] else None
            off = S.pages_off(w, slug, m)
            r = S.resolve(doc, manifest_with(S.without(m, off), inserts_of(w, slug)), w, on)
            waiting = [i["title"] for i in inserts_of(w, slug) if not ready(i)]
            cells[slug] = {"usual": p["kind"] in SUITS.get(slug, []), "ready": not r["unknown"] and not waiting and all(x["choice"] for x in missing), "missing": missing, "waiting": waiting,
                           "off": [s.section or "a page" for s in m.slides if s.slide_id in off], "disclosures": [d["name"] for d in r["disclosures"]], "unknown": [d["name"] for d in r["unknown"]]}
        out["cells"][p["id"]] = cells
        out["portfolios"].append({**{k: p[k] for k in ("id", "name", "kind")}, "holds": w["holds"], "benchmark": values.get("benchmark_name")})
    out["all"] = [{"slug": r["slug"], "name": r["name"], "cadence": r["cadence"], "for": SUITS.get(r["slug"], [])} for r in offered()]
    return out


def _file(*words: str) -> str:
    return " - ".join(re.sub(r"[^\w ().&-]+", " ", w).strip()[:60] for w in words) + ".pptx"


def make(c: dict, slugs: list[str], doc: dict, on: str) -> tuple[bytes, list[dict]]:
    """Every deck of every portfolio, for a day: (zip, [{portfolio, name, report, report_name, ok, slides, problems, file}]). A deck
    that isn't right is held back: it isn't in the zip, and `problems` says why. One portfolio's trouble doesn't stop the others."""
    from .api_shared import _problems
    from .inventory import report

    g = grid(c, slugs, doc, on)
    names = {r["slug"]: r["name"] for r in g["reports"]}
    todo = [(p, slug) for p in g["portfolios"] for slug in for_portfolio(c, p["id"])["reports"] if slug in names]
    if not todo:
        raise ValueError("no portfolio gets a report yet")
    if len(todo) > MAX_DECKS:
        raise ValueError(f"at most {MAX_DECKS} decks at a time here; this would be {len(todo)}")
    models = {r["slug"]: r["manifest"] for r in E.reports() if r["slug"] in names}
    buf, decks = io.BytesIO(), []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p, slug in todo:
            w, cell = for_portfolio(c, p["id"]), g["cells"][p["id"]][slug]
            d: dict[str, Any] = {"portfolio": p["id"], "name": p["name"], "report": slug, "report_name": names[slug], "ok": False, "slides": 0, "problems": held(cell), "file": None}
            decks.append(d)
            if d["problems"]:
                continue
            try:
                pages = S.Pages(doc=doc, on=on, client=w, report=slug, data=E.insert_data)
                deck, rep = S.render_with(pages, report(slug)["template"], models[slug], _values(w, slug), validate_ooxml=True)
                d.update(ok=rep.ok, slides=rep.slides_out, problems=[] if rep.ok else _problems(rep.findings))
            except Exception as exc:  # noqa: BLE001 - it is this deck's answer; the others still go
                d["problems"] = [str(exc)]
            if d["ok"]:
                d["file"] = _file(p["name"], names[slug])
                z.writestr(d["file"], deck)
        z.writestr("decks.json", json.dumps({"client": c["name"], "on": on, "decks": decks}, indent=2))
    return buf.getvalue(), decks


def _values(w: dict, slug: str) -> dict:
    """The report's data; where a page was left out or may go as it is, a setting only that page needs may be missing."""
    try:
        return E.data_for(w, slug=slug)
    except ValueError:
        return E.data_so_far(w, slug)[0]


def held(cell: dict) -> list[str]:
    """Why a deck can't go out, in words; empty when it can."""
    out = [f"{x['title']}: no data for {', '.join(x['parts'])}" if x["fix"] != ["benchmark"] else f"{x['title']}: no benchmark is set up" for x in cell["missing"] if not x["choice"]]
    out += [f"the insert {t} still shows typed values" for t in cell["waiting"]]
    return out + ([f"can't tell which disclosures apply: {', '.join(cell['unknown'])}"] if cell["unknown"] else [])
