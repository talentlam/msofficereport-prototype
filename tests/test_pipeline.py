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


# ------------------------------------------------------------------ the data side of the mapping: query columns -> contract
def test_every_contract_field_says_which_column_fills_it():
    n = nodes(journey(M, SAMPLE_BINDINGS, WB))
    assert n["f:summary.income"]["mapping"] == {"from": "query", "query": "summary", "column": "income", "how": "same name"}
    assert n["f:period.end"]["mapping"] == {"from": "parameter", "param": "as_of", "how": "parameter"}
    assert n["f:market_commentary"]["mapping"]["how"] == "first column"
    cols = {c["name"]: c for c in n["f:returns"]["mapping"]["columns"]}
    assert set(cols) == {"period", "portfolio", "benchmark", "excess"} and all(c["how"] == "same name" for c in cols.values())
    assert n["q:summary"]["columns"] == ["market_value", "qtd_return", "ytd_return", "income"] and n["q:summary"]["unused"] == []
    assert n["q:transactions"]["unused"] == ["grp"]  # a sorting column: shown, not a problem


def test_a_name_that_does_not_match_is_a_configuration_issue_and_a_map_fixes_it():
    from otpl.bindings_edit import set_mapping

    b = SAMPLE_BINDINGS.replace("ytd_return, income FROM portfolios", "ytd_return, income AS total_income FROM portfolios")
    b = b.replace("SELECT period, portfolio, benchmark, ROUND", "SELECT period AS horizon, portfolio, benchmark, ROUND")
    j = journey(M, b, WB)
    n = nodes(j)
    assert not j["ok"] and [s for s in j["steps"] if s["id"] == "report"][0]["issues"] == 2
    assert n["f:summary.income"]["mapping"]["issue"].startswith("no column 'income' in the summary query (it returns")
    assert n["f:summary.income"]["error"] == n["f:summary.income"]["mapping"]["issue"]
    assert {c["name"]: c.get("issue") for c in n["f:returns"]["mapping"]["columns"]}["period"] == "no column 'period' in the query"
    assert n["q:summary"]["unused"] == ["total_income"] and n["q:returns"]["unused"] == ["horizon"]

    b = set_mapping(b, "summary.income", column="total_income")
    b = set_mapping(b, "returns", column="horizon", table_column="period", columns=["period", "portfolio", "benchmark", "excess"])
    j = journey(M, b, WB)
    n = nodes(j)
    assert j["ok"], [x.get("error") for x in j["nodes"] if x.get("error")]
    assert n["f:summary.income"]["mapping"]["how"] == "mapped" and n["f:summary.income"]["output"] == 67757
    payload, _ = resolve_bindings(b, WB, {})
    assert payload["summary"]["income"] == 67757 and payload["returns"][0]["period"] == "Quarter to date"
    # mapping a field back to the column of its own name removes the map entry
    assert "map" not in (yaml_fields(set_mapping(b, "summary.income", column="income"))["summary"])


def yaml_fields(text):
    import yaml

    return yaml.safe_load(text)["fields"]


def test_mapping_a_field_to_a_parameter_and_the_endpoint():
    from otpl.bindings_edit import set_mapping

    assert yaml_fields(set_mapping(SAMPLE_BINDINGS, "client.name", param="portfolio_id"))["client.name"] == {"param": "portfolio_id"}
    r = c.post("/api/bindings/map", json={"bindings": SAMPLE_BINDINGS, "path": "summary.income", "column": "market_value"})
    assert r.status_code == 200 and yaml_fields(r.json()["bindings"])["summary"]["map"] == {"income": "market_value"}
    bad = c.post("/api/bindings/map", json={"bindings": SAMPLE_BINDINGS, "path": "nowhere.x", "column": "a"})
    assert bad.status_code == 400


# ---- steps added from the Data journey prototypes (bindings_edit.set_param, POST /api/bindings/param)
DROP_BENCHMARK = SAMPLE_BINDINGS.replace(
    "  benchmark_id:\n    lookup: {table: portfolio_benchmarks, match: {portfolio_id: portfolio_id}, in_force_on: as_of, column: benchmark_id}\n"
    "    description: The benchmark in force for this portfolio on the report date\n", "")


