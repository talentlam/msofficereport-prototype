"""A client's sample compared page by page with the reports we have.

The sample is read as a request, never onboarded: for each of its pages the closest three of ours are found, with
what both show and what only theirs has. It is a shortlist. A person decides, because pages that look alike can mean
different things and pages in other words can be the same (measured in docs/ONBOARDING-FLOW.md). Rules only, no AI.
"""
from __future__ import annotations

import dataclasses
import functools
import io
import re
from typing import Any

from pptx import Presentation

SURE, CLOSE, LEAD, COLUMNS = 0.72, 0.45, 0.08, 0.7  # tuned on otpl/sample_requests.py; tests/test_compare.py keeps the bar

# Words that mean the same on a report page; the first of each line stands for all of them.
_SAME = """weight percent allocation exposure share
rating credit quality band
maturity ladder bucket years mature
issuer bond fixedincome sovereign
holding security company stock position investment name own
benchmark index market
portfolio fund you
difference active relative excess +/-
country geographic region geography
contributor detractor attribution helped hurt winner loser
gain realised realized loss
transaction trade activity
amount current this
previous prior last
line description item
bought acquired
income profit expense
asset
commentary comment outlook review
carbon emission footprint emitter
engagement stewardship conversation
exclusion screen policy
limit threshold
result status outcome
topic theme issue
fee charge
basis
summary overview glance snapshot
largest top ten 10 biggest
return performance
sector industry segment
esg sustainability environmental"""
_PHRASES = {"fixed income": "bond", "market value": "marketvalue", "capital gain": "gain", "balance sheet": "asset", "net asset": "asset",
            "financial position": "asset", "charged on": "basis", "net amount": "amount", "gain/loss": "gain", "profit and loss": "income expense"}
_CANON = {w: line.split()[0] for line in _SAME.splitlines() for w in line.split()} | {"value": "marketvalue"}
_STOP = set("of the and to vs a an in on what by for still quarterly report net list your our with this page how did when over time".split())


def _one(w: str) -> str:
    if w in _CANON:
        return _CANON[w]
    s = re.sub(r"s$", "", w) if len(w) > 3 else w
    return _CANON.get(s, s)


def words(text: str) -> set[str]:
    t = text.lower().replace("_", " ")
    for a, b in _PHRASES.items():
        t = t.replace(a, b)
    return {_one(w) for w in re.findall(r"[a-z0-9]+|\+/-", t)} - _STOP


def concept(header: str) -> str:
    """A column header as one idea: "% of portfolio", "Weight" and "Share" are the same column."""
    h = re.sub(r"\(.*?\)", "", header.lower().replace("_", " "))
    if re.search(r"%|\bpercent", h):
        return "weight"
    h = re.sub(r"^(avg|average|net|qtd|qtr|trade)\s+", "", h.strip())
    h = re.sub(r"^(previous|prior|current|last|this) (period|quarter|month|year)$", r"\1", h)
    for a, b in _PHRASES.items():
        h = h.replace(a, b)
    return " ".join(_one(w) for w in re.findall(r"[a-z0-9/]+|\+/-", h))


@dataclasses.dataclass
class Page:
    title: str = ""
    about: set[str] = dataclasses.field(default_factory=set)        # words of the title
    columns: list[dict[str, str]] = dataclasses.field(default_factory=list)  # per table: idea -> header as written
    labels: set[str] = dataclasses.field(default_factory=set)       # row names and chart categories
    charts: int = 0
    body: str = ""
    picture: bool = False


def read(slide) -> Page:
    from .ooxml import iter_shapes

    p, texts = Page(), []
    for sh in iter_shapes(slide.shapes):
        if getattr(sh, "has_table", False) and sh.has_table:
            rows = [[c.text.strip() for c in r.cells] for r in sh.table.rows]
            if rows:
                p.columns.append({concept(h): h for h in rows[0] if h})
                p.labels |= {r[0].lower() for r in rows[1:] if r and r[0]}
        elif getattr(sh, "has_chart", False) and sh.has_chart:
            p.charts += 1
            try:
                p.labels |= {str(c).strip().lower() for c in sh.chart.plots[0].categories}
            except (IndexError, KeyError, ValueError, AttributeError):  # a chart kind python-pptx can't read: its title still counts
                pass
        elif sh.shape_type == 13:
            p.picture = True
        elif sh.has_text_frame and sh.text_frame.text.strip():
            size = max((r.font.size.pt for q in sh.text_frame.paragraphs for r in q.runs if r.font.size), default=0)
            texts.append((not (sh.is_placeholder and "itle" in sh.name), sh.top or 0, -size, " ".join(sh.text_frame.text.split())))
    texts.sort()
    if texts and len(texts[0][3]) < 80:
        p.title = texts.pop(0)[3]
    p.about, p.body = words(p.title), " ".join(t for *_, t in texts)
    p.labels -= {"total", ""}
    return p


