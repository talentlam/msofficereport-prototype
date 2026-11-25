"""A menu of ready-made components (tables, charts, KPI tiles, text) common in financial reports, added to a slide
of the user's own deck from the app ("+ Add component").

Each component is built in place with python-pptx and styled from the deck's **theme** (accent colours, fonts), so
it matches whatever deck it's added to; the look can then be tuned (colour, header style, legend, labels, size) and
the data source chosen. Tables get example rows of `{{.field|format}}` tokens (and `{{@row kind}}` markers where a
table has group/subtotal rows), charts get example data, text boxes become `slot:<id>` components or carry
`{{<id>.field}}` tokens. The deck is then re-analysed like any other edit, so an added component is an ordinary
component: settings, formats, rules, data form and contract all work as usual.

    CATALOG                        the menu: id, name, category, kind, description, options, sample data
    add_component(prs, slide, …)   build one on a slide (template_edit's `add_component` op)
    settings_for(comp_id)          manifest settings to apply to the new slot (rules, row types, description)
    gallery(template=None)         a deck with one component per slide, in the given deck's theme (menu previews)
"""
from __future__ import annotations

import copy
import io
import re
from typing import Any

from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

THEME = {f"accent{i}": getattr(MSO_THEME_COLOR, f"ACCENT_{i}") for i in range(1, 7)} | {"dark": MSO_THEME_COLOR.TEXT_1}
COLORS = list(THEME)
SIGNED_STYLES = {"negative": {"font_color": "#C0182C"}, "positive": {"font_color": "#0A7A55"}}

# ------------------------------------------------------------------ the catalog
# Table columns: (header, field, format, align). Rows: kinds in order; "total" rows show `total_label` in column 1.
C = dict  # brevity


def _t(id, name, desc, columns, rows, sample, *, size=(8.5, 2.6), total_label="Total", signed=(), category="Tables",
       group_field=None, **extra):
    return C(id=id, name=name, category=category, kind="table", description=desc, columns=columns, rows=rows,
             sample=sample, size=size, total_label=total_label, signed=list(signed), group_field=group_field,
             options=["color", "header", "lines", "font_size"] + (["total"] if "total" in rows else []), **extra)


def _c(id, name, desc, chart, categories, series, *, size=(6.0, 3.4), fmt="0%", category="Charts", **extra):
    return C(id=id, name=name, category=category, kind="chart", description=desc, chart=chart,
             categories=categories, series=series, size=size, number_format=fmt,
             options=["color", "legend", "labels"], **extra)


def _rows(fields, *rows, rt="detail"):
    return [{"row_type": rt, "cells": dict(zip(fields, r))} for r in rows]


def _sample_table(fields, detail, total=None, rt_rows=None):
    rows = rt_rows if rt_rows is not None else _rows(fields, *detail)
    if total is not None:
        rows.append({"row_type": "total", "cells": dict(zip(fields, total))})
    return {"rows": rows}


H = ["rank", "security", "sector", "market_value", "weight", "qtd_return"]
SECS = [(1, "Contoso Technology", "Technology", 1436700, 0.059, -0.0436), (2, "Northwind Global Bond Fund", "Fixed income", 1327500, 0.0545, 0.0174),
        (3, "Fabrikam Health Care", "Health care", 1327400, 0.0545, 0.0312), (4, "Woodgrove Financial", "Financials", 1266200, 0.052, 0.0218),
        (5, "Litware Software", "Technology", 1217500, 0.05, 0.0611)]
MONTHS = ["Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep"]

