"""The sample: a mock quarterly investment report (v1 and a tweaked v2), manifest, payload, data workbook, bindings.

Used by the CLI (`otpl sample`), the API (/api/sample) and the web UI's "Load sample" button. All data is mock
data; company names are fictional. It shows most features in one deck:

  1 Cover                 inline tokens, dates
  2 Contents              a `toc` table filled after pagination (page numbers / ranges)
  3 Portfolio summary     KPI tokens, allocation table with rules, doughnut chart
  4 Transactions          variable row count: paginates onto continuation slides; dropped when empty; merged dates
  5 Top 10 holdings       table with a colour scale, bar chart
  6 Performance           line chart (growth of 100), returns table with signed percentages
  7 Funds by asset class  grouped table: group headers, funds, subtotals and a total, built by SQL (ROLLUP)
                          with a different summary per column (sum of market value, weighted average duration)
  8 Fund comparison       transposed table: one column per fund (any number; continues sideways), statistics
                          as rows, each row formatted by its kind (currency, percent, number)
  9 Market commentary     rich text (Markdown-lite) in two boxes
 10 Important information disclosures that shrink to fit
  Footers use {{slide.number}} / {{slide.count}}, filled once the final slide order is known.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import random
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

INK = RGBColor(0x0B, 0x0C, 0x0E)
BLUE = RGBColor(0x1F, 0x6F, 0xEB)
TEAL = RGBColor(0x0E, 0x7C, 0x86)
GREY = RGBColor(0x5D, 0x63, 0x6C)
MID = RGBColor(0xA3, 0xA8, 0xB0)
LIGHT = RGBColor(0xF3, 0xF4, 0xF6)
LINE = RGBColor(0xE2, 0xE4, 0xE8)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
PALETTE = [INK, BLUE, MID, RGBColor(0x7F, 0xA8, 0xF0), GREY, RGBColor(0xC9, 0xD8, 0xF5)]


# ------------------------------------------------------------------ drawing helpers
def _tb(slide, name, x, y, w, h, paras, size=14, color=INK, align=None):
    """paras: list of paragraphs; each a list of (text, bold) runs (or a plain string)."""
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    for k, para in enumerate(paras):
        p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
        if align:
            p.alignment = align
        for text, bold in ([(para, False)] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = text
            r.font.size, r.font.bold, r.font.name = Pt(size), bold, FONT
            r.font.color.rgb = color
    return tb


def _rect(slide, x, y, w, h, color, name="decor"):
    sh = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.name = name
    sh.fill.solid()
    sh.fill.fore_color.rgb = color
    sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def _cell(cell, text, size=11, bold=False, fill=None, color=INK, align=None):
    tf = cell.text_frame
    tf.text = ""
    p = tf.paragraphs[0]
    if align:
        p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.size, r.font.bold, r.font.name = Pt(size), bold, FONT
    r.font.color.rgb = color
    cell.margin_left = cell.margin_right = Inches(0.08)
    cell.margin_top = cell.margin_bottom = Inches(0.03)
    if fill is None:
        cell.fill.background()
    else:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill


def _table(slide, name, x, y, widths, header, protos, row_h=0.3, size=11, accent=INK):
    """header: column titles; protos: list of (cells, style) where style is 'detail' | 'total' | 'plain'."""
    rows = 1 + len(protos)
    gf = slide.shapes.add_table(rows, len(widths), Inches(x), Inches(y), Inches(sum(widths)), Inches(row_h * rows))
    gf.name = name
    t = gf.table
    t.first_row = True
    for c, w in enumerate(widths):
        t.columns[c].width = Inches(w)
    right = lambda c: PP_ALIGN.RIGHT if c > 0 and c >= len(widths) - 3 else None  # noqa: E731 - numbers right-aligned
    for c, h in enumerate(header):
        _cell(t.cell(0, c), h, size, True, accent, WHITE, right(c))
    looks = {"total": (True, LIGHT, INK), "group": (True, LINE, INK), "subtotal": (True, None, INK), "grand": (True, INK, WHITE)}
    for r, (cells, style) in enumerate(protos, start=1):
        bold, fill, color = looks.get(style, (False, None, INK))
        for c, text in enumerate(cells):
            _cell(t.cell(r, c), text, size, bold, fill, color, right(c))
    for r in range(rows):
        t.rows[r].height = Inches(row_h)
    # plain look: no banding from the default table style
    tblPr = t._tbl.tblPr
    tblPr.set("bandRow", "0")
    return gf


def _chrome(slide, title, accent=BLUE):
    _tb(slide, "title", 0.5, 0.35, 12.3, 0.7, [[(title, True)]], 26)
    _rect(slide, 0.5, 1.02, 0.9, 0.06, accent, "accent_bar")
    _tb(slide, "footer", 0.5, 7.0, 9.0, 0.3, ["{{portfolio.name}} · Quarterly investment report · {{period.end|date:%B %Y}}"], 9, GREY)
    _tb(slide, "page_number", 11.3, 7.0, 1.5, 0.3, ["{{slide.number}} / {{slide.count}}"], 9, GREY, PP_ALIGN.RIGHT)


def _chart(slide, name, kind, x, y, w, h, categories, series, legend=False):
    cd = CategoryChartData()
    cd.categories = categories
    for s_name, vals in series:
        cd.add_series(s_name, vals)
    gf = slide.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), cd)
    gf.name = name
    ch = gf.chart
    ch.has_title = False  # no automatic series-name title (PowerPoint and LibreOffice both add one otherwise)
    ch.has_legend = legend
    if legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
        ch.legend.font.size = Pt(10)
    ch.font.size, ch.font.name = Pt(10), FONT
    return gf


# ------------------------------------------------------------------ the template
# Calibri: built into PowerPoint, and every renderer here has its metric twin out of the box (Carlito, same glyph
# widths): LibreOffice/Gotenberg map Calibri -> Carlito, the overflow estimator measures with Carlito, and the browser
# preview loads Carlito as a web font. Same widths = same line breaks everywhere. (Aptos has no open twin: LibreOffice
# substitutes Noto Sans, so line breaks drift.)
FONT = "Calibri"


def _set_theme_font(prs, face: str = FONT) -> None:
    """Make `face` the theme's heading and body font, so text without an explicit font (table cells, chart
    labels, text the engine writes) uses it too."""
    from lxml import etree
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT

    theme = prs.slide_master.part.part_related_by(RT.THEME)
    root = etree.fromstring(theme.blob)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    for latin in root.findall(".//a:fontScheme/*/a:latin", ns):
        latin.set("typeface", face)
    scheme = root.find(".//a:fontScheme", ns)
    if scheme is not None:
        scheme.set("name", face)
    theme._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def build_template(variant: str = "v1") -> bytes:
    """variant 'v2' is a designer's tweak: teal accent, wider holdings table, and the performance chart renamed
    (`performance_chart` -> `growth_chart`), which the regression flags for review and records as a migration."""
    accent = TEAL if variant == "v2" else BLUE
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- 1. cover
    s = prs.slides.add_slide(blank)
    _rect(s, 0, 0, 13.333, 7.5, INK, "cover_background")
    _tb(s, "cover_kicker", 0.8, 1.5, 11, 0.5, [[("QUARTERLY INVESTMENT REPORT", True)]], 14, MID)
    _tb(s, "cover_title", 0.8, 2.4, 11.5, 1.2, [[("{{portfolio.name}}", True)]], 44, WHITE)
    _tb(s, "cover_client", 0.8, 3.6, 11.5, 0.6, [[("Prepared for ", False), ("{{client.name}}", True)]], 20, WHITE)
    _tb(s, "cover_date", 0.8, 4.2, 11.5, 0.5, ["Period ending {{period.end|date:%B %d, %Y}}"], 16, MID)
    _tb(s, "cover_note", 0.8, 6.6, 11.5, 0.4, ["Mock data for illustration only"], 10, GREY)

    # ---- 2. contents (filled after pagination)
    s = prs.slides.add_slide(blank)
    _chrome(s, "Contents", accent)
    _table(s, "slot:toc", 0.5, 1.5, [7.0, 1.4], ["Section", "Page"], [(["{{.title}}", "{{.pages}}"], "detail")], row_h=0.5, size=16, accent=INK)

    # ---- 3. portfolio summary
    s = prs.slides.add_slide(blank)
    _chrome(s, "Portfolio summary", accent)
    for k, (label, tok) in enumerate([("Market value", "{{summary.market_value|currency}}"),
                                       ("Quarter return", "{{summary.qtd_return|signed_pct:1}}"),
                                       ("Year to date", "{{summary.ytd_return|signed_pct:1}}"),
                                       ("Income this quarter", "{{summary.income|currency}}")]):
        _rect(s, 0.5 + k * 3.1, 1.35, 2.95, 1.05, LIGHT, f"kpi_tile_{k + 1}")
        _tb(s, f"kpi_{k + 1}", 0.62 + k * 3.1, 1.42, 2.75, 0.95, [[(label, False)], [(tok, True)]], 12, INK)
        # value bigger than the label
        box = s.shapes[-1].text_frame.paragraphs[1].runs[0]
        box.font.size = Pt(24)
    _tb(s, "allocation_title", 0.5, 2.7, 7, 0.4, [[("Asset allocation", True)]], 14)
    _table(s, "slot:allocation", 0.5, 3.15, [2.5, 1.5, 1.0, 1.0, 1.2], ["Asset class", "Market value", "Weight", "Target", "vs target"],
           [(["{{.asset_class}}", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.target|pct:1}}", "{{.difference|signed_pct:1}}"], "detail"),
            (["Total", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.target|pct:1}}", ""], "total")], row_h=0.34, size=12, accent=INK)
    gf = _chart(s, "slot:allocation_chart", XL_CHART_TYPE.DOUGHNUT, 8.2, 2.7, 4.6, 4.1,
                ["US equity", "International equity", "Fixed income", "Real assets", "Cash"], [("Weight", (0.38, 0.22, 0.28, 0.06, 0.06))], legend=True)
    plot = gf.chart.plots[0]
    for i, color in enumerate(PALETTE[:5]):
        pt = plot.series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.rgb = color
    gf.chart.legend.position = XL_LEGEND_POSITION.RIGHT

    # ---- 4. transactions (variable rows; paginates; dropped when empty)
    s = prs.slides.add_slide(blank)
    _chrome(s, "Transactions", accent)
    _tb(s, "activity", 0.5, 1.2, 12, 0.4, ["{{activity.count|number}} transactions this quarter · net cash flow {{activity.net|currency}}"], 12, GREY)
    _table(s, "slot:transactions", 0.5, 1.7, [1.6, 1.3, 4.6, 1.4, 1.5, 1.9], ["Date", "Type", "Security", "Quantity", "Price", "Amount"],
           [(["{{.date|date:%b %d, %Y}}", "{{.type}}", "{{.security}}", "{{.quantity|number}}", "{{.price|currency}}", "{{.amount|currency}}"], "detail"),
            (["Net cash flow", "", "", "", "", "{{.amount|currency}}"], "total")], row_h=0.3, size=11, accent=INK)

    # ---- 5. top 10 holdings
    s = prs.slides.add_slide(blank)
    _chrome(s, "Top 10 holdings", accent)
    widths = [0.4, 3.2, 1.8, 1.5, 0.9, 1.1] if variant == "v2" else [0.4, 2.9, 1.6, 1.4, 0.8, 1.0]
    _table(s, "slot:holdings", 0.5, 1.35, widths, ["#", "Holding", "Sector", "Market value", "Weight", "Qtr return"],
           [(["{{.rank}}", "{{.security}}", "{{.sector}}", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.qtd_return|signed_pct:1}}"], "detail"),
            (["", "Top 10 total", "", "{{.market_value|currency}}", "{{.weight|pct:1}}", ""], "total")], row_h=0.36, size=11, accent=INK)
    gf = _chart(s, "slot:holdings_chart", XL_CHART_TYPE.BAR_CLUSTERED, 9.0 if variant == "v2" else 8.7, 1.35,
                3.8 if variant == "v2" else 4.1, 4.6, ["A", "B", "C"], [("Weight", (0.03, 0.02, 0.01))])
    ser = gf.chart.plots[0].series[0]
    ser.format.fill.solid()
    ser.format.fill.fore_color.rgb = accent
    gf.chart.plots[0].gap_width = 60
    gf.chart.category_axis.reverse_order = True
    gf.chart.value_axis.tick_labels.number_format, gf.chart.value_axis.tick_labels.number_format_is_linked = "0%", False
    gf.chart.plots[0].has_data_labels = True
    dl = gf.chart.plots[0].data_labels
    dl.number_format, dl.number_format_is_linked, dl.position = "0.0%", False, XL_LABEL_POSITION.OUTSIDE_END
    dl.font.size = Pt(9)

    # ---- 6. performance
    s = prs.slides.add_slide(blank)
    _chrome(s, "Performance", accent)
    _tb(s, "growth_title", 0.5, 1.25, 7, 0.4, [[("Growth of 100 over the last 12 months", True)]], 14)
    gf = _chart(s, "slot:growth_chart" if variant == "v2" else "slot:performance_chart", XL_CHART_TYPE.LINE, 0.5, 1.7, 7.4, 5.0,
                ["Oct", "Nov", "Dec"], [("Portfolio", (100, 101, 102)), ("Benchmark", (100, 100.5, 101))], legend=True)
    for i, color in enumerate([INK, accent]):
        line = gf.chart.plots[0].series[i].format.line
        line.color.rgb = color
        line.width = Pt(2.5 if i == 0 else 2)
        gf.chart.plots[0].series[i].smooth = False
    _tb(s, "returns_title", 8.3, 1.25, 4.5, 0.4, [[("Returns vs {{benchmark.name}}", True)]], 14)
    _table(s, "slot:returns", 8.3, 1.7, [1.7, 1.0, 1.0, 0.9], ["Period", "Portfolio", "Benchmark", "Excess"],
           [(["{{.period}}", "{{.portfolio|signed_pct:1}}", "{{.benchmark|signed_pct:1}}", "{{.excess|signed_pct:1}}"], "detail")],
           row_h=0.42, size=12, accent=INK)
    _tb(s, "returns_note", 8.3, 4.6, 4.6, 0.6, ["Periods over one year are annualised. Returns are net of fees."], 10, GREY)

    # ---- 7. funds by asset class: group headers, funds, subtotals, total (the SQL makes the summary rows)
    s = prs.slides.add_slide(blank)
    _chrome(s, "Funds by asset class", accent)
    _tb(s, "funds_note", 0.5, 1.2, 12.3, 0.4, ["Subtotals add up market value and weight; duration is the market-value-weighted "
                                                "average of the funds that have one; yield is a simple average."], 11, GREY)
    _table(s, "slot:fund_groups", 0.5, 1.7, [4.6, 2.0, 1.4, 1.8, 1.4], ["Fund", "Market value", "Weight", "Duration (yrs)", "Yield"],
           [(["{{.asset_class}}", "", "", "", ""], "group"),
            (["{{.fund}}", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.duration|number:1|default:–}}", "{{.yield|pct:2}}"], "detail"),
            (["{{.fund}}", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.duration|number:1}}", "{{.yield|pct:2}}"], "subtotal"),
            (["{{.fund}}", "{{.market_value|currency}}", "{{.weight|pct:1}}", "{{.duration|number:1}}", "{{.yield|pct:2}}"], "grand")],
           row_h=0.3, size=11, accent=INK)
    t = s.shapes[-1].table
    for r in range(len(t.rows)):
        t.cell(r, 1).text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    t.cell(1, 0).merge(t.cell(1, 4))  # the group header row spans the table; every copy of it does too

    # ---- 8. fund comparison: one column per fund (transposed), one row per statistic, formatted by row
    s = prs.slides.add_slide(blank)
    _chrome(s, "Fund comparison", accent)
    _table(s, "slot:fund_comparison", 0.5, 1.4, [2.6, 9.7], ["Statistic", "{{.fund}}"],
           [(["{{@row currency}}{{.statistic}}", "{{.value|currency}}"], "detail"),
            (["{{@row percent}}{{.statistic}}", "{{.value|pct:1}}"], "detail"),
            (["{{@row signed}}{{.statistic}}", "{{.value|signed_pct:1}}"], "detail"),
            (["{{@row decimal}}{{.statistic}}", "{{.value|number:1|default:–}}"], "detail"),
            (["{{@row count}}{{.statistic}}", "{{.value|number}}"], "detail")],
           row_h=0.42, size=11, accent=INK)
    t = s.shapes[-1].table
    for r in range(len(t.rows)):  # the fund columns are numbers: right-aligned
        t.cell(r, 1).text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
    _tb(s, "comparison_note", 0.5, 6.4, 12.3, 0.4, ["One column per fund the portfolio holds; more than five continue on the next slide. "
                                                    "Each row is formatted by its kind of statistic."], 10, GREY)

    # ---- 9. commentary
    s = prs.slides.add_slide(blank)
    _chrome(s, "Market commentary", accent)
    _tb(s, "review_title", 0.5, 1.3, 6, 0.4, [[("Quarter in review", True)]], 16)
    _tb(s, "slot:market_commentary", 0.5, 1.8, 6.0, 4.9, ["Commentary placeholder"], 13)
    _tb(s, "outlook_title", 6.9, 1.3, 6, 0.4, [[("Outlook and positioning", True)]], 16)
    _tb(s, "slot:outlook", 6.9, 1.8, 5.9, 4.9, ["Outlook placeholder"], 13)

    # ---- 10. disclosures
    s = prs.slides.add_slide(blank)
    _chrome(s, "Important information", accent)
    _tb(s, "slot:disclosures", 0.5, 1.3, 12.3, 5.5, ["Disclosures placeholder"], 11, GREY)

    _set_theme_font(prs)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


# ------------------------------------------------------------------ mock data
HOLDINGS = [  # fictional companies and funds
    ("Contoso Technology", "Technology"), ("Northwind Global Bond Fund", "Fixed income"), ("Fabrikam Health Care", "Health care"),
    ("Woodgrove Financial", "Financials"), ("Litware Software", "Technology"), ("Tailspin Industrials", "Industrials"),
    ("Adventure Works Consumer", "Consumer"), ("Proseware Energy", "Energy"), ("Wide World Logistics", "Industrials"),
    ("Alpine Real Estate Trust", "Real estate"),
]
OTHER = [("Blue Yonder Airlines", "Industrials"), ("Coho Utilities", "Utilities"), ("Margie's Travel", "Consumer"),
         ("Treasury Bill 3M", "Cash"), ("Lucerne Short Duration Fund", "Fixed income")]
ALLOCATION = [("US equity", 0.38, 0.35), ("International equity", 0.22, 0.25), ("Fixed income", 0.28, 0.30),
              ("Real assets", 0.06, 0.05), ("Cash", 0.06, 0.05)]


FUNDS = [  # fictional funds: (name, asset class, duration in years or None, yield)
    ("Contoso US Equity Index", "Equity", None, 0.0142), ("Fabrikam Global Equity", "Equity", None, 0.0187),
    ("Litware Emerging Markets", "Equity", None, 0.0251), ("Northwind Global Bond", "Fixed income", 6.4, 0.0418),
    ("Lucerne Short Duration", "Fixed income", 1.9, 0.0466), ("Woodgrove Inflation-Linked", "Fixed income", 7.8, 0.0193),
    ("Alpine Real Estate Trust", "Real assets", None, 0.0372), ("Coho Money Market", "Cash", 0.2, 0.0481),
]
CLASS_ORDER = ["Equity", "Fixed income", "Real assets", "Cash"]


def _growth(rng, months: int, drift: float, vol: float) -> list[float]:
    v, out = 100.0, [100.0]
    for _ in range(months - 1):
        v *= 1 + drift + rng.gauss(0, vol)
        out.append(round(v, 1))
    return out


def portfolio_data(portfolio_id: str = "GBP", transactions: int | None = None, seed: int = 7) -> dict[str, Any]:
    """Mock data for one portfolio, as plain records (used for both the payload and the data workbook)."""
    rng = random.Random(f"{portfolio_id}-{seed}")
    growth = portfolio_id != "GBP"
    name = "Global Growth Portfolio" if growth else "Global Balanced Portfolio"
    client = "Woodgrove Foundation" if growth else "Northwind Family Office"
    mv = 48_600_000 if growth else 24_350_000
    alloc = [(a, w + (0.08 if growth and a == "US equity" else -0.08 if growth and a == "Fixed income" else 0), t)
             for a, w, t in ALLOCATION]
    holdings, weights = [], sorted((rng.uniform(0.021, 0.068) for _ in HOLDINGS), reverse=True)
    for k, ((sec, sector), w) in enumerate(zip(HOLDINGS, weights), start=1):
        holdings.append({"rank": k, "security": sec, "sector": sector, "market_value": round(mv * w, -2), "weight": round(w, 4),
                         "qtd_return": round(rng.uniform(-0.06, 0.11), 4)})
    n = transactions if transactions is not None else (31 if growth else 24)
    start = dt.date(2026, 7, 1)
    txs = []
    universe = HOLDINGS + OTHER
    for _ in range(n):
        d = start + dt.timedelta(days=rng.randrange(0, 91))
        kind = rng.choices(["Buy", "Sell", "Dividend", "Fee"], [5, 3, 3, 1])[0]
        sec = rng.choice(universe)[0]
        if kind in ("Buy", "Sell"):
            qty = rng.randrange(50, 2500, 50)
            price = round(rng.uniform(12, 340), 2)
            amt = round(qty * price) * (-1 if kind == "Buy" else 1)
            txs.append({"date": d.isoformat(), "type": kind, "security": sec, "quantity": qty, "price": price, "amount": amt})
        elif kind == "Dividend":
            txs.append({"date": d.isoformat(), "type": kind, "security": sec, "quantity": None, "price": None,
                        "amount": round(rng.uniform(800, 24000))})
        else:
            txs.append({"date": d.isoformat(), "type": kind, "security": "Advisory fee", "quantity": None, "price": None,
                        "amount": -round(mv * 0.0015)})
    txs.sort(key=lambda t: t["date"])
    months = ["Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep"]
    port = _growth(rng, 12, 0.011 if growth else 0.007, 0.022 if growth else 0.012)
    bench = _growth(rng, 12, 0.009 if growth else 0.006, 0.02 if growth else 0.011)
    qtd = round(port[-1] / port[-4] - 1, 4)
    ytd = round(port[-1] / port[2] - 1, 4)
    one_y_p, one_y_b = round(port[-1] / 100 - 1, 4), round(bench[-1] / 100 - 1, 4)
    returns = []
    for period, p_, b_ in [("Quarter to date", qtd, round(bench[-1] / bench[-4] - 1, 4)), ("Year to date", ytd, round(bench[-1] / bench[2] - 1, 4)),
                           ("1 year", one_y_p, one_y_b), ("3 years (ann.)", round(one_y_p * 0.8, 4), round(one_y_b * 0.82, 4)),
                           ("Since inception (ann.)", round(one_y_p * 0.75, 4), round(one_y_b * 0.74, 4))]:
        returns.append({"period": period, "portfolio": p_, "benchmark": b_, "excess": round(p_ - b_, 4)})
    # funds: each asset class's weight split across its funds
    class_w = {"Equity": alloc[0][1] + alloc[1][1], "Fixed income": alloc[2][1], "Real assets": alloc[3][1], "Cash": alloc[4][1]}
    funds = []
    for cls in CLASS_ORDER:
        members = [f for f in FUNDS if f[1] == cls and not (growth and f[0] == "Woodgrove Inflation-Linked")]
        shares = [rng.uniform(0.6, 1.4) for _ in members]
        for (fname, _, dur, yld), sh in zip(members, shares):
            w = round(class_w[cls] * sh / sum(shares), 4)
            funds.append({"fund": fname, "asset_class": cls, "market_value": round(mv * w, -2), "weight": w,
                          "duration": dur, "yield": yld, "one_year_return": round(rng.uniform(-0.02, 0.16) if cls == "Equity" else rng.uniform(0.0, 0.07), 4),
                          "holdings": rng.randrange(40, 900) if cls != "Cash" else rng.randrange(20, 60)})
    return {
        "portfolio_id": portfolio_id, "name": name, "client": client, "period_end": "2026-09-30", "market_value": mv,
        "funds": funds,
        "qtd_return": qtd, "ytd_return": ytd, "income": round(sum(t["amount"] for t in txs if t["type"] == "Dividend")),
        "allocation": [{"asset_class": a, "market_value": round(mv * w, -2), "weight": round(w, 4), "target": t, "difference": round(w - t, 4)}
                       for a, w, t in alloc],
        "transactions": txs, "holdings": holdings, "months": months, "portfolio_growth": port, "benchmark_growth": bench, "returns": returns,
        "market_commentary": (
            "Global equities **rose** over the quarter as inflation continued to ease and central banks signalled a slower pace of tightening.\n"
            "- Technology and health care led returns; energy lagged as oil prices fell\n"
            "- Bond yields drifted lower, supporting the fixed income sleeve\n"
            "- The portfolio's overweight to US equity added to relative performance\n"
            "_All figures in this report are mock data for illustration._"),
        "outlook": (
            "We expect growth to slow modestly into next year while inflation normalises.\n"
            "- Keep a **neutral** equity weight, tilted to quality companies with resilient margins\n"
            "- Extend bond duration gradually as yields peak\n"
            "- Hold a cash buffer of about 5% for rebalancing opportunities\n"
            "Questions? Contact your advisory team at advisory@example.com."),
        "disclosures": (
            "**This report contains mock data generated for demonstration purposes. It is not investment advice and does not describe any real portfolio, client or security.**\n"
            "Past performance is not a reliable indicator of future results. The value of investments and the income from them can fall as well as rise, and investors may not get back the amount invested.\n"
            "Returns are shown net of fees and include the reinvestment of income. Returns for periods longer than one year are annualised. Benchmark returns do not reflect fees or transaction costs.\n"
            "Holdings, sector classifications and allocations are as at the period end and may change without notice. Totals may not sum due to rounding.\n"
            "Market values are based on closing prices from independent pricing sources where available; otherwise on the most recent valuation provided by the issuer or manager.\n"
            "Transactions are listed on a trade-date basis. Income is shown when received.\n"
            "This document is confidential and intended only for the named recipient. It may not be reproduced or distributed without prior written consent."),
    }


BENCHMARK = {"GBP": "BM-BAL-7030", "GGP": "BM-GROWTH"}  # in force on the sample's report date
BENCHMARK_NAMES = {"BM-BAL-6040": "Balanced 60/40 Index", "BM-BAL-7030": "Balanced 70/30 Index", "BM-GROWTH": "Global Growth Index"}


def resized(d: dict[str, Any], size: float) -> dict[str, Any]:
    """The same portfolio with `size` times the money in it."""
    if size == 1.0:
        return d
    money = lambda rows, *keys: [{**r, **{k: round(r[k] * size, -2) for k in keys if r[k] is not None}} for r in rows]  # noqa: E731
    return {**d, "market_value": round(d["market_value"] * size), "income": round(d["income"] * size), "transactions": money(d["transactions"], "amount", "quantity"),
            **{k: money(d[k], "market_value") for k in ("allocation", "holdings", "funds")}}


def payload_from_data(d: dict[str, Any]) -> dict[str, Any]:
    """Shape the records into the template's payload (the same shapes the SQL bindings produce)."""
    alloc_rows = [{"row_type": "detail", "cells": {k: a[k] for k in ("asset_class", "market_value", "weight", "target", "difference")}}
                  for a in d["allocation"]]
    alloc_rows.append({"row_type": "total", "cells": {"market_value": sum(a["market_value"] for a in d["allocation"]),
                                                      "weight": round(sum(a["weight"] for a in d["allocation"]), 4),
                                                      "target": round(sum(a["target"] for a in d["allocation"]), 4)}})
    tx_rows = [{"row_type": "detail", "cells": {k: v for k, v in t.items() if v is not None}} for t in d["transactions"]]
    net = round(sum(t["amount"] for t in d["transactions"]))
    if tx_rows:
        tx_rows.append({"row_type": "total", "cells": {"amount": net}})
    h_rows = [{"row_type": "detail", "cells": dict(h)} for h in d["holdings"]]
    h_rows.append({"row_type": "total", "cells": {"market_value": sum(h["market_value"] for h in d["holdings"]),
                                                  "weight": round(sum(h["weight"] for h in d["holdings"]), 4)}})
    return {
        "portfolio": {"name": d["name"]}, "client": {"name": d["client"]}, "period": {"end": d["period_end"]},
        "benchmark": {"name": BENCHMARK_NAMES[BENCHMARK.get(d.get("portfolio_id", "GBP"), "BM-BAL-7030")]},
        "summary": {"market_value": d["market_value"], "qtd_return": d["qtd_return"], "ytd_return": d["ytd_return"], "income": d["income"]},
        "activity": {"count": len(d["transactions"]), "net": net},
        "allocation": {"rows": alloc_rows},
        "allocation_chart": {"categories": [a["asset_class"] for a in d["allocation"]],
                             "series": [{"name": "Weight", "values": [a["weight"] for a in d["allocation"]]}]},
        "transactions": {"rows": tx_rows},
        "holdings": {"rows": h_rows},
        "holdings_chart": {"categories": [h["security"] for h in d["holdings"]],
                           "series": [{"name": "Weight", "values": [h["weight"] for h in d["holdings"]]}]},
        "performance_chart": {"categories": d["months"], "series": [
            {"name": "Portfolio", "values": d["portfolio_growth"], "style": "portfolio"},
            {"name": "Benchmark", "values": d["benchmark_growth"], "style": "benchmark"}]},
        "returns": {"rows": [{"row_type": "detail", "cells": r} for r in d["returns"]]},
        "fund_groups": fund_groups(d["funds"]),
        "fund_comparison": fund_comparison(d["funds"]),
        "market_commentary": d["market_commentary"], "outlook": d["outlook"], "disclosures": d["disclosures"],
    }