def score(theirs: Page, ours: Page) -> tuple[float, dict[str, list[str]]]:
    """How likely both say the same (0 to 1), and the columns behind it: on both, only on theirs."""
    title = len(theirs.about & ours.about) / max(1, len(theirs.about | ours.about))
    names = len(theirs.labels & ours.labels) / len(theirs.labels) if len(theirs.labels) > 1 else 0
    hint = min(1.0, max(2 * title, 1.5 * names))
    if theirs.columns:
        want = {k: v for t in theirs.columns for k, v in t.items()}
        have = max((t for t in ours.columns), key=lambda t: len(want.keys() & t.keys()), default={})
        both = [v for k, v in want.items() if k in have]
        why = {"both": both, "theirs_only": [v for k, v in want.items() if k not in have]}
        return (0.7 * len(both) / max(1, len(want)) + 0.3 * hint if have else 0.0), why
    said = set(re.findall(r"[a-z]{5,}", theirs.body.lower()))
    if not theirs.charts and len(said) > 12:  # a page of text
        if ours.columns or ours.charts:
            return 0.5 * title, {}
        return min(1.0, 1.6 * len(said & set(re.findall(r"[a-z]{5,}", ours.body.lower()))) / len(said) + 0.2 * title), {}
    if not ours.columns and not ours.charts:
        return 0.5 * title, {}
    w = words(re.sub(r"[$€£]?[\d.,]+[%mkbn]*", " ", theirs.body))
    return min(1.0, 1.4 * title + 0.6 * max(names, len(w & words(ours.body)) / len(w) if w else 0)), {}


# ------------------------------------------------------------------ our pages
@functools.lru_cache(maxsize=None)
def sample_deck(slug: str) -> tuple[bytes, list[int | None]]:
    """One of our reports filled with the sample client's data, and which template slide each page came from."""
    from . import inventory as I
    from .data import resolve_bindings
    from .engine import render
    from .models import Manifest

    r = I.report(slug)
    payload = resolve_bindings(I.bindings(slug), I.workbook(), {"portfolio_id": "GBP"})[0]
    deck, rep = render(r["template"], Manifest.model_validate(r["manifest"]), {**payload, "disclosures": "The shared disclosures go here."})
    return deck, rep.slide_sources


@functools.lru_cache(maxsize=1)
def our_pages() -> dict[str, dict[str, Any]]:
    """Every page of our reports once, though several reports may hold it: {key: {title, reports, report, slide, fields, read}}.
    Covers, contents and disclosures are left out: those are shared."""
    from . import inventory as I
    from .shared import _tokens

    out: dict[str, dict[str, Any]] = {}
    for spec in (r for r in I.REPORTS if not r.get("assembled")):  # one client's own report isn't one to start from
        slug, r = spec["slug"], I.report(spec["slug"])
        slots: dict[int, list[dict]] = {}
        for s in r["manifest"]["slots"]:
            slots.setdefault(s["locator"]["slide_id"], []).append(s)
        for slide, title in zip(Presentation(io.BytesIO(r["template"])).slides, r["slides"]):
            here = slots.get(slide.slide_id, [])
            ids = [s["id"] for s in here]
            if not here or any(s["type"] == "toc" for s in here) or "disclosures" in ids:
                continue
            same = next((p for p in out.values() if p["title"] == title and set(p["slots"]) & set(ids)), None)
            if same:
                same["reports"].append(slug)
                same["ids"][slug] = slide.slide_id
                continue
            deck, sources = sample_deck(slug)
            at = sources.index(slide.slide_id)
            page = read(list(Presentation(io.BytesIO(deck)).slides)[at])
            page.title = title
            page.about = words(title) | (set.intersection(*(words(i) - {"chart"} for i in ids)))
            out[f"{slug}/{'-'.join(re.findall('[a-z0-9]+', title.lower()))}"] = {
                "title": title, "reports": [slug], "report": slug, "slide": at, "ids": {slug: slide.slide_id}, "slots": ids, "read": page,
                "fields": ids + sorted(t for t in _tokens(slide) if t.split(".")[0] not in ("portfolio", "client", "period", "slide"))}
    return out


def public_pages() -> list[dict]:
    return [{"key": k, **{f: p[f] for f in ("title", "reports", "report", "slide")}} for k, p in our_pages().items()]


# ------------------------------------------------------------------ the comparison
def closest(theirs: Page, n: int = 3) -> tuple[list[dict], str]:
    """The nearest of our pages, best first, and how far to trust it: "sure", "check" or "none" (nothing close was found,
    which is not the same as nothing exists)."""
    ranked = []
    for key, p in our_pages().items():
        x, why = score(theirs, p["read"])
        ranked.append({"key": key, "score": round(x, 2), **({k: v for k, v in why.items()} if why else {})})
    ranked.sort(key=lambda r: -r["score"])
    a, b = ranked[0], ranked[1]
    n_cols = len(a.get("both", [])) + len(a.get("theirs_only", []))
    fits = not n_cols or len(a["both"]) / n_cols >= COLUMNS
    # "You / Market" fits every page with a benchmark: such columns alone prove nothing
    fits = fits and (not n_cols or bool({concept(c) for c in a["both"]} - {"portfolio", "benchmark"}) or bool((theirs.about & our_pages()[a["key"]]["read"].about) - {"portfolio"}))
    how = "sure" if a["score"] >= SURE and a["score"] - b["score"] >= LEAD and fits else "check" if a["score"] >= CLOSE else "none"
    return ranked[:n], how


