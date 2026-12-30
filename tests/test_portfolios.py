"""One client with many portfolios: each gets its own reports, and a deck of its own (otpl/portfolios.py, otpl/client_decks.py)."""
import base64
import io
import json
import zipfile

import pytest
import yaml
from fastapi.testclient import TestClient
from pptx import Presentation

from otpl import estate as E, inventory as I, qa, shared as S
from otpl.api import app
from otpl.batch import batch_render
from otpl.models import Manifest
from otpl.portfolios import as_report, decks_of, empty_pages, for_portfolio, getting, portfolios

DAY = "2026-12-28"
FI, CASH, REG = "fixed-income-pack", "cash-pack", "regulatory-pack"
api = TestClient(app)


def usual() -> dict:
    return {p["id"]: {"reports": [s for s, kinds in I.SUITS.items() if p["kind"] in kinds]} for p in E.client("LIT")["portfolios"]}


@pytest.fixture(scope="module")
def grid():
    r = api.post("/api/clients/LIT/portfolios", json={"reports": [FI, CASH, REG], "on": DAY})
    assert r.status_code == 200, r.text
    return r.json()


def _words(deck: bytes) -> str:
    return " ".join(sh.text_frame.text for s in Presentation(io.BytesIO(deck)).slides for sh in s.shapes if sh.has_text_frame)


def test_a_client_is_seen_for_one_portfolio():
    c = {**E.client("LIT"), "reports": [FI], "settings": {f"{FI}:frequency": "monthly"}, "off": {FI: [1]}, "inserts": {FI: [{"id": "x"}, {"id": "y"}]},
         "each": {"LIT-02": {"reports": [REG], "settings": {"benchmark_id": "BM-BOND"}, "off": {FI: [2]}, "without": {FI: ["x"]}}}}
    two, one = for_portfolio(c, "LIT-02"), for_portfolio(c, "LIT-01")
    assert two["reports"] == [REG] and two["holds"] == ["Bonds", "Derivatives"] and two["off"] == {FI: [1, 2]} and two["inserts"] == {FI: [{"id": "y"}]}
    assert E.run_params(two, FI) == {"portfolio_id": "LIT-02", "frequency": "monthly", "benchmark_id": "BM-BOND"}
    assert one["reports"] == [FI] and one["off"] == {FI: [1]}  # nothing said about it: what the client gets
    assert [p["id"] for p in getting(c, REG)] == ["LIT-02"] and len(decks_of(c)) == 10
    assert portfolios(E.client("GBP")) == [] and decks_of(E.client("GBP")) == [E.client("GBP")]
    assert [x["portfolio"]["id"] for x in decks_of(as_report(c, "new", FI)) if x["reports"]] == [p["id"] for p in c["portfolios"] if p["id"] != "LIT-02"]
    assert [x["portfolio"]["id"] for x in decks_of(as_report(c, "new", None, ["LIT-09"]))] == ["LIT-09"]
    with pytest.raises(KeyError):
        for_portfolio(c, "GBP")


def test_an_id_finds_the_client_or_the_portfolio():
    assert E.find("LIT-06")["portfolio"]["name"] == "Operating Cash" and E.find("LIT-06")["id"] == "LIT" and E.find("nope") is None
    assert E.find("LIT-06", {"LIT": {"region": "UK"}})["region"] == "UK"
    whole = api.get("/api/clients/LIT-06").json()
    assert whole["portfolio"]["id"] == "LIT-06" and len(whole["portfolios"]) == 10  # their own record, and which one was asked for
    a, b = (api.get(f"/api/clients/{p}/data?report={CASH}").json()["data"] for p in ("LIT-06", "LIT-07"))
    assert a["client"]["name"] == b["client"]["name"] == "Litware Insurance Group" and a["cash_summary"]["balance"] != b["cash_summary"]["balance"]


