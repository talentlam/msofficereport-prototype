"""Template library: versions, manifest ops, golden payloads, the regression gate, channels, pins, renders."""
import io
import json

import pytest
from fastapi.testclient import TestClient

from otpl.api import app
from otpl.manifest_ops import apply_op, apply_ops

SLUG = "monthly-client-review"


@pytest.fixture()
def client():
    return TestClient(app)


def _create(client, t1, m1):
    r = client.post("/api/templates", data={"name": "Monthly client review", "manifest": m1.model_dump_json()},
                    files={"template": ("t1.pptx", t1)})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ manifest ops (pure)
def test_ops_edit_by_slot_id_and_validate(m1):
    m = m1.model_dump(mode="json")
    m2, mig = apply_ops(m, [
        {"op": "set", "slot": "sales_table", "path": "options.min_rows_last_page", "value": 4},
        {"op": "add_rule", "slot": "sales_table", "rule": {"top": 1, "by": "revenue", "scope": "group", "style": "highlight"}},
        {"op": "set_merge", "slot": "sales_table", "merge": {"columns": ["region"]}},
        {"op": "set_style", "key": "best", "spec": {"bold": True}},
        {"op": "set", "path": "locale", "value": "en-GB"},
    ])
    t = next(s for s in m2["slots"] if s["id"] == "sales_table")
    assert t["options"]["min_rows_last_page"] == 4 and t["merge"]["columns"] == ["region"] and len(t["rules"]) == 2
    assert m2["style_map"]["best"] == {"bold": True, "fill": None, "font_color": None, "italic": None, "underline": None}
    assert m2["locale"] == "en-GB" and mig == {}
    assert m == m1.model_dump(mode="json"), "ops must not mutate their input"


def test_ops_reject_invalid_edits(m1):
    m = m1.model_dump(mode="json")
    for bad in ({"op": "set", "slot": "sales_table", "path": "options.overflow", "value": "explode"},
                {"op": "add_rule", "slot": "sales_table", "rule": {"when": "x > 1"}},
                {"op": "set", "slot": "sales_table", "path": "locator.shape_id", "value": 1},
                {"op": "set", "path": "slots", "value": []},
                {"op": "rename_slot", "from": "sales_table", "to": "Bad Name"},
                {"op": "add_rule", "slot": "summary", "rule": {"when": "x > 1", "style": "s"}},
                {"op": "nope"}):
        with pytest.raises(ValueError):
            apply_op(m, bad)
    with pytest.raises(ValueError, match="op 2"):
        apply_ops(m, [{"op": "set", "path": "locale", "value": "en-GB"}, {"op": "nope"}])


def test_rename_chain_keeps_original_name(m1):
    m = m1.model_dump(mode="json")
    m, mig = apply_op(m, {"op": "rename_slot", "from": "summary", "to": "commentary"})
    m, mig = apply_op(m, {"op": "rename_slot", "from": "commentary", "to": "narrative"}, mig)
    assert mig == {"summary": "narrative"}
    m, mig = apply_op(m, {"op": "rename_slot", "from": "narrative", "to": "summary"}, mig)
    assert mig == {}, "renaming back cancels the migration"


