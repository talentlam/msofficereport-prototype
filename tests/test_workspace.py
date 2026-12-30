"""Two workspaces on one data store, decks to practise with, and matching an uploaded report to the store by its figures."""
import io
import json

import pytest
import yaml
from fastapi.testclient import TestClient
from pptx import Presentation

from otpl import datastore, estate as E, practice, qa, report_match as R, workspace
from otpl.analyze import analyze
from otpl.api import app
from otpl.engine import render
from otpl.models import Manifest

api = TestClient(app)
MINE = {"X-Workspace": "mine"}


def _words(deck: bytes) -> str:
    out = []
    for s in Presentation(io.BytesIO(deck)).slides:
        for sh in s.shapes:
            if sh.has_text_frame:
                out.append(sh.text_frame.text)
            elif getattr(sh, "has_table", False) and sh.has_table:
                out += [c.text for r in sh.table.rows for c in r.cells]
    return " | ".join(out)


@pytest.fixture(scope="module")
def matched():
    """Each practice deck, analysed and matched as an upload in one's own workspace is."""
    out = {}
    with workspace.use("mine"):
        for d in practice.DECKS:
            deck = practice.build(d["id"])
            m = Manifest.model_validate(analyze(deck, d["id"])["manifest"])
            out[d["id"]] = (deck, m, R.match(deck, m))
    return out


def test_ones_own_workspace_has_clients_and_nothing_else():
    inv = api.get("/api/demo/inventory", headers=MINE).json()
    assert inv["reports"] == [] and len(inv["clients"]) == 5 and all(c["new"] for c in inv["clients"])
    assert api.get("/api/clients", headers=MINE).json()["total"] == 5 and api.get("/api/clients").json()["total"] == 5003
    assert api.get("/api/clients/GBP", headers=MINE).json()["reports"] == [] and api.get("/api/clients/GBP").json()["reports"]
    assert api.get("/api/clients/C0009", headers=MINE).status_code == 404
    s = api.get("/api/shared", headers=MINE).json()
    assert s["doc"] == {"pages": []} and s["saved"] is False
    assert api.get("/api/shared").json()["doc"]["pages"] and api.get("/api/shared/starter", headers=MINE).json()["doc"]["pages"]
    assert api.post("/api/reports/usage", json={}, headers=MINE).json()["reports"] == []
    assert api.get("/api/estate?workspace=mine").json()["reports"] == []  # a link can say it too
    # a change there starts from nothing and is handed back, never kept with the demo's
    r = api.post("/api/shared/change", headers=MINE, json={"op": {"op": "new_page", "kind": "disclosure", "name": "Ours", "text": "x", "effective": "2027-04-01", "note": "n", "audience": {}}, "on": "2026-12-30"}).json()
    assert [p["name"] for p in r["doc"]["pages"]] == ["Ours"] and "Ours" not in str(api.get("/api/shared").json()["doc"])


def test_the_demo_firm_has_clients_with_few_and_many_reports_standard_and_custom():
    use = {r["slug"]: r for r in api.post("/api/reports/usage", json={}).json()["reports"]}
    assert sum(r["kind"] == "custom" for r in use.values()) == 4 and use["wealth-review"]["clients"] == 1 and use["treasury-board-pack"]["clients"] == 2
    assert {len(c["reports"]) for c in E.clients()} >= {0, 1, 2, 3, 4, 5}
    some = api.get("/api/clients/examples").json()["items"]
    assert {(x["standard"] > 0, x["custom"] > 0) for x in some} == {(True, True), (True, False), (False, False)}
    # a report put together for one client isn't offered to others
    assert "wealth-review" not in [x["slug"] for x in api.get("/api/demo/recommend/CPF").json()["items"]]


def test_both_workspaces_read_the_same_data_store():
    here, there = (api.get("/api/store", headers=h).json() for h in (MINE, {}))
    assert here == there and {"portfolios", "holdings", "cash"} <= {t["name"] for t in here["tables"]}
    assert all(t["about"] for t in here["tables"])
    assert api.get("/api/store/file").content == datastore.file()
    assert set(yaml.safe_load(api.get("/api/store/start").json()["bindings"])["fields"]) == {"portfolio", "client", "period.end", "benchmark.name"}


def test_a_practice_deck_looks_like_a_finished_report_and_nothing_else():
    assert [d["id"] for d in api.get("/api/practice").json()["decks"]] == [d["id"] for d in practice.DECKS]
    for d in practice.DECKS:
        deck = api.get(f"/api/practice/{d['id']}").content
        assert not qa.structural_check(deck) and "{{" not in _words(deck)
        assert not [sh.name for s in Presentation(io.BytesIO(deck)).slides for sh in s.shapes if sh.name.startswith(("slot:", "kpi", "cover"))]
    own = api.get("/api/demo/reports/fund-review/deck")
    assert own.status_code == 200 and "Fund%20review" in own.headers["content-disposition"] and "{{" not in _words(own.content)
    assert api.get("/api/practice/nope").status_code == 404 and api.get("/api/demo/reports/nope/deck").status_code == 404


