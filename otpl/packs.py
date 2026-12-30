"""Six sample standard reports: fixed income, equity, accounting, sustainability, cash management and regulatory
(made-up names and numbers).

A pack is a list of slides from one catalogue (`SLIDES`), so what two packs have in common is the same slide with the
same data connection, not a lookalike. Rule for the catalogue: a field name means one thing everywhere, with the same
columns; only then can a slide be lent to another report without renaming its data.

Used by the demo inventory (otpl/inventory.py). Decks, data and SQL are generated here; no file is kept.
"""
from __future__ import annotations

import functools
import io
import random
from typing import Any, Callable

import yaml
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.util import Inches, Pt

from .sample import BLUE, GREY, INK, LIGHT, MID, PALETTE, TEAL, WHITE, _chart, _rect, _set_theme_font, _table, _tb
from .sample import PP_ALIGN, RGBColor

GREEN = RGBColor(0x2E, 0x7D, 0x4F)
SLATE = RGBColor(0x47, 0x55, 0x69)

PACKS: dict[str, dict[str, Any]] = {
    "fixed-income-pack": {
        "name": "Fixed income investment pack", "cover": "house-cover", "cadence": "Quarterly", "accent": BLUE,
        "purpose": "Yield, duration, credit quality and maturities of a bond portfolio, with performance and commentary.",
        "slides": ["bond_summary", "credit_quality", "maturity_profile", "bond_holdings", "performance", "bond_commentary"]},
    "equity-pack": {
        "name": "Equity investment pack", "cover": "house-cover", "cadence": "Quarterly", "accent": TEAL,
        "purpose": "Sector and country positions, top holdings, what helped and hurt, performance and commentary.",
        "slides": ["equity_summary", "sector_weights", "country_weights", "holdings", "contributors", "performance", "commentary"]},
    "accounting-pack": {
        "name": "Accounting report", "cover": "plain-cover", "cadence": "Monthly", "accent": SLATE,
        "purpose": "Net assets, income and expenses, transactions, realised gains and fees, for the client's books.",
        "slides": ["net_assets", "income_statement", "transactions", "realised_gains", "fees"]},
    "sustainability-pack": {
        "name": "Sustainability report", "cover": "plain-cover", "cadence": "Annual", "accent": GREEN,
        "purpose": "Sustainability scores, carbon footprint, largest emitters, company engagement and exclusions.",
        "slides": ["esg_summary", "carbon_trend", "top_emitters", "engagement", "exclusions"]},
    "cash-pack": {
        "name": "Cash management report", "cover": "plain-cover", "cadence": "Monthly", "accent": TEAL,
        "purpose": "Cash balances and yield, where the cash is held, when it falls due, and money in and out.",
        "slides": ["cash_summary", "cash_counterparties", "cash_ladder", "cash_flows"]},
    "regulatory-pack": {
        "name": "Regulatory report", "cover": "plain-cover", "cadence": "Quarterly", "accent": SLATE,
        "purpose": "Checks against limits, exposure and leverage, how quickly the portfolio can be sold, and stress tests.",
        "slides": ["limits_check", "exposure", "liquidity", "stress_tests"]},
}
# Which reports are usual for which kind of portfolio: the suggestion when a client has several.
SUITS = {"fixed-income-pack": ["Bonds"], "equity-pack": ["Equities"], "cash-pack": ["Cash"], "regulatory-pack": ["Cash", "Derivatives"], "quarterly-investment-report": ["Multi-asset"]}

# ------------------------------------------------------------------ the slides
SLIDES: dict[str, dict[str, Any]] = {}


def _slide(key: str, title: str, fields: list[str], total: tuple[str, ...] = ()):
    """Register a slide: its title, the fields that fill it, and which of its tables end in a total row."""
    def wrap(fn: Callable) -> Callable:
        SLIDES[key] = {"title": title, "fields": fields, "total": total, "draw": fn}
        return fn
    return wrap


def _tiles(s, tiles: list[tuple[str, str]]) -> None:
    w = 12.3 / len(tiles)
    for k, (label, tok) in enumerate(tiles):
        _rect(s, 0.5 + k * w, 1.35, w - 0.15, 1.05, LIGHT, f"kpi_tile_{k + 1}")
        _tb(s, f"kpi_{k + 1}", 0.62 + k * w, 1.42, w - 0.35, 0.95, [[(label, False)], [(tok, True)]], 12)
        s.shapes[-1].text_frame.paragraphs[1].runs[0].font.size = Pt(24)


def _head(s, name: str, x: float, y: float, text: str) -> None:
    _tb(s, name, x, y, 6.5, 0.4, [[(text, True)]], 14)


def _colours(gf, colours, by_point=False) -> None:
    plot = gf.chart.plots[0]
    for i, c in enumerate(colours):
        f = (plot.series[0].points[i] if by_point else plot.series[i]).format.fill
        f.solid()
        f.fore_color.rgb = c


def _bars(s, name, x, y, w, h, cats, series, accent, *, column=False, fmt="0%", labels="0.0%"):
    gf = _chart(s, f"slot:{name}", XL_CHART_TYPE.COLUMN_CLUSTERED if column else XL_CHART_TYPE.BAR_CLUSTERED, x, y, w, h, cats, series, legend=len(series) > 1)
    _colours(gf, [accent, MID][:len(series)])
    ch = gf.chart
    ch.plots[0].gap_width = 60
    if not column:
        ch.category_axis.reverse_order = True
    ch.value_axis.tick_labels.number_format, ch.value_axis.tick_labels.number_format_is_linked = fmt, False
    if len(series) == 1:
        ch.plots[0].has_data_labels = True
        dl = ch.plots[0].data_labels
        dl.number_format, dl.number_format_is_linked, dl.position = labels, False, XL_LABEL_POSITION.OUTSIDE_END
        dl.font.size = Pt(9)
    return gf


def _doughnut(s, name, x, y, w, h, cats, vals):
    gf = _chart(s, f"slot:{name}", XL_CHART_TYPE.DOUGHNUT, x, y, w, h, cats, [("Weight", vals)], legend=True)
    _colours(gf, PALETTE[:len(cats)], by_point=True)
    gf.chart.legend.position = XL_LEGEND_POSITION.RIGHT


def _lines(s, name, x, y, w, h, cats, series, accent):
    gf = _chart(s, f"slot:{name}", XL_CHART_TYPE.LINE, x, y, w, h, cats, series, legend=True)
    for i, c in enumerate([INK, accent][:len(series)]):
        ser = gf.chart.plots[0].series[i]
        ser.format.line.color.rgb, ser.format.line.width, ser.smooth = c, Pt(2.5 if i == 0 else 2), False


def _t(s, name, x, y, cols, total=None, group=False, row_h=0.36, size=11):
    """cols: [(header, field, formatter, width)]; total: cells of a total row; group: header and subtotal rows too."""
    tok = lambda f, fmt: "{{." + f + (f"|{fmt}" if fmt else "") + "}}"  # noqa: E731
    detail = [tok(f, fmt) for _, f, fmt, _ in cols]
    rows = [(detail, "detail")]
    if group:
        rows = [(["{{.section}}"] + [""] * (len(cols) - 1), "group"), (detail, "detail"), (detail, "subtotal"), (detail, "grand")]
    elif total:
        rows.append((total, "total"))
    gf = _table(s, f"slot:{name}", x, y, [c[3] for c in cols], [c[0] for c in cols], rows, row_h=row_h, size=size, accent=INK)
    for c, (_, _, fmt, _) in enumerate(cols):  # numbers to the right, words to the left
        for r in range(len(gf.table.rows)):
            num = fmt and not fmt.startswith("date")
            gf.table.cell(r, c).text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT if num else PP_ALIGN.LEFT


