"""A demo estate for the shared pages: about 5,000 made-up clients, who receives which report, and a starting set of
covers and disclosures. Generated in code (the same every time); in production these come from the client master and
the report library. Only two clients' numbers exist, so every other client borrows one of the two (``like``).
"""
from __future__ import annotations

import copy
import datetime as dt
import functools
import random
import threading
from collections import Counter
from typing import Any

from . import workspace
from .inventory import CLIENTS, PORTFOLIOS, REPORTS, listed
from .models import Manifest
from .portfolios import decks_of, for_portfolio, getting, shown_name

N_CLIENTS = 5000
# How many also get a standard report that only suits some: (report, client types, how many)
SOME = [("sustainability-pack", ("Foundation", "Pension"), 150), ("cash-pack", ("Institution",), 180), ("regulatory-pack", ("Institution",), 120)]
# A few clients get a standard report without some of its pages: (report, page, client type, how many)
WITHOUT = [("quarterly-investment-report", 264, "Institution", 26), ("quarterly-investment-report", 263, "Family office", 14)]
CUSTOM = {"fund-review": 1, "market-letter": 4, "wealth-review": 0, "treasury-board-pack": 2}  # built for a handful of clients; the other reports are standard

_FIRST = ("Adatum", "Alpine", "Bellows", "Blue Yonder", "Coho", "Consolidated", "Datum", "Fourth", "Graphic", "Humongous", "Lamna",
          "Liberty", "Litware", "Lucerne", "Margie", "Munson", "Nod", "Proseware", "Relecloud", "School of Fine", "Southridge",
          "Tailspin", "Trey", "VanArsdel", "Wide World", "Wingtip", "Harbour", "Juniper", "Meridian", "Orchard", "Quarry", "Willow")
_PLACE = ("North", "South", "East", "West", "Lake", "Hill", "Park", "River", "Bridge", "Grove", "Field", "Coast", "Valley", "Ridge", "Bay", "Moor")
_SUFFIX = {"Retail": ("Household", "Family Account"), "Family office": ("Family Office", "Partners"), "Foundation": ("Foundation", "Endowment"),
           "Pension": ("Pension Fund", "Retirement Plan"), "Institution": ("Holdings", "Insurance")}
_DETAILS = {
    "GBP": {"region": "US", "type": "Family office", "holds": ["Equities", "Bonds", "Funds"]},
    "GGP": {"region": "UK", "type": "Foundation", "holds": ["Equities", "Bonds", "Funds", "Alternatives"]},
    "CPF": {"region": None, "type": "Pension", "holds": ["Equities", "Bonds", "Derivatives"]},  # a new client: region not filled in yet
    "FCT": {"region": None, "type": "Foundation", "holds": ["Equities", "Bonds", "Funds"]},
    "LIT": {"region": "US", "type": "Institution", "holds": ["Equities", "Bonds", "Funds", "Derivatives"]},
}


def kind(slug: str) -> str:
    return "custom" if slug in CUSTOM else "standard"


def clients() -> list[dict[str, Any]]:
    return _in_the_store() if workspace.mine() else _made_up()


@functools.lru_cache(maxsize=1)
def _in_the_store() -> list[dict[str, Any]]:
    """The clients the data store knows, before anyone sends them anything: those of an empty workspace."""
    return [{**c, "reports": [], "off": {}, "new": True} for c in _made_up() if c["id"] in {x["id"] for x in CLIENTS}]


