"""The data journey (otpl/pipeline.py): run settings -> enrichment rounds -> queries -> report data -> render,
with every value traced back to the run settings it comes from; and /api/run, the same pipeline for real."""
from __future__ import annotations

import base64
import io
import json

from fastapi.testclient import TestClient
from openpyxl import Workbook
from pptx import Presentation

from otpl.api import app
from otpl.data import resolve_bindings
from otpl.pipeline import journey, run
from otpl.sample import SAMPLE_BINDINGS, build_template, sample_data_workbook, sample_manifest

WB = sample_data_workbook()
TPL = build_template()
M = sample_manifest()
c = TestClient(app)


def nodes(j):
    return {n["id"]: n for n in j["nodes"]}


def deck_text(data: bytes) -> str:
    return "\n".join(sh.text_frame.text for s in Presentation(io.BytesIO(data)).slides for sh in s.shapes if sh.has_text_frame)


def test_the_sample_journey_has_two_rounds_of_enrichment():
    j = journey(M, SAMPLE_BINDINGS, WB)
    n = nodes(j)
    assert j["ok"] and j["rounds"] == 2
    assert [s["id"] for s in j["steps"]] == ["settings", "enrich-1", "enrich-2", "queries", "report", "render"]
    assert {k: n[f"p:{k}"]["round"] for k in ("portfolio_id", "as_of", "frequency", "start_date", "benchmark_id", "benchmark_name")} == {
        "portfolio_id": 0, "as_of": 0, "frequency": 0, "start_date": 1, "benchmark_id": 1, "benchmark_name": 2}
    # a lookup by SQL that returns a parameter (round 2) vs a query that returns report data
    assert n["p:benchmark_name"]["lookup"] == "sql" and n["p:benchmark_id"]["lookup"] == "table"
    assert n["p:benchmark_name"]["value"] == "Balanced 70/30 Index"
    assert n["q:returns"]["reads"] == ["portfolio_id", "benchmark_id"] and n["q:returns"]["feeds"] == ["returns"]


def test_every_report_value_traces_back_to_the_run_settings():
    n = nodes(journey(M, SAMPLE_BINDINGS, WB))
    assert n["f:benchmark.name"]["from_settings"] == ["portfolio_id", "as_of"]          # via two lookups
    assert set(n["f:transactions"]["from_settings"]) == {"portfolio_id", "as_of", "frequency"}  # via start_date
    assert n["f:period.end"]["from_settings"] == ["as_of"] and n["f:period.end"]["source"] == "parameter"
    assert n["f:returns"]["source"] == "query"
    # and forward: what a run setting ends up in
    assert "benchmark.name" in n["p:as_of"]["reaches"] and "transactions" in n["p:frequency"]["reaches"]
    assert n["p:ytd_start"]["reaches"] == []  # defined, not used yet


def test_other_settings_change_the_whole_journey():
    n = nodes(journey(M, SAMPLE_BINDINGS, WB, {"as_of": "2026-06-30", "frequency": "monthly"}))
    assert n["p:start_date"]["value"] == "2026-05-31" and n["p:benchmark_id"]["value"] == "BM-BAL-6040"
    assert n["f:benchmark.name"]["output"] == "Balanced 60/40 Index"


def test_a_failed_lookup_is_reported_where_it_happens_and_downstream_in_plain_words():
    j = journey(M, SAMPLE_BINDINGS, WB, {"portfolio_id": "NOPE"})
    n = nodes(j)
    assert not j["ok"]
    assert n["p:benchmark_id"]["error"] == "the lookup found nothing for portfolio_id = NOPE, as_of = 2026-09-30"
    assert n["p:benchmark_name"]["status"] == "skipped"
    assert n["f:returns"]["error"].startswith("needs the parameter benchmark_id")
    assert n["f:client.name"]["error"] == "the client query found no rows for these settings"
    assert not any("Error:" in (x.get("error") or "") for x in j["nodes"])