@_slide("bond_summary", "Portfolio summary", ["bond_summary", "bond_sectors", "bond_sectors_chart"], ("bond_sectors",))
def _(s, a):
    _tiles(s, [("Market value", "{{bond_summary.market_value|currency}}"), ("Yield to maturity", "{{bond_summary.yield|pct:2}}"),
               ("Duration (years)", "{{bond_summary.duration|number:1}}"), ("Average coupon", "{{bond_summary.coupon|pct:2}}")])
    _head(s, "sectors_title", 0.5, 2.7, "Bond sectors")
    _t(s, "bond_sectors", 0.5, 3.15, [("Sector", "sector", "", 2.9), ("Market value", "market_value", "currency", 1.7), ("Weight", "weight", "pct:1", 1.1), ("Yield", "yield", "pct:2", 1.1)],
       ["Total", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.yield|pct:2}}"])
    _doughnut(s, "bond_sectors_chart", 8.0, 2.7, 4.8, 4.1, ["Government", "Corporate", "Securitised", "Inflation-linked"], (.4, .35, .15, .1))


@_slide("credit_quality", "Credit quality", ["credit_quality", "credit_quality_chart"], ("credit_quality",))
def _(s, a):
    _t(s, "credit_quality", 0.5, 1.4, [("Rating", "rating", "", 1.6), ("Market value", "market_value", "currency", 1.8), ("Weight", "weight", "pct:1", 1.1), ("Bonds", "bonds", "number", 1.0)],
       ["Total", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.bonds|number}}"])
    _bars(s, "credit_quality_chart", 6.6, 1.3, 6.2, 5.2, ["AAA", "AA", "A", "BBB"], [("Weight", (.3, .3, .25, .15))], a, column=True)


@_slide("maturity_profile", "Maturity profile", ["maturity_profile", "maturity_chart"], ("maturity_profile",))
def _(s, a):
    _t(s, "maturity_profile", 0.5, 1.4, [("Years to maturity", "bucket", "", 2.0), ("Market value", "market_value", "currency", 1.8), ("Weight", "weight", "pct:1", 1.1), ("Yield", "yield", "pct:2", 1.0)],
       ["Total", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.yield|pct:2}}"])
    _bars(s, "maturity_chart", 6.8, 1.3, 6.0, 5.2, ["0-3", "3-5", "5-10", "10+"], [("Weight", (.3, .25, .3, .15))], a, column=True)


@_slide("bond_holdings", "Largest bond holdings", ["bond_holdings"], ("bond_holdings",))
def _(s, a):
    _t(s, "bond_holdings", 0.5, 1.4, [("Issuer", "issuer", "", 3.7), ("Coupon", "coupon", "pct:2", 1.1), ("Maturity", "maturity", "date:%b %Y", 1.4), ("Rating", "rating", "", 1.0),
                                      ("Market value", "market_value", "currency", 1.8), ("Weight", "weight", "pct:1", 1.1), ("Yield", "yield", "pct:2", 1.1)],
       ["Total", "", "", "", "{{.market_value|currency}}", "{{.weight|pct:1}}", ""])


@_slide("bond_commentary", "Market commentary", ["bond_commentary", "bond_outlook"])
def _(s, a):
    _head(s, "review_title", 0.5, 1.3, "Quarter in review")
    _tb(s, "slot:bond_commentary", 0.5, 1.8, 6.0, 4.9, ["Commentary placeholder"], 13)
    _head(s, "outlook_title", 6.9, 1.3, "Outlook and positioning")
    _tb(s, "slot:bond_outlook", 6.9, 1.8, 5.9, 4.9, ["Outlook placeholder"], 13)


@_slide("equity_summary", "Portfolio summary", ["summary", "equity_facts", "holdings_chart"])
def _(s, a):
    _tiles(s, [("Market value", "{{summary.market_value|currency}}"), ("Quarter return", "{{summary.qtd_return|signed_pct:1}}"),
               ("Year to date", "{{summary.ytd_return|signed_pct:1}}"), ("Dividends this quarter", "{{summary.income|currency}}")])
    _head(s, "facts_title", 0.5, 2.7, "Portfolio against benchmark")
    _t(s, "equity_facts", 0.5, 3.15, [("Measure", "measure", "", 3.0), ("Portfolio", "portfolio", "number:1", 1.4), ("Benchmark", "benchmark", "number:1", 1.4)])
    _head(s, "top_title", 7.0, 2.7, "Top 10 holdings by weight")
    _bars(s, "holdings_chart", 7.0, 3.05, 5.8, 3.8, ["A", "B", "C"], [("Weight", (.05, .04, .03))], a)


@_slide("sector_weights", "Sector weights", ["sector_weights", "sector_chart"])
def _(s, a):
    _t(s, "sector_weights", 0.5, 1.4, [("Sector", "sector", "", 2.4), ("Portfolio", "portfolio", "pct:1", 1.1), ("Benchmark", "benchmark", "pct:1", 1.2), ("Difference", "difference", "signed_pct:1", 1.2)])
    _bars(s, "sector_chart", 6.8, 1.3, 6.0, 5.4, ["A", "B"], [("Portfolio", (.2, .1)), ("Benchmark", (.18, .12))], a)


@_slide("country_weights", "Country weights", ["country_weights", "country_chart"])
def _(s, a):
    _t(s, "country_weights", 0.5, 1.4, [("Country", "country", "", 2.4), ("Portfolio", "portfolio", "pct:1", 1.1), ("Benchmark", "benchmark", "pct:1", 1.2), ("Difference", "difference", "signed_pct:1", 1.2)])
    _bars(s, "country_chart", 6.8, 1.3, 6.0, 5.4, ["A", "B"], [("Portfolio", (.2, .1)), ("Benchmark", (.18, .12))], a)


@_slide("holdings", "Top 10 holdings", ["holdings"], ("holdings",))
def _(s, a):
    _t(s, "holdings", 0.5, 1.4, [("#", "rank", "number", 0.5), ("Holding", "security", "", 4.2), ("Sector", "sector", "", 2.4), ("Market value", "market_value", "currency", 1.9),
                                 ("Weight", "weight", "pct:1", 1.2), ("Qtr return", "qtd_return", "signed_pct:1", 1.4)],
       ["", "Top 10 total", "", "{{.market_value|currency}}", "{{.weight|pct:1}}", ""])


@_slide("contributors", "What helped and what hurt", ["contributors", "detractors"])
def _(s, a):
    cols = [("Holding", "security", "", 2.9), ("Avg weight", "weight", "pct:1", 1.0), ("Return", "return", "signed_pct:1", 1.0), ("Contribution", "contribution", "signed_pct:2", 1.1)]
    _head(s, "helped_title", 0.5, 1.3, "Top contributors")
    _t(s, "contributors", 0.5, 1.75, cols)
    _head(s, "hurt_title", 6.8, 1.3, "Top detractors")
    _t(s, "detractors", 6.8, 1.75, cols)