CATALOG: list[dict] = [
    # ---------------------------------------------------------------- tables
    _t("top_holdings", "Top holdings", "Largest positions with sector, market value, weight and return; a total row.",
       [("#", "rank", "", "l"), ("Holding", "security", "", "l"), ("Sector", "sector", "", "l"),
        ("Market value", "market_value", "currency", "r"), ("Weight", "weight", "pct:1", "r"), ("Qtr return", "qtd_return", "signed_pct:1", "r")],
       ["detail", "total"], _sample_table(H, SECS, (None, None, None, 6575300, 0.27, None)), signed=["qtd_return"], size=(8.5, 2.4),
       total_label="Top 5 total"),
    _t("allocation_vs_target", "Asset allocation vs target", "Market value and weight per asset class against the policy target, with the difference.",
       [("Asset class", "asset_class", "", "l"), ("Market value", "market_value", "currency", "r"), ("Weight", "weight", "pct:1", "r"),
        ("Target", "target", "pct:1", "r"), ("Difference", "difference", "signed_pct:1", "r")],
       ["detail", "total"], _sample_table(["asset_class", "market_value", "weight", "target", "difference"],
                                          [("US equity", 9253000, 0.38, 0.35, 0.03), ("International equity", 5114000, 0.21, 0.25, -0.04),
                                           ("Fixed income", 7305000, 0.30, 0.30, 0.0), ("Alternatives", 1948000, 0.08, 0.07, 0.01), ("Cash", 730000, 0.03, 0.03, 0.0)],
                                          (None, 24350000, 1.0, 1.0, None)), signed=["difference"]),
    _t("returns_by_period", "Returns by period", "Portfolio vs benchmark returns for the quarter, year to date, 1, 3 and 5 years and since inception.",
       [("Period", "period", "", "l"), ("Portfolio", "portfolio", "signed_pct:1", "r"), ("Benchmark", "benchmark", "signed_pct:1", "r"),
        ("Excess", "excess", "signed_pct:1", "r")],
       ["detail"], _sample_table(["period", "portfolio", "benchmark", "excess"],
                                 [("Quarter to date", -0.0132, 0.0289, -0.0421), ("Year to date", 0.0264, 0.0412, -0.0148), ("1 year", 0.0815, 0.0902, -0.0087),
                                  ("3 years (ann.)", 0.0544, 0.0498, 0.0046), ("5 years (ann.)", 0.0631, 0.0587, 0.0044), ("Since inception", 0.0702, 0.0655, 0.0047)]),
       signed=["portfolio", "benchmark", "excess"]),
    _t("calendar_year_returns", "Calendar-year returns", "Portfolio and benchmark return for each of the last calendar years.",
       [("Year", "year", "", "l"), ("Portfolio", "portfolio", "signed_pct:1", "r"), ("Benchmark", "benchmark", "signed_pct:1", "r"),
        ("Excess", "excess", "signed_pct:1", "r")],
       ["detail"], _sample_table(["year", "portfolio", "benchmark", "excess"],
                                 [("2025", 0.112, 0.104, 0.008), ("2024", 0.087, 0.095, -0.008), ("2023", 0.141, 0.132, 0.009), ("2022", -0.128, -0.141, 0.013), ("2021", 0.098, 0.091, 0.007)]),
       signed=["portfolio", "benchmark", "excess"]),
    _t("transactions", "Transactions", "Every trade, income and cash movement in the period, with a net total.",
       [("Date", "date", "date:%b %d", "l"), ("Type", "type", "", "l"), ("Security", "security", "", "l"), ("Quantity", "quantity", "number", "r"),
        ("Price", "price", "currency", "r"), ("Amount", "amount", "currency", "r")],
       ["detail", "total"], _sample_table(["date", "type", "security", "quantity", "price", "amount"],
                                          [("2026-07-10", "Buy", "Contoso Technology", 1000, 242.10, -242100), ("2026-07-15", "Dividend", "Woodgrove Financial", None, None, 6218),
                                           ("2026-08-02", "Sell", "Tailspin Industrials", 800, 118.40, 94720), ("2026-09-01", "Interest", "Northwind Global Bond Fund", None, None, 12400)],
                                          (None, None, None, None, None, -128762)), signed=["amount"], total_label="Net cash flow", size=(8.5, 2.2)),
    _t("sector_exposure", "Sector exposure vs benchmark", "Portfolio weight per sector against the benchmark, with the active weight.",
       [("Sector", "sector", "", "l"), ("Portfolio", "portfolio", "pct:1", "r"), ("Benchmark", "benchmark", "pct:1", "r"), ("Active", "active", "signed_pct:1", "r")],
       ["detail"], _sample_table(["sector", "portfolio", "benchmark", "active"],
                                 [("Technology", 0.24, 0.22, 0.02), ("Financials", 0.15, 0.13, 0.02), ("Health care", 0.12, 0.13, -0.01), ("Industrials", 0.10, 0.11, -0.01), ("Consumer", 0.09, 0.10, -0.01)]),
       signed=["active"], size=(6.0, 2.2)),
    _t("fixed_income_characteristics", "Fixed income characteristics", "Duration, yield, credit quality and coupon of the bond portfolio vs its benchmark (values sent as shown).",
       [("Characteristic", "characteristic", "", "l"), ("Portfolio", "portfolio", "", "r"), ("Benchmark", "benchmark", "", "r")],
       ["detail"], _sample_table(["characteristic", "portfolio", "benchmark"],
                                 [("Effective duration", "6.2 yrs", "6.4 yrs"), ("Yield to worst", "4.8%", "4.6%"), ("Average quality", "AA-", "AA"), ("Average coupon", "3.9%", "3.7%")]),
       size=(5.0, 1.8)),
    _t("risk_statistics", "Risk statistics", "Volatility, Sharpe ratio, beta, tracking error and maximum drawdown over 3 and 5 years (values sent as shown).",
       [("Statistic", "statistic", "", "l"), ("3 years", "y3", "", "r"), ("5 years", "y5", "", "r")],
       ["detail"], _sample_table(["statistic", "y3", "y5"],
                                 [("Standard deviation", "9.8%", "10.4%"), ("Sharpe ratio", "0.62", "0.71"), ("Beta", "0.94", "0.96"), ("Tracking error", "2.1%", "2.3%"), ("Max drawdown", "-14.2%", "-18.9%")]),
       size=(5.0, 2.0)),
    _t("account_summary", "Account summary", "Market value and share of each account in a household or relationship, with a total.",
       [("Account", "account", "", "l"), ("Type", "type", "", "l"), ("Market value", "market_value", "currency", "r"), ("Weight", "weight", "pct:1", "r")],
       ["detail", "total"], _sample_table(["account", "type", "market_value", "weight"],
                                          [("Family trust", "Trust", 12100000, 0.497), ("Retirement", "IRA", 7300000, 0.30), ("Joint brokerage", "Taxable", 4950000, 0.203)],
                                          (None, None, 24350000, 1.0)), size=(7.0, 1.8)),
    _t("change_in_value", "Change in portfolio value", "From beginning to ending market value: contributions, withdrawals, income and market change, for the quarter and year.",
       [("", "item", "", "l"), ("Quarter", "qtd", "currency", "r"), ("Year to date", "ytd", "currency", "r")],
       ["detail", "total"], _sample_table(["item", "qtd", "ytd"],
                                          [("Beginning value", 24120000, 23280000), ("Contributions", 500000, 1250000), ("Withdrawals", -150000, -600000),
                                           ("Income", 67757, 211400), ("Market change", -187757, 208600)], (None, 24350000, 24350000)),
       signed=["qtd", "ytd"], total_label="Ending value", size=(6.0, 2.2)),
    _t("income_summary", "Income summary", "Dividends, interest and other income for the quarter and year, with a total.",
       [("Source", "source", "", "l"), ("Quarter", "qtd", "currency", "r"), ("Year to date", "ytd", "currency", "r")],
       ["detail", "total"], _sample_table(["source", "qtd", "ytd"], [("Dividends", 41200, 128900), ("Interest", 24100, 76300), ("Other", 2457, 6200)],
                                          (None, 67757, 211400)), size=(5.5, 1.6)),
    _t("holdings_by_asset_class", "Holdings grouped by asset class", "Funds grouped under each asset class with a subtotal per group and a grand total.",
       [("Fund", "fund", "", "l"), ("Market value", "market_value", "currency", "r"), ("Weight", "weight", "pct:1", "r"), ("Return", "return", "signed_pct:1", "r")],
       ["group0", "detail", "subtotal", "total"],
       {"rows": [{"row_type": "group0", "cells": {"fund": "Equity"}},
                 {"row_type": "detail", "cells": {"fund": "Fabrikam Global Equity", "market_value": 6021800, "weight": 0.247, "return": 0.041}},
                 {"row_type": "detail", "cells": {"fund": "Contoso US Large Cap", "market_value": 3231200, "weight": 0.133, "return": 0.052}},
                 {"row_type": "subtotal", "cells": {"fund": "Equity", "market_value": 9253000, "weight": 0.38, "return": 0.045}},
                 {"row_type": "group0", "cells": {"fund": "Fixed income"}},
                 {"row_type": "detail", "cells": {"fund": "Northwind Global Bond", "market_value": 7305000, "weight": 0.30, "return": 0.017}},
                 {"row_type": "subtotal", "cells": {"fund": "Fixed income", "market_value": 7305000, "weight": 0.30, "return": 0.017}},
                 {"row_type": "total", "cells": {"market_value": 16558000, "weight": 0.68, "return": 0.033}}]},
       signed=["return"], group_field="fund", size=(7.0, 2.6)),
    _t("contributors_detractors", "Top contributors and detractors", "Securities that added or took away the most return, with weight, return and contribution.",
       [("Security", "security", "", "l"), ("Weight", "weight", "pct:1", "r"), ("Return", "return", "signed_pct:1", "r"), ("Contribution", "contribution", "signed_pct:2", "r")],
       ["detail"], _sample_table(["security", "weight", "return", "contribution"],
                                 [("Litware Software", 0.05, 0.0611, 0.0031), ("Fabrikam Health Care", 0.0545, 0.0312, 0.0017), ("Contoso Technology", 0.059, -0.0436, -0.0026), ("Tailspin Industrials", 0.046, -0.051, -0.0023)]),
       signed=["return", "contribution"], size=(6.5, 1.9)),
    _t("currency_exposure", "Currency exposure", "Share of the portfolio in each currency and how much of it is hedged.",
       [("Currency", "currency", "", "l"), ("Exposure", "exposure", "pct:1", "r"), ("Hedged", "hedged", "pct:0", "r")],
       ["detail"], _sample_table(["currency", "exposure", "hedged"], [("USD", 0.71, 0.0), ("EUR", 0.12, 0.5), ("JPY", 0.06, 0.5), ("GBP", 0.05, 0.5), ("Other", 0.06, 0.0)]),
       size=(4.5, 2.0)),
    # ---------------------------------------------------------------- charts
    _c("allocation_doughnut", "Allocation doughnut", "Share of each asset class as a doughnut with percentage labels.",
       "doughnut", ["US equity", "Intl equity", "Fixed income", "Alternatives", "Cash"], [("Weight", [0.38, 0.21, 0.30, 0.08, 0.03])], size=(4.5, 3.4)),
    _c("allocation_pie", "Allocation pie", "Share of each asset class as a pie with percentage labels.",
       "pie", ["US equity", "Intl equity", "Fixed income", "Alternatives", "Cash"], [("Weight", [0.38, 0.21, 0.30, 0.08, 0.03])], size=(4.5, 3.4)),
    _c("allocation_vs_target_bars", "Allocation vs target bars", "Current weight and target weight per asset class, side by side.",
       "bar", ["US equity", "Intl equity", "Fixed income", "Alternatives", "Cash"], [("Current", [0.38, 0.21, 0.30, 0.08, 0.03]), ("Target", [0.35, 0.25, 0.30, 0.07, 0.03])]),
    _c("cumulative_performance", "Cumulative performance", "Growth of the portfolio vs its benchmark over the last 12 months (cumulative return).",
       "line", MONTHS, [("Portfolio", [0.0, 0.012, 0.025, 0.018, 0.031, 0.044, 0.038, 0.052, 0.061, 0.057, 0.049, 0.0815]),
                        ("Benchmark", [0.0, 0.015, 0.022, 0.026, 0.035, 0.041, 0.047, 0.055, 0.063, 0.068, 0.072, 0.0902])], size=(7.0, 3.4)),
    _c("calendar_returns_columns", "Calendar-year returns chart", "Portfolio vs benchmark return per calendar year as clustered columns.",
       "column", ["2021", "2022", "2023", "2024", "2025"], [("Portfolio", [0.098, -0.128, 0.141, 0.087, 0.112]), ("Benchmark", [0.091, -0.141, 0.132, 0.095, 0.104])], fmt="0.0%"),
    _c("sector_bars", "Sector weights", "Portfolio weight per sector as horizontal bars, largest first.",
       "bar", ["Technology", "Financials", "Health care", "Industrials", "Consumer", "Energy"], [("Weight", [0.24, 0.15, 0.12, 0.10, 0.09, 0.05])], fmt="0.0%"),
    _c("market_value_area", "Market value over time", "Total market value at each month end as a filled area.",
       "area", MONTHS, [("Market value", [22.1, 22.4, 22.9, 22.6, 23.1, 23.4, 23.0, 23.6, 23.9, 24.3, 24.1, 24.35])], fmt='"$"0.0"m"', size=(7.0, 3.0)),
    _c("monthly_returns", "Monthly returns", "Return for each month as columns; losses fall below the axis.",
       "column", MONTHS, [("Return", [0.012, 0.013, -0.007, 0.013, 0.013, -0.006, 0.014, 0.009, -0.004, -0.008, 0.031, 0.006])], fmt="0.0%", size=(7.0, 3.0)),
    _c("top_holdings_bars", "Top holdings bars", "Weight of the largest holdings as horizontal bars.",
       "bar", ["Contoso Technology", "Northwind Global Bond", "Fabrikam Health Care", "Woodgrove Financial", "Litware Software"],
       [("Weight", [0.059, 0.0545, 0.0545, 0.052, 0.05])], fmt="0.0%"),
    _c("allocation_over_time", "Allocation over time", "How the mix of asset classes changed quarter by quarter (stacked to 100%).",
       "stacked", ["Q4 25", "Q1 26", "Q2 26", "Q3 26"], [("Equity", [0.57, 0.58, 0.60, 0.59]), ("Fixed income", [0.33, 0.32, 0.30, 0.30]),
                                                        ("Alternatives", [0.07, 0.07, 0.07, 0.08]), ("Cash", [0.03, 0.03, 0.03, 0.03])], size=(6.0, 3.4)),
    _c("income_by_month", "Income by month", "Dividends and interest received each month.",
       "stacked_abs", MONTHS[-6:], [("Dividends", [18.2, 9.4, 13.6, 15.1, 11.2, 14.9]), ("Interest", [8.1, 7.9, 8.3, 8.0, 8.2, 7.9])], fmt='"$"0.0"k"', size=(6.0, 3.0)),
    _c("risk_return_scatter", "Risk vs return", "Annualised return against volatility for the portfolio, benchmark and peers (scatter).",
       "xy", [], [("Portfolio", [(9.8, 5.4)]), ("Benchmark", [(10.4, 5.0)]), ("Peers", [(8.9, 4.1), (11.6, 5.9), (12.4, 6.3), (7.7, 3.6)])], fmt="0.0", size=(5.5, 3.4)),
    # ---------------------------------------------------------------- KPIs and text
    C(id="kpi_value", name="KPI tile: amount", category="KPIs & text", kind="kpi", description="A big amount with a label and the change (e.g. total market value).",
      size=(2.8, 1.3), fields=[("label", "", "Market value"), ("value", "currency", 24350000), ("change", "signed_pct:1", 0.0096)],
      template=["{{%(id)s.label}}", "{{%(id)s.value|%(f1)s}}", "{{%(id)s.change|%(f2)s}} this quarter"], options=["color", "tile"]),
    C(id="kpi_return", name="KPI tile: return", category="KPIs & text", kind="kpi", description="A big percentage with a label and the benchmark (e.g. quarter return).",
      size=(2.8, 1.3), fields=[("label", "", "Quarter return"), ("value", "signed_pct:1", -0.0132), ("benchmark", "signed_pct:1", 0.0289)],
      template=["{{%(id)s.label}}", "{{%(id)s.value|%(f1)s}}", "Benchmark {{%(id)s.benchmark|%(f2)s}}"], options=["color", "tile"]),
    C(id="kpi_row", name="KPI row (3 tiles)", category="KPIs & text", kind="kpi_row", description="Three KPI tiles side by side: market value, quarter return and income.",
      size=(9.0, 1.3), tiles=[("market_value", "Market value", "currency", 24350000), ("qtd_return", "Quarter return", "signed_pct:1", -0.0132),
                              ("income", "Income this quarter", "currency", 67757)], options=["color", "tile"]),
    C(id="commentary", name="Commentary", category="KPIs & text", kind="text", description="A heading and a formatted paragraph (market or manager commentary).",
      size=(6.0, 2.6), heading="Market commentary", rich=True,
      sample="Global equities **fell 1.3%** in the quarter as rate expectations rose. Bonds steadied, helped by easing inflation.\n\n- We added to short-duration bonds\n- We trimmed technology after a strong run",
      options=["color"]),
    C(id="key_takeaways", name="Key takeaways", category="KPIs & text", kind="text", description="A heading and three to five bullet points.",
      size=(5.0, 2.2), heading="Key takeaways", rich=True,
      sample="- Portfolio value rose to **$24.4m**\n- Returns lagged the benchmark by 4.2%\n- Allocation is within all policy ranges", options=["color"]),
    C(id="callout", name="Callout box", category="KPIs & text", kind="callout", description="A highlighted box with an accent bar for one important message.",
      size=(5.0, 1.0), rich=True, sample="Rebalancing is planned for **October 15**: equity will move back to its 35% target.", options=["color"]),
    C(id="footnote", name="Footnote / disclosure", category="KPIs & text", kind="text", description="Small print for sources, definitions and disclosures.",
      size=(9.0, 0.6), heading=None, rich=True, font_size=8,
      sample="Past performance does not guarantee future results. Returns are net of fees; periods over one year are annualised.", options=[]),
    C(id="section_title", name="Section title", category="KPIs & text", kind="title", description="A title and a subtitle line for a section (fixed text, edit it on the slide).",
      size=(9.0, 1.0), title="Portfolio review", subtitle="Quarter ending September 30, 2026", options=["color"]),
    C(id="as_of", name="As-of line", category="KPIs & text", kind="kpi", description="'Data as of <date> · <source>' line, filled from the data.",
      size=(5.0, 0.4), fields=[("date", "date:%B %d, %Y", "2026-09-30"), ("source", "", "Custodian records")],
      template=None, line="Data as of {{%(id)s.date|date:%%B %%d, %%Y}} · {{%(id)s.source}}", options=[]),
]
BY_ID = {c["id"]: c for c in CATALOG}
DEFAULTS = {"color": "accent1", "header": "filled", "lines": True, "font_size": 10, "total": True, "legend": "bottom",
            "labels": True, "tile": "tint"}