@functools.lru_cache(maxsize=1)
def _made_up() -> list[dict[str, Any]]:
    """Every client: {id, name, region, type, holds, reports, off, like, new}. `off` are the pages switched off for
    them, by report: {slug: [slide ids]}. One with several portfolios lists them (`portfolios`, otpl/portfolios.py).
    Treat as read-only."""
    used = {c["id"]: [r["slug"] for r in REPORTS if c["id"] in r["used_by"] and (r["slug"] not in CUSTOM or r.get("assembled"))] for c in CLIENTS}
    out = [{"id": c["id"], "name": c["client"], **_DETAILS[c["id"]], "reports": used[c["id"]], "off": {}, "like": c["id"], "new": c["new"]} for c in CLIENTS]
    out, many = out[:4], [{**c, "like": f"{c['id']}-01", "portfolios": [{k: p[k] for k in ("id", "name", "kind", "holds")} for p in PORTFOLIOS if p["of"] == c["id"]]} for c in out[4:]]
    rng = random.Random(20260101)
    seen = {c["name"] for c in out}
    while len(out) < N_CLIENTS + 2:  # the two new clients receive nothing yet
        n = len(out) + 1
        typ = rng.choices(["Retail", "Family office", "Foundation", "Pension", "Institution"], [58, 12, 10, 11, 9])[0]
        region = rng.choices(["US", "Canada", "UK", "EU", "Asia Pacific"], [52, 9, 17, 16, 6])[0]
        holds = [h for h, p in (("Equities", .99), ("Bonds", .85), ("Funds", .6), ("Alternatives", .18), ("Derivatives", .08)) if rng.random() < p] or ["Equities"]
        name = f"{rng.choice(_FIRST)} {rng.choice(_PLACE)} {rng.choice(_SUFFIX[typ])}"
        if name in seen:
            name = f"{name} {n}"
        seen.add(name)
        reports = ["quarterly-investment-report"] + [s for s, p in (("portfolio-snapshot", .38), ("activity-statement", .52), ("performance-review", .25)) if rng.random() < p]
        out.append({"id": f"C{n:04d}", "name": name, "region": region if rng.random() > .004 else None, "type": typ, "holds": holds,
                    "reports": reports, "off": {}, "like": rng.choice(["GBP", "GGP"]), "new": False})
    for slug, types, n in SOME:
        for c in [x for x in out[4:] if x["type"] in types][::3][:n]:
            c["reports"] = [*c["reports"], slug]
    for slug, n in CUSTOM.items():
        for c in [x for x in out[4:] if x["type"] == ("Foundation" if n == 1 else "Institution") and x["region"]][:n]:
            c["reports"] = [*c["reports"], slug]
    for slug, page, typ, n in WITHOUT:
        for c in [x for x in out[4:] if x["type"] == typ and x["region"] == "US" and x["holds"] == ["Equities", "Bonds", "Funds"]][:n]:
            c["off"] = {slug: [page]}
    return out + many


def client(cid: str) -> dict | None:
    return _by_id().get(cid)


def find(cid: str, details: dict[str, dict] | None = None, whole: bool = False) -> dict | None:
    """A client by id, or by the id of one of their portfolios: then as seen for that portfolio (or, with `whole`, the
    client's own record with `portfolio` saying which). `details`: what was filled in for clients, {client id: {...}}."""
    c = client(cid)
    p = None if c else next((p for p in PORTFOLIOS if p["id"] == cid), None)
    if p:
        c = client(p["of"])
    if c is None:
        return None
    c = {**c, **((details or {}).get(c["id"]) or {})}
    if not p:
        return c
    return {**c, "portfolio": {"id": p["id"], "name": p["name"]}} if whole else for_portfolio(c, cid)


def _by_id() -> dict[str, dict]:
    return _ids(workspace.mine())


@functools.lru_cache(maxsize=2)
def _ids(mine: bool) -> dict[str, dict]:
    return {c["id"]: c for c in (_in_the_store() if mine else _made_up())}


def with_details(overrides: dict[str, dict] | None) -> list[dict]:
    """The clients with details someone filled in ({id: {region, type, holds, reports, off, inserts}})."""
    if not overrides:
        return clients()
    return [{**c, **{k: v for k, v in overrides[c["id"]].items() if k in ("region", "type", "holds", "reports", "off", "inserts", "settings", "each")}} if c["id"] in overrides else c
            for c in clients()]


NOT_SET = "Not filled in"