@_slide("performance", "Performance", ["performance_chart", "returns", "benchmark.name"])
def _(s, a):
    _head(s, "growth_title", 0.5, 1.25, "Growth of 100 over the last 12 months")
    _lines(s, "performance_chart", 0.5, 1.7, 7.4, 5.0, ["Oct", "Nov", "Dec"], [("Portfolio", (100, 101, 102)), ("Benchmark", (100, 100.5, 101))], a)
    _tb(s, "returns_title", 8.3, 1.25, 4.5, 0.4, [[("Returns vs {{benchmark.name}}", True)]], 14)
    _t(s, "returns", 8.3, 1.7, [("Period", "period", "", 1.7), ("Portfolio", "portfolio", "signed_pct:1", 1.0), ("Benchmark", "benchmark", "signed_pct:1", 1.0), ("Excess", "excess", "signed_pct:1", 0.9)], row_h=0.42)
    _tb(s, "returns_note", 8.3, 4.9, 4.6, 0.6, ["Periods over one year are annualised. Returns are net of fees."], 10, GREY)


@_slide("commentary", "Market commentary", ["market_commentary", "outlook"])
def _(s, a):
    _head(s, "review_title", 0.5, 1.3, "Quarter in review")
    _tb(s, "slot:market_commentary", 0.5, 1.8, 6.0, 4.9, ["Commentary placeholder"], 13)
    _head(s, "outlook_title", 6.9, 1.3, "Outlook and positioning")
    _tb(s, "slot:outlook", 6.9, 1.8, 5.9, 4.9, ["Outlook placeholder"], 13)


_LEDGER = [("Amount", "amount", "currency", 2.2), ("Previous period", "previous", "currency", 2.2), ("Change", "change", "currency", 2.0)]


@_slide("net_assets", "Statement of net assets", ["net_assets"])
def _(s, a):
    _t(s, "net_assets", 0.5, 1.4, [("Item", "line", "", 5.4), *_LEDGER], group=True, row_h=0.34)


@_slide("income_statement", "Income and expenses", ["income_statement"])
def _(s, a):
    _t(s, "income_statement", 0.5, 1.4, [("Item", "line", "", 5.4), *_LEDGER], group=True, row_h=0.34)


@_slide("transactions", "Transactions", ["transactions", "activity"], ("transactions",))
def _(s, a):
    _tb(s, "activity", 0.5, 1.2, 12, 0.4, ["{{activity.count|number}} transactions in the period · net cash flow {{activity.net|currency}}"], 12, GREY)
    _t(s, "transactions", 0.5, 1.7, [("Date", "date", "date:%b %d, %Y", 1.6), ("Type", "type", "", 1.3), ("Security", "security", "", 4.6), ("Quantity", "quantity", "number", 1.4), ("Price", "price", "currency", 1.5), ("Amount", "amount", "currency", 1.9)],
       ["Net cash flow", "", "", "", "", "{{.amount|currency}}"], row_h=0.3)


@_slide("realised_gains", "Realised gains and losses", ["realised_gains"], ("realised_gains",))
def _(s, a):
    _t(s, "realised_gains", 0.5, 1.4, [("Security", "security", "", 3.6), ("Bought", "bought", "date:%b %d, %Y", 1.5), ("Sold", "sold", "date:%b %d, %Y", 1.5), ("Proceeds", "proceeds", "currency", 1.7), ("Cost", "cost", "currency", 1.7), ("Gain or loss", "gain", "currency", 1.7)],
       ["Total", "", "", "{{.proceeds|currency}}", "{{.cost|currency}}", "{{.gain|currency}}"])


@_slide("fees", "Fees and charges", ["fees"], ("fees",))
def _(s, a):
    _t(s, "fees", 0.5, 1.4, [("Fee", "fee", "", 4.0), ("Charged on", "basis", "", 3.6), ("Rate", "rate", "pct:2", 1.3), ("Amount", "amount", "currency", 1.8)],
       ["Total", "", "", "{{.amount|currency}}"])


@_slide("esg_summary", "Sustainability at a glance", ["esg_summary", "esg_scores", "esg_scores_chart"])
def _(s, a):
    _tiles(s, [("Overall score (0-100)", "{{esg_summary.score|number:0}}"), ("Carbon intensity", "{{esg_summary.intensity|number:0}} t / $m"),
               ("Holdings with a net-zero target", "{{esg_summary.net_zero|pct:0}}"), ("Data coverage", "{{esg_summary.coverage|pct:0}}")])
    _head(s, "scores_title", 0.5, 2.7, "Scores by pillar")
    _t(s, "esg_scores", 0.5, 3.15, [("Pillar", "pillar", "", 2.6), ("Portfolio", "portfolio", "number:0", 1.3), ("Benchmark", "benchmark", "number:0", 1.3)])
    _bars(s, "esg_scores_chart", 6.6, 2.7, 6.2, 4.1, ["Environment", "Social", "Governance"], [("Portfolio", (60, 62, 70)), ("Benchmark", (55, 60, 66))], a, column=True, fmt="0")


@_slide("carbon_trend", "Carbon footprint", ["carbon_trend", "carbon_chart"])
def _(s, a):
    _head(s, "carbon_title", 0.5, 1.25, "Tonnes of CO2e per $m of revenue")
    _lines(s, "carbon_chart", 0.5, 1.7, 7.4, 5.0, ["2024", "2025", "2026"], [("Portfolio", (150, 130, 110)), ("Benchmark", (170, 160, 150))], a)
    _t(s, "carbon_trend", 8.3, 1.7, [("Year", "year", "", 1.1), ("Portfolio", "portfolio", "number:0", 1.2), ("Benchmark", "benchmark", "number:0", 1.2), ("Change", "change", "signed_pct:0", 1.0)], row_h=0.42)


@_slide("top_emitters", "Largest emitters", ["top_emitters"])
def _(s, a):
    _t(s, "top_emitters", 0.5, 1.4, [("Holding", "security", "", 3.8), ("Sector", "sector", "", 2.4), ("Weight", "weight", "pct:1", 1.2), ("Carbon intensity", "intensity", "number:0", 1.8), ("Share of footprint", "share", "pct:1", 1.9)])


@_slide("engagement", "Company engagement", ["engagement"])
def _(s, a):
    _t(s, "engagement", 0.5, 1.4, [("Company", "company", "", 3.4), ("Topic", "topic", "", 4.4), ("Meetings", "meetings", "number", 1.2), ("Status", "status", "", 2.4)])


@_slide("exclusions", "Exclusions check", ["exclusions"])
def _(s, a):
    _t(s, "exclusions", 0.5, 1.4, [("Policy", "policy", "", 4.6), ("Limit", "limit", "pct:0", 1.3), ("Portfolio", "portfolio", "pct:1", 1.4), ("Result", "result", "", 2.0)])