def test_a_step_that_feeds_other_steps_but_not_the_report_can_be_added():
    from otpl.bindings_edit import set_param

    assert "benchmark_id:" not in DROP_BENCHMARK.split("fields:")[0]
    j = journey(sample_manifest(), DROP_BENCHMARK, sample_data_workbook())
    gap = next(n for n in j["nodes"] if n["id"] == "p:benchmark_id")
    assert gap["origin"] == "missing"  # read by benchmark_name and returns, given by nothing
    text = set_param(DROP_BENCHMARK, "benchmark_id", {
        "kind": "query", "description": "The benchmark in force",
        "query": "SELECT benchmark_id FROM portfolio_benchmarks WHERE portfolio_id = :portfolio_id "
                 "AND :as_of BETWEEN valid_from AND COALESCE(valid_to, :as_of)"})
    j = journey(sample_manifest(), text, sample_data_workbook())
    nodes = {n["id"]: n for n in j["nodes"]}
    assert nodes["p:benchmark_id"]["status"] == "ok" and nodes["p:benchmark_id"]["value"] == "BM-BAL-7030"
    assert nodes["p:benchmark_name"]["round"] == 2
    assert "benchmark.name" in nodes["p:benchmark_id"]["reaches"]  # through benchmark_name, without a field of its own
    assert not any(f["name"] == "benchmark_id" for f in j["nodes"] if f["type"] == "field")


def test_set_param_kinds_rename_remove_and_refusals():
    import pytest

    from otpl.bindings_edit import set_param

    t = set_param(SAMPLE_BINDINGS, "fx_lag_days", {"kind": "input", "input": "number", "example": 2})
    t = set_param(t, "fx_date", {"kind": "formula", "formula": "as_of - fx_lag_days"})
    j = journey(sample_manifest(), t, sample_data_workbook(), {"fx_lag_days": 3})
    assert next(n for n in j["nodes"] if n["id"] == "p:fx_date")["value"] == "2026-09-27"
    t2 = set_param(t, "fx_date", {"kind": "formula", "formula": "as_of - fx_lag_days"}, rename_to="fx_on")
    assert "fx_on:" in t2 and "fx_date:" not in t2
    assert "fx_on:" not in set_param(t2, "fx_on", None)
    with pytest.raises(ValueError, match="loop"):
        set_param(SAMPLE_BINDINGS, "as_of", {"kind": "formula", "formula": "start_date + 1"})
    with pytest.raises(ValueError, match="expected"):
        set_param(SAMPLE_BINDINGS, "x", {"kind": "formula", "formula": "EOMONTH(as_of"})
    with pytest.raises(ValueError, match="letters"):
        set_param(SAMPLE_BINDINGS, "bad name", {"kind": "input"})
    # a name that isn't a step yet is allowed: it is the next step to define
    assert "needs_later" in set_param(SAMPLE_BINDINGS, "y", {"kind": "formula", "formula": "needs_later + 1"})


def test_bindings_param_endpoint_and_the_catalog():
    c = TestClient(app)
    r = c.post("/api/bindings/param", json={"bindings": SAMPLE_BINDINGS, "name": "z", "step": {"kind": "formula", "formula": "PRIOR_YEAR_END(as_of)"}})
    assert r.status_code == 200 and "z:" in r.json()["bindings"]
    assert c.post("/api/bindings/param", json={"bindings": SAMPLE_BINDINGS, "name": "z", "step": {"kind": "magic"}}).status_code == 400
    j = journey(sample_manifest(), SAMPLE_BINDINGS, sample_data_workbook())
    tables = {t["name"]: t["columns"] for t in j["catalog"]["tables"]}
    assert "benchmark_id" in tables["portfolio_benchmarks"] and any(f["name"] == "EOMONTH" for f in j["catalog"]["functions"])
    assert next(n for n in j["nodes"] if n["id"] == "p:as_of")["definition"]["example"] == "2026-09-30"