def receivers(slug: str | None = None, details: dict[str, dict] | None = None, audience: dict | None = None, without: list[dict] | None = None,
              q: str = "", type_: str = "", region: str = "", offset: int = 0, limit: int = 25, check: list[str] | None = None, off: bool = False) -> dict:
    """Who gets one report: how many, of which types and in which regions, and the clients themselves.

    The report is one of the inventory's (`slug`), or one started by a user (`audience`: who was chosen). `without` are
    groups that have moved to a version of their own. Each breakdown counts what the other filters leave, so a number
    is always what choosing it would show. `check`: which of these client ids are among them. `off`: only those with pages switched off or inserted."""
    from .shared import applies

    names = {r["slug"]: r["name"] for r in REPORTS}
    gets = [c for c in with_details(details)
            if (slug is None or slug in c["reports"]) and (audience is None or applies(audience, c, [])[0] == "yes")
            and not any(applies(a, c, [])[0] == "yes" for a in without or [])]
    ql = q.strip().lower()
    found = [c for c in gets if not ql or ql in c["name"].lower() or ql == c["id"].lower()]
    want = {"type": type_, "region": region}
    fewer = [c for c in found if any((x.get("off") or {}).get(slug or "") or (x.get("inserts") or {}).get(slug or "") for x in decks_of(c))]
    if off:
        found = fewer

    def ok(c: dict, skip: str = "") -> bool:
        return all(k == skip or not v or (c.get(k) or NOT_SET) == v for k, v in want.items())

    def split(key: str) -> list[dict]:
        n = Counter(c.get(key) or NOT_SET for c in found if ok(c, key))
        return [{"value": v, "clients": k} for v, k in sorted(n.items(), key=lambda x: (x[0] == NOT_SET, -x[1], x[0]))]

    hits = [c for c in found if ok(c)]
    return {"total": len(gets), "matching": len(hits), "types": split("type"), "regions": split("region"), "with_off": sum(ok(c) for c in fewer), "among": [c["id"] for c in gets if c["id"] in set(check or [])],
            "items": [{k: c[k] for k in ("id", "name", "type", "region", "new", "off")} | {"portfolios": getting(c, slug or "")} | {"also": [names[s] for s in c["reports"] if s != slug and s in names]}
                      for c in hits[offset:offset + limit]]}


def usage(details: dict[str, dict] | None = None) -> list[dict]:
    """Every report with how many clients get it, the most used first."""
    n = Counter(s for c in with_details(details) for s in c["reports"])
    return sorted(({"slug": r["slug"], "name": r["name"], "purpose": r["purpose"], "cadence": r["cadence"], "kind": kind(r["slug"]), "clients": n[r["slug"]]}
                   for r in listed()), key=lambda r: -r["clients"])


def reports() -> list[dict]:
    """The reports with their manifests: [{slug, name, kind, clients, manifest}]."""
    from .inventory import report

    count: dict[str, int] = {}
    for c in clients():
        for s in c["reports"]:
            count[s] = count.get(s, 0) + 1
    return [{"slug": r["slug"], "name": r["name"], "kind": kind(r["slug"]), "clients": count.get(r["slug"], 0),
             "manifest": Manifest.model_validate(report(r["slug"])["manifest"])} for r in listed()]


def run_params(c: dict, slug: str = "") -> dict[str, str]:
    """What a client's reports run with: their portfolio, and what was chosen for them instead of what is on record.
    `settings` on a client is {parameter: value}, or {"report:parameter": value} for one report only."""
    out = {"portfolio_id": c.get("like") or c["id"]}
    if slug:
        from .inventory import frequency

        out["frequency"] = frequency(slug)
    for k, v in (c.get("settings") or {}).items():
        report, _, name = k.rpartition(":")
        if v not in (None, "") and report in ("", slug) and name != "portfolio_id":
            out[name] = str(v)
    return out


@functools.lru_cache(maxsize=64)
def _data(params: tuple) -> dict:
    from .data import resolve_bindings
    from .inventory import workbook
    from .packs import bindings  # every report's rules: the standard packs' included

    return resolve_bindings(bindings(), workbook(), dict(params))[0]


def data_for(c: dict, bindings: str | None = None, workbook: bytes | None = None, slug: str = "") -> dict:
    """The report data of one client, with their settings. Clients without numbers of their own borrow another's; the name is theirs."""
    if bindings:
        from .data import resolve_bindings

        d = resolve_bindings(bindings, workbook, run_params(c, slug))[0]
    else:
        d = copy.deepcopy(_data(tuple(sorted(run_params(c, slug).items()))))
    if isinstance(d.get("client"), dict):
        d["client"]["name"] = c["name"]
    return d


def data_so_far(c: dict, slug: str = "quarterly-investment-report") -> tuple[dict, list[str]]:
    """What there is for a client whose data isn't complete, and the fields nothing fills yet. Never another
    client's numbers: a field without data is left out."""
    from .inventory import _no_rows, bindings, workbook
    from .pipeline import journey

    m = next(r["manifest"] for r in reports() if r["slug"] == slug)
    j = journey(m, bindings(slug), workbook(), params=run_params(c, slug))
    d = copy.deepcopy(j["payload"])
    if isinstance(d.get("client"), dict):
        d["client"]["name"] = c["name"]
    return d, sorted(n["name"] for n in j["nodes"] if n["id"].startswith("f:") and (n.get("status") != "ok" or _no_rows(n.get("output"))))