def test_every_part_is_recognised_by_its_figures(matched):
    _, _, r = matched["wealth-review"]
    assert r["client"]["id"] == "GBP" and r["found"] and r["contents"]["slide"] == 1
    assert len(r["parts"]) == 6 and all(p["how"] == "figures" for p in r["parts"])
    top = next(p for p in r["parts"] if p["title"] == "Top 10 holdings")
    assert top["link"]["source"] == "field:holdings" and top["link"]["columns"]["holding"] == "security"
    said = {v["typed"]: v["token"] for v in r["values"]}
    assert said["Northwind Family Office"] == "{{client.name}}" and said["$24,350,000"].startswith("{{summary.market_value|") and "period.end" in said["September 30, 2026"]
    assert {t["slot"] for t in r["texts"]} == {"market_commentary", "outlook"}
    assert "Contents" not in r["sections"].values()
    assert matched["treasury-board-pack"][2]["client"]["id"] == "LIT-07"  # one of ten portfolios


def test_other_headings_dont_matter_and_what_isnt_there_is_said(matched):
    _, _, r = matched["bond-review"]
    how = {(p["title"], p["kind"]): p for p in r["parts"]}
    assert how["Funding level", "table"]["how"] is None and how["Funding level", "table"]["link"] is None
    assert how["Ten largest positions", "table"]["link"]["first"] == 10 and how["Ten largest positions", "table"]["link"]["columns"]["borrower"] == "issuer"
    assert how["How safe are the issuers?", "table"]["link"]["total"] == ["worth", "of_fund"]
    assert not [v for v in r["values"] if v["slide"] == 6]  # nothing on the funding page is mistaken for ours
    # another client's figures: nothing is claimed to be the same
    deck, m, _ = matched["wealth-review"]
    wrong = R.match(deck, m, "GGP")
    assert not [p for p in wrong["parts"] if p["how"] == "figures" and "holdings" in p["link"]["source"]]


@pytest.mark.parametrize("deck_id, other", [("wealth-review", "GGP"), ("treasury-board-pack", "LIT-06")])
def test_a_connected_report_repeats_what_was_typed_and_fills_for_another_client(matched, deck_id, other):
    deck, m, r = matched[deck_id]
    with workspace.use("mine"):
        got = R.apply(deck, m, datastore.starting_rules(), r, r["client"]["id"])
        out, rep = render(got["template"], Manifest.model_validate(got["manifest"]), got["payload"])
        assert rep.ok and not qa.structural_check(out)
        was, now = _words(deck), _words(out)
        assert [x for x in was.split(" | ") if x and len(x) < 80] == [x for x in now.split(" | ") if x and len(x) < 80]  # every figure and heading, in order; the texts are compared below
        flat = lambda t: " ".join(t.replace("-", " ").replace("•", " ").split())  # noqa: E731
        assert all(flat(x)[:60] in flat(now) for x in was.split(" | ") if len(x) >= 80)
        c = E.find(other)
        theirs, rep = render(got["template"], Manifest.model_validate(got["manifest"]), E.fill(yaml.safe_load(got["bindings"]), E.run_params(c)))
        assert rep.ok and r["values"][0]["typed"] not in _words(theirs)


def test_what_stays_or_comes_off_needs_no_data(matched):
    deck, m, r = matched["bond-review"]
    parts = [{**p, "part": {**p["part"], "use": "off" if p["how"] is None else "data"}} for p in r["parts"]]
    send = {**r, "parts": parts}
    files = {"template": ("a.pptx", deck), "accepted": ("a.json", json.dumps(send).encode())}
    got = api.post("/api/store/apply", headers=MINE, files=files, data={"manifest": m.model_dump_json(), "client": "LIT-01"}).json()
    assert "table_s7" not in [s["id"] for s in got["manifest"]["slots"]] and len(got["payload"]["table_s5"]) == 10
    stays = [{**p, "part": {**p["part"], "use": "stays"}} for p in r["parts"] if p["how"] is None]
    got = api.post("/api/store/apply", headers=MINE, files={"template": ("a.pptx", deck), "accepted": ("a.json", json.dumps({"parts": stays}).encode())}, data={"manifest": m.model_dump_json(), "client": "LIT-01"}).json()
    assert "table_s7" not in [s["id"] for s in got["manifest"]["slots"]] and got["manifest"]["static_shapes"]


def test_nobodys_name_in_it_means_asking():
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6])
    buf = io.BytesIO()
    prs.save(buf)
    r = R.match(buf.getvalue(), Manifest.model_validate(analyze(buf.getvalue(), "x")["manifest"]))
    assert r["client"] is None and r["parts"] == [] and r["values"] == []


def test_a_link_into_a_workspace_survives_the_way_in():
    assert api.get("/?workspace=demo", follow_redirects=False).headers["location"] == "/index.html?workspace=demo"
    assert api.get("/", follow_redirects=False).headers["location"] == "/index.html"