def catalog() -> list[dict]:
    """The menu as JSON: everything the UI needs (sample data, size, options, the slot or token fields it adds)."""
    out = []
    for c in CATALOG:
        out.append({k: v for k, v in c.items() if k not in ("template",)} | {"sample": sample_value(c, c["id"])})
    return out


def sample_value(c: dict, slot_id: str) -> Any:
    """Example data for the component under `slot_id` (what's seeded into the data form)."""
    from .flat import chart_flat, rows_flat

    kind = c["kind"]
    if kind == "table":  # the flat contract: rows whose keys are the columns
        return rows_flat(copy.deepcopy(c["sample"]))
    if kind == "chart":
        if c["chart"] == "xy":
            return chart_flat({"series": [{"name": n, "points": [list(p) for p in pts]} for n, pts in c["series"]]})
        return chart_flat({"categories": list(c["categories"]), "series": [{"name": n, "values": list(v)} for n, v in c["series"]]})
    if kind == "kpi":
        return {f: v for f, _, v in c["fields"]}
    if kind == "kpi_row":
        return {k: {"label": lab, "value": v} for k, lab, _, v in c["tiles"]}
    if kind in ("text", "callout"):
        return c["sample"]
    return None


def settings_for(comp_id: str, slot_id: str) -> dict:
    """Manifest settings for the new slot (merged into the analyzer's defaults)."""
    c = BY_ID[comp_id]
    out: dict[str, Any] = {"description": c["description"]}
    if c["kind"] == "table":
        if c["signed"]:
            out["style_map"] = copy.deepcopy(SIGNED_STYLES)
            out["rules"] = [r for f in c["signed"] for r in ({"when": f"{f} < 0", "cell": f, "style": "negative"},)]
        if c.get("group_field"):
            out["merge"] = None
        if "subtotal" in c["rows"] or "group0" in c["rows"]:
            out["options"] = {"keep_with_next": ["group0"], "min_rows_last_page": 2}
    return out


