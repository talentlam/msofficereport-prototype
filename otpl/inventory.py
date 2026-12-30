"""A demo report inventory and data-readiness recommendations, for the guided-journey prototypes.

The inventory is generated in code: six standard packs (otpl/packs.py) and six reports that are subsets of the
sample's slides, so the repository holds no client deck or data. Recommending reports to a client is deterministic and explainable:

- **Data readiness:** run the report's data journey (``pipeline.journey``) for that client and count the contract
  fields that come back filled. A field that comes back empty names the table that has no rows for the client.
- **Peers:** which clients like this one (same segment) already receive the report.

No AI is involved here; an assistant can call the same endpoints and explain the result.
"""
from __future__ import annotations

import functools
import io
import re
from typing import Any

from . import workspace
from .models import Manifest
from .packs import PACKS, SUITS, TABLES as PACK_TABLES

# Reports in the demo inventory: which template slides (by position in the sample) each one keeps.
REPORTS: list[dict[str, Any]] = [
    # the standard packs (otpl/packs.py): decks of their own, new, so nobody receives them yet
    *({"slug": slug, "pack": True, "used_by": [], **{k: p[k] for k in ("cover", "name", "cadence", "purpose")}} for slug, p in PACKS.items()),
    {"slug": "quarterly-investment-report", "cover": "house-cover", "name": "Quarterly investment report", "keep": None, "cadence": "Quarterly",
     "purpose": "The full pack: summary, activity, holdings, performance, funds and commentary.", "used_by": ["GBP", "GGP"]},
    {"slug": "portfolio-snapshot", "cover": "plain-cover", "name": "Portfolio snapshot", "keep": [0, 2, 4, 9], "cadence": "Monthly",
     "purpose": "Value, allocation and the top 10 holdings on one page.", "used_by": ["GBP"]},
    {"slug": "performance-review", "cover": "house-cover", "name": "Performance review", "keep": [0, 2, 5, 9], "cadence": "Quarterly",
     "purpose": "Growth against the benchmark and returns by period.", "used_by": ["GGP"]},
    {"slug": "activity-statement", "cover": "plain-cover", "name": "Activity statement", "keep": [0, 3, 9], "cadence": "Monthly",
     "purpose": "Every transaction in the period, with net cash flow.", "used_by": ["GBP", "GGP"]},
    {"slug": "fund-review", "cover": "private-cover", "name": "Fund review", "keep": [0, 6, 7, 9], "cadence": "Semi-annual",
     "purpose": "Funds by asset class and a side-by-side fund comparison.", "used_by": []},
    {"slug": "market-letter", "cover": "private-cover", "name": "Market commentary letter", "keep": [0, 8, 9], "cadence": "Quarterly",
     "purpose": "The investment team's commentary and outlook.", "used_by": ["GBP"]},
    # custom reports, each put together for one or two clients from pages of ours (otpl/custom.py): kept out of what is offered to others
    {"slug": "wealth-review", "assembled": [("equity-pack", "Portfolio summary"), ("equity-pack", "Top 10 holdings"), ("equity-pack", "Performance"), ("accounting-pack", "Fees and charges"), ("equity-pack", "Market commentary")],
     "cover": "private-cover", "name": "Family wealth review", "cadence": "Quarterly", "purpose": "One family's own report: summary, holdings, performance, fees and commentary.", "used_by": ["GBP"]},
    {"slug": "treasury-board-pack", "assembled": [("cash-pack", "Cash at a glance"), ("cash-pack", "When the cash falls due"), ("cash-pack", "Money in and out"), ("regulatory-pack", "Checks against limits"), ("regulatory-pack", "Stress tests")],
     "cover": "plain-cover", "name": "Treasury board pack", "cadence": "Monthly", "purpose": "Cash and risk on five pages, for the boards of two insurers.", "used_by": []},
]

