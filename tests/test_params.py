"""The parameter step: configured -> looked up -> computed, before any SQL runs (otpl/params.py, otpl/formula.py)."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from otpl import formula as fx
from otpl.api import app
from otpl.data import DuckDBSource, resolve_bindings
from otpl.params import ParamError, define, flow, order, resolve_params, table_sql
from otpl.sample import SAMPLE_BINDINGS, sample_data_workbook

WB = sample_data_workbook()
c = TestClient(app)


def ev(text: str, **values):
    return fx.to_text(fx.parse(text).evaluate(values))


# ------------------------------------------------------------------ dates: calendar month-ends, no business-day shifting
@pytest.mark.parametrize("as_of,freq,want", [
    ("2026-09-30", "monthly", "2026-08-31"),     # the agreed example
    ("2026-09-15", "monthly", "2026-08-31"),     # any day in the month
    ("2026-03-31", "monthly", "2026-02-28"),
    ("2028-03-31", "monthly", "2028-02-29"),     # leap year
    ("2026-01-31", "monthly", "2025-12-31"),     # across the year
    ("2026-09-30", "quarterly", "2026-06-30"),
    ("2026-07-01", "quarterly", "2026-06-30"),
    ("2026-09-30", "semiannual", "2026-06-30"),
    ("2026-12-31", "semiannual", "2026-06-30"),
    ("2026-09-30", "annual", "2025-12-31"),
    ("2025-08-31", "monthly", "2025-07-31"),     # Aug 31, 2025 was a Sunday: calendar month-ends regardless
])
def test_prior_period_end(as_of, freq, want):
    assert ev("PRIOR_PERIOD_END(as_of, frequency)", as_of=as_of, frequency=freq) == want


@pytest.mark.parametrize("f", ["Monthly", "M", "month", "QUARTERLY", "q", "semi-annual", "half", "yearly", "A"])
def test_frequency_spellings(f):
    assert fx.months_in(f) in (1, 3, 6, 12)


def test_every_documented_example_holds():
    for f in fx.FUNCTIONS.values():
        assert ev(f.example) == f.result, f.signature


def test_spreadsheet_functions_and_operators():
    assert ev("EOMONTH(d, -1)", d="2026-09-30") == "2026-08-31"
    assert ev("EOMONTH(d, -12)", d="2026-02-28") == "2025-02-28"
    assert ev("EDATE(d, 1)", d="2026-01-31") == "2026-02-28"
    assert ev("d - 1", d=fx.to_date("2026-09-01")) == "2026-08-31"
    assert ev("DAYS(a, b)", a="2026-09-30", b="2026-06-30") == "92"
    assert ev('IF(frequency = "MONTHLY", "M", "other")', frequency="monthly") == "M"  # text compares ignoring case
    assert ev('"P-" & portfolio_id', portfolio_id="GBP") == "P-GBP"
    assert ev("1 + 2 * 3 - -1") == "8"
    assert ev("MAX(a, b)", a="2026-01-31", b="2025-12-31") == "2026-01-31"


@pytest.mark.parametrize("text,msg", [
    ("PRIOR_PERIODEND(as_of, 'monthly')", "did you mean PRIOR_PERIOD_END"),
    ("TODAY()", "no function TODAY"),                      # deliberately absent: re-runs must be reproducible
    ("__import__('os')", "no function __import__"),        # never evaluated as code
    ("EOMONTH(as_of)", "takes 2 arguments; 1 given"),
    ("EOMONTH(as_of, -1", "expected '\\)'"),
    ("", "empty"),
    ("as_of +", "expected a value"),
    ("as_of $ 1", "can't read"),
])
def test_formula_errors_are_plain(text, msg):
    with pytest.raises(fx.FormulaError, match=msg):
        fx.parse(text).evaluate({"as_of": "2026-09-30"})


def test_unknown_names_suggest_the_right_one():
    with pytest.raises(fx.FormulaError, match="did you mean as_of"):
        fx.parse("EOMONTH(as_off, -1)").evaluate({"as_of": "2026-09-30"})


# ------------------------------------------------------------------ definitions and order
SPEC = """
params:
  portfolio_id: {input: text, example: GBP}
  as_of: {input: date, example: 2026-09-30}
  frequency: {input: [monthly, quarterly, annual], example: monthly}
  start_date: {formula: "PRIOR_PERIOD_END(as_of, frequency)"}
  benchmark_id:
    lookup: {table: portfolio_benchmarks, match: {portfolio_id: portfolio_id}, in_force_on: lookup_date, column: benchmark_id}
  lookup_date: {formula: "as_of"}                    # a formula feeding a lookup
  benchmark_label: {formula: 'CONCAT(benchmark_id, " from ", start_date)'}   # a lookup feeding a formula
fields:
  period.end: {param: as_of}
  trades: {query: "SELECT * FROM transactions WHERE portfolio_id = :portfolio_id AND date > :start_date"}
