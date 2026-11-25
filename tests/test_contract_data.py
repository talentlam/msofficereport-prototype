from otpl.contract import diff_contracts, sample_payload, validate_payload
from otpl.data import excel_payload_template, payload_from_excel, resolve_bindings
from otpl.engine import render
from otpl.models import Manifest
from otpl.fixtures_review import SAMPLE_BINDINGS, sample_data_workbook


def test_sample_payloads_validate(m1, payload):
    assert validate_payload(m1, payload) == []
    assert validate_payload(m1, sample_payload(m1)) == []


def test_contract_diff_levels(m1):
    d = m1.model_dump()
    assert diff_contracts(m1, Manifest.model_validate(d))["level"] == "none"
    d2 = m1.model_dump()
    next(s for s in d2["slots"] if s["id"] == "sales_table")["row_types"]["highlighted"] = {"proto_row": 2}
    assert diff_contracts(m1, Manifest.model_validate(d2))["level"] == "additive"
    d3 = m1.model_dump()
    d3["slots"] = [s for s in d3["slots"] if s["id"] != "summary"]
    r = diff_contracts(m1, Manifest.model_validate(d3))
    assert r["level"] == "breaking" and r["changes"][0]["change"] == "removed"


def test_pull_mode_bindings(t1, m1):
    p, log = resolve_bindings(SAMPLE_BINDINGS, sample_data_workbook(), {"client_id": "GLOBEX"})
    assert p["client"]["name"] == "Globex Inc"
    rows = p["sales_table"]  # the flat contract: a list of rows, the columns at the top level
    assert rows[0] == {"row_type": "group0", "region": "Central"}
    assert rows[-1]["row_type"] == "total"
    assert [k for k in p["revenue_trend"][0] if k != "category"] == ["Revenue", "Target"]  # one column per series, by name
    assert validate_payload(m1, p) == []
    _, rep = render(t1, m1, p)
    assert rep.ok


def test_excel_payload_round_trip(t1, m1):
    p = payload_from_excel(excel_payload_template(m1), m1)
    assert validate_payload(m1, p) == []
    _, rep = render(t1, m1, p)
    assert rep.ok, [f.message for f in rep.findings if f.level != "info"]