# Clients: two existing ones (all data), two new ones whose data is only partly there.
CLIENTS: list[dict[str, Any]] = [
    {"id": "GBP", "client": "Northwind Family Office", "name": "Global Balanced Portfolio", "segment": "Family office", "new": False},
    {"id": "GGP", "client": "Woodgrove Foundation", "name": "Global Growth Portfolio", "segment": "Foundation", "new": False},
    {"id": "CPF", "client": "Contoso Pension Fund", "name": "Contoso Liability-Driven Portfolio", "segment": "Pension", "new": True,
     "like": "GGP", "benchmark": "BM-GROWTH", "tables": ["portfolios", "allocation", "holdings", "performance", "returns", "bonds"]},
    {"id": "FCT", "client": "Fabrikam Charitable Trust", "name": "Fabrikam Endowment Portfolio", "segment": "Foundation", "new": True,
     "like": "GBP", "benchmark": None, "tables": ["portfolios", "allocation", "performance", "returns", "transactions", "commentary", "ledger", "lots", "tax_lots", "fees", *(t for t in PACK_TABLES if t.startswith("e") and t not in ("equity_facts", "exposures"))]},
    # one client with many portfolios (otpl/portfolios.py): each gets its own set of reports
    {"id": "LIT", "client": "Litware Insurance Group", "name": "10 portfolios", "segment": "Institution", "new": True, "like": "LIT-01"},
]
_ALL = ["portfolios", "allocation", "holdings", "performance", "returns", "transactions", "commentary", "limits", "exposures", "liquidity", "stress"]
_BONDS, _CASH = [*_ALL, "bonds"], ["portfolios", "commentary", "cash", "cash_flows", "limits", "exposures", "liquidity", "stress"]
PORTFOLIOS: list[dict[str, Any]] = [
    {"id": "LIT-01", "of": "LIT", "name": "Life Fund Bonds", "kind": "Bonds", "holds": ["Bonds"], "benchmark": "BM-BOND", "size": 3.1, "tables": _BONDS},
    {"id": "LIT-02", "of": "LIT", "name": "Annuity Matching", "kind": "Bonds", "holds": ["Bonds", "Derivatives"], "benchmark": "BM-BOND", "size": 5.4, "tables": _BONDS},
    {"id": "LIT-03", "of": "LIT", "name": "Corporate Credit", "kind": "Bonds", "holds": ["Bonds"], "benchmark": "BM-BOND", "size": 1.2, "tables": _BONDS},
    {"id": "LIT-04", "of": "LIT", "name": "Short Duration", "kind": "Bonds", "holds": ["Bonds"], "benchmark": None, "size": .8, "tables": _BONDS},  # nobody chose a benchmark
    {"id": "LIT-05", "of": "LIT", "name": "Inflation-Linked", "kind": "Bonds", "holds": ["Bonds"], "benchmark": "BM-BOND", "size": .5,
     "tables": [t for t in _BONDS if t not in ("performance", "returns")]},  # opened this quarter: no track record yet
    {"id": "LIT-06", "of": "LIT", "name": "Operating Cash", "kind": "Cash", "holds": ["Funds"], "benchmark": None, "size": .4, "tables": _CASH},
    {"id": "LIT-07", "of": "LIT", "name": "Claims Reserve", "kind": "Cash", "holds": ["Funds"], "benchmark": None, "size": 1.6, "tables": _CASH},
    {"id": "LIT-08", "of": "LIT", "name": "Collateral", "kind": "Cash", "holds": ["Funds", "Derivatives"], "benchmark": None, "size": .7, "tables": _CASH},
    {"id": "LIT-09", "of": "LIT", "name": "With-Profits Growth", "kind": "Multi-asset", "holds": ["Equities", "Bonds", "Funds"], "benchmark": "BM-BAL-6040", "size": 2.2},
    {"id": "LIT-10", "of": "LIT", "name": "Derivatives Overlay", "kind": "Derivatives", "holds": ["Derivatives"], "benchmark": None, "size": .3, "tables": ["portfolios", "limits", "exposures", "liquidity", "stress"]},
]