@_slide("cash_summary", "Cash at a glance", ["cash_summary", "cash_types", "cash_types_chart"], ("cash_types",))
def _(s, a):
    _tiles(s, [("Cash balance", "{{cash_summary.balance|currency}}"), ("Yield", "{{cash_summary.yield|pct:2}}"),
               ("Average days to maturity", "{{cash_summary.days|number:0}}"), ("Available the same day", "{{cash_summary.same_day|pct:0}}")])
    _head(s, "types_title", 0.5, 2.7, "Kinds of cash holding")
    _t(s, "cash_types", 0.5, 3.15, [("Kind of holding", "holding", "", 2.9), ("Balance", "balance", "currency", 1.7), ("Share", "share", "pct:1", 1.1), ("Yield", "yield", "pct:2", 1.1)],
       ["Total", "{{.balance|currency}}", "{{.share|pct:1}}", "{{.yield|pct:2}}"])
    _doughnut(s, "cash_types_chart", 8.0, 2.7, 4.8, 4.1, ["Money market fund", "Term deposit", "Treasury bill", "Current account"], (.4, .3, .2, .1))


@_slide("cash_counterparties", "Where the cash is held", ["cash_counterparties"], ("cash_counterparties",))
def _(s, a):
    _t(s, "cash_counterparties", 0.5, 1.4, [("Bank or fund", "held_at", "", 4.0), ("Short-term rating", "rating", "", 1.8), ("Balance", "balance", "currency", 1.8), ("Share", "share", "pct:1", 1.1),
                                            ("Most allowed", "limit", "pct:0", 1.5), ("Result", "result", "", 1.7)],
       ["Total", "", "{{.balance|currency}}", "{{.share|pct:1}}", "", ""])


@_slide("cash_ladder", "When the cash falls due", ["cash_ladder", "cash_ladder_chart"], ("cash_ladder",))
def _(s, a):
    _t(s, "cash_ladder", 0.5, 1.4, [("Falls due", "due", "", 2.4), ("Balance", "balance", "currency", 1.8), ("Share", "share", "pct:1", 1.1)], ["Total", "{{.balance|currency}}", "{{.share|pct:1}}"])
    _bars(s, "cash_ladder_chart", 6.4, 1.3, 6.4, 5.2, ["Same day", "Within a week", "Within a month", "Later"], [("Share", (.4, .2, .25, .15))], a, column=True)


@_slide("cash_flows", "Money in and out", ["cash_flows", "cash_flows_chart"], ("cash_flows",))
def _(s, a):
    _t(s, "cash_flows", 0.5, 1.4, [("Month", "month", "", 1.3), ("Money in", "money_in", "currency", 1.6), ("Money out", "money_out", "currency", 1.6), ("Net", "net", "currency", 1.5)],
       ["Total", "{{.money_in|currency}}", "{{.money_out|currency}}", "{{.net|currency}}"])
    _bars(s, "cash_flows_chart", 6.9, 1.3, 5.9, 5.2, ["Jul", "Aug", "Sep"], [("Money in", (3, 2, 4)), ("Money out", (2, 3, 3))], a, column=True, fmt="$#,##0,,\"m\"")


@_slide("limits_check", "Checks against limits", ["limits_check"])
def _(s, a):
    _t(s, "limits_check", 0.5, 1.4, [("Rule", "rule", "", 6.2), ("Limit", "limit", "pct:0", 1.4), ("Portfolio", "actual", "pct:1", 1.5), ("Room left", "room", "signed_pct:1", 1.4), ("Result", "result", "", 1.7)], row_h=0.42)


@_slide("exposure", "Exposure and leverage", ["exposure", "exposure_chart"])
def _(s, a):
    _t(s, "exposure", 0.5, 1.4, [("Measure", "measure", "", 3.4), ("Portfolio", "actual", "pct:0", 1.2), ("Limit", "limit", "pct:0", 1.1)], row_h=0.42)
    _bars(s, "exposure_chart", 6.8, 1.3, 6.0, 5.2, ["Gross", "Net"], [("Portfolio", (1.2, .9)), ("Limit", (2, 1.5))], a, column=True)


@_slide("liquidity", "How quickly it can be sold", ["liquidity", "liquidity_chart"])
def _(s, a):
    _t(s, "liquidity", 0.5, 1.4, [("Within", "within", "", 1.9), ("Can be sold", "assets", "pct:0", 1.5), ("Could be withdrawn", "withdrawals", "pct:0", 2.0)], row_h=0.42)
    _bars(s, "liquidity_chart", 6.4, 1.3, 6.4, 5.2, ["1 day", "1 week", "1 month"], [("Can be sold", (.5, .8, 1)), ("Could be withdrawn", (.1, .2, .4))], a, column=True)


@_slide("stress_tests", "Stress tests", ["stress_tests", "stress_chart"])
def _(s, a):
    _t(s, "stress_tests", 0.5, 1.4, [("If this happened", "scenario", "", 3.5), ("Effect", "effect", "signed_pct:1", 1.1), ("In money", "amount", "currency", 1.6)], row_h=0.42)
    _bars(s, "stress_chart", 7.0, 1.3, 5.8, 5.2, ["Rates up 1%", "Shares fall 20%"], [("Effect", (-.05, -.08))], a).chart.category_axis.tick_label_position = XL_TICK_LABEL_POSITION.LOW  # beside the bars, also those to the left


# ------------------------------------------------------------------ the decks
def build(slug: str) -> bytes:
    """The pack's PowerPoint template: cover, contents, its slides, important information."""
    return _deck(PACKS[slug])


def frame(name: str) -> tuple[bytes, dict]:
    """A report with nothing in it yet: our cover, contents and disclosures, for a custom report's pages. (template, manifest)"""
    data = _deck({"name": name, "accent": INK, "slides": []})
    return data, _manifest([], data, name)


def _deck(p: dict) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def page(title):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        _tb(s, "title", 0.5, 0.35, 12.3, 0.7, [[(title, True)]], 26)
        _rect(s, 0.5, 1.02, 0.9, 0.06, p["accent"], "accent_bar")
        _tb(s, "footer", 0.5, 7.0, 9.0, 0.3, ["{{portfolio.name}} · " + p["name"] + " · {{period.end|date:%B %Y}}"], 9, GREY)
        _tb(s, "page_number", 11.3, 7.0, 1.5, 0.3, ["{{slide.number}} / {{slide.count}}"], 9, GREY, PP_ALIGN.RIGHT)
        return s

    s = prs.slides.add_slide(prs.slide_layouts[6])
    _rect(s, 0, 0, 13.333, 7.5, INK, "cover_background")
    _tb(s, "cover_kicker", 0.8, 1.5, 11, 0.5, [[(p["name"].upper(), True)]], 14, MID)
    _tb(s, "cover_title", 0.8, 2.4, 11.5, 1.2, [[("{{portfolio.name}}", True)]], 44, WHITE)
    _tb(s, "cover_client", 0.8, 3.6, 11.5, 0.6, [[("Prepared for ", False), ("{{client.name}}", True)]], 20, WHITE)
    _tb(s, "cover_date", 0.8, 4.2, 11.5, 0.5, ["Period ending {{period.end|date:%B %d, %Y}}"], 16, MID)
    s = page("Contents")
    _table(s, "slot:toc", 0.5, 1.5, [7.0, 1.4], ["Section", "Page"], [(["{{.title}}", "{{.pages}}"], "detail")], row_h=0.5, size=16, accent=INK)
    for key in p["slides"]:
        SLIDES[key]["draw"](page(SLIDES[key]["title"]), p["accent"])
    s = page("Important information")
    _tb(s, "slot:disclosures", 0.5, 1.3, 12.3, 5.5, ["Disclosures placeholder"], 11, GREY)
    _set_theme_font(prs)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def manifest(slug: str, template: bytes) -> dict:
    """What a designer would set up: sections, row kinds, what to do with long tables, red and green."""
    return _manifest(PACKS[slug]["slides"], template, slug)


