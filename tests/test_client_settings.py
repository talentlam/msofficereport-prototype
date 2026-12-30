"""A client's settings decide what their reports show (otpl/client_settings.py, choose_from in otpl/params.py)."""
import json

import pytest
from fastapi.testclient import TestClient

from otpl import estate as E
from otpl.api import app
from otpl.client_settings import board, difference
from otpl.params import ParamError, resolve_params
from otpl.sample import SAMPLE_BINDINGS, sample_data_workbook
from otpl.data import DuckDBSource

QUARTERLY, ACTIVITY = "quarterly-investment-report", "activity-statement"
api = TestClient(app)


def _pages(b, slug):
    return {p["title"]: p for p in next(r for r in b["reports"] if r["slug"] == slug)["pages"]}


def _with(cid, **settings):
    return {**E.client(cid), "settings": settings}


def test_a_looked_up_value_can_be_chosen_only_where_its_rule_offers_a_choice():
    src = {"workbook": DuckDBSource(sample_data_workbook())}
    values, trace = resolve_params(SAMPLE_BINDINGS, {"portfolio_id": "GBP", "benchmark_id": "BM-GROWTH"}, src, strict=False)
    b = next(t for t in trace if t["name"] == "benchmark_id")
    assert values["benchmark_name"] == "Global Growth Index"  # what hangs off it follows
    assert b["origin"] == "chosen" and b["set_by"] == "client" and {o["value"] for o in b["options"]} == {"BM-BAL-6040", "BM-BAL-7030", "BM-GROWTH"}
    with pytest.raises(ParamError):
        resolve_params(SAMPLE_BINDINGS, {"portfolio_id": "GBP", "start_date": "2026-01-01"}, src)


def test_each_client_starts_from_what_is_on_record():
    got = {cid: {s["name"]: s["shown"] for s in board(E.client(cid), [QUARTERLY])["settings"]} for cid in ("GBP", "GGP", "FCT")}
    assert got["GBP"]["benchmark_id"] == "Balanced 70/30 Index" and got["GGP"]["benchmark_id"] == "Global Growth Index"
    assert got["FCT"]["benchmark_id"] == ""  # none set up yet
    assert got["GBP"]["portfolio_id"] != got["GGP"]["portfolio_id"]


def test_a_change_reaches_only_the_pages_that_use_it():
    was, now = board(E.client("GBP"), [QUARTERLY, ACTIVITY]), board(_with("GBP", benchmark_id="BM-GROWTH"), [QUARTERLY, ACTIVITY])
    assert not any(p["changes"] for r in was["reports"] for p in r["pages"])
    changed = {t: p for t, p in _pages(now, QUARTERLY).items() if p["changes"]}
    assert list(changed) == ["Performance"] and "benchmark_id" in changed["Performance"]["uses"]
    assert {"part": "benchmark name", "how": "Global Growth Index, was Balanced 70/30 Index"} in changed["Performance"]["changes"]
    assert not any(p["changes"] for p in _pages(now, ACTIVITY).values())


def test_how_often_is_set_per_report():
    b = board(_with("GBP", **{f"{ACTIVITY}:frequency": "quarterly"}), [QUARTERLY, ACTIVITY])
    s = {x["key"]: x for r in b["reports"] for x in r["settings"]}
    assert s[f"{ACTIVITY}:frequency"]["record"] == "monthly" and s[f"{ACTIVITY}:frequency"]["value"] == "quarterly"
    assert s[f"{ACTIVITY}:frequency"]["leads_to"] == [{"label": "Period starts after", "value": "30 June 2026"}]
    assert "rows, was" in _pages(b, ACTIVITY)["Transactions"]["changes"][0]["how"]
    assert not _pages(b, QUARTERLY)["Transactions"]["changes"]


def test_figures_we_hold_for_one_benchmark_only_are_said_to_stay():
    stays = {t: p["stays"] for t, p in _pages(board(_with("GBP", benchmark_id="BM-GROWTH"), ["equity-pack"]), "equity-pack").items() if p["stays"]}
    assert "Sector weights" in stays and set(map(tuple, stays.values())) == {("Benchmark",)}


def test_changes_are_against_what_the_client_has_today():
    kept = {"benchmark_id": "BM-GROWTH"}
    same = board(_with("GBP", **kept), [QUARTERLY], kept)
    assert not any(p["changes"] for p in _pages(same, QUARTERLY).values())
    s = next(x for x in same["settings"] if x["name"] == "benchmark_id")
    assert s["shown"] == "Global Growth Index" and s["record_shown"] == "Balanced 70/30 Index"


def test_choosing_the_missing_benchmark_completes_the_report():
    from otpl.inventory import recommend

    ready = lambda s: next(x for x in recommend("FCT", s)["items"] if x["slug"] == "performance-review")["verdict"]
    assert ready({}) != "ready" and ready({"benchmark_id": "BM-BAL-6040"}) == "ready"


def test_difference_in_words():
    assert difference([{"a": 1}], [{"a": 1}]) is None
    assert difference([{"a": 1}], []) == "no data" and difference(None, "x") == "filled in"
    assert difference([{"a": 1}, {"a": 2}], [{"a": 1}, {"a": 3}]) == "1 figure"
    assert difference([{"a": 1}], [{"a": 1}, {"a": 2}]) == "2 rows, was 1"


def test_the_deck_and_the_data_follow_the_settings():
    pick = json.dumps({"benchmark_id": "BM-GROWTH"})
    data = lambda **q: api.get("/api/clients/GBP/data", params={"report": QUARTERLY, **q}).json()["data"]
    assert data()["benchmark"]["name"] == "Balanced 70/30 Index" and data(settings=pick)["benchmark"]["name"] == "Global Growth Index"
    c = E.client("GBP")
    r = api.post("/api/shared/try?files=false", data={"report": QUARTERLY, "on": "2026-10-01", "client": json.dumps({**c, "settings": json.loads(pick)}), "before_client": json.dumps(c)}).json()
    assert r["ok"], r["problems"]
    assert [x["title"] for x in r["changed"]] == ["Performance"]


def test_settings_endpoint():
    r = api.post("/api/clients/GBP/settings", json={"reports": [QUARTERLY], "settings": {"benchmark_id": "BM-BAL-6040"}})
    assert r.status_code == 200 and next(s for s in r.json()["settings"] if s["name"] == "benchmark_id")["shown"] == "Balanced 60/40 Index"
    assert api.post("/api/clients/NOPE/settings", json={"reports": [QUARTERLY]}).status_code == 404
    assert api.post("/api/clients/GBP/settings", json={"reports": ["nope"]}).status_code == 404
    assert api.get("/api/clients/GBP/data", params={"settings": "["}).status_code == 400