def client(cid: str) -> dict:
    """A demo client by id: {id, client, name, segment, new, like}. The made-up ones have a borrowed portfolio."""
    from . import estate

    known = next((c for c in CLIENTS if c["id"] == cid), None)
    if known:
        return known
    c = estate.client(cid)
    if c is None:
        raise KeyError(f"no client '{cid}'")
    return {"id": cid, "client": c["name"], "name": next(x["name"] for x in CLIENTS if x["id"] == c["like"]), "segment": c["type"], "new": False, "like": c["like"]}


@functools.lru_cache(maxsize=1)
def workbook() -> bytes:
    from .packs import add_to_workbook
    from .sample import ALL_TABLES, sample_data_workbook

    many = {p["of"] for p in PORTFOLIOS}
    named = {c["id"]: c["client"] for c in CLIENTS}
    single = [c for c in CLIENTS if c["id"] not in many]
    each = [{**p, "client": named[p["of"]], "like": p["id"]} for p in PORTFOLIOS]
    data = sample_data_workbook([c for c in single if c["new"]] + [{**p, "tables": p.get("tables") or ALL_TABLES} for p in each], {"BM-BOND": "Global Bond Index"})
    return add_to_workbook(data, [{"id": c["id"], "like": c.get("like", c["id"]), "tables": c.get("tables"), "size": c.get("size", 1.0)} for c in [*single, *each]])


@functools.lru_cache(maxsize=None)
def bindings(slug: str | None = None) -> str:
    """A report's SQL rules without the disclosures: in the inventory's reports those come from the shared pages."""
    from . import packs
    from .sample import SAMPLE_BINDINGS

    spec = next((r for r in REPORTS if r["slug"] == slug), {})
    if spec.get("assembled"):
        text = packs.bindings(fields=frozenset(f for r, t in spec["assembled"] for p in pages(r) if p["title"] == t for f in p["fields"]))
    else:
        text = packs.bindings(slug) if slug in PACKS else SAMPLE_BINDINGS.split("  disclosures:\n")[0]
    return re.sub(r"example: quarterly\b", f"example: {frequency(slug)}", text, count=1)


def frequency(slug: str | None) -> str:
    """How often a report goes out unless a client asks otherwise: a monthly statement covers a month."""
    cadence = next((r["cadence"] for r in REPORTS if r["slug"] == slug), "Quarterly")
    return cadence.lower().replace("-", "")


def shared_pages(m: dict, name: str, cover: str) -> dict:
    """Which of a report's pages are the shared ones: its cover, with this report's name on it, and its disclosures."""
    toc = next((x["locator"]["slide_id"] for x in m["slots"] if x["type"] == "toc"), None)
    first = next(x["slide_id"] for x in m["slides"] if x["slide_id"] != toc)
    return {"cover": {"page": cover, "slide_id": first, "fields": {
        "report": name.upper(), "title": "{{portfolio.name}}", "client": "Prepared for {{client.name}}",
        "date": "Period ending {{period.end|date:%B %d, %Y}}"}}, "disclosures": {"slot": "disclosures"}}


@functools.lru_cache(maxsize=None)
def report(slug: str) -> dict:
    """{template: bytes, manifest: dict, slides: [titles]} for one inventory report (built once, then cached)."""
    from pptx import Presentation

    from . import packs
    from .analyze import analyze
    from .ooxml import delete_slide
    from .sample import build_template, sample_manifest

    spec = next((r for r in REPORTS if r["slug"] == slug), None)
    if spec is None:
        raise KeyError(f"no report '{slug}'")
    if spec.get("assembled"):
        from .custom import assemble

        got = assemble(spec["name"], [{"report": r, "page": next(p["id"] for p in pages(r) if p["title"] == t)} for r, t in spec["assembled"]], spec["cover"])
        data, m = got["template"], got["manifest"]
    elif spec.get("pack"):
        data = packs.build(slug)
        m = packs.manifest(slug, data)
    else:
        base = sample_manifest()
        prs = Presentation(io.BytesIO(build_template()))
        if spec["keep"] is not None:
            for k, s in reversed(list(enumerate(prs.slides))):
                if k not in spec["keep"]:
                    delete_slide(prs, s)
        for sh in prs.slides[0].shapes:  # the cover names this report
            if sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    for run in p.runs:
                        if run.text.strip() == "QUARTERLY INVESTMENT REPORT":
                            run.text = spec["name"].upper()
        buf = io.BytesIO()
        prs.save(buf)
        data = buf.getvalue()
        m = analyze(data, slug, base)["manifest"]
    m["template"] = slug
    m["shared"] = shared_pages(m, spec["name"], spec["cover"])
    titles = []
    for s in Presentation(io.BytesIO(data)).slides:
        t = next((sh.text_frame.text.strip() for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()
                  and "{{" not in sh.text_frame.text), "")
        titles.append(t.title() if t.isupper() else t)
    return {"template": data, "manifest": m, "slides": titles}