def _summary(rows: list[dict]) -> dict:
    """What the SQL computes for a subtotal or total: sums, a weighted average and a simple average."""
    mv = sum(f["market_value"] for f in rows)
    with_dur = [f for f in rows if f["duration"] is not None]
    dur_mv = sum(f["market_value"] for f in with_dur)
    return {"market_value": mv, "weight": round(sum(f["weight"] for f in rows), 4),
            "duration": round(sum(f["duration"] * f["market_value"] for f in with_dur) / dur_mv, 2) if dur_mv else None,
            "yield": round(sum(f["yield"] for f in rows) / len(rows), 4)}


def fund_groups(funds: list[dict]) -> dict:
    """The grouped table: a header per asset class, its funds (largest first), a subtotal, then a total."""
    out = []
    for cls in CLASS_ORDER:
        members = sorted((f for f in funds if f["asset_class"] == cls), key=lambda f: (-f["market_value"], f["fund"]))
        if not members:
            continue
        out.append({"row_type": "group0", "cells": {"asset_class": cls}})
        out += [{"row_type": "detail", "cells": {k: f[k] for k in ("fund", "market_value", "weight", "duration", "yield") if f[k] is not None}}
                for f in members]
        out.append({"row_type": "subtotal", "cells": {"fund": f"Total {cls.lower()}",
                                                      **{k: v for k, v in _summary(members).items() if v is not None}}})
    out.append({"row_type": "total", "cells": {"fund": "Total portfolio", **{k: v for k, v in _summary(funds).items() if v is not None}}})
    return {"rows": out}