def compare(sample: bytes, doc: dict, on: str) -> dict:
    """The sample's pages, each with our closest three. Cover, contents and disclosures are marked: the shared ones are used."""
    from .analyze import analyze
    from .models import Manifest
    from .shared import detect

    a = analyze(sample, "sample")
    found = detect(sample, Manifest.model_validate(a["manifest"]), doc, on)
    aside = {found[k]["slide_id"]: k for k in ("cover", "contents", "disclosures") if found[k]} | {x["slide_id"]: "disclosures" for x in found["notices"]}
    pages = []
    for i, s in enumerate(Presentation(io.BytesIO(sample)).slides):
        p = read(s)
        near, how = closest(p)
        pages.append({"slide": i, "title": p.title, "shared": aside.get(s.slide_id), "closest": near, "match": how,
                      "picture": p.picture and not p.columns and not p.charts})
    return {"pages": pages, "slide_size": a["slide_size"], "ours": public_pages()}


def _inserts(want: list[dict], slug: str, ours: dict) -> list[dict]:
    """Their pages the report doesn't have, as pages to insert: each follows the page of ours that comes before it in
    their own order. {slide, report | None (their file), page, after}."""
    from . import inventory as I

    pages = I.pages(slug)
    first = next((i for i, p in enumerate(pages) if not p["fixed"]), len(pages))
    after = pages[first - 1]["id"] if first else None
    out = []
    for c in sorted(want, key=lambda c: c["slide"]):
        p = ours[c["key"]] if c["use"] == "ours" else None
        if p and slug in p["ids"]:
            after = p["ids"][slug]
        else:
            out.append({"slide": c["slide"], "report": p["report"] if p else None, "page": p["ids"][p["report"]] if p else c["slide"], "after": after})
    return out


def _custom(want: list[dict], ours: dict) -> list[dict]:
    """The pages of a custom report, in the client's order: {slide, report | None (their file), page}. One of ours chosen
    twice comes once."""
    out, had = [], set()
    for c in sorted(want, key=lambda c: c["slide"]):
        p = ours[c["key"]] if c["use"] == "ours" else None
        if p and c["key"] in had:
            continue
        had.add(c.get("key"))
        out.append({"slide": c["slide"], "report": p["report"] if p else None, "page": p["ids"][p["report"]] if p else c["slide"]})
    return out


def suggest(choices: list[dict], client: str | None = None) -> dict:
    """What to start from, once someone has decided each page: choices are {slide, use: ours | theirs | out, key?}.

    Every page they want in one report: send that report, with the pages they didn't ask for (`extra`) switched off. Half or more: the same, with the pages it doesn't have as `inserts` for this client. Less: a custom report. `pages` are what that is put together from (otpl/custom.py)."""
    from . import inventory as I
    from .estate import client as estate_client
    from .portfolios import portfolios

    ours = our_pages()
    want = [c for c in choices if c["use"] != "out"]
    for c in want:
        if c["use"] == "ours" and c.get("key") not in ours:
            raise KeyError(f"no page '{c.get('key')}'")
    keys = list(dict.fromkeys(c["key"] for c in want if c["use"] == "ours"))
    names = {s["slug"]: s["name"] for s in I.REPORTS}
    ranked = []
    for slug in names:
        has = [k for k, p in ours.items() if slug in p["reports"]]
        ranked.append({"slug": slug, "name": names[slug], "covers": [c["slide"] for c in want if c["use"] == "ours" and c["key"] in has],
                       "extra": [k for k in has if k not in keys], "extra_ids": [ours[k]["ids"][slug] for k in has if k not in keys]})
    ranked.sort(key=lambda r: (-len(r["covers"]), len(r["extra"])))
    best = ranked[0]
    n, of = len(best["covers"]), len(want)
    start = None if not want else "standard" if n == of else "ours" if 2 * n >= of else "sample"
    out = {"start": start, "report": best if n else None, "wanted": of,
           "lend": [k for k in keys if best["slug"] not in ours[k]["reports"]], "build": [c["slide"] for c in want if c["use"] == "theirs"],
           "missing_data": None, "pages": _custom(want, ours), "inserts": _inserts(want, best["slug"], ours) if start == "ours" else []}
    known = estate_client(client) if client else None
    if portfolios(known):  # what there is data for differs by portfolio: asked for each once it is chosen who gets it
        out["portfolios"] = len(portfolios(known))
    elif client and keys:
        I.client(client)
        gaps = []
        for k in keys:
            slug = best["slug"] if best["slug"] in ours[k]["reports"] else ours[k]["report"]
            need = {x["field"]: x for x in I.readiness(slug, client)["needs"]}
            bad = [need[f] for f in ours[k]["fields"] if f in need and not need[f]["ok"]]
            if bad:
                gaps.append({"key": k, "fields": [b["label"] for b in bad], "fix": sorted({s for b in bad for s in b["fix"]})})
        out["missing_data"] = gaps
    return out