def test_a_query_reading_an_undefined_parameter_shows_it_as_a_missing_setting():
    b = "fields:\n  client:\n    query: SELECT client AS name FROM portfolios WHERE portfolio_id = :pid\n    shape: row\n"
    n = nodes(journey(M, b, WB))
    assert n["p:pid"]["status"] == "error" and "isn't a parameter" in n["p:pid"]["error"]
    assert n["f:client.name"]["from_settings"] == ["pid"]


def test_a_lookup_can_feed_the_next_lookup_and_the_query():
    """The ticker case: a ticker finds its benchmark by SQL; ticker and benchmark together pull the performance."""
    wb = Workbook()
    t = wb.active
    t.title = "tickers"
    t.append(["ticker", "benchmark"]); t.append(["ABC", "IDX1"]); t.append(["XYZ", "IDX2"])
    p = wb.create_sheet("perf")
    p.append(["ticker", "benchmark", "period", "value"])
    for row in (("ABC", "IDX1", "1Y", 0.05), ("ABC", "IDX2", "1Y", 0.9), ("XYZ", "IDX2", "1Y", 0.07)):
        p.append(list(row))
    buf = io.BytesIO(); wb.save(buf)
    spec = """
params:
  ticker: {input: text, example: ABC}
  benchmark: {lookup: {query: "SELECT benchmark FROM tickers WHERE ticker = :ticker"}}
fields:
  perf:
    query: SELECT period, value FROM perf WHERE ticker = :ticker AND benchmark = :benchmark
    shape: rows
"""
    trace: list = []
    out, _ = resolve_bindings(spec, buf.getvalue(), {"ticker": "XYZ"}, trace=trace)
    assert out["perf"] == [{"period": "1Y", "value": 0.07}]
    assert [(e["name"], e["value"]) for e in trace] == [("ticker", "XYZ"), ("benchmark", "IDX2")]


def test_run_is_the_same_pipeline_for_real():
    deck, rep, record = run(TPL, M, SAMPLE_BINDINGS, WB, {"as_of": "2026-06-30"})
    assert rep.ok and not record["errors"]
    assert "Returns vs Balanced 60/40 Index" in deck_text(deck)
    assert {e["name"]: e["value"] for e in record["params"]}["benchmark_id"] == "BM-BAL-6040"
    assert record["payload"]["period"]["end"] == "2026-06-30"


def test_run_keeps_values_typed_in_the_form_that_no_rule_fills():
    b = "params:\n  portfolio_id: GBP\nfields:\n  client.name:\n    query: SELECT client FROM portfolios WHERE portfolio_id = :portfolio_id\n    shape: value\n"
    _, _, record = run(TPL, M, b, WB, {}, {"client": {"name": "typed"}, "portfolio": {"name": "Typed portfolio"}})
    assert record["payload"]["client"]["name"] == "Northwind Family Office"
    assert record["payload"]["portfolio"]["name"] == "Typed portfolio"


def test_journey_and_run_endpoints():
    form = {"manifest": M.model_dump_json(), "bindings": SAMPLE_BINDINGS, "params": json.dumps({"frequency": "monthly"})}
    j = c.post("/api/journey", data=form, files={"data": ("d.xlsx", WB)}).json()
    assert j["ok"] and nodes(j)["p:start_date"]["value"] == "2026-08-31"
    r = c.post("/api/run?preview=false", data=form, files={"data": ("d.xlsx", WB), "template": ("t.pptx", TPL)})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["report"]["ok"] and "Returns vs Balanced 70/30 Index" in deck_text(base64.b64decode(out["file_b64"]))
    assert {e["name"]: e["value"] for e in out["run"]["params"]}["start_date"] == "2026-08-31"
    bad = c.post("/api/run", data={**form, "params": json.dumps({"portfolio_id": "NOPE"})},
                 files={"data": ("d.xlsx", WB), "template": ("t.pptx", TPL)})
    assert bad.status_code == 400 and "benchmark_id" in bad.json()["detail"] and "found nothing" in bad.json()["detail"]