# ------------------------------------------------------------------ lifecycle over the API
def test_full_lifecycle(client, t1, t2, m1, payload):
    assert client.get("/api/health").json()["library"] in ("sqlite", "postgres")
    v1 = _create(client, t1, m1)
    assert v1["version"] == 1 and v1["status"] == "draft" and v1["compat"]["level"] == "initial"
    assert client.post("/api/templates", data={"name": "Monthly client review"}, files={"template": ("t.pptx", t1)}).status_code == 409

    # gate: no golden payloads, no regression
    assert client.post(f"/api/templates/{SLUG}/versions/1/publish").status_code == 409
    assert client.post(f"/api/templates/{SLUG}/versions/1/regress").status_code == 400
    assert client.put(f"/api/templates/{SLUG}/golden/acme-oct", json={"payload": payload}).status_code == 200
    reg = client.post(f"/api/templates/{SLUG}/versions/1/regress").json()
    assert reg["verdict"] == "pass" and reg["golden"] == ["acme-oct"]
    pub = client.post(f"/api/templates/{SLUG}/versions/1/publish").json()
    assert pub["status"] == "published" and pub["channels"] == ["published"]

    # published versions are frozen
    r = client.post(f"/api/templates/{SLUG}/versions/1/ops", json={"ops": [{"op": "set", "path": "locale", "value": "en-GB"}]})
    assert r.status_code == 409

    # v2: the designer's tweaked deck; settings carry over, the renamed chart becomes a migration
    r = client.post(f"/api/templates/{SLUG}/versions", data={"note": "v2 deck"}, files={"template": ("t2.pptx", t2)})
    assert r.status_code == 201, r.text
    v2 = r.json()
    assert v2["version"] == 2 and v2["parent_version"] == 1 and v2["migrations"] == {"revenue_trend": "revenue_chart"}
    assert v2["mapping"]["renamed"] == {"revenue_trend": "revenue_chart"}
    sales = next(s for s in v2["manifest"]["slots"] if s["id"] == "sales_table")
    assert sales["rules"] == next(s for s in m1.model_dump(mode="json")["slots"] if s["id"] == "sales_table")["rules"]

    # edits after a regression make it stale; publish then refuses
    reg = client.post(f"/api/templates/{SLUG}/versions/2/regress").json()
    assert reg["verdict"] == "review"
    client.post(f"/api/templates/{SLUG}/versions/2/ops", json={"ops": [{"op": "set_merge", "slot": "sales_table", "merge": {"columns": ["region"]}}]})
    v2 = client.get(f"/api/templates/{SLUG}/versions/2").json()
    assert v2["regress_stale"] and len(v2["ops"]) == 1
    r = client.post(f"/api/templates/{SLUG}/versions/2/publish", json={"approve_review": True})
    assert r.status_code == 409 and "run it again" in r.json()["detail"]
    reg = client.post(f"/api/templates/{SLUG}/versions/2/regress").json()
    assert reg["verdict"] == "review"
    r = client.post(f"/api/templates/{SLUG}/versions/2/publish")
    assert r.status_code == 409 and "approve_review" in r.json()["detail"]
    assert client.post(f"/api/templates/{SLUG}/versions/2/publish", json={"approve_review": True}).status_code == 200

    # client pin stays on v1; the channel moved to v2; the old payload (old slot name) still renders on v2
    assert client.put(f"/api/templates/{SLUG}/clients/GLOBEX", json={"version": 1}).status_code == 200
    r = client.post(f"/api/templates/{SLUG}/render", json={"payload": payload, "client": "GLOBEX"}).json()
    assert r["version"] == 1 and r["resolved_by"] == "client:GLOBEX" and r["report"]["ok"]
    r = client.post(f"/api/templates/{SLUG}/render", json={"payload": payload}).json()
    assert r["version"] == 2 and r["resolved_by"] == "channel:published" and r["report"]["ok"], r["report"]["findings"]
    assert r["report"]["ooxml_validation"]["valid"]

    # rollback, history, file download
    assert client.put(f"/api/templates/{SLUG}/channels/published", json={"version": 1}).json() == {"published": 1}
    hist = client.get(f"/api/templates/{SLUG}/renders").json()
    assert [h["version"] for h in hist] == [2, 1]
    f = client.get(f"/api/templates/{SLUG}/versions/2/file")
    assert f.status_code == 200 and f.content == t2
    t = client.get(f"/api/templates/{SLUG}").json()
    assert [v["version"] for v in t["versions"]] == [2, 1] and t["channels"] == {"published": 1}
    assert t["clients"] == [{"client_key": "GLOBEX", "channel": None, "version": 1}]


def test_failing_regression_blocks_publish(client, t1, m1, payload):
    _create(client, t1, m1)
    bad = {**payload}
    del bad["summary"]  # a required slot is missing: golden payload no longer validates
    client.put(f"/api/templates/{SLUG}/golden/broken", json={"payload": bad})
    reg = client.post(f"/api/templates/{SLUG}/versions/1/regress").json()
    assert reg["verdict"] == "fail"
    r = client.post(f"/api/templates/{SLUG}/versions/1/publish", json={"approve_review": True})
    assert r.status_code == 409 and "failed" in r.json()["detail"]


