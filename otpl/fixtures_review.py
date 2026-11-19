"""Test fixture: a monthly client review deck (v1 and a tweaked v2), manifest, payload, data workbook, bindings.

Used by the test suite. The user-facing sample (CLI, API, "Load sample") is the investment report in sample.py.
"""
from __future__ import annotations

import io
import json
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.util import Inches, Pt

NAVY = RGBColor(0x1F, 0x3A, 0x5F)
LIGHT = RGBColor(0xEE, 0xF2, 0xF7)
GREY = RGBColor(0xD9, 0xD9, 0xD9)
GREEN = RGBColor(0x0B, 0x6E, 0x4F)


def _tb(slide, name, x, y, w, h, runs, size=14, wrap=True):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.name = name
    tf = tb.text_frame
    tf.word_wrap = wrap
    p = tf.paragraphs[0]
    for text, bold in runs:
        r = p.add_run()
        r.text = text
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.name = "Calibri"
    return tb


def _style_cell(cell, text, size=11, bold=False, fill=None, color=None):
    tf = cell.text_frame
    tf.text = ""
    r = tf.paragraphs[0].add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.name = "Calibri"
    if color is not None:
        r.font.color.rgb = color
    if fill is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
    else:
        cell.fill.background()


def build_template(variant: str = "v1") -> bytes:
    """variant 'v2' is a product manager's tweak: green group rows, wider table, renamed chart (breaking)."""
    group_fill = GREEN if variant == "v2" else NAVY
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- slide 1: overview
    s = prs.slides.add_slide(blank)
    _tb(s, "title", 0.5, 0.3, 12.3, 0.8, [("{{client.name}}", True), (" — Monthly Review, {{period.end|date:%B %Y}}", False)], 30)
    for k, (label, tok) in enumerate([("Revenue", "{{kpi.revenue|currency}}"), ("Month over month", "{{kpi.mom|signed_pct:1}}"),
                                       ("Active users", "{{kpi.users|number}}")]):
        box = _tb(s, f"kpi_{k + 1}", 0.5 + k * 2.1, 1.3, 2.0, 1.0, [(label, False)], 12)
        p = box.text_frame.add_paragraph()
        r = p.add_run()
        r.text = tok
        r.font.size, r.font.bold, r.font.name = Pt(22), True, "Calibri"
    _tb(s, "slot:summary", 0.5, 2.5, 6.2, 2.2, [("Summary placeholder", False)], 14)
    cd = CategoryChartData()
    cd.categories = ["May", "Jun", "Jul"]
    cd.add_series("Revenue", (1, 2, 3))
    cd.add_series("Target", (1, 2, 3))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(7.0), Inches(1.3), Inches(5.8), Inches(4.2), cd)
    gf.name = "slot:revenue_chart" if variant == "v2" else "slot:revenue_trend"
    ch = gf.chart
    ch.has_legend = True
    ch.legend.position = XL_LEGEND_POSITION.BOTTOM
    ch.legend.include_in_layout = False
    ch.plots[0].series[0].format.fill.solid()
    ch.plots[0].series[0].format.fill.fore_color.rgb = NAVY
    ch.plots[0].series[1].format.fill.solid()
    ch.plots[0].series[1].format.fill.fore_color.rgb = GREY
    _tb(s, "footer", 0.5, 6.9, 8, 0.4, [("Source: {{source|default:'Internal reporting'}}", False)], 10)

    # ---- slide 2: sales table
    s = prs.slides.add_slide(blank)
    _tb(s, "title", 0.5, 0.3, 12.3, 0.8, [("Sales by region — {{period.end|date:%B %Y}}", True)], 28)
    _tb(s, "slot:table_note", 0.5, 1.15, 12.3, 0.6, [("Note placeholder", False)], 12)
    width = 9.0 if variant == "v2" else 8.0
    gt = s.shapes.add_table(5, 4, Inches(0.5), Inches(1.9), Inches(width), Inches(2.0))
    gt.name = "slot:sales_table"
    t = gt.table
    widths = [0.3, 0.35, 0.15, 0.2]
    for c, f in enumerate(widths):
        t.columns[c].width = Inches(width * f)
    for c, h in enumerate(["Region", "Product", "Units", "Revenue"]):
        _style_cell(t.cell(0, c), h, 12, True, NAVY, RGBColor(255, 255, 255))
    # prototype rows: group0 (merged across), detail, total
    _style_cell(t.cell(1, 0), "{{.region}}", 11, True, group_fill, RGBColor(255, 255, 255))
    for c in range(1, 4):
        _style_cell(t.cell(1, c), "", 11, True, group_fill, RGBColor(255, 255, 255))
    t.cell(1, 0).merge(t.cell(1, 3))
    for c, tok in enumerate(["", "{{.product}}", "{{.units|number}}", "{{.revenue|currency}}"]):
        _style_cell(t.cell(2, c), tok, 11, False, None)
    for c, tok in enumerate(["{{.region}}", "", "{{.units|number}}", "{{.revenue|currency}}"]):
        _style_cell(t.cell(3, c), tok, 11, True, LIGHT)
    for c, tok in enumerate(["Total", "", "{{.units|number}}", "{{.revenue|currency}}"]):
        _style_cell(t.cell(4, c), tok, 12, True, GREY)
    for r in range(5):
        t.rows[r].height = Inches(0.36)

    # ---- slide 3: region spotlight (repeated per region)
    s = prs.slides.add_slide(blank)
    _tb(s, "title", 0.5, 0.3, 12.3, 0.8, [("{{item.name}} spotlight", True)], 28)
    _tb(s, "slot:region_note", 0.5, 1.3, 5.8, 3.0, [("Region note", False)], 14)
    cd = CategoryChartData()
    cd.categories = ["A", "B", "C"]
    cd.add_series("Revenue", (1, 2, 3))
    gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(6.8), Inches(1.3), Inches(6.0), Inches(4.5), cd)
    gf.name = "slot:region_mix"
    gf.chart.plots[0].series[0].format.fill.solid()
    gf.chart.plots[0].series[0].format.fill.fore_color.rgb = NAVY
    gf.chart.has_legend = False

    # ---- slide 4: incidents (only when there are any)
    s = prs.slides.add_slide(blank)
    _tb(s, "title", 0.5, 0.3, 12.3, 0.8, [("Incidents this month", True)], 28)
    gt = s.shapes.add_table(2, 3, Inches(0.5), Inches(1.4), Inches(12.3), Inches(0.8))
    gt.name = "slot:incidents"
    for c, h in enumerate(["Date", "Severity", "Description"]):
        _style_cell(gt.table.cell(0, c), h, 12, True, NAVY, RGBColor(255, 255, 255))
    for c, tok in enumerate(["{{.date|date:%b %d}}", "{{.severity|upper}}", "{{.description}}"]):
        _style_cell(gt.table.cell(1, c), tok, 11)
    gt.table.columns[0].width, gt.table.columns[1].width, gt.table.columns[2].width = Inches(1.5), Inches(1.5), Inches(9.3)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