def insert_data(c: dict, slug: str) -> dict:
    """The data an insert may need beyond the report's own: all there is for the client, and what fills the parts of
    pages from their own file. A part with no rows for the client is left out."""
    from .connect import linked

    out = _all_data(c)
    for i in (c.get("inserts") or {}).get(slug) or []:
        for p in linked(i):
            v = link_value(c, p, p["link"])
            if v:
                out[p["id"]] = v
    return out


def _all_data(c: dict) -> dict:
    """Everything our reports can show for the client. One whose data isn't complete gets what there is."""
    try:
        return data_for(c)
    except ValueError:
        d = copy.deepcopy(_each_field(tuple(sorted(run_params(c).items()))))
        d.setdefault("client", {})["name"] = c["name"]
        return d


@functools.lru_cache(maxsize=64)
def _each_field(params: tuple) -> dict:
    """Every field of our reports that has data for this client, each on its own, so one without data doesn't stop the rest."""
    return fill(report_rules(), dict(params))


@functools.lru_cache(maxsize=1)
def report_rules() -> dict:
    """The data connections of all our reports."""
    import yaml

    from .packs import bindings

    return yaml.safe_load(bindings())


def fill(spec: dict, params: dict) -> dict:
    """What a set of data connections gives for a client (their run_params), field by field; those without data are left out."""
    from .data import _put, resolve_bindings

    out: dict = {}
    for name, rule in spec["fields"].items():
        try:
            with _LOCK:
                got = resolve_bindings({**spec, "fields": {"v": rule}}, None, params, {"workbook": _tables()[0]})[0]["v"]
        except ValueError:
            continue
        if got not in (None, "", [], {}) and not (isinstance(got, dict) and all(v is None for v in got.values())):
            _put(out, name, got)
    return out


@functools.lru_cache(maxsize=1)
def _tables():
    """Our tables, loaded once: (source, {table: columns}) for those that have rows per portfolio."""
    from .data import DuckDBSource
    from .inventory import workbook

    src = DuckDBSource(workbook())
    cols: dict[str, list[str]] = {}
    for t, c in src.con.execute("SELECT table_name, column_name FROM information_schema.columns ORDER BY table_name, ordinal_position").fetchall():
        cols.setdefault(t, []).append(c)
    return src, {t: [x for x in c if x != "portfolio_id"] for t, c in cols.items() if "portfolio_id" in c}


def has_rows(table: str, pid: str) -> bool:
    if table not in _tables()[1]:
        return True  # not kept per client
    with _LOCK:
        return bool(_tables()[0].con.execute(f'SELECT COUNT(*) FROM "{table}" WHERE portfolio_id = ?', [pid]).fetchone()[0])


_LOCK = threading.Lock()  # one connection, used from the server's threads


def _query(c: dict, name: str, rule: dict):
    from .data import resolve_bindings

    with _LOCK:
        return resolve_bindings({**report_rules(), "fields": {name: rule}}, None, run_params(c), {"workbook": _tables()[0]})[0].get(name)


def link_rule(part: dict, link: dict) -> dict:
    """The data connection of a part of a client's own page (otpl/connect.py)."""
    from . import connect as K

    kind, _, name = link["source"].partition(":")
    if kind == "field":
        field = report_rules()["fields"].get(name)
        if field is None:
            raise ValueError(f"our reports have no '{name}'")
        return K.field_rule(part, link, field, _shown(name))
    if kind not in ("table", "text"):
        raise ValueError(f"unknown source '{link['source']}'")
    has = _tables()[1].get(name if kind == "table" else "commentary")
    if has is None:
        raise ValueError(f"we have no table '{name}'")
    return K.rule(part, link, has)


@functools.lru_cache(maxsize=None)
def _shown(name: str) -> list[str]:
    """The columns a field of our reports shows, seen on a client who has all the data."""
    from .connect import columns_of

    v = _data((("portfolio_id", CLIENTS[0]["id"]),)).get(name)
    return columns_of(v) if isinstance(v, list) else []