def _manifest(slides: list[str], template: bytes, name: str) -> dict:
    from .analyze import analyze
    from .models import Manifest

    d = analyze(template, name)["manifest"]
    titles = [None, None, *(SLIDES[k]["title"] for k in slides), "Important information"]
    for spec, t in zip(d["slides"], titles):
        spec["section"] = t
    d["style_map"] = {"negative": {"font_color": "#C0182C"}, "positive": {"font_color": "#0A7A55"}, "breach": {"font_color": "#C0182C", "bold": True}}
    totals = {t for k in slides for t in SLIDES[k]["total"]}
    signed = {"returns": "excess", "sector_weights": "difference", "country_weights": "difference", "contributors": "contribution",
              "detractors": "contribution", "holdings": "qtd_return", "realised_gains": "gain", "transactions": "amount", "stress_tests": "effect", "cash_flows": "net"}
    for slot in d["slots"]:
        i = slot["id"]
        if slot["type"] == "rich_text":
            slot["options"].update(overflow="shrink", min_font_pt=7 if i == "disclosures" else 10)
        if slot["type"] != "table":
            continue
        if i in ("net_assets", "income_statement"):
            slot["row_types"] = {"group0": {"proto_row": 1}, "detail": {"proto_row": 2}, "subtotal": {"proto_row": 3}, "total": {"proto_row": 4}}
        else:
            slot["row_types"] = {"detail": {"proto_row": 1}} | ({"total": {"proto_row": 2}} if i in totals else {})
        slot["options"].update(continuation_title=" (continued)")
        if i in signed:
            f = signed[i]
            slot["rules"] = [{"when": f"{f} < 0", "cell": f, "style": "negative"}] + ([] if i in ("transactions", "cash_flows") else [{"when": f"{f} > 0", "cell": f, "style": "positive"}])
        if i in ("exclusions", "limits_check", "cash_counterparties"):
            slot["rules"] = [{"when": "result == 'Above limit'", "cell": "result", "style": "breach"}]
        if i == "transactions":
            slot["options"].update(max_bottom_in=6.8, min_rows_last_page=4)
    return Manifest.model_validate(d).model_dump(mode="json")


# ------------------------------------------------------------------ the data connections
_W = "WHERE portfolio_id = :portfolio_id"


def _q(query: str, shape: str = "table", **kw) -> dict:
    return {"query": " ".join(query.split()), "shape": shape, **kw}


def _with_total(cols: list[str], **kw) -> dict:
    return {"map": {"row_type": "rt", "cells": {c: c for c in cols}}, **kw}


def _bond_group(by: str, order: str, extra: str = "") -> dict:
    cols = [by, "market_value", "weight"] + (["bonds"] if extra == "bonds" else ["yield"])
    last = "COUNT(*) AS bonds" if extra == "bonds" else "ROUND(SUM(yield * market_value) / SUM(market_value), 4) AS yield"
    return _q(f"""SELECT CASE WHEN GROUPING({by}) = 1 THEN 'total' ELSE 'detail' END AS rt, {by}, SUM(market_value) AS market_value,
                  ROUND(SUM(weight), 4) AS weight, {last} FROM bonds {_W} GROUP BY ROLLUP ({by}) HAVING COUNT(*) > 0 ORDER BY GROUPING({by}), {order}""", **_with_total(cols))


def _ledger(statement: str, total: str) -> dict:
    return _q(f"""SELECT CASE WHEN GROUPING(section) = 1 THEN 'total' WHEN GROUPING(line) = 1 THEN 'subtotal' ELSE 'detail' END AS rt, section,
                  CASE WHEN GROUPING(section) = 1 THEN '{total}' WHEN GROUPING(line) = 1 THEN 'Total ' || lower(section) ELSE line END AS line,
                  SUM(amount) AS amount, SUM(previous) AS previous, SUM(amount) - SUM(previous) AS change
                  FROM ledger {_W} AND statement = '{statement}' GROUP BY ROLLUP (section, line) HAVING COUNT(*) > 0
                  ORDER BY GROUPING(section), MIN(sort) - MIN(sort) % 100, GROUPING(line), MIN(sort)""",
              map={"row_type": "rt", "group_header": {"by": "section", "cells": {"section": "section"}},
                   "cells": {c: c for c in ("line", "amount", "previous", "change")}})


def _long_chart(table: str, cat: str) -> dict:
    return _q(f"""SELECT {cat}, sort, 'Portfolio' AS series, portfolio AS value, 0 AS s FROM {table} {_W}
                  UNION ALL SELECT {cat}, sort, 'Benchmark', benchmark, 1 FROM {table} {_W} ORDER BY sort, s""", "chart",
              pivot={"index": cat, "columns": "series", "values": "value"})


def _text(key: str) -> dict:
    return _q(f"SELECT text FROM commentary {_W} AND key = '{key}'", "value")


_DUE = "CASE WHEN days = 0 THEN 'Same day' WHEN days <= 7 THEN 'Within a week' WHEN days <= 31 THEN 'Within a month' ELSE 'Later' END"


def _cash_group(expr: str, name: str, order: str, more: str = "", cols: list[str] | None = None) -> dict:
    return _q(f"""WITH c AS (SELECT {expr} AS {name}, balance, share, yield, days FROM cash {_W})
                  SELECT CASE WHEN GROUPING({name}) = 1 THEN 'total' ELSE 'detail' END AS rt, {name}, SUM(balance) AS balance, ROUND(SUM(share), 4) AS share{more}
                  FROM c GROUP BY ROLLUP ({name}) HAVING COUNT(*) > 0 ORDER BY GROUPING({name}), {order}""", **_with_total([name, "balance", "share", *(cols or [])]))