def test_the_grid_says_what_is_usual_ready_and_missing(grid):
    cells = grid["cells"]
    assert cells["LIT-01"][FI]["usual"] and cells["LIT-01"][FI]["ready"] and not cells["LIT-01"][CASH]["usual"]
    assert all(cells["LIT-06"][s]["usual"] and cells["LIT-06"][s]["ready"] for s in (CASH, REG))
    unset, = cells["LIT-04"][FI]["missing"]
    assert unset["title"] == "Performance" and unset["fix"][0] == "benchmark" and unset["choice"] is None
    new, = cells["LIT-05"][FI]["missing"]  # opened this quarter
    assert new["all"] and new["fix"] == ["performance", "returns"] and not cells["LIT-05"][FI]["ready"]
    assert "Derivatives" in cells["LIT-08"][CASH]["disclosures"] and "Derivatives" not in cells["LIT-06"][CASH]["disclosures"]
    assert api.post("/api/clients/GBP/portfolios", json={"reports": [FI]}).status_code == 400
    assert api.post("/api/clients/LIT/portfolios", json={"reports": ["nope"]}).status_code == 404


def test_a_choice_is_one_portfolios_only(grid):
    page = grid["cells"]["LIT-05"][FI]["missing"][0]["page"]
    each = {"LIT-05": {"off": {FI: [page]}}, "LIT-04": {"settings": {"benchmark_id": "BM-BOND"}}}
    got = api.post("/api/clients/LIT/portfolios", json={"reports": [FI], "client": {"each": each}, "on": DAY}).json()["cells"]
    assert got["LIT-05"][FI]["ready"] and got["LIT-05"][FI]["missing"][0]["choice"] == "out" and got["LIT-05"][FI]["off"] == ["Performance"]
    assert got["LIT-04"][FI]["ready"] and not got["LIT-04"][FI]["missing"] and got["LIT-01"][FI]["off"] == []
    # a page with nothing on it can't go "as it is"
    fine = api.post("/api/clients/LIT/portfolios", json={"reports": [FI], "client": {"each": {"LIT-05": {"fine": {FI: [page]}}}}}).json()["cells"]
    assert not fine["LIT-05"][FI]["ready"]


def test_all_the_decks_are_made_and_the_incomplete_ones_held_back():
    r = api.post("/api/clients/LIT/decks", json={"reports": [FI, CASH], "client": {"each": usual()}, "on": DAY}).json()
    decks = {(d["portfolio"], d["report"]): d for d in r["decks"]}
    assert len(decks) == 8 and sorted(p for (p, _), d in decks.items() if not d["ok"]) == ["LIT-04", "LIT-05"]
    assert decks["LIT-04", FI]["problems"] == ["Performance: no benchmark is set up"] and decks["LIT-04", FI]["file"] is None
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(r["zip_b64"])))
    assert sorted(z.namelist()) == sorted([d["file"] for d in r["decks"] if d["ok"]] + ["decks.json"])
    one, two = z.read(decks["LIT-06", CASH]["file"]), z.read(decks["LIT-08", CASH]["file"])
    assert "Operating Cash" in _words(one) and "Prepared for Litware Insurance Group" in _words(one)
    assert "Derivatives" in _words(two) and "Derivatives" not in _words(one)
    assert not qa.structural_check(one) and not qa.structural_check(two)
    assert api.post("/api/clients/LIT/decks", json={"reports": [FI], "client": {"each": {p: {"reports": []} for p in usual()}}}).status_code == 400


