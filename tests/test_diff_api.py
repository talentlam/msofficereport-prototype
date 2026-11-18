import base64
import json

from fastapi.testclient import TestClient

from otpl.analyze import analyze
from otpl.api import app
from otpl.diff import regress
from otpl.models import Manifest


def test_identical_versions_pass(t1, m1, payload):
    assert regress(t1, m1, t1, m1, [payload])["verdict"] == "pass"


def test_pm_tweak_is_flagged_for_review(t1, t2, m1, payload):
    a = analyze(t2, "x", base=m1)
    assert a["mapping"]["renamed"] == {"revenue_trend": "revenue_chart"}
    m2 = Manifest.model_validate(a["manifest"])
    assert m2.slot("sales_table").row_types == m1.slot("sales_table").row_types  # settings carried over
    res = regress(t1, m1, t2, m2, [payload], a["mapping"]["renamed"])
    assert res["verdict"] == "review"
    kinds = {c["kind"] for c in res["runs"][0]["changes"]}
    assert {"row_format", "geometry"} <= kinds


def test_layout_change_gates_publish(t1, m1, payload):
    d = m1.model_dump()
    next(s for s in d["slots"] if s["id"] == "sales_table")["options"]["max_bottom_in"] = 5.0
    res = regress(t1, m1, t1, Manifest.model_validate(d), [payload])
    assert res["verdict"] == "review"
    assert any(c["kind"] == "pagination" and c["gate"] for c in res["runs"][0]["changes"])
    ack = [{"kind": c["kind"], "slot": c["slot"]} for c in res["runs"][0]["changes"]]
    assert regress(t1, m1, t1, Manifest.model_validate(d), [payload], acknowledged=ack)["verdict"] == "pass"


client = TestClient(app)


def test_api_end_to_end():
    assert client.get("/api/health").json()["ok"]
    s = client.get("/api/sample").json()
    t1 = base64.b64decode(s["files"]["template_v1"])
    a = client.post("/api/analyze", files={"template": ("deck.pptx", t1)}).json()
    assert {x["id"] for x in a["manifest"]["slots"]} >= {"sales_table", "summary"}
    c = client.post("/api/contract", json={"manifest": s["manifest"]}).json()
    assert "sales_table" in c["schema"]["properties"]
    r = client.post("/api/render", files={"template": ("t.pptx", t1)},
                    data={"manifest": json.dumps(s["manifest"]), "payload": json.dumps(s["payload"])}).json()
    assert r["report"]["ok"] and r["report"]["slides_out"] == 8
    raw = client.post("/api/render?format=pptx", files={"template": ("t.pptx", t1)},
                      data={"manifest": json.dumps(s["manifest"]), "payload": json.dumps(s["payload"])})
    assert raw.headers["X-Render-Ok"] == "true" and raw.content[:2] == b"PK"
    res = client.post("/api/resolve", files={"data": ("d.xlsx", base64.b64decode(s["files"]["data"]))},
                      data={"bindings": s["bindings"], "params": json.dumps({"client_id": "ACME"}), "manifest": json.dumps(s["manifest"])}).json()
    assert res["errors"] == []
    d = client.post("/api/diff?visual=false", files={"base_template": ("a.pptx", t1), "cand_template": ("b.pptx", base64.b64decode(s["files"]["template_v2"]))},
                    data={"base_manifest": json.dumps(s["manifest"]), "payloads": json.dumps([s["payload"]])}).json()
    assert d["verdict"] == "review" and d["mapping"]["renamed"] == {"revenue_trend": "revenue_chart"}


def test_api_rejects_bad_input():
    r = client.post("/api/render", files={"template": ("t.pptx", b"not a pptx")}, data={"manifest": "{}", "payload": "{}"})
    assert r.status_code in (400, 422)
    r = client.post("/api/contract", json={"manifest": {"slots": [{"id": "x", "type": "table"}]}})
    assert r.status_code == 422
