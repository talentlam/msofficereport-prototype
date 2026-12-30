"""The data store: the firm's tables, which every report in every workspace is filled from.

Here it is a made-up set of tables behind SQL (DuckDB over a generated workbook). A firm puts its own data lake in its
place (Snowflake, Databricks, Postgres, ...): `source()` is the one thing to swap for anything with the same
`run(sql, params)`, and `file()` is only how this prototype hands the tables to a run. See docs/PORTING.md."""
from __future__ import annotations

import functools
from typing import Any

ABOUT = {
    "portfolios": "One row per portfolio: its name, its client, value and returns", "allocation": "Weight of each asset class, and its target", "transactions": "Purchases, sales, dividends and fees",
    "holdings": "The ten largest holdings", "performance": "Growth of 100 by month, with each benchmark", "returns": "Returns by period, with each benchmark", "funds": "Funds held, by asset class",
    "commentary": "Written texts, by subject", "portfolio_benchmarks": "Which benchmark a portfolio is measured against, and since when", "benchmarks": "What each benchmark is called",
    "bonds": "Every bond: rating, maturity, yield", "sector_weights": "Weight of each sector, with the benchmark's", "country_weights": "Weight of each country, with the benchmark's",
    "equity_facts": "Valuation measures, with the benchmark's", "contribution": "What each holding added to the return", "ledger": "Balances and income, line by line", "lots": "Sales, with what they cost",
    "fees": "Fees charged", "esg_summary": "Sustainability score and coverage", "esg_scores": "Scores by pillar", "carbon": "Carbon footprint by year", "emitters": "Largest emitters held",
    "engagement": "Meetings with companies", "exclusions": "What the portfolio may not hold", "cash": "Every cash holding: where, until when, yield", "cash_flows": "Money in and out by month",
    "limits": "Rules the portfolio is checked against", "exposures": "Exposure and leverage", "liquidity": "How quickly it can be sold", "stress": "What would happen if", "tax_lots": "Purchases still held",
}


def source() -> Any:
    """The tables, to run SQL on (loaded once)."""
    from . import estate as E

    return E._tables()[0]


def file() -> bytes:
    from .inventory import workbook

    return workbook()


@functools.lru_cache(maxsize=1)
def tables() -> list[dict]:
    """[{name, about, columns: [{name, type}], rows, sample: [rows]}], to browse."""
    from . import estate as E

    src, out = source(), []
    with E._LOCK:
        for t in src.tables:
            cols = [{"name": r[0], "type": "text" if "CHAR" in r[1] else "date" if "DATE" in r[1] or "TIME" in r[1] else "number"} for r in src.con.execute(f'DESCRIBE "{t}"').fetchall()]
            n = src.con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            got = src.con.execute(f'SELECT * FROM "{t}" LIMIT 4').fetchall()
            out.append({"name": t, "about": ABOUT.get(t, ""), "columns": cols, "rows": n, "sample": [[str(v)[:60] if v is not None else "" for v in r] for r in got]})
    return out


@functools.lru_cache(maxsize=1)
def starting_rules() -> str:
    """The data connections every report starts with: who it is for, the period, the benchmark. The rest is matched or added."""
    import yaml

    from .estate import report_rules

    r = report_rules()
    return yaml.safe_dump({"params": r["params"], "fields": {k: r["fields"][k] for k in ("portfolio", "client", "period.end", "benchmark.name")}}, sort_keys=False, width=110, allow_unicode=True)
