"""The placeholder popover knows where a field's value comes from without a round trip: the app fetches the bindings
index once (POST /api/bindings/fields) and looks fields up in the browser (web/src/fieldLookup.ts). These tests pin
the rule on the server side; tests/data/field_lookup_cases.json is shared with web/tests/fieldLookup.test.ts so the
browser's copy of the rule can't drift from this one."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from otpl.api import app
from otpl.bindings_edit import binding_for, binding_index, lookup
from otpl.sample import SAMPLE_BINDINGS

CASES = json.loads((Path(__file__).parent / "data" / "field_lookup_cases.json").read_text())
c = TestClient(app)


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda k: k["path"])
def test_shared_cases_hold_on_the_server(case):
    assert binding_for(CASES["bindings"], case["path"]) == case["want"]
    assert lookup(binding_index(CASES["bindings"]), case["path"]) == case["want"]


def test_the_index_endpoint_is_what_the_browser_looks_up():
    got = c.post("/api/bindings/fields", json={"bindings": CASES["bindings"]}).json()["fields"]
    assert got == CASES["index"]


def test_one_index_answers_what_asking_per_field_would():
    idx = c.post("/api/bindings/fields", json={"bindings": SAMPLE_BINDINGS}).json()["fields"]
    assert idx, "the sample has bindings"
    paths = {p for f in idx for p in (f, f"{f}.x", f.rsplit(".", 1)[0])} | {"client.name", "nothing.here"}
    for p in sorted(paths):
        per_field = c.post("/api/bindings/field", json={"bindings": SAMPLE_BINDINGS, "path": p}).json()["binding"]
        assert lookup(idx, p) == per_field, p


def test_bad_or_empty_bindings():
    assert c.post("/api/bindings/fields", json={"bindings": ""}).json() == {"fields": {}}
    assert c.post("/api/bindings/fields", json={"bindings": "- just\n- a list"}).status_code == 400