FIELDS: dict[str, dict] = {
    "bond_summary": _q(f"""SELECT SUM(market_value) AS market_value, ROUND(SUM(yield * market_value) / SUM(market_value), 4) AS yield,
        ROUND(SUM(duration * market_value) / SUM(market_value), 2) AS duration, ROUND(SUM(coupon * market_value) / SUM(market_value), 4) AS coupon FROM bonds {_W}""", "row"),
    "bond_sectors": _bond_group("sector", "SUM(market_value) DESC"),
    "bond_sectors_chart": _q(f'SELECT sector, ROUND(SUM(weight), 4) AS "Weight" FROM bonds {_W} GROUP BY sector ORDER BY SUM(market_value) DESC', "chart"),
    "credit_quality": _bond_group("rating", "MIN(rating_sort)", "bonds"),
    "credit_quality_chart": _q(f'SELECT rating, ROUND(SUM(weight), 4) AS "Weight" FROM bonds {_W} GROUP BY rating ORDER BY MIN(rating_sort)', "chart"),
    "maturity_profile": _bond_group("bucket", "MIN(maturity)"),
    "maturity_chart": _q(f'SELECT bucket, ROUND(SUM(weight), 4) AS "Weight" FROM bonds {_W} GROUP BY bucket ORDER BY MIN(maturity)', "chart"),
    "bond_holdings": _q(f"""WITH b AS (SELECT * FROM bonds {_W} ORDER BY market_value DESC LIMIT 12)
        SELECT 'detail' AS rt, issuer, coupon, maturity, rating, market_value, weight, yield, 0 AS g FROM b
        UNION ALL SELECT 'total', NULL, NULL, NULL, NULL, SUM(market_value), ROUND(SUM(weight), 4), NULL, 1 FROM b HAVING COUNT(*) > 0 ORDER BY g, market_value DESC""",
        **_with_total(["issuer", "coupon", "maturity", "rating", "market_value", "weight", "yield"])),
    "bond_commentary": _text("bond_commentary"), "bond_outlook": _text("bond_outlook"),
    "equity_facts": _q(f"SELECT measure, portfolio, benchmark FROM equity_facts {_W} ORDER BY sort"),
    "sector_weights": _q(f"SELECT sector, portfolio, benchmark, ROUND(portfolio - benchmark, 4) AS difference FROM sector_weights {_W} ORDER BY sort"),
    "sector_chart": _long_chart("sector_weights", "sector"),
    "country_weights": _q(f"SELECT country, portfolio, benchmark, ROUND(portfolio - benchmark, 4) AS difference FROM country_weights {_W} ORDER BY sort"),
    "country_chart": _long_chart("country_weights", "country"),
    "contributors": _q(f"SELECT security, weight, return, contribution FROM contribution {_W} AND contribution > 0 ORDER BY contribution DESC LIMIT 8"),
    "detractors": _q(f"SELECT security, weight, return, contribution FROM contribution {_W} AND contribution < 0 ORDER BY contribution LIMIT 8"),
    "net_assets": _ledger("net_assets", "Net assets"),
    "income_statement": _ledger("income", "Net income"),
    "realised_gains": _q(f"""SELECT 'detail' AS rt, security, bought, sold, proceeds, cost, proceeds - cost AS gain, 0 AS g FROM lots {_W}
        UNION ALL SELECT 'total', NULL, NULL, NULL, SUM(proceeds), SUM(cost), SUM(proceeds) - SUM(cost), 1 FROM lots {_W} HAVING COUNT(*) > 0 ORDER BY g, sold""",
        **_with_total(["security", "bought", "sold", "proceeds", "cost", "gain"])),
    "fees": _q(f"""SELECT 'detail' AS rt, fee, basis, rate, amount, sort FROM fees {_W}
        UNION ALL SELECT 'total', NULL, NULL, NULL, SUM(amount), 99 FROM fees {_W} HAVING COUNT(*) > 0 ORDER BY sort""", **_with_total(["fee", "basis", "rate", "amount"])),
    "esg_summary": _q(f"SELECT score, intensity, net_zero, coverage FROM esg_summary {_W}", "row"),
    "esg_scores": _q(f"SELECT pillar, portfolio, benchmark FROM esg_scores {_W} ORDER BY sort"),
    "esg_scores_chart": _long_chart("esg_scores", "pillar"),
    "carbon_trend": _q(f"SELECT year, portfolio, benchmark, ROUND(portfolio * 1.0 / LAG(portfolio) OVER (ORDER BY sort) - 1, 4) AS change FROM carbon {_W} ORDER BY sort"),
    "carbon_chart": _long_chart("carbon", "year"),
    "top_emitters": _q(f"SELECT security, sector, weight, intensity, share FROM emitters {_W} ORDER BY share DESC"),
    "engagement": _q(f"SELECT company, topic, meetings, status FROM engagement {_W} ORDER BY company"),
    "exclusions": _q(f"SELECT policy, limit_pct AS \"limit\", portfolio, CASE WHEN portfolio > limit_pct THEN 'Above limit' ELSE 'Within limit' END AS result FROM exclusions {_W} ORDER BY sort"),
    "cash_summary": _q(f"""SELECT SUM(balance) AS balance, ROUND(SUM(yield * balance) / SUM(balance), 4) AS yield, ROUND(SUM(days * balance) / SUM(balance), 1) AS days,
        ROUND(SUM(CASE WHEN days = 0 THEN balance ELSE 0 END) / SUM(balance), 4) AS same_day FROM cash {_W}""", "row"),
    "cash_types": _cash_group("kind", "holding", "SUM(balance) DESC", ", ROUND(SUM(yield * balance) / SUM(balance), 4) AS yield", ["yield"]),
    "cash_types_chart": _q(f'SELECT kind, ROUND(SUM(share), 4) AS "Weight" FROM cash {_W} GROUP BY kind ORDER BY SUM(balance) DESC', "chart"),
    "cash_counterparties": _q(f"""SELECT 'detail' AS rt, held_at, rating, balance, share, limit_pct AS "limit", CASE WHEN share > limit_pct THEN 'Above limit' ELSE 'Within limit' END AS result, 0 AS g FROM cash {_W}
        UNION ALL SELECT 'total', NULL, NULL, SUM(balance), ROUND(SUM(share), 4), NULL, NULL, 1 FROM cash {_W} HAVING COUNT(*) > 0 ORDER BY g, balance DESC""",
        **_with_total(["held_at", "rating", "balance", "share", "limit", "result"])),
    "cash_ladder": _cash_group(_DUE, "due", "MIN(days)"),
    "cash_ladder_chart": _q(f'SELECT {_DUE} AS due, ROUND(SUM(share), 4) AS "Share" FROM cash {_W} GROUP BY due ORDER BY MIN(days)', "chart"),
    "cash_flows": _q(f"""SELECT 'detail' AS rt, month, money_in, money_out, money_in - money_out AS net, sort FROM cash_flows {_W}
        UNION ALL SELECT 'total', NULL, SUM(money_in), SUM(money_out), SUM(money_in) - SUM(money_out), 99 FROM cash_flows {_W} HAVING COUNT(*) > 0 ORDER BY sort""", **_with_total(["month", "money_in", "money_out", "net"])),
    "cash_flows_chart": _q(f'SELECT month, money_in AS "Money in", money_out AS "Money out" FROM cash_flows {_W} ORDER BY sort', "chart"),
    "limits_check": _q(f"""SELECT rule, limit_pct AS "limit", actual, ROUND(limit_pct - actual, 4) AS room, CASE WHEN actual > limit_pct THEN 'Above limit' ELSE 'Within limit' END AS result
        FROM limits {_W} ORDER BY sort"""),
    "exposure": _q(f'SELECT measure, actual, limit_pct AS "limit" FROM exposures {_W} ORDER BY sort'),
    "exposure_chart": _q(f'SELECT measure, actual AS "Portfolio", limit_pct AS "Limit" FROM exposures {_W} ORDER BY sort', "chart"),
    "liquidity": _q(f"SELECT within, assets, withdrawals FROM liquidity {_W} ORDER BY sort"),
    "liquidity_chart": _q(f'SELECT within, assets AS "Can be sold", withdrawals AS "Could be withdrawn" FROM liquidity {_W} ORDER BY sort', "chart"),
    "stress_tests": _q(f"SELECT scenario, effect, amount FROM stress {_W} ORDER BY sort"),
    "stress_chart": _q(f'SELECT scenario, effect AS "Effect" FROM stress {_W} ORDER BY sort', "chart"),
}
TABLES = ("bonds", "sector_weights", "country_weights", "equity_facts", "contribution", "ledger", "lots", "fees", "esg_summary", "esg_scores", "carbon",
          "emitters", "engagement", "exclusions", "cash", "cash_flows", "limits", "exposures", "liquidity", "stress", "tax_lots")  # tax_lots: no report of ours shows it (a client's own page can)