"""


def _src():
    return {"workbook": DuckDBSource(WB)}


def test_dependency_order_mixes_lookups_and_formulas():
    names = order(define(json_free(SPEC)))
    assert names.index("lookup_date") < names.index("benchmark_id") < names.index("benchmark_label")
    assert names.index("start_date") < names.index("benchmark_label")


def json_free(text: str) -> dict:
    import yaml

    return yaml.safe_load(text)


def test_resolve_with_trace():
    values, trace = resolve_params(SPEC, {"as_of": "2026-09-30", "frequency": "Quarterly"}, _src())
    assert values["start_date"].isoformat() == "2026-06-30"
    assert values["frequency"] == "quarterly"  # a choice is matched ignoring case, kept as defined
    assert values["benchmark_label"] == "BM-BAL-7030 from 2026-06-30"
    t = {e["name"]: e for e in trace}
    assert (t["as_of"]["kind"], t["as_of"]["origin"]) == ("configured", "run")
    assert (t["portfolio_id"]["origin"], t["portfolio_id"]["value"]) == ("example", "GBP")  # the run didn't give one
    assert (t["benchmark_id"]["kind"], t["benchmark_id"]["depends"]) == ("looked_up", ["portfolio_id", "lookup_date"])
    assert t["start_date"] == {**t["start_date"], "kind": "computed", "how": "PRIOR_PERIOD_END(as_of, frequency)",
                               "value": "2026-06-30", "depends": ["as_of", "frequency"], "status": "ok"}


@pytest.mark.parametrize("as_of,portfolio,want", [
    ("2026-06-30", "GBP", "BM-BAL-6040"),   # last day of the old benchmark
    ("2026-07-01", "GBP", "BM-BAL-7030"),   # first day of the new one
    ("2030-01-01", "GBP", "BM-BAL-7030"),   # blank valid_to: still in force
    ("2026-09-30", "GGP", "BM-GROWTH"),
])
def test_benchmark_is_the_one_in_force_on_the_report_date(as_of, portfolio, want):
    values, _ = resolve_params(SPEC, {"as_of": as_of, "portfolio_id": portfolio}, _src())
    assert values["benchmark_id"] == want


def test_lookup_finding_nothing_or_too_much():
    with pytest.raises(ParamError, match="benchmark_id: the lookup found nothing for portfolio_id = NOPE"):
        resolve_params(SPEC, {"portfolio_id": "NOPE"}, _src())
    with pytest.raises(ParamError, match="found nothing"):
        resolve_params(SPEC, {"as_of": "2019-12-31"}, _src())  # before GBP had a benchmark
    blank = SPEC.replace("column: benchmark_id}", "column: benchmark_id}\n    on_missing: default\n    default: BM-NONE")
    assert resolve_params(blank, {"portfolio_id": "NOPE"}, _src())[0]["benchmark_id"] == "BM-NONE"
    overlap = SPEC.replace("in_force_on: lookup_date, ", "")  # no date: GBP has two benchmark rows
    with pytest.raises(ParamError, match="found 2 rows.*overlap"):
        resolve_params(overlap, {}, _src())


def test_dry_run_reports_problems_and_carries_on():
    values, trace = resolve_params(SPEC, {"portfolio_id": "NOPE"}, _src(), strict=False)
    t = {e["name"]: e for e in trace}
    assert t["benchmark_id"]["status"] == "error"
    assert t["benchmark_label"]["status"] == "skipped" and "benchmark_id" in t["benchmark_label"]["error"]
    assert values["start_date"].isoformat() == "2026-08-31"  # what doesn't depend on it still resolves


def test_the_run_sets_inputs_only():
    with pytest.raises(ParamError, match="start_date: is computed by its rule; the run can't set it"):
        resolve_params(SPEC, {"start_date": "2026-01-01"}, _src())
    with pytest.raises(ParamError, match="frequency must be one of monthly, quarterly, annual"):
        resolve_params(SPEC, {"frequency": "weekly"}, _src())
    with pytest.raises(ParamError, match="as_of must be a date"):
        resolve_params(SPEC, {"as_of": "30/09/2026"}, _src())
    no_example = SPEC.replace("as_of: {input: date, example: 2026-09-30}", "as_of: {input: date}")
    with pytest.raises(ParamError, match="as_of: no value: the run must supply it"):
        resolve_params(no_example, {}, _src())


def test_loops_and_unknown_names_are_named():
    loop = "params:\n  a: {formula: b + 1}\n  b: {formula: c + 1}\n  c: {formula: a + 1}\n"
    with pytest.raises(ParamError, match="loop: a → b → c → a"):
        resolve_params(loop, {})
    typo = "params:\n  as_of: {input: date, example: 2026-09-30}\n  s: {formula: 'EOMONTH(as_off, -1)'}\n"
    with pytest.raises(ParamError, match="uses as_off, which isn't a parameter \\(did you mean as_of\\?\\)"):
        resolve_params(typo, {})


def test_table_lookups_cannot_inject_sql():
    with pytest.raises(ParamError, match="plain name"):
        table_sql({"table": 'x"; DROP TABLE y; --', "match": {"a": "a"}, "column": "c"})
    sql, reads = table_sql({"table": "t", "match": {"id": "pid"}, "in_force_on": "d", "column": "v"})
    assert sql == 'SELECT "v" FROM "t" WHERE "id" = :pid AND "valid_from" <= :d AND ("valid_to" IS NULL OR :d <= "valid_to")'
    assert reads == ["pid", "d"]


def test_api_lookups_use_the_platforms_connection():
    spec = "params:\n  pid: GBP\n  bm: {lookup: {api: benchmarks, with: {portfolio: pid}}}\n"
    seen = {}

    def benchmarks(lk, args):
        seen.update(args)
        return "BM-FROM-API"

    assert resolve_params(spec, {}, {}, apis={"benchmarks": benchmarks})[0]["bm"] == "BM-FROM-API"
    assert seen == {"portfolio": "GBP"}
    with pytest.raises(ParamError, match="need the 'benchmarks' connection"):
        resolve_params(spec, {})


def test_bare_values_still_work():
    """Bindings from before the parameter step: `params: {portfolio_id: GBP}`, and names the run adds."""
    values, trace = resolve_params("params:\n  portfolio_id: GBP\n", {"client_id": "X"})
    assert values == {"client_id": "X", "portfolio_id": "GBP"}
    assert {e["name"]: e["origin"] for e in trace} == {"client_id": "run", "portfolio_id": "example"}


# ------------------------------------------------------------------ where parameters go
def test_flow_shows_sql_and_report_use():
    f = {p["name"]: p for p in flow(SAMPLE_BINDINGS)["params"]}
    assert f["as_of"]["used_by"]["report"] == ["period.end"] and "transactions" in f["as_of"]["used_by"]["sql"]
    assert f["as_of"]["used_by"]["params"] == ["start_date", "ytd_start", "benchmark_id"]
    assert f["start_date"]["used_by"] == {"sql": ["transactions"], "report": [], "params": []}
    assert f["benchmark_id"]["used_by"]["sql"] == ["performance_chart", "returns"]
    assert f["portfolio_id"]["kind"] == "configured" and len(f["portfolio_id"]["used_by"]["sql"]) > 10


def test_flow_problems():
    spec = "params:\n  a: {input: text, example: x}\n  unused: {formula: '1'}\nfields:\n  t: {query: 'SELECT :b'}\n  r: {param: nope}\n"
    probs = flow(spec)["problems"]
    assert any(p["level"] == "error" and ":b, but no parameter b" in p["message"] for p in probs)
    assert any(p["level"] == "error" and "nope, which isn't defined" in p["message"] for p in probs)
    assert {p["where"] for p in probs if p["level"] == "info"} == {"a", "unused"}


# ------------------------------------------------------------------ runs and the API
def test_a_run_resolves_parameters_before_the_sql():
    trace: list = []
    payload, _ = resolve_bindings(SAMPLE_BINDINGS, WB, {"portfolio_id": "GBP"}, trace=trace)
    assert payload["period"]["end"] == "2026-09-30" and len(payload["transactions"]) > 2 and payload["returns"]
    assert {e["name"] for e in trace} >= {"as_of", "start_date", "benchmark_id"}
    # a monthly report only shows the last month's transactions: start_date moves, the SQL follows
    monthly, _ = resolve_bindings(SAMPLE_BINDINGS, WB, {"portfolio_id": "GBP", "frequency": "monthly"})
    assert 0 < len(monthly["transactions"]) < len(payload["transactions"])
    assert all(r["date"] > "2026-08-31" for r in monthly["transactions"] if r.get("date"))


def test_dry_run_endpoint():
    r = c.post("/api/params/resolve", data={"bindings": SAMPLE_BINDINGS, "params": json.dumps({"as_of": "2026-06-30"})},
               files={"data": ("d.xlsx", WB)}).json()
    t = {e["name"]: e for e in r["params"]}
    assert r["ok"] and t["benchmark_id"]["value"] == "BM-BAL-6040" and t["start_date"]["value"] == "2026-03-31"
    assert t["as_of"]["used_by"]["report"] == ["period.end"]
    bad = c.post("/api/params/resolve", data={"bindings": SAMPLE_BINDINGS, "params": json.dumps({"frequency": "weekly"})},
                 files={"data": ("d.xlsx", WB)}).json()
    assert not bad["ok"] and {e["name"]: e["status"] for e in bad["params"]}["start_date"] == "skipped"


def test_functions_endpoint_lists_every_function():
    r = c.get("/api/params/functions").json()
    names = {f["name"] for f in r["functions"]}
    assert {"PRIOR_PERIOD_END", "EOMONTH", "EDATE", "IF"} <= names and "TODAY" not in names
    assert all(f["example"] and f["result"] and f["doc"] for f in r["functions"])