COMPARISON = [("Market value", "market_value", "currency"), ("Weight", "weight", "percent"), ("1-year return", "one_year_return", "signed"),
              ("Yield", "yield", "percent"), ("Duration (yrs)", "duration", "decimal"), ("Holdings", "holdings", "count")]


def fund_comparison(funds: list[dict]) -> dict:
    """The transposed table: one column per fund (largest first), one row per statistic, with its kind."""
    order = sorted(funds, key=lambda f: (-f["market_value"], f["fund"]))
    return {"columns": [{"fund": f["fund"]} for f in order],
            "rows": [{"row_type": kind, "cells": {"statistic": label, "value": [f[key] for f in order]}} for label, key, kind in COMPARISON]}


def sample_payload(transactions: int | None = None, portfolio_id: str = "GBP") -> dict[str, Any]:
    """The sample's data in the flat contract: single values, and every table and chart as a list of rows."""
    from .flat import auto_flat

    return auto_flat(payload_from_data(portfolio_data(portfolio_id, transactions)))


def sample_manifest(template: bytes | None = None, variant: str = "v1"):
    """Analyze the sample template, then apply the author's choices (what a designer would do in the UI)."""
    from .analyze import analyze
    from .models import Manifest

    template = template or build_template(variant)
    d = analyze(template, "quarterly-investment-report")["manifest"]
    sections = [None, None, "Portfolio summary", "Transactions", "Top 10 holdings", "Performance", "Funds by asset class",
                "Fund comparison", "Market commentary", "Important information"]
    for spec, section in zip(d["slides"], sections):
        spec["section"] = section
    d["slides"][3]["include_if"] = "transactions"  # no trades this quarter: the slide and its contents entry disappear
    d["style_map"] = {"negative": {"font_color": "#C0182C"}, "positive": {"font_color": "#0A7A55"},
                      "income": {"font_color": "#0A7A55"}, "emphasis": {"bold": True}}
    for slot in d["slots"]:
        if slot["id"] == "allocation":
            slot["row_types"] = {"detail": {"proto_row": 1}, "total": {"proto_row": 2}}
            slot["rules"] = [{"when": "difference < -0.02", "cell": "difference", "style": "negative"},
                             {"when": "difference > 0.02", "cell": "difference", "style": "positive"}]
            slot["options"].update(overflow="shrink")
        if slot["id"] == "transactions":
            slot["row_types"] = {"detail": {"proto_row": 1}, "total": {"proto_row": 2}}
            slot["rules"] = [{"when": "amount < 0", "cell": "amount", "style": "negative"},
                             {"when": "type == 'Dividend'", "cells": ["type", "amount"], "style": "income"}]
            slot["merge"] = {"columns": ["date"], "mode": "blank"}
            slot["options"].update(max_bottom_in=6.8, keep_with_next=[], min_rows_last_page=4,
                                   continuation_title=" (continued)", continuation_keep=[])
            slot["description"] = "Every transaction in the period (any number of rows) and a net cash flow total"
        if slot["id"] == "holdings":
            slot["row_types"] = {"detail": {"proto_row": 1}, "total": {"proto_row": 2}}
            slot["rules"] = [{"cell": "qtd_return", "scale": {"stops": [[-0.06, "#F4B6BE"], [0, "#FFFFFF"], [0.1, "#A9DCC6"]]}},
                             {"top": 1, "by": "weight", "cells": ["security"], "style": "emphasis"}]
            slot["options"].update(overflow="truncate")
        if slot["id"] == "returns":
            slot["row_types"] = {"detail": {"proto_row": 1}}
            slot["rules"] = [{"when": "excess < 0", "cell": "excess", "style": "negative"},
                             {"when": "excess > 0", "cell": "excess", "style": "positive"}]
        if slot["id"] == "fund_groups":
            slot["row_types"] = {"group0": {"proto_row": 1}, "detail": {"proto_row": 2}, "subtotal": {"proto_row": 3}, "total": {"proto_row": 4}}
            slot["options"].update(keep_with_next=["group0"], min_rows_last_page=3, continuation_title=" (continued)")
            slot["description"] = "Funds grouped by asset class, with a subtotal per class and a total (built by the SQL)"
        if slot["id"] == "fund_comparison":
            slot["repeat_columns"]["max_per_slide"] = 5
            slot["description"] = "One column per fund, one row per statistic; each row's kind sets its number format"
        if slot["id"] in ("performance_chart", "growth_chart"):
            slot["series_styles"] = {"portfolio": 0, "benchmark": 1}
        if slot["id"] in ("market_commentary", "outlook"):
            slot["options"].update(overflow="shrink", min_font_pt=10)
        if slot["id"] == "disclosures":
            slot["options"].update(overflow="shrink", min_font_pt=7)
    return Manifest.model_validate(d)