def test_manifest_only_draft_reuses_file_and_classifies_compat(client, t1, m1, payload):
    _create(client, t1, m1)
    client.put(f"/api/templates/{SLUG}/golden/acme", json={"payload": payload})
    client.post(f"/api/templates/{SLUG}/versions/1/regress")
    client.post(f"/api/templates/{SLUG}/versions/1/publish")
    v2 = client.post(f"/api/templates/{SLUG}/versions", data={"base_version": "1"}).json()
    assert v2["template_sha"] == client.get(f"/api/templates/{SLUG}/versions/1").json()["template_sha"]
    assert v2["compat"]["level"] == "none"
    v2 = client.post(f"/api/templates/{SLUG}/versions/2/ops", json={"ops": [{"op": "rename_slot", "from": "summary", "to": "commentary"}]}).json()
    assert v2["compat"]["level"] == "breaking" and v2["migrations"] == {"summary": "commentary"}
    bad = client.post(f"/api/templates/{SLUG}/versions/2/ops", json={"ops": [{"op": "set", "slot": "nope", "path": "x", "value": 1}]})
    assert bad.status_code == 400
    assert client.delete(f"/api/templates/{SLUG}/versions/2").status_code == 204
    assert client.delete(f"/api/templates/{SLUG}/versions/1").status_code == 409


def test_unknown_things_are_404(client):
    assert client.get("/api/templates/nope").status_code == 404
    assert client.get("/api/templates").json() == []


def test_library_off_without_database(client, monkeypatch):
    monkeypatch.delenv("OTPL_DATABASE_URL")
    monkeypatch.setenv("VERCEL", "1")  # hosted without DATABASE_URL / Blob
    for var in ("DATABASE_URL", "POSTGRES_URL", "BLOB_READ_WRITE_TOKEN", "BLOB_STORE_ID"):
        monkeypatch.delenv(var, raising=False)
    r = client.get("/api/templates")
    assert r.status_code == 503 and "DATABASE_URL" in r.json()["detail"]


def test_renames_in_an_edited_manifest_become_migrations(client, t1, m1, payload):
    """The UI's data dictionary renames slots in the manifest; saving it must keep old payloads working."""
    _create(client, t1, m1)
    client.put(f"/api/templates/{SLUG}/golden/acme", json={"payload": payload})
    client.post(f"/api/templates/{SLUG}/versions/1/regress")
    client.post(f"/api/templates/{SLUG}/versions/1/publish")
    m = m1.model_dump(mode="json")
    for s in m["slots"]:
        if s["id"] == "summary":
            s["id"] = "commentary"
    v2 = client.post(f"/api/templates/{SLUG}/versions", data={"base_version": "1", "manifest": json.dumps(m)}).json()
    assert v2["migrations"] == {"summary": "commentary"} and v2["compat"]["level"] == "breaking"
    for s in m["slots"]:
        if s["id"] == "commentary":
            s["id"] = "narrative"
    v2 = client.put(f"/api/templates/{SLUG}/versions/2/manifest", json={"manifest": m}).json()
    assert v2["migrations"] == {"summary": "narrative"}
    r = client.post(f"/api/templates/{SLUG}/render", json={"payload": payload, "version": 2}).json()
    assert r["report"]["ok"], r["report"]["findings"]


def test_an_identical_file_is_stored_once(client, t1, m1, monkeypatch):
    """Files are content-addressed: re-uploading the same deck writes nothing (a billed put on Blob)."""
    from otpl import objects

    puts = []
    real = objects.LocalObjects.put

    async def counting(self, key, data, content_type=""):
        puts.append(key)
        return await real(self, key, data, content_type)

    monkeypatch.setattr(objects.LocalObjects, "put", counting)
    _create(client, t1, m1)
    r = client.post(f"/api/templates/{SLUG}/versions", data={"base_version": "1"}, files={"template": ("t1.pptx", t1)})
    assert r.status_code == 201, r.text
    assert len(puts) == 1
