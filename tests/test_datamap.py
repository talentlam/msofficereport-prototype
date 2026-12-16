"""Data map: rules -> output per field, one bad rule doesn't hide the others."""
import io
import json

from fastapi.testclient import TestClient
from pptx import Presentation

from otpl.api import app
from otpl.bindings_edit import set_field
from otpl.datamap import data_map
from otpl.sample import SAMPLE_BINDINGS, build_template, sample_data_workbook, sample_manifest
from otpl.template_edit import edit_template

T = build_template("v1")
M = sample_manifest(T)
WB = sample_data_workbook()


def _row(dm, path):
    return next(r for r in dm["fields"] if r["path"] == path)


def test_every_field_has_its_rule_and_output():
    dm = data_map(M, SAMPLE_BINDINGS, WB, {"portfolio_id": "GBP"})
    name = _row(dm, "client.name")
    assert name["rule"]["field"] == "client" and name["rule"]["column"] == "name" and name["status"] == "ok" and name["output"]
    alloc = _row(dm, "allocation")
    assert alloc["rule"]["kind"] == "sql" and alloc["output"]["rows"] >= 2 and "asset_class" in alloc["output"]["columns"]
    assert _row(dm, "performance_chart")["output"]["series"]
    assert dm["counts"]["sql"] + dm["counts"]["param"] == len(dm["fields"]) and not dm["errors"]
    assert _row(dm, "period.end")["rule"]["kind"] == "param" and _row(dm, "period.end")["output"] == "2026-09-30"
    assert dm["params"]["portfolio_id"] == "GBP"


def test_bad_rule_fixed_value_and_typed_fields():
    b = set_field(SAMPLE_BINDINGS, "outlook", {"query": "SELECT nope FROM missing_table"})
    b = set_field(b, "disclosures", {"value": "Fixed disclosures text."})
    b = set_field(b, "market_commentary", None)
    dm = data_map(M, b, WB, {}, {"market_commentary": "typed by hand"})
    assert _row(dm, "outlook")["status"] == "error" and "missing_table" in _row(dm, "outlook")["error"]
    assert _row(dm, "client.name")["status"] == "ok"  # the others still ran
    d = _row(dm, "disclosures")
    assert d["rule"] == {"field": "disclosures", "kind": "value", "exact": True, "value": "Fixed disclosures text."}
    assert d["output"] == "Fixed disclosures text."
    mc = _row(dm, "market_commentary")
    assert mc["rule"] is None and mc["status"] == "typed" and dm["payload"]["market_commentary"] == "typed by hand"
    assert dm["counts"] == {"sql": len(dm["fields"]) - 4, "value": 1, "param": 2, "template": 0, "typed": 1}


def test_unused_rules_and_missing_typed():
    b = set_field(SAMPLE_BINDINGS, "extra.thing", {"query": "SELECT 1"})
    b = set_field(b, "client", None)
    dm = data_map(M, b, WB, {}, {})
    assert [u["field"] for u in dm["unused"]] == ["extra.thing"]
    assert _row(dm, "client.name")["status"] == "missing"


def test_api_datamap():
    r = TestClient(app).post("/api/datamap", files={"data": ("d.xlsx", WB)},
                             data={"manifest": M.model_dump_json(), "bindings": SAMPLE_BINDINGS, "params": json.dumps({"portfolio_id": "GGP"})})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["params"]["portfolio_id"] == "GGP" and body["payload"]["client"]["name"]


def test_set_format_keeps_default_and_updates_column_formats():
    from otpl.analyze import analyze

    data = edit_template(T, [{"op": "set_format", "path": ".market_value", "format": "number:1", "shapes": [[258, 15]]}])
    a = analyze(data, "x", M)
    alloc = next(s for s in a["manifest"]["slots"] if s["id"] == "allocation")
    assert alloc["column_formats"]["market_value"] == "number:1"
    texts = [p["text"] for s in a["slides"] for sh in s["shapes"] if sh["slot_id"] == "allocation" for p in sh["paragraphs"]]
    assert "{{.market_value|number:1}}" in texts
    holdings = [p["text"] for s in a["slides"] for sh in s["shapes"] if sh["slot_id"] == "holdings" for p in sh["paragraphs"]]
    assert "{{.market_value|currency}}" in holdings  # other tables untouched
    client = next(sh.shape_id for sh in Presentation(io.BytesIO(T)).slides.get(256).shapes if sh.name == "cover_client")
    d = edit_template(T, [{"op": "replace_text", "slide_id": 256, "shape_id": client, "find": "{{client.name}}", "replace": "{{client.name|default:n/a}}"}])
    d = edit_template(d, [{"op": "set_format", "path": "client.name", "format": "upper"}])
    assert "{{client.name|upper|default:n/a}}" in str([p["text"] for s in analyze(d)["slides"] for sh in s["shapes"] for p in sh["paragraphs"]])