@functools.lru_cache(maxsize=None)
def pages(slug: str) -> list[dict]:
    """A report's pages: [{id, title, fixed, fields}]. `fixed` (cover, contents, disclosures) can't be switched off for a
    client; `fields` is the data the page shows."""
    from pptx import Presentation

    from .shared import _tokens, fixed_pages

    r = report(slug)
    m = Manifest.model_validate(r["manifest"])
    fixed = fixed_pages(m)
    return [{"id": s.slide_id, "title": t, "fixed": fixed.get(s.slide_id),
             "fields": [x.id for x in m.slots if x.locator.slide_id == s.slide_id] + sorted(x for x in _tokens(s) if not x.startswith("slide."))}
            for s, t in zip(Presentation(io.BytesIO(r["template"])).slides, r["slides"])]


def _label(path: str, m: Manifest) -> str:
    info = m.fields.get(path)
    if info is not None and getattr(info, "description", ""):
        return info.description
    return path.replace("_", " ").replace(".", " · ")


TABLES = {"portfolios", "allocation", "transactions", "holdings", "performance", "returns", "funds", "commentary",
          "portfolio_benchmarks", "benchmarks", *PACK_TABLES}
_FROM = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_]\w*)", re.I)


def _no_rows(out: Any) -> bool:
    """A table or chart that came back with no real rows (none, or only an empty total row)."""
    if not isinstance(out, dict) or "rows" not in out:
        return False
    sample = out.get("sample") or []
    return out["rows"] == 0 or (bool(sample) and len(sample) >= out["rows"] and all(
        set(r) <= {"row_type"} or r.get("row_type") in ("total", "subtotal") for r in sample))


def readiness(slug: str, cid: str, settings: dict | None = None) -> dict:
    """How much of this report the client's data fills: {ready, total, percent, gaps: [{field, label, why, tables}]}.
    `settings`: what was chosen for them (otpl/estate.py run_params)."""
    from .estate import client as estate_client, run_params

    c = {**(estate_client(cid) or {"id": cid}), "settings": settings or {}}
    return _readiness(slug, tuple(sorted(run_params(c, slug).items())))


@functools.lru_cache(maxsize=256)
def _readiness(slug: str, params: tuple) -> dict:
    from .estate import has_rows
    from .pipeline import journey

    r = report(slug)
    m = Manifest.model_validate(r["manifest"])
    j = journey(m, bindings(slug), workbook(), params=dict(params))
    pid = dict(params)["portfolio_id"]
    fields = [n for n in j["nodes"] if n["id"].startswith("f:") and n.get("required", True)]
    gaps, needs = [], []
    for n in fields:
        rule = n.get("rule") or {}
        tables = sorted({t for t in _FROM.findall(rule.get("query") or "") if t in TABLES})
        ok = n.get("status") == "ok" and not _no_rows(n.get("output"))
        sources = tables or (["client settings"] if rule.get("kind") == "param" else ["typed in"])
        # what to fix: a failure caused by a missing client setting (the benchmark) is fixed there, not in its table
        # (and, when its table has nothing for them either, there too: both are asked for at once)
        fix = ["client settings", *(t for t in tables if not has_rows(t, pid))] if not ok and "benchmark" in str(n.get("error") or "").lower() else sources
        needs.append({"field": n["name"], "label": _label(n["name"], m), "kind": n.get("kind"), "sources": sources,
                      "fix": fix, "ok": ok})
        if ok:
            continue
        if n.get("status") in ("empty", "ok") or not n.get("error"):
            why = f"no rows for this client in {', '.join(tables)}" if tables else "comes back empty for this client"
        else:
            why = str(n.get("error"))
            if "benchmark" in why.lower() or n["name"].startswith("benchmark"):
                why = "no benchmark is set up for this client"
        gaps.append({"field": n["name"], "label": _label(n["name"], m), "why": why, "tables": tables,
                     "status": n.get("status")})
    total = len(fields)
    ready = total - len(gaps)
    return {"ready": ready, "total": total, "percent": round(100 * ready / total) if total else 100, "gaps": gaps,
            "needs": needs}


