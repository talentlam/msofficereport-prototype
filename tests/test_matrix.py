"""Transposed tables: one template column repeated per entry of `columns` (e.g. per fund), statistics as rows,
each row formatted by its row type; more columns than fit continue on extra slides."""
import io

import duckdb  # noqa: F401  (data source used by resolve_bindings)
from pptx import Presentation
from pptx.util import Inches, Pt

from otpl.analyze import analyze
from otpl.data import resolve_bindings
from otpl.engine import render
from otpl.models import Manifest


def _template() -> bytes:
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[5])  # title only
    s.shapes.title.text = "Fund comparison"
    rows = [["Statistic", "{{.fund}}"],
            ["{{@row percent}}{{.statistic}}", "{{.value|pct:1}}"],
            ["{{@row currency}}{{.statistic}}", "{{.value|currency}}"],
            ["{{@row number}}{{.statistic}}", "{{.value|number:1}}"]]
    t = s.shapes.add_table(4, 2, Inches(0.5), Inches(1.5), Inches(9), Inches(2)).table
    t.columns[0].width, t.columns[1].width = Inches(2.5), Inches(6.5)
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            cell = t.cell(r, c)
            cell.text = txt
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(11)
    s.shapes[-1].name = "slot:fund_stats"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


T = _template()


def _payload(n: int) -> dict:
    funds = [f"Fund {chr(65 + i)}" for i in range(n)]
    return {"fund_stats": {
        "columns": [{"fund": f} for f in funds],
        "rows": [
            {"row_type": "percent", "cells": {"statistic": "1-year return", "value": [0.05 + i / 100 for i in range(n)]}},
            {"row_type": "currency", "cells": {"statistic": "Market value", "value": [1_000_000 * (i + 1) for i in range(n)]}},
            {"row_type": "number", "cells": {"statistic": "Duration (yrs)", "value": [3.2 + i for i in range(n)]}},
        ]}}


def _tables(data: bytes):
    prs = Presentation(io.BytesIO(data))
    out = []
    for s in prs.slides:
        for sh in s.shapes:
            if getattr(sh, "has_table", False) and sh.has_table:
                out.append((s.shapes.title.text_frame.text, [[c.text for c in r.cells] for r in sh.table.rows]))
    return out


def test_analyzer_detects_the_repeated_column_and_row_formats():
    a = analyze(T)
    slot = a["manifest"]["slots"][0]
    assert slot["repeat_columns"]["proto_col"] == 1 and slot["repeat_columns"]["fields"] == ["fund"]
    assert set(slot["row_types"]) == {"percent", "currency", "number"}
    assert slot["columns"] == ["statistic", "value"]


def test_render_repeats_columns_and_formats_by_row():
    m = Manifest.model_validate(analyze(T)["manifest"])
    data, rep = render(T, m, _payload(3))
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    (title, grid), = _tables(data)
    assert grid[0] == ["Statistic", "Fund A", "Fund B", "Fund C"]
    assert grid[1] == ["1-year return", "5.0%", "6.0%", "7.0%"]          # percent row
    assert grid[2] == ["Market value", "$1,000,000", "$2,000,000", "$3,000,000"]  # currency row
    assert grid[3] == ["Duration (yrs)", "3.2", "4.2", "5.2"]                    # number row
    prs = Presentation(io.BytesIO(data))
    tbl = next(sh for sh in prs.slides[0].shapes if sh.has_table).table
    widths = [c.width for c in tbl.columns]
    assert abs(sum(widths[1:]) - Inches(6.5)) < 10  # the example column's width is shared


def test_more_columns_than_fit_continue_on_extra_slides():
    m = Manifest.model_validate(analyze(T)["manifest"])
    m.slots[0].repeat_columns.max_per_slide = 4
    data, rep = render(T, m, _payload(9))
    assert rep.ok and rep.slides_out == 3
    tables = _tables(data)
    assert [t for t, _ in tables] == ["Fund comparison (1–4 of 9)", "Fund comparison (5–8 of 9)", "Fund comparison (9–9 of 9)"]
    assert tables[1][1][0] == ["Statistic", "Fund E", "Fund F", "Fund G", "Fund H"]
    assert tables[2][1][1] == ["1-year return", "13.0%"]  # the label column repeats; values follow their fund