# ------------------------------------------------------------------ building blocks
def _theme(color: str):
    return THEME.get(color, MSO_THEME_COLOR.ACCENT_1)


def _fill(cell_or_shape, color: str | None, brightness: float = 0.0):
    f = cell_or_shape.fill
    if color is None:
        f.background()
        return
    f.solid()
    f.fore_color.theme_color = _theme(color) if color in THEME else MSO_THEME_COLOR.BACKGROUND_1
    if brightness:
        f.fore_color.brightness = brightness


def _font(run, size=None, bold=None, color: str | None = None, brightness=0.0, italic=None):
    if size:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color == "white":
        run.font.color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
    elif color:
        run.font.color.theme_color = _theme(color)
        if brightness:
            run.font.color.brightness = brightness


def _border(cell, side: str, color="dark", brightness=0.75, w=6350):
    """A thin line on one side of a cell (lnB / lnT), in a theme colour."""
    tcPr = cell._tc.get_or_add_tcPr()
    tag = {"bottom": "a:lnB", "top": "a:lnT"}[side]
    for old in tcPr.findall(qn(tag)):
        tcPr.remove(old)
    ln = etree.SubElement(tcPr, qn(tag), w=str(w), cap="flat", cmpd="sng", algn="ctr")
    sf = etree.SubElement(ln, qn("a:solidFill"))
    sc = etree.SubElement(sf, qn("a:schemeClr"), val="tx1" if color == "dark" else color)
    if brightness:
        etree.SubElement(sc, qn("a:lumMod"), val=str(int((1 - brightness) * 100000)))
        etree.SubElement(sc, qn("a:lumOff"), val=str(int(brightness * 100000)))
    etree.SubElement(ln, qn("a:prstDash"), val="solid")
    # schema order inside tcPr: lnL, lnR, lnT, lnB, ..., fill; keep borders before the fill
    fill = next((c for c in tcPr if c.tag in (qn("a:solidFill"), qn("a:noFill"))), None)
    if fill is not None:
        tcPr.remove(ln)
        fill.addprevious(ln)