def link_value(c: dict, part: dict, link: dict):
    """What fills a part of a client's own page, for this client."""
    from .connect import every_cell

    return every_cell(part, _query(c, part["id"], link_rule(part, link)))


def sources(c: dict) -> list[dict]:
    """What a client's own page can be filled from: {id, name, columns, rows (for this client)}."""
    from .connect import columns_of, usable

    def human(s: str) -> str:
        return s.replace("_", " ").capitalize().replace("Esg", "ESG")

    data, out = _all_data(c), []
    for k, v in data.items():
        if isinstance(v, list) and v and isinstance(v[0], dict) and usable(report_rules()["fields"].get(k) or {}):
            out.append({"id": f"field:{k}", "name": human(k), "columns": _shown(k) or columns_of(v), "rows": sum((r.get("row_type") or "detail") == "detail" for r in v),
                        "total": [x for r in v if r.get("row_type") == "total" for x in r if x != "row_type"]})
    several = {t for t, cols in _tables()[1].items() if "benchmark_id" in cols}
    one = {t: len(table_rows(c, t)) for t in several}
    with _LOCK:
        con, pid = _tables()[0].con, c.get("like") or c["id"]
        for t, cols in _tables()[1].items():
            if t == "commentary":
                out += [{"id": f"text:{k}", "name": human(k), "columns": [], "rows": 1} for (k,) in con.execute("SELECT DISTINCT key FROM commentary WHERE portfolio_id = ? ORDER BY key", [pid]).fetchall()]
            else:
                n = one[t] if t in several else con.execute(f'SELECT COUNT(*) FROM "{t}" WHERE portfolio_id = ?', [pid]).fetchone()[0]
                out.append({"id": f"table:{t}", "name": human(t), "columns": cols, "rows": n})
    return out


def table_rows(c: dict, table: str) -> list[dict]:
    """A client's rows of one of our tables."""
    from .connect import theirs

    try:
        return _query(c, "rows", {"query": f'SELECT * FROM "{table}" WHERE {theirs(_tables()[1][table])}', "shape": "rows"}) or []
    except ValueError:  # no benchmark set up yet
        return []


def picks(c: dict, source: str) -> list[dict]:
    """The columns that split a source's rows into a few kinds ("statement": income, net_assets), to fill from one of them only."""
    kind, _, name = source.partition(":")
    if kind == "field":
        rows = [r for r in _all_data(c).get(name) or [] if (r.get("row_type") or "detail") == "detail"]
    elif kind == "table" and name in _tables()[1]:
        rows = table_rows(c, name)
    else:
        return []
    out = []
    for col in dict.fromkeys(k for r in rows for k in r if k not in ("row_type", "portfolio_id")):
        vals = [r[col] for r in rows if r.get(col) is not None]
        kinds = sorted({v for v in vals if isinstance(v, str)})
        if len(kinds) > 1 and len(kinds) <= 12 and len(kinds) * 2 <= len(vals) and all(isinstance(v, str) for v in vals):
            out.append({"column": col, "values": kinds})
    return out


# ------------------------------------------------------------------ the starting set of shared pages
def _quarter_after(day: dt.date) -> dt.date:
    q = (day.month - 1) // 3 * 3 + 4
    return dt.date(day.year + (q > 12), (q - 1) % 12 + 1, 1)


def start_doc(today: str) -> dict:
    """The shared pages a workspace starts with: the made-up firm has some, a firm's own has none yet."""
    return {"pages": []} if workspace.mine() else demo_doc(today)


def examples() -> list[dict]:
    """A few clients worth a look: with one report and with many, standard and custom, new ones, one with pages switched off."""
    rows, seen = [], set()

    def add(c: dict | None, why: str) -> None:
        if c and c["id"] not in seen:
            seen.add(c["id"])
            own = sum(kind(s) == "custom" for s in c["reports"])
            rows.append({"id": c["id"], "name": c["name"], "type": c["type"], "standard": len(c["reports"]) - own, "custom": own, "portfolios": len(c.get("portfolios") or []), "why": why})

    every = [c for c in clients() if c["region"]]
    has = lambda n: next((c for c in every[4:] if len(c["reports"]) == n and not c["off"] and not any(kind(s) == "custom" for s in c["reports"])), None)  # noqa: E731
    add(client("GBP"), "Standard reports, and one custom report of their own")
    add(next((c for c in every if "treasury-board-pack" in c["reports"]), None), "Shares a custom report with one other client")
    add(max(every, key=lambda c: len(c["reports"]), default=None), "Gets the most reports")
    add(has(2), "Two standard reports")
    add(has(1), "One standard report")
    add(next((c for c in every if c["off"]), None), "A standard report with a page switched off")
    add(client("LIT"), "New: ten portfolios, nothing sent yet")
    add(client("CPF"), "New: nothing sent yet, and a detail is missing")
    return rows