def test_contract_and_sample_payload_for_a_repeated_column():
    from otpl.contract import sample_payload, validate_payload

    m = Manifest.model_validate(analyze(T)["manifest"])
    sp = sample_payload(m)
    rows = sp["fund_stats"]  # long form: one row per statistic and fund
    field = (next(s for s in m.slots if s.id == "fund_stats").repeat_columns.fields or ["name"])[0]
    assert len({r[field] for r in rows}) == 3 and all(not isinstance(v, list) for r in rows for v in r.values())
    assert validate_payload(m, sp) == [] and validate_payload(m, _payload(5)) == []
    data, rep = render(T, m, sp)
    assert rep.ok


def test_matrix_shape_from_long_sql_rows():
    spec = {"fields": {"fund_stats": {"shape": "matrix", "map": {"column": "fund", "row": "statistic", "value": "value", "row_type": "kind"},
                                      "query": """
        SELECT * FROM (VALUES
          ('Fund A', '1-year return', 0.05, 'percent', 1), ('Fund B', '1-year return', 0.07, 'percent', 1),
          ('Fund A', 'Market value', 1000000, 'currency', 2), ('Fund B', 'Market value', 2500000, 'currency', 2),
          ('Fund B', 'Duration (yrs)', 4.5, 'number', 3)
        ) t(fund, statistic, value, kind, sort) ORDER BY sort, fund"""}}}
    payload, _ = resolve_bindings(spec, None)
    rows = payload["fund_stats"]  # the query's own rows: one per statistic and fund
    assert rows[-1] == {"row_type": "number", "statistic": "Duration (yrs)", "fund": "Fund B", "value": 4.5}
    m = Manifest.model_validate(analyze(T)["manifest"])
    from otpl.flat import table_to_internal

    v = table_to_internal(next(s for s in m.slots if s.id == "fund_stats"), rows)
    assert v["columns"] == [{"fund": "Fund A"}, {"fund": "Fund B"}]
    assert v["rows"][2] == {"row_type": "number", "cells": {"statistic": "Duration (yrs)", "value": [None, 4.5]}}
    data, rep = render(T, m, payload)
    assert rep.ok
    assert _tables(data)[0][1][3] == ["Duration (yrs)", "", "4.5"]


def test_values_preview_shows_repeated_columns():
    from otpl.template_edit import display_copy

    m = Manifest.model_validate(analyze(T)["manifest"])
    (title, grid), = _tables(display_copy(T, _payload(3), "en-US", m))
    assert grid[0] == ["Statistic", "Fund A", "Fund B", "Fund C"] and grid[1][1:] == ["5.0%", "6.0%", "7.0%"]


def test_sample_sql_matches_the_sample_data():
    """The sample's SQL (ROLLUP subtotals, matrix pivot) produces exactly the payload the sample ships with."""
    from otpl.sample import SAMPLE_BINDINGS, sample_data_workbook, sample_payload

    for pid in ("GBP", "GGP"):
        sql, _ = resolve_bindings(SAMPLE_BINDINGS, sample_data_workbook(), {"portfolio_id": pid})
        py = sample_payload(portfolio_id=pid)
        assert sql["fund_groups"] == py["fund_groups"] and sql["fund_comparison"] == py["fund_comparison"]
    rows = sql["fund_groups"]  # flat rows: the columns at the top level
    kinds = [r["row_type"] for r in rows]
    assert kinds[0] == "group0" and kinds[-1] == "total" and kinds.count("subtotal") == kinds.count("group0")
    fi = next(r for r in rows if r.get("fund") == "Total fixed income")
    members = [r for r in rows if r["row_type"] == "detail"][3:5]  # GGP has two fixed income funds
    assert fi["market_value"] == sum(m["market_value"] for m in members)  # summed
    weighted = sum(m["duration"] * m["market_value"] for m in members) / sum(m["market_value"] for m in members)
    assert abs(fi["duration"] - weighted) < 0.01  # market-value-weighted average, not a plain average
