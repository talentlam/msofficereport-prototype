"""Data catalog: data model columns -> report fields (SQL lineage or recorded sources) -> templates -> components."""
from fastapi.testclient import TestClient

from otpl.analyze import analyze
from otpl.api import app
from otpl.catalog import build, field_uses
from otpl.lineage import field_sources, sql_sources
from otpl.sample import SAMPLE_BINDINGS, build_template, sample_manifest


def test_sql_lineage_follows_aliases_expressions_unions_and_ctes():
    assert sql_sources("SELECT h.security, SUM(h.mv) AS market_value FROM holdings h WHERE h.pid = :pid GROUP BY 1") == {
        "security": ["holdings.security"], "market_value": ["holdings.mv"]}
    assert sql_sources("WITH x AS (SELECT a AS aa, b FROM t1) SELECT aa, b * 2 AS bb FROM x") == {"aa": ["t1.a"], "bb": ["t1.b"]}
    assert sql_sources("WITH f AS (SELECT * FROM funds) SELECT fund FROM f") == {"fund": ["funds.fund"]}
    u = sql_sources("SELECT a AS v FROM t1 UNION ALL SELECT SUM(b) FROM t2")
    assert u == {"v": ["t1.a", "t2.b"]}
    assert sql_sources("not sql at all ((") == {}


def test_field_sources_from_the_sample_rules():
    fs = field_sources(sample_manifest(), SAMPLE_BINDINGS)
    assert fs["holdings[].market_value"] == ["holdings.market_value"]
    assert fs["client.name"] == ["portfolios.client"]  # a row binding supplies the group's fields
    assert fs["allocation[].difference"] == ["allocation.weight", "allocation.target"]  # an expression
    assert "funds.duration" in fs["fund_comparison"]


def test_uses_say_where_and_how_a_field_is_used():
    m, a = sample_manifest(), analyze(build_template(), "x")
    uses = field_uses(m, a, "transactions[].amount")
    hows = {(u["slide"], u["how"], u["level"]) for u in uses}
    assert (4, "table column", "breaking") in hows and (4, "highlighting rule", "visual") in hows
    cond = field_uses(m, a, "transactions")
    assert any(u["how"] == "slide condition" and u["level"] == "structure" for u in cond)
    tok = field_uses(m, a, "client.name")
    assert tok and all(u["how"] == "placeholder" for u in tok) and tok[0]["slide"] == 1


def test_catalog_answers_what_a_column_change_touches_across_the_library():
    c = TestClient(app)
    m = sample_manifest()
    # a second template in the library with a recorded source (no SQL rules stored there)
    d = m.model_dump(mode="json")
    d["fields"] = {"holdings[].market_value": {"source": ["holdings.market_value"]}}
    r = c.post("/api/templates", data={"name": "Holdings pack", "manifest": __import__("json").dumps(d)},
               files={"template": ("t.pptx", build_template())})
    assert r.status_code == 201, r.text
    cat = c.post("/api/catalog", json={"manifest": m.model_dump(mode="json"), "analysis": analyze(build_template(), "x"),
                                       "bindings": SAMPLE_BINDINGS, "name": "Quarterly"}).json()
    assert cat["note"] is None
    p = next(s for s in cat["sources"] if s["key"] == "holdings.market_value")
    statuses = {(u["name"], u["status"]) for u in p["used_by"]}
    assert ("Quarterly", "open in the editor") in statuses and ("Holdings pack", "draft") in statuses
    assert p["level"] == "breaking" and "holdings[].market_value" in p["fields"]
    assert "activity.count" in cat["unmapped"]  # no rule and nothing recorded: listed so people can fill it in
    csv = c.post("/api/catalog?format=csv", json={"manifest": m.model_dump(mode="json"), "bindings": SAMPLE_BINDINGS}).text
    assert csv.splitlines()[0].startswith("data model column,report field") and "holdings.market_value" in csv


def test_build_without_sources_still_lists_fields():
    cat = build([{"template": "t", "version": 1, "status": "draft", "manifest": sample_manifest()}])
    assert cat["sources"] == [] and any(f["key"] == "holdings[].market_value" for f in cat["fields"])
