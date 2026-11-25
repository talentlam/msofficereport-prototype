"""Field metadata: suggested from the template, tuned by people (manifest.fields), kept through renames and re-uploads."""
from otpl.contract import SCALAR, contract_schema, validate_payload
from otpl.fieldinfo import effective, humanize, suggest
from otpl.manifest_ops import apply_ops
from otpl.models import Manifest
from otpl.sample import build_template, sample_manifest, sample_payload


def test_suggestions_cover_fields_and_columns_with_types():
    m = sample_manifest()
    s = suggest(m)
    assert s["client.name"]["type"] == "text" and s["period.end"]["type"] == "date"
    assert s["summary.market_value"]["type"] == "currency" and s["summary.qtd_return"]["type"] == "percent"
    assert s["holdings"]["type"] == "table" and isinstance(s["holdings"]["example"], list) and "weight" in s["holdings"]["example"][0]
    assert s["holdings[].weight"]["type"] == "percent" and s["holdings[].security"]["type"] == "text"
    assert s["allocation_chart"]["type"] == "chart" and not s["allocation_chart"]["description"].startswith("Allocation chart chart")
    assert humanize("summary.qtd_return") == "Summary QTD return"


def test_examples_come_from_the_data_when_given():
    m = sample_manifest()
    p = sample_payload()
    e = effective(m, p)
    assert e["client.name"]["example"] == p["client"]["name"]
    assert len(e["holdings"]["example"]) == 2  # trimmed (a flat list of rows)


def test_stored_values_win_and_suggested_is_tracked():
    m = sample_manifest().model_dump(mode="json")
    m, _ = apply_ops(m, [{"op": "set_field", "path": "client.name", "info": {"description": "Legal name of the client", "notes": "From CRM"}}])
    e = effective(Manifest.model_validate(m))["client.name"]
    assert e["description"] == "Legal name of the client" and e["notes"] == "From CRM"
    assert e["suggested"] == ["type", "example"] and "string" in e["how"]
    m, _ = apply_ops(m, [{"op": "set_field", "path": "client.name", "info": None}])
    assert "client.name" not in m["fields"]


def test_rename_slot_moves_metadata_with_its_columns():
    m = sample_manifest().model_dump(mode="json")
    m, _ = apply_ops(m, [{"op": "set_field", "path": "holdings", "info": {"notes": "top 10 by weight"}},
                         {"op": "set_field", "path": "holdings[].weight", "info": {"description": "Share of the portfolio"}},
                         {"op": "rename_slot", "from": "holdings", "to": "top_holdings"}])
    assert set(m["fields"]) == {"top_holdings", "top_holdings[].weight"}
    assert effective(Manifest.model_validate(m))["top_holdings[].weight"]["description"] == "Share of the portfolio"


def test_contract_carries_descriptions_without_changing_validation():
    m = sample_manifest()
    before = validate_payload(m, sample_payload())
    sch = contract_schema(m)
    name = sch["properties"]["client"]["properties"]["name"]
    assert name["x-otpl-type"] == "text" and "Send a string" in name["description"]
    weight = sch["properties"]["holdings"]["items"]["properties"]["weight"]  # a table: rows whose keys are the columns
    assert weight["x-otpl-type"] == "percent" and "0.123" in weight["description"]
    assert "description" not in SCALAR  # shared schema pieces are copied, not annotated in place
    assert validate_payload(m, sample_payload()) == before == []


def test_metadata_survives_placeholder_rename_and_reupload():
    from otpl.analyze import analyze
    from otpl.template_edit import edit_and_analyze

    m = sample_manifest()
    m = Manifest.model_validate({**m.model_dump(mode="json"), "fields": {"client.name": {"description": "Client's legal name"}}})
    out = edit_and_analyze(build_template(), m, [{"op": "retoken", "path": "client.name", "to": "client.legal_name"}])
    assert list(out["manifest"]["fields"]) == ["client.legal_name"]
    assert out["manifest"]["fields"]["client.legal_name"]["description"] == "Client's legal name"
    again = analyze(build_template(), "x", m)["manifest"]  # re-upload: carried over
    assert again["fields"]["client.name"]["description"] == "Client's legal name"