REGIONS = {
    "North": [("Widgets", 1200, 48000), ("Gadgets", 640, 25600), ("Gizmos with an extended warranty bundle", 310, 18600)],
    "South": [("Widgets", 980, 39200), ("Gadgets", 410, -1200), ("Gizmos with an extended warranty bundle", 150, 9000)],
    "East": [("Widgets", 1500, 60000), ("Gadgets", 720, 28800), ("Gizmos with an extended warranty bundle", 290, 17400)],
    "West": [("Widgets", 860, 34400), ("Gadgets", 530, 21200), ("Gizmos with an extended warranty bundle", 210, 12600)],
    "Central": [("Widgets", 1100, 44000), ("Gadgets", 390, 15600), ("Gizmos with an extended warranty bundle", 120, 7200)],
    "International": [("Widgets", 2100, 84000), ("Gadgets", 900, 36000), ("Gizmos with an extended warranty bundle", 400, 24000)],
}


def sample_payload(regions: int = 6) -> dict[str, Any]:
    rows = []
    tu = tr = 0
    names = list(REGIONS)[:regions]
    for name in names:
        rows.append({"row_type": "group0", "cells": {"region": name}})
        for prod, u, r in REGIONS[name]:
            rows.append({"row_type": "detail", "cells": {"product": prod, "units": u, "revenue": r}})
        su, sr = sum(x[1] for x in REGIONS[name]), sum(x[2] for x in REGIONS[name])
        rows.append({"row_type": "subtotal", "cells": {"region": f"{name} subtotal", "units": su, "revenue": sr}})
        tu, tr = tu + su, tr + sr
    rows.append({"row_type": "total", "cells": {"units": tu, "revenue": tr}})
    return {
        "client": {"name": "Acme Corp"},
        "period": {"end": "2026-10-31"},
        "kpi": {"revenue": tr, "mom": 0.124, "users": 18250},
        "summary": "Revenue grew **12.4%** month over month, led by _International_.\n"
                   "- Widgets remain the top product in every region\n"
                   "- South Gadgets were negative after a one-off refund\n"
                   "Questions? Email ops@acme.example or see [the dashboard](https://example.com/acme).",
        "revenue_trend": {"categories": ["May", "Jun", "Jul", "Aug", "Sep", "Oct"],
                          "series": [{"name": "Revenue", "values": [402, 418, 431, 455, 490, 551], "style": "revenue"},
                                     {"name": "Target", "values": [400, 420, 440, 460, 480, 500], "style": "target"}],
                          "number_format": "$#,##0\"k\"", "highlight": [{"category": "Oct", "style": "highlight"}]},
        "table_note": f"{len(names)} regions, {len(names) * 3} product lines. Negative revenue is shown in red.",
        "sales_table": {"rows": rows},
        "regions": [{"name": n, "region_note": f"**{n}** sold {sum(x[1] for x in REGIONS[n]):,} units.\n- Top product: Widgets",
                     "region_mix": {"categories": [p for p, _, _ in REGIONS[n]], "series": [{"name": "Revenue", "values": [r for _, _, r in REGIONS[n]]}]}}
                    for n in names[:3]],
        "incidents": {"rows": [{"cells": {"date": "2026-10-04", "severity": "low", "description": "Delayed nightly sync (resolved in 2h)"}}]},
    }