def _cell(cell, text: str, align: str, size: float, bold=False, color=None, italic=False):
    tf = cell.text_frame
    tf.clear()
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT if align == "r" else PP_ALIGN.CENTER if align == "c" else PP_ALIGN.LEFT
    r = p.add_run()
    r.text = text
    _font(r, size=size, bold=bold, color=color, italic=italic)
    cell.margin_left = cell.margin_right = Inches(0.06)
    cell.margin_top = cell.margin_bottom = Inches(0.03)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE


def _name(shape, name: str) -> None:
    shape.name = name


def _box(prs, slide, w_in: float, h_in: float, box) -> tuple[int, int, int, int]:
    """Where to put it: the requested box (EMU), else the first free band below the slide's shapes, else centred."""
    if box:
        return tuple(int(v) for v in box)  # type: ignore[return-value]
    W, Hs = prs.slide_width, prs.slide_height
    w, h = min(Inches(w_in), W - Inches(0.6)), Inches(h_in)
    bottom = max([(s.top or 0) + (s.height or 0) for s in slide.shapes if (s.top or 0) + (s.height or 0) < Hs - Inches(0.6)] or [Inches(1.2)])
    top = bottom + Inches(0.15)
    if top + h > Hs - Inches(0.5):
        top = max(Inches(1.2), (Hs - h) // 2)
    return (int((W - w) // 2), int(top), int(w), int(h))


# ------------------------------------------------------------------ builders
def _build_table(prs, slide, c, slot_id, box, o):
    rows = [r for r in c["rows"] if r != "total" or o.get("total", True)]
    cols = c["columns"]
    l, t, w, h = _box(prs, slide, *c["size"], box)
    row_h = Inches(0.3 if o["font_size"] >= 11 else 0.27)
    gf = slide.shapes.add_table(1 + len(rows), len(cols), Emu(l), Emu(t), Emu(w), Emu(row_h * (1 + len(rows))))
    _name(gf, f"slot:{slot_id}")
    tbl = gf.table
    tbl.first_row = tbl.horz_banding = tbl.vert_banding = tbl.last_row = tbl.first_col = tbl.last_col = False
    weights = [3.0 if a == "l" and k == 0 or f in ("security", "fund", "account", "characteristic", "statistic", "item") else 1.6 if a == "l" else 1.3
               for k, (_, f, _, a) in enumerate(cols)]
    for k, wt in enumerate(weights):
        tbl.columns[k].width = Emu(int(w * wt / sum(weights)))
    for r in tbl.rows:
        r.height = Emu(row_h)
    color, size, header = o["color"], o["font_size"], o["header"]
    for k, (head, _, _, align) in enumerate(cols):
        cell = tbl.cell(0, k)
        if header == "filled":
            _fill(cell, color)
            _cell(cell, head, align, size, bold=True, color="white")
        elif header == "light":
            _fill(cell, color, 0.8)
            _cell(cell, head, align, size, bold=True, color="dark")
        else:
            _fill(cell, None)
            _cell(cell, head, align, size, bold=True, color=color)
            _border(cell, "bottom", color, 0.0, 12700)
    mark_all = True  # explicit {{@row kind}} markers: row types never depend on wording or formatting
    for i, kind in enumerate(rows, start=1):
        marker = f"{{{{@row {kind}}}}}" if mark_all else ""
        for k, (_, field, fmt, align) in enumerate(cols):
            cell = tbl.cell(i, k)
            tok = f"{{{{.{field}{'|' + fmt if fmt else ''}}}}}"
            if kind == "total":
                text = (marker + c.get("total_label", "Total")) if k == 0 else (tok if any((r.get("cells") or {}).get(field) is not None for r in c["sample"]["rows"] if r.get("row_type") == "total") else "")
                _fill(cell, color, 0.85)
                _cell(cell, text, align, size, bold=True, color="dark")
                _border(cell, "top", "dark", 0.5)
            elif kind == "group0":
                _fill(cell, color, 0.9)
                _cell(cell, (marker + f"{{{{.{field}}}}}") if k == 0 else "", align, size, bold=True, color="dark")
            elif kind == "subtotal":
                _fill(cell, None)
                _cell(cell, (marker + "Subtotal") if k == 0 else tok, align, size, bold=True, color="dark", italic=True)
                _border(cell, "top", "dark", 0.75)
            else:
                _fill(cell, None)
                _cell(cell, (marker if k == 0 else "") + tok, align, size, color="dark")
                if o.get("lines", True):
                    _border(cell, "bottom", "dark", 0.85)
    return gf


_CHART = {"pie": XL_CHART_TYPE.PIE, "doughnut": XL_CHART_TYPE.DOUGHNUT, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
          "column": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS, "area": XL_CHART_TYPE.AREA,
          "stacked": XL_CHART_TYPE.COLUMN_STACKED_100, "stacked_abs": XL_CHART_TYPE.COLUMN_STACKED, "xy": XL_CHART_TYPE.XY_SCATTER}


def _build_chart(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    kind = c["chart"]
    if kind == "xy":
        data = XyChartData()
        for name, pts in c["series"]:
            s = data.add_series(name)
            for x, y in pts:
                s.add_data_point(x, y)
    else:
        data = CategoryChartData(number_format=c["number_format"])
        data.categories = c["categories"]
        for name, vals in c["series"]:
            data.add_series(name, vals)
    gf = slide.shapes.add_chart(_CHART[kind], Emu(l), Emu(t), Emu(w), Emu(h), data)
    _name(gf, f"slot:{slot_id}")
    ch = gf.chart
    ch.has_title = False
    ch.font.size = Pt(10)
    start = COLORS.index(o["color"]) if o["color"] in COLORS[:6] else 0
    order = [COLORS[(start + i) % 6] for i in range(6)]
    plot = ch.plots[0]
    single = len(c["series"]) == 1
    if kind in ("pie", "doughnut"):
        for i, pt in enumerate(plot.series[0].points):
            pt.format.fill.solid()
            pt.format.fill.fore_color.theme_color = _theme(order[i % 6])
            if i >= 6:
                pt.format.fill.fore_color.brightness = 0.4
    else:
        for i, s in enumerate(plot.series):
            col = _theme(order[i % 6]) if o["color"] != "dark" or i else MSO_THEME_COLOR.TEXT_1
            if kind in ("line", "xy"):
                s.format.line.color.theme_color = col
                s.format.line.width = Pt(2.25)
                if kind == "xy":
                    from pptx.enum.chart import XL_MARKER_STYLE

                    s.marker.style = XL_MARKER_STYLE.CIRCLE
                    s.marker.size = 10
                    s.marker.format.line.fill.background()
                    s.marker.format.fill.solid()
                    s.marker.format.fill.fore_color.theme_color = col
                    s.format.line.fill.background()
                else:
                    s.smooth = False
            else:
                s.format.fill.solid()
                s.format.fill.fore_color.theme_color = col
                if kind == "column" and single:
                    s.invert_if_negative = False
    if kind in ("bar", "column", "stacked", "stacked_abs"):
        plot.gap_width = 60 if kind != "bar" else 50
        if kind in ("stacked", "stacked_abs"):
            plot.overlap = 100
        elif not single:
            plot.overlap = -10
    if kind != "xy" and kind not in ("pie", "doughnut"):
        try:
            ch.value_axis.tick_labels.number_format = c["number_format"]
            ch.value_axis.tick_labels.number_format_is_linked = False
            ch.value_axis.has_major_gridlines = True
            ch.value_axis.major_gridlines.format.line.color.rgb = RGBColor(0xE2, 0xE4, 0xE8)
            ch.value_axis.format.line.fill.background()
            if kind == "bar":
                ch.category_axis.reverse_order = True
        except (AttributeError, ValueError):
            pass
    legend = o.get("legend", "bottom")
    if kind in ("pie", "doughnut") or not single:
        ch.has_legend = legend != "none"
        if ch.has_legend:
            ch.legend.position = XL_LEGEND_POSITION.RIGHT if legend == "right" else XL_LEGEND_POSITION.BOTTOM
            ch.legend.include_in_layout = False
            ch.legend.font.size = Pt(9)
    else:
        ch.has_legend = False
    if o.get("labels", True) and kind not in ("line", "area", "xy"):
        plot.has_data_labels = True
        dl = plot.data_labels
        dl.font.size = Pt(9)
        dl.number_format = "0%" if kind in ("pie", "doughnut") else c["number_format"]
        dl.number_format_is_linked = False
        if kind in ("pie", "doughnut"):
            dl.show_percentage, dl.show_value = True, False
        elif kind in ("bar", "column"):
            dl.position = XL_LABEL_POSITION.OUTSIDE_END
    if kind == "doughnut":
        hole = ch._chartSpace.find(".//" + qn("c:holeSize"))
        if hole is not None:
            hole.set("val", "55")
    return gf


def _text_box(slide, l, t, w, h, name=None):
    tb = slide.shapes.add_textbox(Emu(l), Emu(t), Emu(w), Emu(h))
    if name:
        _name(tb, name)
    tf = tb.text_frame
    tf.word_wrap = True
    return tb


def _tile(slide, l, t, w, h, lines: list[tuple[str, float, bool, str]], o):
    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Emu(l), Emu(t), Emu(w), Emu(h))
    shp.adjustments[0] = 0.08
    shp.line.fill.background()
    if o.get("tile", "tint") == "filled":
        _fill(shp, o["color"])
    elif o.get("tile") == "outline":
        _fill(shp, None)
        shp.line.color.theme_color = _theme(o["color"])
        shp.line.width = Pt(1)
    else:
        _fill(shp, o["color"], 0.88)
    shp.shadow.inherit = False
    tf = shp.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.15)
    filled = o.get("tile") == "filled"
    for i, (text, size, bold, role) in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run()
        r.text = text
        _font(r, size=size, bold=bold, color="white" if filled else ("dark" if role != "value" else o["color"] if o["color"] != "dark" else "dark"))
    return shp


def _build_kpi(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    if c.get("line"):
        tb = _text_box(slide, l, t, w, h)
        r = tb.text_frame.paragraphs[0].add_run()
        r.text = c["line"] % {"id": slot_id}
        _font(r, size=10, color="dark", brightness=0.35)
        _name(tb, f"{slot_id} line")
        return tb
    f = {"id": slot_id, "f1": c["fields"][1][1], "f2": c["fields"][2][1]}
    lines = [(c["template"][0] % f, 11, False, "label"), (c["template"][1] % f, 26, True, "value"), (c["template"][2] % f, 10, False, "note")]
    shp = _tile(slide, l, t, w, h, lines, o)
    _name(shp, f"{slot_id} tile")
    return shp


def _build_kpi_row(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    n, gap = len(c["tiles"]), Inches(0.2)
    tw = (w - gap * (n - 1)) // n
    shapes = []
    for i, (key, _label, fmt, _v) in enumerate(c["tiles"]):
        lines = [(f"{{{{{slot_id}.{key}.label}}}}", 11, False, "label"), (f"{{{{{slot_id}.{key}.value|{fmt}}}}}", 24, True, "value")]
        shp = _tile(slide, l + i * (tw + gap), t, tw, h, lines, o)
        _name(shp, f"{slot_id} {key}")
        shapes.append(shp)
    return shapes[0]


def _md_runs(p, text: str, size: float):
    """Example text with **bold** shown as bold runs (the engine replaces it with the data's rich text)."""
    for k, part in enumerate(re.split(r"\*\*", text)):
        if part:
            r = p.add_run()
            r.text = part
            _font(r, size=size, bold=bool(k % 2), color="dark")


def _build_text(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    size = c.get("font_size", 12)
    top = t
    if c.get("heading"):
        hd = _text_box(slide, l, t, w, Inches(0.4), name=f"{slot_id} heading")
        r = hd.text_frame.paragraphs[0].add_run()
        r.text = c["heading"]
        _font(r, size=16, bold=True, color=o.get("color", "accent1"))
        top = t + Inches(0.45)
    tb = _text_box(slide, l, top, w, h - (top - t), name=f"slot:{slot_id}")
    paras = [x for x in c["sample"].split("\n") if x.strip()]
    for i, line in enumerate(paras):
        p = tb.text_frame.paragraphs[0] if i == 0 else tb.text_frame.add_paragraph()
        _md_runs(p, line[2:] if line.startswith("- ") else line, size)
        if line.startswith("- "):
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", "228600")
            pPr.set("indent", "-228600")
            etree.SubElement(pPr, qn("a:buChar"), char="•")
        p.space_after = Pt(4)
    return tb


def _build_callout(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(l), Emu(t), Emu(w), Emu(h))
    _fill(bg, o["color"], 0.9)
    bg.line.fill.background()
    bg.shadow.inherit = False
    _name(bg, f"{slot_id} background")
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(l), Emu(t), Inches(0.08), Emu(h))
    _fill(bar, o["color"])
    bar.line.fill.background()
    bar.shadow.inherit = False
    _name(bar, f"{slot_id} accent bar")
    tb = _text_box(slide, l + Inches(0.2), t, w - Inches(0.3), h, name=f"slot:{slot_id}")
    tb.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    _md_runs(tb.text_frame.paragraphs[0], c["sample"], 13)
    return tb


def _build_title(prs, slide, c, slot_id, box, o):
    l, t, w, h = _box(prs, slide, *c["size"], box)
    tb = _text_box(slide, l, t, w, h, name=f"{slot_id} title")
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = c["title"]
    _font(r, size=28, bold=True, color=o["color"])
    p = tb.text_frame.add_paragraph()
    r = p.add_run()
    r.text = c["subtitle"]
    _font(r, size=14, color="dark", brightness=0.35)
    return tb


BUILDERS = {"table": _build_table, "chart": _build_chart, "kpi": _build_kpi, "kpi_row": _build_kpi_row, "text": _build_text,
            "callout": _build_callout, "title": _build_title}


def add_component(prs, slide, comp_id: str, slot_id: str, box=None, options: dict | None = None):
    """Build component `comp_id` on `slide` as `slot_id` (box in EMU [left, top, width, height], or a free spot)."""
    c = BY_ID.get(comp_id)
    if c is None:
        raise ValueError(f"unknown component '{comp_id}'")
    if not re.match(r"^[a-z][a-z0-9_]{0,63}$", slot_id or ""):
        raise ValueError("the component's name must be lower_snake_case (a-z, 0-9, _), starting with a letter")
    taken = {sh.name for s in prs.slides for sh in s.shapes}
    if f"slot:{slot_id}" in taken or any(n.startswith(f"{slot_id} ") for n in taken):
        raise ValueError(f"'{slot_id}' is already used in this deck: pick another name")
    o = {**DEFAULTS, **{k: v for k, v in (options or {}).items() if v is not None}}
    if o["color"] not in THEME:
        o["color"] = "accent1"
    return BUILDERS[c["kind"]](prs, slide, c, slot_id, box, o)


# ------------------------------------------------------------------ the gallery (menu previews)
def gallery(template: bytes | None = None, only: list[str] | None = None, options: dict | None = None,
            boxes: list | None = None) -> tuple[bytes, dict]:
    """A deck with one component per slide (in `template`'s theme and fonts when given) and the data for it.
    Rendering it through the engine shows each component with its example data."""
    from .ooxml import _ensure_unique_partname, delete_slide

    if template:
        prs = Presentation(io.BytesIO(template))
        for s in list(prs.slides):
            delete_slide(prs, s)
        layout = min(prs.slide_layouts, key=lambda lay: len(lay.placeholders))
    else:
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        layout = prs.slide_layouts[6]
    payload: dict[str, Any] = {}
    W, Hs = prs.slide_width, prs.slide_height
    for c in [BY_ID[i] for i in only] if only else CATALOG:
        slide = prs.slides.add_slide(layout)
        _ensure_unique_partname(prs, slide)
        for ph in list(slide.placeholders):
            ph._element.getparent().remove(ph._element)
        w, h = Inches(c["size"][0]), Inches(c["size"][1])
        scale = min(1.0, (W - Inches(1)) / w, (Hs - Inches(1)) / h)
        w, h = int(w * scale), int(h * scale)
        sid = f"c_{c['id']}"
        add_component(prs, slide, c["id"], sid, ((W - w) // 2, (Hs - h) // 2, w, h), options)
        if boxes is not None:  # where it sits on its slide, as fractions (the menu crops its thumbnail to this)
            boxes.append([round(((W - w) // 2) / W, 4), round(((Hs - h) // 2) / Hs, 4), round(w / W, 4), round(h / Hs, 4)])
        payload[sid] = sample_value(c, sid)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), payload