def demo_doc(today: str) -> dict:
    nxt = _quarter_after(dt.date.fromisoformat(today)).isoformat()
    was = "2026-01-01" if today >= "2026-02-01" else "2025-01-01"

    def live(**kw):
        return {"v": 1, "effective": was, "status": "approved", "approved_by": "Compliance desk", "approved_on": was, "note": "First version", **kw}

    def disc(pid, name, order, text, audience=None, about="", more=()):
        return {"id": pid, "kind": "disclosure", "name": name, "owner": "Compliance", "order": order, "about": about,
                "versions": [live(text=text, audience=audience or {}), *more]}

    def cover(pid, name, order, about, more=(), **look):
        return {"id": pid, "kind": "cover", "name": name, "owner": "Brand", "order": order, "about": about,
                "versions": [live(**look, approved_by="Brand team"), *more]}

    rule = lambda f, *v: {"field": f, "in": list(v)}  # noqa: E731
    foot = "For the named client only"
    return {"pages": [
        cover("house-cover", "House cover", 1, "Standard reports", design="band", color="#1B2A41", footer=foot, more=[
            {"v": 2, "effective": nxt, "status": "approved", "approved_by": "Brand team", "approved_on": was, "note": "Lighter look",
             "design": "light", "color": "#1B2A41", "footer": foot}]),
        cover("private-cover", "Private client cover", 2, "Families and foundations", design="split", color="#5B3A29", footer="Private and confidential"),
        cover("plain-cover", "Plain cover", 3, "Short monthly statements", design="light", color="#0F766E", footer=""),
        disc("about-this-report", "About this report", 10,
             "This report contains mock data made for demonstration. It is for information only, is not investment advice, and does not describe a real portfolio, client or security."),
        disc("past-performance", "Past performance", 20,
             "Past performance is not a reliable indicator of future results. The value of investments and the income from them can fall as well as rise, and you may not get back the amount you invested."),
        disc("how-returns-are-calculated", "How returns are calculated", 30,
             "Returns are shown net of fees and include reinvested income. Returns for periods longer than one year are annualised.",
             {"rules": [rule("shows", "Performance")]}),
        disc("benchmarks", "Benchmarks", 40,
             "Benchmark returns do not include fees or trading costs. You cannot invest directly in an index.", {"rules": [rule("shows", "Benchmark")]}),
        disc("funds", "Funds", 50,
             "Fund figures come from each fund's administrator and may be revised. Read the fund's prospectus before investing; it sets out the charges and the main risks.",
             {"rules": [rule("shows", "Funds")]}),
        disc("commentary", "Commentary and outlook", 55,
             "Opinions are those of the investment team on the date shown, may change without notice, and are not a forecast or a recommendation.",
             {"rules": [rule("shows", "Commentary")]}),
        disc("uk-eu", "UK and EU clients", 60,
             "This communication is directed at professional clients in the United Kingdom and the European Union. Your capital is at risk.",
             {"rules": [rule("region", "UK", "EU")]}),
        disc("canada", "Canadian clients", 65, "Figures are in the currency shown and may not reflect Canadian tax. Speak to a tax adviser about your situation.",
             {"rules": [rule("region", "Canada")]}),
        disc("pension-schemes", "Pension schemes", 70,
             "Funding levels and liabilities are not shown here. Trustees should read this report together with the scheme's latest actuarial valuation.",
             {"rules": [rule("type", "Pension")]}),
        disc("derivatives", "Derivatives", 75, "The portfolio may use derivatives. Derivatives can magnify losses and carry the risk that the other party does not pay.",
             {"rules": [rule("holds", "Derivatives")]}),
        disc("woodgrove-policy", "Woodgrove investment policy", 90,
             "This portfolio is managed under the Foundation's investment policy statement, which excludes tobacco and thermal coal producers.",
             {"clients": ["GGP"]}, about="Extra wording one client asked for"),
    ]}