# ------------------------------------------------------------------ pull mode: a data workbook + SQL bindings


ALL_TABLES = ("portfolios", "allocation", "transactions", "holdings", "performance", "returns", "funds", "commentary")


def benchmark_data(bid: str) -> dict:
    """A benchmark's own figures, whichever portfolio is measured against it: {growth by month, returns by period}."""
    d = portfolio_data("GGP" if bid == "BM-GROWTH" else "GBP")
    calm = 0.8 if bid == "BM-BAL-6040" else 1  # fewer shares, smaller moves
    return {"growth": [round(100 + (v - 100) * calm, 1) for v in d["benchmark_growth"]], "returns": [round(r["benchmark"] * calm, 4) for r in d["returns"]]}


def sample_data_workbook(extra_clients: list[dict] | None = None, more_benchmarks: dict[str, str] | None = None) -> bytes:
    """The sample's data as a workbook (one sheet per table). `extra_clients` adds demo clients whose data is only
    partly there: [{id, name, client, like ("GBP"/"GGP"), tables: [...], benchmark: id | None, size?}] (used by the demo
    report inventory, so recommendations differ by client)."""
    from openpyxl import Workbook

    wb = Workbook()
    sheets = {name: wb.create_sheet(name) for name in
              ("portfolios", "allocation", "transactions", "holdings", "performance", "returns", "funds", "commentary",
               "portfolio_benchmarks", "benchmarks")}
    wb.remove(wb["Sheet"])
    sheets["portfolios"].append(["portfolio_id", "name", "client", "period_end", "market_value", "qtd_return", "ytd_return", "income"])
    sheets["allocation"].append(["portfolio_id", "asset_class", "market_value", "weight", "target", "sort"])
    sheets["transactions"].append(["portfolio_id", "date", "type", "security", "quantity", "price", "amount"])
    sheets["holdings"].append(["portfolio_id", "rank", "security", "sector", "market_value", "weight", "qtd_return"])
    sheets["performance"].append(["portfolio_id", "month_idx", "month", "series", "value", "benchmark_id"])  # the benchmark line, once per benchmark
    sheets["returns"].append(["portfolio_id", "benchmark_id", "sort", "period", "portfolio", "benchmark"])
    # which benchmark a portfolio is measured against, and from when: GBP changed benchmark on 1 July 2026, so a run
    # as of 30 June uses the old one (the parameter step looks it up as of the report date)
    sheets["portfolio_benchmarks"].append(["portfolio_id", "benchmark_id", "valid_from", "valid_to"])
    for row in (("GBP", "BM-BAL-6040", dt.date(2020, 1, 1), dt.date(2026, 6, 30)), ("GBP", "BM-BAL-7030", dt.date(2026, 7, 1), None),
                ("GGP", "BM-GROWTH", dt.date(2021, 1, 1), None)):
        sheets["portfolio_benchmarks"].append(list(row))
    # what each benchmark is called: a second lookup, from the benchmark the first one found
    sheets["benchmarks"].append(["benchmark_id", "name"])
    names = {**BENCHMARK_NAMES, **(more_benchmarks or {})}
    for bid, name in names.items():
        sheets["benchmarks"].append([bid, name])
    sheets["funds"].append(["portfolio_id", "fund", "asset_class", "class_sort", "market_value", "weight", "duration", "yield",
                            "one_year_return", "holdings"])
    sheets["commentary"].append(["portfolio_id", "key", "text"])
    clients = [{"id": "GBP", "tables": ALL_TABLES}, {"id": "GGP", "tables": ALL_TABLES}, *(extra_clients or [])]
    for c in clients:
        pid, has = c["id"], set(c.get("tables") or ALL_TABLES)
        d = portfolio_data(c.get("like", pid)) if pid not in ("GBP", "GGP") else portfolio_data(pid)
        if pid not in ("GBP", "GGP"):
            d = {**resized(d, c.get("size", 1.0)), "name": c.get("name", d["name"]), "client": c.get("client", d["client"])}
            if c.get("benchmark"):
                sheets["portfolio_benchmarks"].append([pid, c["benchmark"], dt.date(2020, 1, 1), None])
        sheets["portfolios"].append([pid, d["name"], d["client"], dt.date.fromisoformat(d["period_end"]), d["market_value"],
                                     d["qtd_return"], d["ytd_return"], d["income"]])
        for k, a in enumerate(d["allocation"] if "allocation" in has else []):
            sheets["allocation"].append([pid, a["asset_class"], a["market_value"], a["weight"], a["target"], k])
        for t in d["transactions"] if "transactions" in has else []:
            sheets["transactions"].append([pid, dt.date.fromisoformat(t["date"]), t["type"], t["security"], t["quantity"], t["price"], t["amount"]])
        for h in d["holdings"] if "holdings" in has else []:
            sheets["holdings"].append([pid, h["rank"], h["security"], h["sector"], h["market_value"], h["weight"], h["qtd_return"]])
        for k, m in enumerate(d["months"] if "performance" in has else []):
            sheets["performance"].append([pid, k, m, "Portfolio", d["portfolio_growth"][k], None])
            for bid in names:
                sheets["performance"].append([pid, k, m, "Benchmark", benchmark_data(bid)["growth"][k], bid])
        for bid in sorted(names, key=lambda b: b != BENCHMARK.get(pid, c.get("benchmark"))):
            for k, r in enumerate(d["returns"] if "returns" in has else []):
                sheets["returns"].append([pid, bid, k, r["period"], r["portfolio"], benchmark_data(bid)["returns"][k]])
        for f in d["funds"] if "funds" in has else []:
            sheets["funds"].append([pid, f["fund"], f["asset_class"], CLASS_ORDER.index(f["asset_class"]), f["market_value"], f["weight"],
                                    f["duration"], f["yield"], f["one_year_return"], f["holdings"]])
        for key in ("market_commentary", "outlook", "disclosures") if "commentary" in has else ():
            sheets["commentary"].append([pid, key, d[key]])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