def offered() -> list[dict[str, Any]]:
    """The reports anyone can be given: all but those put together for one or two clients. None in an empty workspace."""
    return [r for r in listed() if not r.get("assembled")]


def listed() -> list[dict[str, Any]]:
    return [] if workspace.mine() else REPORTS


def inventory() -> dict:
    """The reports and clients, without the files: what a picker shows."""
    from .contract import contract_summary

    reports = []
    for spec in listed():
        r = report(spec["slug"])
        m = Manifest.model_validate(r["manifest"])
        reports.append({k: spec[k] for k in ("slug", "name", "purpose", "cadence", "used_by")}
                       | {"pack": bool(spec.get("pack")), "own": bool(spec.get("assembled")), "suits": SUITS.get(spec["slug"], []), "slides": r["slides"], "pages": pages(spec["slug"]), "fields": len(contract_summary(m))})
    return {"reports": reports, "clients": [{k: c[k] for k in ("id", "client", "name", "segment", "new")} | ({"new": True} if workspace.mine() else {}) for c in CLIENTS]}


def recommend(cid: str, settings: dict | None = None) -> dict:
    """Every inventory report ranked for this client: data readiness first, then what similar clients receive."""
    from .estate import client as estate_client

    c = client(cid)
    gets = (estate_client(cid) or {}).get("reports") or []
    peers = {p["id"]: p for p in CLIENTS if p["id"] != cid}
    items = []
    for spec in offered():
        rd = readiness(spec["slug"], cid, settings)
        same = [peers[p]["client"] for p in spec["used_by"] if p in peers and peers[p]["segment"] == c["segment"]]
        others = [peers[p]["client"] for p in spec["used_by"] if p in peers and peers[p]["segment"] != c["segment"]]
        reasons = []
        if rd["percent"] == 100:
            reasons.append("all the data it needs is there for this client")
        elif rd["percent"] >= 60:
            reasons.append(f"{rd['total'] - rd['ready']} of {rd['total']} fields need data first")
        else:
            reasons.append(f"most of its data is missing for this client ({rd['ready']} of {rd['total']} fields)")
        if same:
            reasons.append(f"sent to {', '.join(same)} ({c['segment'].lower()}, like this client)")
        elif others:
            reasons.append(f"sent to {', '.join(others)}")
        score = rd["percent"] / 100 * 0.75 + (0.25 if same else 0.12 if others else 0)
        verdict = "ready" if rd["percent"] == 100 else "gaps" if rd["percent"] >= 60 else "missing"
        items.append({"slug": spec["slug"], "name": spec["name"], "purpose": spec["purpose"], "cadence": spec["cadence"],
                      "readiness": rd, "peers_same": same, "peers_other": others, "reasons": reasons,
                      "score": round(score, 3), "verdict": verdict, "current": cid in spec["used_by"] or spec["slug"] in gets})
    items.sort(key=lambda x: (-x["score"], x["name"]))
    return {"client": {k: c[k] for k in ("id", "client", "name", "segment", "new")}, "items": items}
