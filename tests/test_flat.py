"""The flat data contract: every field is a single value or a table (a list of rows whose keys are the columns)."""
import io
import zipfile

from otpl.contract import contract_schema, sample_payload, validate_payload
from otpl.engine import render
from otpl.flat import chart_to_internal, table_to_internal, to_flat, to_internal
from otpl.models import ChartSlot
from otpl.sample import build_template, payload_from_data, portfolio_data, sample_manifest
from otpl.sample import sample_payload as demo_payload

T = build_template("v1")
M = sample_manifest(T)


def _is_flat(v) -> bool:
    """A single value, a group of single values, or a list of rows whose values are all single values."""
    if isinstance(v, list):
        return all(isinstance(r, dict) and all(not isinstance(x, list) and (not isinstance(x, dict) or "cells" not in x) for x in r.values()) for r in v)
    if isinstance(v, dict):
        return "rows" not in v and "series" not in v and "categories" not in v and all(not isinstance(x, (list, dict)) or _is_flat(x) for x in v.values())
    return True


def test_every_published_shape_is_rows_or_values():
    for p in (demo_payload(), sample_payload(M)):
        bad = [k for k, v in p.items() if not _is_flat(v)]
        assert bad == [], bad
    sch = contract_schema(M)["properties"]
    for slot in M.slots:
        if slot.type in ("table", "chart") and slot.id in sch:
            assert sch[slot.id]["type"] == "array" and sch[slot.id]["items"]["type"] == "object", slot.id


def test_old_nested_payloads_still_work_and_render_the_same():
    old = payload_from_data(portfolio_data("GBP", None))
    assert validate_payload(M, old) == []
    a, ra = render(T, M, old, qa=False)
    b, rb = render(T, M, demo_payload(), qa=False)
    assert ra.ok and rb.ok
    za, zb = zipfile.ZipFile(io.BytesIO(a)), zipfile.ZipFile(io.BytesIO(b))
    assert [n for n in za.namelist() if n.endswith(".xml") and za.read(n) != zb.read(n)] == []
    assert to_flat(M, old) == demo_payload()  # the nested form reads as exactly the flat one


def test_snowflake_upper_case_columns():
    p = demo_payload()
    up = {**p, "holdings": [{k.upper(): (v.upper() if k == "row_type" else v) for k, v in r.items()} for r in p["holdings"]]}
    assert validate_payload(M, up) == []
    slot = next(s for s in M.slots if s.id == "holdings")
    assert table_to_internal(slot, up["holdings"]) == table_to_internal(slot, p["holdings"])


def test_transposed_table_from_long_rows():
    slot = next(s for s in M.slots if s.id == "fund_comparison")
    rows = demo_payload()["fund_comparison"]
    v = table_to_internal(slot, rows)
    assert len(v["columns"]) == len({r["fund"] for r in rows})
    assert all(isinstance(r["cells"]["value"], list) and len(r["cells"]["value"]) == len(v["columns"]) for r in v["rows"])
    assert to_flat(M, {"fund_comparison": v})["fund_comparison"] == rows


def test_charts_wide_long_points_and_steps():
    cat = ChartSlot.model_construct(chart_kind="category", sample=None)
    wide = [{"category": "Equity", "Portfolio": 4.3, "Benchmark": 2.4}, {"category": "Cash", "Portfolio": 1.0, "Benchmark": 2.0, "highlight": "best"}]
    long = [{"category": c["category"], "series": s, "value": c[s]} for c in wide for s in ("Portfolio", "Benchmark")]
    a, b = chart_to_internal(cat, wide), chart_to_internal(cat, long)
    assert a["categories"] == b["categories"] == ["Equity", "Cash"]
    assert a["series"] == b["series"] == [{"name": "Portfolio", "values": [4.3, 1.0]}, {"name": "Benchmark", "values": [2.4, 2.0]}]
    assert a["highlight"] == [{"category": "Cash", "style": "best"}]
    xy = ChartSlot.model_construct(chart_kind="bubble", sample=None)
    assert chart_to_internal(xy, [{"SERIES": "A", "X": 1, "Y": 2, "SIZE": 5}])["series"] == [{"name": "A", "points": [[1, 2, 5]]}]
    wf = ChartSlot.model_construct(chart_kind="waterfall", sample=None)
    assert chart_to_internal(wf, [{"LABEL": "Open", "VALUE": 100, "KIND": "START"}]) == {"rows": [{"label": "Open", "value": 100, "kind": "start"}]}


def test_to_internal_leaves_values_and_groups_alone():
    p = demo_payload()
    i = to_internal(M, p)
    assert i["client"] == p["client"] and i["period"] == p["period"]
    assert isinstance(i["holdings"], dict) and "rows" in i["holdings"]


def test_include_if_checks_the_data_as_sent():
    """'Only when there's data in transactions': an empty table (an empty list) drops the slide, whatever the path style."""
    from otpl.models import Manifest

    p = demo_payload()
    for path in ("transactions", "transactions.rows"):  # the flat path, and the older nested one
        d = M.model_dump()
        for s in d["slides"]:
            if s.get("include_if"):
                s["include_if"] = path
        m = Manifest.model_validate(d)
        _, full = render(T, m, p, qa=False)
        _, empty = render(T, m, {**p, "transactions": []}, qa=False)
        assert empty.slides_out < full.slides_out and not any(f.code == "slide_dropped" for f in full.findings), path
        assert any(f.code == "slide_dropped" for f in empty.findings)