SAMPLE_BINDINGS = """\
# Pull-mode bindings for the sample investment report. Every query is SQL; each sheet of the uploaded workbook
# is a table. Point `source` at Snowflake/Postgres later without touching the queries.
#
# Parameters are worked out before any query runs (otpl/params.py, docs/PARAMETERS.md): the run is configured with
# portfolio_id, as_of and frequency; the benchmark is looked up as of the report date, then its name from the
# benchmark (a second round); the dates are computed.
params:
  portfolio_id: {input: text, example: GBP, label: Portfolio, set_by: client, description: The portfolio the report is for}
  as_of: {input: date, example: 2026-09-30, label: Report date, set_by: run, description: The report (value) date}
  frequency: {input: [monthly, quarterly, semiannual, annual], example: quarterly, label: How often, set_by: report, description: How often the report is produced}
  start_date:
    formula: PRIOR_PERIOD_END(as_of, frequency)
    label: Period starts after
    description: Where the period starts from (the previous calendar period end)
  ytd_start:
    formula: PRIOR_YEAR_END(as_of)
    description: Where year-to-date starts from
  benchmark_id:
    lookup: {table: portfolio_benchmarks, match: {portfolio_id: portfolio_id}, in_force_on: as_of, column: benchmark_id}
    choose_from: {table: benchmarks, value: benchmark_id, label: name, shows: benchmark}   # a client may ask for another
    label: Benchmark
    description: The benchmark in force for this portfolio on the report date
  benchmark_name:
    lookup: {query: "SELECT name FROM benchmarks WHERE benchmark_id = :benchmark_id"}
    label: Benchmark name
    description: What the benchmark is called (a second lookup, from the benchmark the first one found)
fields:
  portfolio:
    query: SELECT name FROM portfolios WHERE portfolio_id = :portfolio_id
    shape: row
  client:
    query: SELECT client AS name FROM portfolios WHERE portfolio_id = :portfolio_id
    shape: row
  period.end: {param: as_of}           # a parameter shown in the report (start_date only feeds SQL)
  benchmark.name: {param: benchmark_name}
  summary:
    query: SELECT market_value, qtd_return, ytd_return, income FROM portfolios WHERE portfolio_id = :portfolio_id
    shape: row
  activity:
    query: SELECT COUNT(*) AS count, ROUND(SUM(amount)) AS net FROM transactions WHERE portfolio_id = :portfolio_id
    shape: row
  allocation:
    query: |
      SELECT asset_class, market_value, weight, target, ROUND(weight - target, 4) AS difference, 'detail' AS rt, sort
      FROM allocation WHERE portfolio_id = :portfolio_id
      UNION ALL
      SELECT NULL, SUM(market_value), ROUND(SUM(weight), 4), ROUND(SUM(target), 4), NULL, 'total', 99
      FROM allocation WHERE portfolio_id = :portfolio_id
      ORDER BY sort
    shape: table
    map:
      row_type: rt
      cells: {asset_class: asset_class, market_value: market_value, weight: weight, target: target, difference: difference}
  allocation_chart:
    query: SELECT asset_class, weight AS "Weight" FROM allocation WHERE portfolio_id = :portfolio_id ORDER BY sort
    shape: chart
  transactions:
    query: |
      SELECT date, type, security, quantity, price, amount, 'detail' AS rt, 0 AS grp
      FROM transactions WHERE portfolio_id = :portfolio_id AND date > :start_date AND date <= :as_of
      UNION ALL
      SELECT NULL, NULL, NULL, NULL, NULL, ROUND(SUM(amount)), 'total', 1
      FROM transactions WHERE portfolio_id = :portfolio_id AND date > :start_date AND date <= :as_of
      HAVING COUNT(*) > 0
      ORDER BY grp, date
    shape: table
    map:
      row_type: rt
      cells: {date: date, type: type, security: security, quantity: quantity, price: price, amount: amount}
  holdings:
    query: |
      SELECT rank, security, sector, market_value, weight, qtd_return, 'detail' AS rt
      FROM holdings WHERE portfolio_id = :portfolio_id
      UNION ALL
      SELECT 99, NULL, NULL, SUM(market_value), ROUND(SUM(weight), 4), NULL, 'total'
      FROM holdings WHERE portfolio_id = :portfolio_id
      ORDER BY rank
    shape: table
    map:
      row_type: rt
      cells_by_type:
        detail: {rank: rank, security: security, sector: sector, market_value: market_value, weight: weight, qtd_return: qtd_return}
        total: {market_value: market_value, weight: weight}
  holdings_chart:
    query: SELECT security, weight AS "Weight" FROM holdings WHERE portfolio_id = :portfolio_id ORDER BY rank
    shape: chart
  performance_chart:
    query: |
      SELECT month, series, value FROM performance WHERE portfolio_id = :portfolio_id
      AND (benchmark_id IS NULL OR benchmark_id = :benchmark_id) ORDER BY month_idx, series DESC
    shape: chart
    pivot: {index: month, columns: series, values: value}
    series_styles: {Portfolio: portfolio, Benchmark: benchmark}
  returns:
    query: |
      SELECT period, portfolio, benchmark, ROUND(portfolio - benchmark, 4) AS excess
      FROM returns WHERE portfolio_id = :portfolio_id AND benchmark_id = :benchmark_id ORDER BY sort
    shape: table
  # Grouped table with summary rows, all from one query. ROLLUP adds a subtotal row per asset class and a grand
  # total; GROUPING() tells them apart. Each column says how it summarises: market value and weight are summed,
  # duration is a market-value-weighted average (funds without a duration don't count), yield a simple AVG.
  # The group header rows ("Equity", "Fixed income", ...) are added by `group_header` when asset_class changes.
  fund_groups:
    query: |
      SELECT
        CASE WHEN GROUPING(asset_class) = 1 THEN 'total'
             WHEN GROUPING(fund) = 1 THEN 'subtotal'
             ELSE 'detail' END                                        AS rt,
        asset_class,
        CASE WHEN GROUPING(asset_class) = 1 THEN 'Total portfolio'
             WHEN GROUPING(fund) = 1 THEN 'Total ' || lower(asset_class)
             ELSE fund END                                            AS fund,
        SUM(market_value)                                             AS market_value,
        ROUND(SUM(weight), 4)                                         AS weight,
        ROUND(SUM(duration * market_value)
              / SUM(CASE WHEN duration IS NOT NULL THEN market_value END), 2) AS duration,
        ROUND(AVG(yield), 4)                                          AS yield
      FROM funds
      WHERE portfolio_id = :portfolio_id
      GROUP BY ROLLUP (asset_class, fund)
      ORDER BY GROUPING(asset_class), MIN(class_sort), GROUPING(fund), SUM(market_value) DESC, fund
    shape: table
    map:
      row_type: rt
      group_header: {by: asset_class, cells: {asset_class: asset_class}}
      cells: {fund: fund, market_value: market_value, weight: weight, duration: duration, yield: yield}
  # Transposed table: one column per fund, one row per statistic. The query returns long rows (fund, statistic,
  # value, kind); `shape: matrix` turns them into columns x rows. `kind` picks the row's example row, and so its
  # format (currency, percent, number). Funds come out largest first because of the ORDER BY.
  fund_comparison:
    query: |
      WITH f AS (SELECT * FROM funds WHERE portfolio_id = :portfolio_id)
      SELECT fund, statistic, value, kind FROM (
        SELECT fund, 'Market value' AS statistic, market_value AS value, 'currency' AS kind, 1 AS s, market_value AS mv FROM f
        UNION ALL SELECT fund, 'Weight', weight, 'percent', 2, market_value FROM f
        UNION ALL SELECT fund, '1-year return', one_year_return, 'signed', 3, market_value FROM f
        UNION ALL SELECT fund, 'Yield', yield, 'percent', 4, market_value FROM f
        UNION ALL SELECT fund, 'Duration (yrs)', duration, 'decimal', 5, market_value FROM f
        UNION ALL SELECT fund, 'Holdings', holdings, 'count', 6, market_value FROM f
      ) ORDER BY s, mv DESC, fund
    shape: matrix
    map: {column: fund, row: statistic, value: value, row_type: kind}
  market_commentary:
    query: SELECT text FROM commentary WHERE portfolio_id = :portfolio_id AND key = 'market_commentary'
    shape: value
  outlook:
    query: SELECT text FROM commentary WHERE portfolio_id = :portfolio_id AND key = 'outlook'
    shape: value
  disclosures:
    query: SELECT text FROM commentary WHERE portfolio_id = :portfolio_id AND key = 'disclosures'
    shape: value
"""


def sample_bundle() -> dict[str, Any]:
    t1 = build_template("v1")
    return {"template_v1": t1, "template_v2": build_template("v2"), "manifest": sample_manifest(t1).model_dump(mode="json"),
            "payload": sample_payload(), "data": sample_data_workbook(), "bindings": SAMPLE_BINDINGS}


__all__ = ["build_template", "sample_manifest", "sample_payload", "sample_bundle", "sample_data_workbook", "SAMPLE_BINDINGS", "json"]