@functools.lru_cache(maxsize=None)
def bindings(slug: str | None = None, fields: frozenset[str] | None = None) -> str:
    """The SQL rules of one pack, or of these fields; without either, every rule in the catalogue (the sample report's included)."""
    from .sample import SAMPLE_BINDINGS

    base = yaml.safe_load(SAMPLE_BINDINGS.split("  disclosures:\n")[0])
    every = {**base["fields"], **FIELDS}
    if fields is not None:
        every = {k: v for k, v in every.items() if k in ("portfolio", "client", "period.end") or any(f == k or f.startswith(k + ".") for f in fields)}
    elif slug is not None:
        want = {"portfolio", "client", "period.end", *(f for k in PACKS[slug]["slides"] for f in SLIDES[k]["fields"])}
        every = {k: v for k, v in every.items() if k in want}
    return yaml.safe_dump({"params": base["params"], "fields": every}, sort_keys=False, width=110, allow_unicode=True)


# ------------------------------------------------------------------ made-up data
_ISSUERS = [("Government of Example 2028", "Government", "AAA", 2028), ("Government of Example 2031", "Government", "AAA", 2031), ("Government of Example 2036", "Government", "AA", 2036),
            ("Example Inflation-Linked 2033", "Inflation-linked", "AA", 2033), ("Contoso Technology 2029", "Corporate", "A", 2029), ("Woodgrove Financial 2030", "Corporate", "A", 2030),
            ("Fabrikam Health Care 2034", "Corporate", "BBB", 2034), ("Proseware Energy 2028", "Corporate", "BBB", 2028), ("Coho Utilities 2039", "Corporate", "A", 2039),
            ("Wide World Logistics 2027", "Corporate", "BBB", 2027), ("Alpine Mortgage Pool A", "Securitised", "AAA", 2032), ("Alpine Mortgage Pool B", "Securitised", "AA", 2041),
            ("Lucerne Covered Bond 2029", "Securitised", "AAA", 2029), ("Tailspin Industrials 2035", "Corporate", "BBB", 2035)]
_SECTORS = ["Technology", "Financials", "Health care", "Industrials", "Consumer", "Energy", "Utilities", "Real estate"]
_COUNTRIES = ["United States", "United Kingdom", "Japan", "Germany", "France", "Canada", "Switzerland", "Other"]


def _split(rng, n: int, spread: float = 0.6) -> list[float]:
    raw = sorted((rng.uniform(1 - spread, 1 + spread) for _ in range(n)), reverse=True)
    out = [round(x / sum(raw), 4) for x in raw]
    out[0] = round(out[0] + 1 - sum(out), 4)
    return out