def sample_manifest(template: bytes | None = None, variant: str = "v1"):
    """Analyze the sample template, then apply the author's choices (what a designer would do in the UI)."""
    from .analyze import analyze
    from .models import Manifest

    template = template or build_template(variant)
    d = analyze(template, "monthly-client-review")["manifest"]
    d["slides"][2]["repeat"] = "regions"
    d["slides"][3]["include_if"] = "incidents.rows"
    d["style_map"] = {"negative": {"font_color": "#C00000"}, "highlight": {"fill": "#E8A33D", "bold": True}}
    for slot in d["slots"]:
        if slot["id"] == "sales_table":
            slot["columns"] = ["region", "product", "units", "revenue"]
            slot["row_types"] = {"group0": {"proto_row": 1}, "detail": {"proto_row": 2}, "subtotal": {"proto_row": 3}, "total": {"proto_row": 4}}
            slot["rules"] = [{"when": "revenue < 0", "cell": "revenue", "style": "negative"}]
            slot["options"].update(continuation_top_in=1.2, keep_with_next=["group0"], min_rows_last_page=3)
            slot["description"] = "Revenue by region with group header, detail, subtotal and total rows"
        if slot["id"] == "incidents":
            slot["columns"] = ["date", "severity", "description"]
            slot["row_types"] = {"detail": {"proto_row": 1}}
        if slot["id"] in ("revenue_trend", "revenue_chart"):
            slot["series_styles"] = {"revenue": 0, "target": 1}
    return Manifest.model_validate(d)


