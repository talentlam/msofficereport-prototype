"""The demo report inventory: reports are recommended to a client by how much of them the client's data fills."""
from fastapi.testclient import TestClient

from otpl.api import app
from otpl import inventory as I


def test_recommendations_follow_the_clients_data():
    fct = {x["slug"]: x for x in I.recommend("FCT")["items"]}
    assert fct["activity-statement"]["verdict"] == "ready"  # the trust has transactions
    snap = fct["portfolio-snapshot"]["readiness"]
    assert snap["percent"] < 100 and {g["field"] for g in snap["gaps"]} == {"holdings", "holdings_chart"}
    assert all("holdings" in g["tables"] for g in snap["gaps"])
    perf = fct["performance-review"]
    assert any("benchmark" in g["why"] for g in perf["readiness"]["gaps"])
    assert any("foundation" in r for r in perf["reasons"])  # Woodgrove, also a foundation, gets it
    assert all(x["verdict"] == "ready" for x in I.recommend("GBP")["items"])
    # every field says where it comes from; a gap caused by the missing benchmark is fixed in the client settings
    needs = {n["field"]: n for n in perf["readiness"]["needs"]}
    assert needs["client.name"]["ok"] and needs["client.name"]["sources"] == ["portfolios"]
    assert needs["returns"]["sources"] == ["returns"] and needs["returns"]["fix"] == ["client settings"]
    assert needs["performance_chart"]["fix"] == ["client settings"]
    cpf = I.recommend("CPF")["items"]
    assert cpf[0]["readiness"]["percent"] >= cpf[-1]["readiness"]["percent"]


def test_inventory_endpoints():
    c = TestClient(app)
    inv = c.get("/api/demo/inventory").json()
    assert len(inv["reports"]) == 12 and sum(r["pack"] for r in inv["reports"]) == 6 and {x["id"] for x in inv["clients"]} == {"GBP", "GGP", "CPF", "FCT", "LIT"}
    snap = next(r for r in inv["reports"] if r["slug"] == "portfolio-snapshot")
    assert snap["slides"][0] == "Portfolio Snapshot" and "Top 10 holdings" in snap["slides"]
    assert c.get("/api/demo/recommend/FCT").json()["client"]["client"] == "Fabrikam Charitable Trust"
    assert c.get("/api/demo/recommend/NOPE").status_code == 404
    r = c.get("/api/demo/report/activity-statement").json()
    assert r["files"]["template"] and r["manifest"]["template"] == "activity-statement" and "params:" in r["bindings"]
    assert r["payload"] and r["files"]["data"]
    assert c.get("/api/demo/report/nope").status_code == 404
