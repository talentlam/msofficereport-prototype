"""Decks to practise with: finished reports as a client would hold them, with figures typed in and no trace of our own names.

Two are custom reports of the made-up firm; one is in a client's own words, with a page we have no data for. The figures
are those of the data store, so a report uploaded and matched to it can be checked against what was typed."""
from __future__ import annotations

import functools
import io
from typing import Any

DAY = "2026-10-15"
DECKS: list[dict[str, Any]] = [
    {"id": "wealth-review", "report": "wealth-review", "client": "GBP", "file": "Family wealth review.pptx", "name": "Family wealth review", "level": "Start here",
     "about": "A custom report for one family. Everything on it is in the data store."},
    {"id": "treasury-board-pack", "report": "treasury-board-pack", "client": "LIT-07", "file": "Treasury board pack.pptx", "name": "Treasury board pack", "level": "Many portfolios",
     "about": "A custom report on cash and risk, for an insurer with ten portfolios. Try it for three of them."},
    {"id": "bond-review", "report": None, "client": "LIT-01", "file": "Bond portfolio review.pptx", "name": "Bond portfolio review", "level": "Harder",
     "about": "In the client's own words, with a disclaimer up front and one page the data store has nothing for."},
]


def typed(deck: bytes) -> bytes:
    """A finished deck without our names for its parts: what is left is what anyone sees in PowerPoint."""
    from pptx import Presentation

    from .ooxml import iter_shapes

    prs = Presentation(io.BytesIO(deck))
    for s in prs.slides:
        for sh in iter_shapes(s.shapes):
            what = "Table" if getattr(sh, "has_table", False) and sh.has_table else "Chart" if getattr(sh, "has_chart", False) and sh.has_chart else \
                "TextBox" if getattr(sh, "has_text_frame", False) and sh.has_text_frame and sh.text_frame.text.strip() else "Rectangle"
            for el in sh._element.xpath(".//p:cNvPr")[:1]:
                el.set("name", f"{what} {sh.shape_id}")
                el.attrib.pop("descr", None)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def report_deck(slug: str, who: str, day: str = DAY) -> bytes:
    """One of the made-up firm's reports, made for a client (or one of their portfolios), with everything typed in."""
    from . import estate as E, shared as S, workspace
    from .inventory import bindings, report, workbook
    from .models import Manifest

    with workspace.use("demo"):
        c = E.find(who)
        if c is None:
            raise KeyError(f"no client '{who}'")
        c = {**c, "region": c.get("region") or "US"}
        r = report(slug)
        pages = S.Pages(doc=E.demo_doc(day), on=day, client=c, report=slug, data=E.insert_data)
        deck, rep = S.render_with(pages, r["template"], Manifest.model_validate(r["manifest"]), E.data_for(c, bindings(slug), workbook(), slug), validate_ooxml=False)
    if not rep.ok:
        raise ValueError(f"{c['name']} doesn't have all the data for this report")
    return typed(deck)


@functools.lru_cache(maxsize=None)
def build(deck_id: str) -> bytes:
    d = next((d for d in DECKS if d["id"] == deck_id), None)
    if d is None:
        raise KeyError(f"no practice deck '{deck_id}'")
    return report_deck(d["report"], d["client"]) if d["report"] else _bond_review(d["client"])


def _bond_review(who: str) -> bytes:
    """A client's own layout and headings, with the store's figures for one of their portfolios."""
    from pptx import Presentation

    from . import estate as E, text as T
    from .ooxml import move_slide
    from .sample_requests import deck

    c = E.find(who)
    d = E.data_for(c)
    f = lambda v, how: "" if v is None else T.apply_filters(v, T.parse_filters("|" + how))  # noqa: E731
    line = lambda r, *cols: [f(r.get(k), how) if how else str(r.get(k) or "") for k, how in cols]  # noqa: E731
    body = lambda k: [r for r in d[k] if r.get("row_type") != "total"]  # noqa: E731
    total = lambda k: [r for r in d[k] if r.get("row_type") == "total"]  # noqa: E731
    b, usd, pct = d["bond_summary"], "currency:USD", "pct:1"
    quality = [line(r, ("rating", ""), ("market_value", usd), ("weight", pct)) for r in body("credit_quality")]
    t = total("credit_quality")[0]
    top = [line(r, ("issuer", ""), ("coupon", "pct:2"), ("maturity", "date:%b %Y"), ("rating", ""), ("market_value", usd)) for r in body("bond_holdings")]
    series = lambda k: [(n, [r[n] for r in d[k]]) for n in d[k][0] if n not in ("category", "row_type")]  # noqa: E731
    plain = lambda s: s.replace("**", "").replace("_", "")  # noqa: E731
    out = deck([
        dict(t="At a glance", text=[f"Fund value {f(b['market_value'], usd)}   Yield to maturity {f(b['yield'], 'pct:2')}   Average coupon {f(b['coupon'], 'pct:2')}"],
             charts=[("DOUGHNUT", [r["category"] for r in d["bond_sectors_chart"]], [("Share", [r["Weight"] for r in d["bond_sectors_chart"]])])]),
        dict(t="How safe are the issuers?", tables=[(["Grade", "Worth", "% of fund"], quality + [["Total", f(t["market_value"], usd), f(t["weight"], pct)]])]),
        dict(t="Ten largest positions", tables=[(["Borrower", "Pays", "Falls due", "Grade", "Worth"], top[:10])]),
        dict(t="How we did", tables=[(["Over", "Fund", "Index", "+/-"], [line(r, ("period", ""), ("portfolio", "signed_pct:1"), ("benchmark", "signed_pct:1"), ("excess", "signed_pct:1")) for r in d["returns"]])],
             charts=[("LINE", [r["category"] for r in d["performance_chart"]], [("Fund" if n == "Portfolio" else "Index", v) for n, v in series("performance_chart")])]),
        dict(t="Funding level", tables=[(["Date", "Assets", "Liabilities", "Funded"], [["Sep 2026", "$61.2m", "$57.9m", "106%"], ["Jun 2026", "$60.0m", "$58.4m", "103%"]])]),
        dict(t="From the manager", text=[plain(d["bond_commentary"])]),
    ], f"{c['portfolio']['name']}", c["name"], when="Quarter ended 30 September 2026")
    prs = Presentation(io.BytesIO(out))
    move_slide(prs, list(prs.slides)[-1], 1)  # the disclaimer up front
    buf = io.BytesIO()
    prs.save(buf)
    return typed(buf.getvalue())