def sample_data_workbook() -> bytes:
    """Warehouse-style data for pull mode: long tables, as they would come from Snowflake."""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "sales"
    ws.append(["client_id", "period", "region", "product", "units", "revenue"])
    for region, prods in REGIONS.items():
        for prod, u, r in prods:
            ws.append(["ACME", "2026-10", region, prod, u, r])
            ws.append(["GLOBEX", "2026-10", region, prod, u // 2, r // 2])
    ws = wb.create_sheet("kpi_trend")
    ws.append(["client_id", "month_idx", "month", "series", "value"])
    for k, (m, rev, tgt) in enumerate(zip(["May", "Jun", "Jul", "Aug", "Sep", "Oct"], [402, 418, 431, 455, 490, 551], [400, 420, 440, 460, 480, 500])):
        ws.append(["ACME", k, m, "Revenue", rev])
        ws.append(["ACME", k, m, "Target", tgt])
        ws.append(["GLOBEX", k, m, "Revenue", rev // 2])
        ws.append(["GLOBEX", k, m, "Target", tgt // 2])
    ws = wb.create_sheet("clients")
    ws.append(["client_id", "name", "users", "mom"])
    ws.append(["ACME", "Acme Corp", 18250, 0.124])
    ws.append(["GLOBEX", "Globex Inc", 9100, -0.031])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


SAMPLE_BINDINGS = """\
# Pull-mode bindings for the sample template. Every query is SQL; the uploaded workbook's sheets are tables.
# Swap `source` to a Snowflake/Postgres connection later without touching the queries.
params:
  client_id: ACME
  period: "2026-10"
fields:
  client:
    query: SELECT name FROM clients WHERE client_id = :client_id
    shape: row
  period:
    value: {end: "2026-10-31"}
  kpi:
    query: |
      SELECT (SELECT SUM(revenue) FROM sales WHERE client_id = :client_id AND period = :period) AS revenue,
             mom, users
      FROM clients WHERE client_id = :client_id
    shape: row
  summary:
    value: "Revenue grew month over month. Questions? Email ops@acme.example."
  table_note:
    value: "Negative revenue is shown in red."
  sales_table:
    query: |
      SELECT region, product, SUM(units) AS units, SUM(revenue) AS revenue,
             GROUPING_ID(region, product) AS gid,
             CASE WHEN GROUPING_ID(region, product) = 1 THEN region || ' subtotal' END AS label
      FROM sales WHERE client_id = :client_id AND period = :period
      GROUP BY ROLLUP(region, product)
      ORDER BY region NULLS LAST, gid, product
    shape: table
    map:
      row_type: {from: gid, values: {"3": total, "1": subtotal, "0": detail}}
      group_header: {by: region, row_type: group0, cells: {region: region}}
      cells_by_type:
        detail: {product: product, units: units, revenue: revenue}
        subtotal: {region: label, units: units, revenue: revenue}
        total: {units: units, revenue: revenue}
  revenue_trend:
    query: |
      SELECT month, series, value FROM kpi_trend
      WHERE client_id = :client_id ORDER BY month_idx, series
    shape: chart
    pivot: {index: month, columns: series, values: value}
    series_styles: {Revenue: revenue, Target: target}
  regions:
    query: |
      SELECT region AS name, SUM(units) AS units FROM sales
      WHERE client_id = :client_id GROUP BY region ORDER BY SUM(revenue) DESC LIMIT 3
    shape: rows
    each:
      region_note:
        template: "**{name}** sold {units:,} units this month."
      region_mix:
        query: |
          SELECT product, SUM(revenue) AS revenue FROM sales
          WHERE client_id = :client_id AND region = :item_name GROUP BY product ORDER BY product
        shape: chart
"""


def sample_bundle() -> dict[str, Any]:
    t1 = build_template("v1")
    t2 = build_template("v2")
    m1 = sample_manifest(t1)
    return {
        "template_v1": t1, "template_v2": t2, "manifest": json.loads(m1.model_dump_json()),
        "payload": sample_payload(), "data": sample_data_workbook(), "bindings": SAMPLE_BINDINGS,
    }