def test_a_release_counts_decks_and_tests_one_of_each_kind():
    m = I.report(FI)["manifest"]
    details = {"LIT": {"reports": [FI, CASH, REG], "each": usual()}}
    i = api.post("/api/shared/impact", json={"report": FI, "manifest": m, "details": details, "on": DAY}).json()
    assert i["clients"] == 1 and i["decks"] == 5 and sum(g["decks"] for g in i["groups"]) == 5
    assert {g["decks"] for g in i["groups"]} == {4, 1}  # the one with derivatives has a disclosure more
    who = i["groups"][0]["sample"][0]
    assert who == {"id": "LIT-01", "name": "Litware Insurance Group · Life Fund Bonds", "client": "Litware Insurance Group"}
    t = api.post("/api/shared/try", data={"client": who["id"], "report": FI, "on": DAY}).json()
    assert t["ok"] and t["client"]["name"] == who["name"]
    some = api.post("/api/shared/impact", json={"manifest": m, "audience": {"clients": ["LIT"], "portfolios": {"LIT": ["LIT-01", "LIT-03"]}}, "on": DAY}).json()
    assert some["decks"] == 2 and api.post("/api/shared/impact", json={"manifest": m, "audience": {"clients": ["LIT"]}, "on": DAY}).json()["decks"] == 10
    got = api.post("/api/reports/clients", json={"report": REG, "details": details}).json()
    before = api.post("/api/reports/clients", json={"report": REG}).json()["total"]
    litware = next(x for x in api.post("/api/reports/clients", json={"report": REG, "details": details, "q": "LIT"}).json()["items"] if x["id"] == "LIT")
    assert got["total"] == before + 1 and len(litware["portfolios"]) == 4
    # a disclosure that depends on what is invested in reaches the client through the portfolio that has it
    reach = api.post("/api/shared/reach", json={"details": {"LIT": {"reports": [CASH], "each": {p: {"reports": [CASH] if p == "LIT-08" else []} for p in usual()}}}, "on": DAY}).json()["pages"]
    before = api.post("/api/shared/reach", json={"on": DAY}).json()["pages"]
    assert reach["derivatives"]["clients"] == before["derivatives"]["clients"] + 1


def test_a_production_run_knows_whose_portfolio_it_is_and_never_sends_an_empty_page():
    r = I.report(FI)
    m = Manifest.model_validate(r["manifest"])
    from otpl.api_shared import pages_for

    details = {"LIT": {"reports": [FI], "each": {**usual(), "LIT-04": {"settings": {"benchmark_id": "BM-BOND"}}}}}
    pages = pages_for(m, {"doc": E.demo_doc(DAY), "on": DAY, "report": FI, "details": details})
    z, runs = batch_render(r["template"], m, I.bindings(FI), I.workbook(), "portfolio_id", ["LIT-02", "LIT-04", "LIT-05"], validate_ooxml=False, pages=pages)
    assert [x["ok"] for x in runs] == [True, True, False]
    assert "there is no data for the page 'Performance'" in runs[2]["errors"]
    names = zipfile.ZipFile(io.BytesIO(z)).namelist()
    assert any(n.startswith("failed/") and "LIT-05" in n for n in names) and "Litware" in _words(zipfile.ZipFile(io.BytesIO(z)).read(next(n for n in names if "LIT-02" in n)))


def test_a_page_counts_as_empty_only_when_nothing_on_it_is_filled():
    m = Manifest.model_validate(I.report(FI)["manifest"])
    data = E.data_for(E.find("LIT-01"), slug=FI)
    assert empty_pages(m, data) == []  # the disclosures are not in the data: the shared pages fill them
    bare = {**data, "returns": []}
    assert "Performance" not in empty_pages(m, bare) and "Performance" in empty_pages(m, {**bare, "performance_chart": []})


def test_new_reports_have_their_data_connected():
    for slug in (CASH, REG):
        rules = yaml.safe_load(I.bindings(slug))["fields"]
        m = Manifest.model_validate(I.report(slug)["manifest"])
        assert {s.id for s in m.slots if s.type != "toc" and s.id != "disclosures"} <= set(rules)
    json.dumps(I.inventory())
    assert S.topics(Manifest.model_validate(I.report(CASH)["manifest"])) == []


def test_a_sample_for_a_client_with_portfolios_doesnt_claim_the_data_is_there():
    from otpl import compare as C

    key = next(p["key"] for p in C.public_pages() if p["title"] == "Performance")
    got = C.suggest([{"slide": 0, "use": "ours", "key": key}], "LIT")
    assert got["missing_data"] is None and got["portfolios"] == 10
    assert C.suggest([{"slide": 0, "use": "ours", "key": key}], "GBP")["missing_data"] == []


def test_a_column_called_kind_keeps_its_words():
    from otpl.flat import canon_rows
    from otpl.models import TableSlot

    slot = TableSlot.model_construct(columns=["kind", "balance"], fields=[], repeat_columns=None, row_types={"detail": None})
    assert canon_rows(slot, [{"KIND": "Treasury bill", "ROW_TYPE": "DETAIL"}]) == [{"kind": "Treasury bill", "row_type": "detail"}]