def tables(pid: str, like: str, size: float = 1.0) -> dict[str, list[list]]:
    """Every pack table's rows for one portfolio: {table: [[portfolio_id, ...]]}. `size` times the money in it."""
    import datetime as dt

    from .sample import HOLDINGS, portfolio_data, resized

    rng = random.Random(f"pack-{like}")
    d = resized(portfolio_data(like), size)
    mv = d["market_value"]
    out: dict[str, list[list]] = {t: [] for t in TABLES}
    order = {"AAA": 0, "AA": 1, "A": 2, "BBB": 3}
    for (issuer, sector, rating, year), w in zip(rng.sample(_ISSUERS, len(_ISSUERS)), _split(rng, len(_ISSUERS))):
        n = year - 2026
        bucket = "Under 3 years" if n < 3 else "3 to 5 years" if n < 5 else "5 to 10 years" if n < 10 else "Over 10 years"
        coupon = round(.02 + .004 * order[rating] + rng.uniform(0, .015), 4)
        out["bonds"].append([pid, issuer, sector, rating, order[rating], coupon, dt.date(year, rng.randrange(1, 13), 15), bucket, round(mv * .4 * w, -2), w,
                             round(coupon + rng.uniform(-.003, .008), 4), round(n * rng.uniform(.8, .93), 2)])
    for table, names in (("sector_weights", _SECTORS), ("country_weights", _COUNTRIES)):
        for k, (n, a, b) in enumerate(zip(names, _split(rng, len(names)), _split(rng, len(names), .45))):
            out[table].append([pid, n, a, b, k])
    for k, (m, lo, hi) in enumerate([("Price / earnings", 14, 24), ("Price / book", 2, 4), ("Dividend yield (%)", 1.4, 2.8), ("Number of holdings", 60, 140), ("Active share (%)", 55, 85)]):
        out["equity_facts"].append([pid, m, round(rng.uniform(lo, hi), 1), 100.0 if "Active" in m else 1480.0 if "Number" in m else round(rng.uniform(lo, hi), 1), k])
    for h in d["holdings"]:
        out["contribution"].append([pid, h["security"], h["weight"], h["qtd_return"], round(h["weight"] * h["qtd_return"], 5)])
    near = lambda x: round(x * rng.uniform(.9, 1.05), -2)  # noqa: E731
    inc, fee = d["income"], round(mv * .0015)
    for st, sec, base, lines in (("net_assets", "Assets", 100, [("Investments at market value", mv * .955), ("Cash at bank", mv * .038), ("Income receivable", mv * .004), ("Trades to settle", mv * .009)]),
                                 ("net_assets", "Liabilities", 200, [("Trades to settle, payable", -mv * .0045), ("Fees payable", -fee), ("Tax payable", -mv * .0002)]),
                                 ("income", "Income", 100, [("Dividends", inc), ("Bond interest", mv * .0031), ("Bank interest", mv * .0002)]),
                                 ("income", "Expenses", 200, [("Management fee", -fee), ("Custody fee", -mv * .0001), ("Withholding tax", -inc * .12)])):
        for k, (line, amount) in enumerate(lines):
            out["ledger"].append([pid, st, sec, line, round(amount, -2), near(amount), base + k])
    for sec, _ in rng.sample(HOLDINGS, 7):
        cost = round(rng.uniform(40_000, 420_000), -2)
        sold = dt.date(2026, 7, 1) + dt.timedelta(days=rng.randrange(0, 90))
        out["lots"].append([pid, sec, sold - dt.timedelta(days=rng.randrange(60, 1500)), sold, round(cost * rng.uniform(.82, 1.45), -2), cost])
    for k, (f, basis, rate) in enumerate([("Management fee", "Average market value", .0015), ("Custody fee", "Assets in custody", .0001), ("Reporting fee", "Fixed", None)]):
        out["fees"].append([pid, f, basis, rate, round(mv * rate) if rate else 2500, k])
    pillars = [("Environment", 58), ("Social", 61), ("Governance", 68)]
    scores = [(p, b + rng.randrange(0, 14), b) for p, b in pillars]
    out["esg_scores"] = [[pid, p, a, b, k] for k, (p, a, b) in enumerate(scores)]
    c = [rng.randrange(150, 175)]
    for _ in range(4):
        c.append(round(c[-1] * rng.uniform(.84, .95)))
    out["carbon"] = [[pid, str(2022 + k), v, 182 - 7 * k, k] for k, v in enumerate(c)]
    out["esg_summary"] = [[pid, round(sum(a for _, a, _ in scores) / 3), c[-1], round(rng.uniform(.45, .7), 2), round(rng.uniform(.9, .98), 2)]]
    shares = sorted((rng.uniform(.03, .22) for _ in range(6)), reverse=True)
    out["emitters"] = [[pid, h["security"], h["sector"], h["weight"], rng.randrange(180, 900), round(s, 3)] for h, s in zip(rng.sample(d["holdings"], 6), shares)]
    topics = ["Emissions targets", "Board independence", "Supply chain labour standards", "Climate risk disclosure", "Executive pay", "Water use"]
    for co, t in zip(rng.sample([h[0] for h in HOLDINGS], 6), topics):
        out["engagement"].append([pid, co, t, rng.randrange(1, 5), rng.choice(["In progress", "Target agreed", "Completed"])])
    for k, (p, lim, v) in enumerate([("Tobacco producers", 0.0, 0.0), ("Thermal coal", .05, .012), ("Controversial weapons", 0.0, 0.0), ("Oil sands", .05, round(rng.uniform(0, .06), 3))]):
        out["exclusions"].append([pid, p, lim, v, k])
    own = random.Random(f"cash-{like}")  # of their own too
    held = [("Woodgrove Liquidity Fund", "Money market fund", "AAA", 0, .3), ("Contoso Treasury Fund", "Money market fund", "AAA", 0, .3), ("Bank of Example", "Current account", "A-1", 0, .15),
            ("First Up Bank", "Term deposit", "A-1", 7, .15), ("Lucerne Bank", "Term deposit", "A-1", 30, .15), ("Government of Example bill, Nov 2026", "Treasury bill", "AAA", 46, .3),
            ("Government of Example bill, Jan 2027", "Treasury bill", "AAA", 107, .3)]
    for (at, kind, rating, days, lim), w in zip(held, [round(x, 4) for x in (lambda r: [x / sum(r) for x in r])([own.uniform(.5, 1) * lim for *_, lim in held])]):
        out["cash"].append([pid, at, kind, rating, days, round(mv * w, -2), w, round(own.uniform(.031, .043), 4), lim])
    for k, month in enumerate(["Apr", "May", "Jun", "Jul", "Aug", "Sep"]):
        out["cash_flows"].append([pid, month, round(mv * own.uniform(.02, .06), -2), round(mv * own.uniform(.02, .06), -2), k])
    for k, (r_, lim, lo, hi) in enumerate([("Largest single issuer", .10, .03, .09), ("Five largest issuers together", .40, .2, .38), ("One bank or fund group", .20, .06, .18), ("Holdings that are hard to sell", .15, .01, .09),
                                           ("Derivatives, share of value at risk", .20, .02, .15), ("Borrowing", .10, 0, .04)]):
        out["limits"].append([pid, r_, lim, round(own.uniform(lo, hi), 3), k])
    for k, (m, lim, lo, hi) in enumerate([("Gross exposure", 2.0, 1.0, 1.6), ("Commitment method", 1.5, 1.0, 1.25), ("Derivatives", 1.0, .05, .5), ("Repurchase agreements", .3, 0, .15)]):
        out["exposures"].append([pid, m, lim, round(own.uniform(lo, hi), 2), k])
    a, b = own.uniform(.35, .6), own.uniform(.04, .1)
    out["liquidity"] = [[pid, w, round(min(1, a + x), 2), round(b * y, 2), k] for k, (w, x, y) in enumerate([("1 day", 0, 1), ("1 week", .25, 2), ("1 month", .37, 3.5), ("3 months", .5, 5), ("1 year", 1, 7)])]
    for k, (sc, lo, hi) in enumerate([("Interest rates rise 1%", -.07, -.01), ("Interest rates fall 1%", .01, .07), ("Shares fall 20%", -.12, -.01), ("Credit spreads widen 1%", -.05, -.005), ("The currency falls 10%", -.03, .02)]):
        x = round(own.uniform(lo, hi), 3)
        out["stress"].append([pid, sc, x, round(mv * x, -2), k])
    more = random.Random(f"lots-{like}")  # of its own, so the other tables' figures stay as they are
    for h in more.sample(d["holdings"], min(8, len(d["holdings"]))):
        value, qty = h["market_value"], more.randrange(200, 9000, 100)
        cost = round(value * more.uniform(.7, 1.1), -2)
        out["tax_lots"].append([pid, h["security"], dt.date(2026, 6, 30) - dt.timedelta(days=more.randrange(90, 2400)), qty, cost, value, value - cost])
    return out


COLUMNS = {
    "bonds": ["issuer", "sector", "rating", "rating_sort", "coupon", "maturity", "bucket", "market_value", "weight", "yield", "duration"],
    "sector_weights": ["sector", "portfolio", "benchmark", "sort"], "country_weights": ["country", "portfolio", "benchmark", "sort"],
    "equity_facts": ["measure", "portfolio", "benchmark", "sort"], "contribution": ["security", "weight", "return", "contribution"],
    "ledger": ["statement", "section", "line", "amount", "previous", "sort"], "lots": ["security", "bought", "sold", "proceeds", "cost"],
    "fees": ["fee", "basis", "rate", "amount", "sort"], "esg_summary": ["score", "intensity", "net_zero", "coverage"],
    "esg_scores": ["pillar", "portfolio", "benchmark", "sort"], "carbon": ["year", "portfolio", "benchmark", "sort"],
    "emitters": ["security", "sector", "weight", "intensity", "share"], "engagement": ["company", "topic", "meetings", "status"],
    "exclusions": ["policy", "limit_pct", "portfolio", "sort"],
    "cash": ["held_at", "kind", "rating", "days", "balance", "share", "yield", "limit_pct"], "cash_flows": ["month", "money_in", "money_out", "sort"],
    "limits": ["rule", "limit_pct", "actual", "sort"], "exposures": ["measure", "limit_pct", "actual", "sort"],
    "liquidity": ["within", "assets", "withdrawals", "sort"], "stress": ["scenario", "effect", "amount", "sort"],
    "tax_lots": ["security", "bought", "quantity", "cost", "market_value", "unrealised_gain"],
}
TEXTS = {
    "bond_commentary": "Government bond yields **fell** over the quarter as inflation eased.\n- Corporate bonds did better than government bonds\n- The portfolio's longer duration added to returns\n_All figures are mock data for illustration._",
    "bond_outlook": "We expect central banks to move slowly from here.\n- Keep duration close to the benchmark\n- Prefer higher-quality corporate bonds\n- Hold some inflation-linked bonds as protection",
}


def add_to_workbook(data: bytes, clients: list[dict]) -> bytes:
    """The sample workbook plus the packs' tables. `clients`: [{id, like, tables?, size?}]; no `tables` means all of them."""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data))
    ws = {t: wb.create_sheet(t) for t in TABLES}
    for t, sheet in ws.items():
        sheet.append(["portfolio_id", *COLUMNS[t]])
    for c in clients:
        for t, rows in tables(c["id"], c["like"], c.get("size", 1.0)).items():
            for row in rows if c.get("tables") is None or t in c["tables"] else []:
                ws[t].append(row)
        if c.get("tables") is None or "bonds" in c["tables"]:
            for key, text in TEXTS.items():
                wb["commentary"].append([c["id"], key, text])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
