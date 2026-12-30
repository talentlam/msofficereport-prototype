"""One client, many portfolios: each portfolio gets its own set of reports, one deck for each.

A client's record may list ``portfolios: [{id, name, kind, holds}]``. What was decided for each is kept with the client:
``each: {portfolio id: {reports, settings, holds, off, without, fine}}``: the reports it gets (left out: all the client's), a
benchmark of its own, what it invests in, pages left out (`off`, by report) and inserts left out (`without`), and pages that
may go out although part of them is empty (`fine`).

`for_portfolio` is the client as seen for one of them: a plain client whose data, settings, disclosures and pages are that
portfolio's, so whatever makes a deck for a client makes one for a portfolio. Pure: dicts in, dicts out."""
from __future__ import annotations

from typing import Any


def portfolios(c: dict | None) -> list[dict]:
    """A client's portfolios, when there is more than one to choose between."""
    have = (c or {}).get("portfolios") or []
    return have if len(have) > 1 else []


def _joined(a: dict | None, b: dict | None) -> dict:
    return {k: list(dict.fromkeys([*((a or {}).get(k) or []), *((b or {}).get(k) or [])])) for k in {**(a or {}), **(b or {})}}


def for_portfolio(c: dict, pid: str) -> dict:
    p = next((p for p in portfolios(c) if p["id"] == pid), None)
    if p is None:
        raise KeyError(f"{c.get('name', 'this client')} has no portfolio '{pid}'")
    e = (c.get("each") or {}).get(pid) or {}
    gone = e.get("without") or {}
    out = {k: v for k, v in c.items() if k not in ("portfolios", "each")}
    return {**out, "like": pid, "portfolio": {"id": pid, "name": p["name"]}, "holds": e.get("holds") or p.get("holds") or c.get("holds") or [],
            "settings": {**(c.get("settings") or {}), **(e.get("settings") or {})}, "off": _joined(c.get("off"), e.get("off")),
            "inserts": {slug: [i for i in x if i.get("id") not in (gone.get(slug) or [])] for slug, x in (c.get("inserts") or {}).items()},
            "fine": e.get("fine") or {}, "reports": list(e["reports"] if e.get("reports") is not None else c.get("reports") or [])}


def decks_of(c: dict) -> list[dict]:
    """The client once per deck run: itself, or once for each portfolio that gets something."""
    have = portfolios(c)
    if not have:
        return [c]
    return [x for x in (for_portfolio(c, p["id"]) for p in have) if x["reports"]]


def getting(c: dict, slug: str) -> list[dict]:
    """The portfolios that get one report."""
    return [x["portfolio"] for x in decks_of(c) if x.get("portfolio") and slug in x["reports"]]


def as_report(c: dict, slug: str, base: str | None, only: list[str] | None = None) -> dict:
    """The client as a receiver of a report that isn't on their record yet (`slug`), with the pages they had off in the one it
    started from (`base`). `only`: the portfolios chosen for it; otherwise those that get `base`, or all."""
    def moved(x: dict | None) -> dict:
        return {slug: (x or {}).get(base or "") or []}

    had = {p["id"] for p in getting(c, base)} if base else set()
    each = {}
    for p in portfolios(c):
        e = (c.get("each") or {}).get(p["id"]) or {}
        gets = p["id"] in only if only is not None else p["id"] in had if had else True
        each[p["id"]] = {**e, "reports": [slug] if gets else [], "off": moved(e.get("off")), "without": moved(e.get("without"))}
    return {**c, "reports": [slug], "off": moved(c.get("off")), "inserts": moved(c.get("inserts")), **({"each": each} if each else {})}


def shown_name(c: dict) -> str:
    """Whose deck: the client's name, and the portfolio's when they have several."""
    return f"{c['name']} · {c['portfolio']['name']}" if c.get("portfolio") else c["name"]


# ------------------------------------------------------------------ pages with nothing on them
def _filled(v: Any) -> bool:
    if isinstance(v, list):
        return any((r.get("row_type") or "detail") not in ("total", "subtotal") for r in v if isinstance(r, dict)) or any(not isinstance(r, dict) for r in v)
    if isinstance(v, dict):
        return any(_filled(x) for x in v.values())
    return v not in (None, "")


def empty_pages(m, payload: dict) -> list[str]:
    """The titles of pages whose every table, chart and text came back empty: such a deck must not go out. A part
    marked optional may be empty, and the shared disclosures are filled later."""
    out = []
    later = m.shared.disclosures.slot if m.shared and m.shared.disclosures else None
    for k, s in enumerate(m.slides):
        parts = [x for x in m.slots if x.locator.slide_id == s.slide_id and x.type != "toc" and x.id != later]
        if parts and not s.repeat and not s.include_if and not any(x.optional or _filled(payload.get(x.id)) for x in parts):
            out.append(s.section or f"page {k + 1}")
    return out
