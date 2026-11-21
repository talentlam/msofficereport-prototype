"""AI settings assistant: proposals are validated before they're shown; invalid ones go back once for repair.
The model is replaced by a fake client here (no network, no key)."""
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from otpl.api import app
from otpl.assist import check, suggest
from otpl.sample import build_template, sample_manifest, sample_payload

M = sample_manifest(build_template("v1")).model_dump(mode="json")


class FakeClient:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        text = json.dumps(self.answers.pop(0))
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])


def test_valid_proposal_is_checked_and_not_applied():
    answer = {"summary": "Negative amounts turn red.", "questions": [], "changes": [
        {"explain": "Show negative amounts in red", "op": json.dumps({"op": "add_rule", "slot": "transactions",
                                                                     "rule": {"when": "amount < 0", "cell": "amount", "style": "negative"}})},
        {"explain": "Show market value in millions", "op": json.dumps({"target": "template", "op": "set_format", "path": ".market_value",
                                                                       "format": "currency", "slot": "holdings"})}]}
    fake = FakeClient([answer])
    out = suggest(M, "make negative amounts red", "transactions", sample_payload(), client=fake)
    assert [c["ok"] for c in out["changes"]] == [True, True] and [c["kind"] for c in out["changes"]] == ["manifest", "template"]
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["output_config"]["format"]["type"] == "json_schema"
    assert "transactions" in call["messages"][0]["content"] and "make negative amounts red" in call["messages"][0]["content"]


def test_invalid_ops_are_sent_back_once():
    bad = {"summary": "x", "questions": [], "changes": [
        {"explain": "Merge", "op": json.dumps({"op": "set_merge", "slot": "market_commentary", "merge": {"columns": ["a"]}})}]}
    good = {"summary": "y", "questions": [], "changes": [
        {"explain": "Merge dates", "op": json.dumps({"op": "set_merge", "slot": "transactions", "merge": {"columns": ["date"], "mode": "blank"}})}]}
    fake = FakeClient([bad, good])
    out = suggest(M, "merge the dates", None, None, client=fake)
    assert len(fake.calls) == 2 and "rejected" in fake.calls[1]["messages"][-1]["content"]
    assert out["changes"][0]["ok"] and out["summary"] == "y"


def test_check_reports_errors_per_op():
    res = check(M, [{"explain": "a", "op": "{not json"}, {"explain": "b", "op": json.dumps({"target": "template", "op": "set_format", "path": ".x", "format": "bogus"})}])
    assert not res[0]["ok"] and not res[1]["ok"] and "unknown format" in res[1]["error"]


def test_api_without_key_and_manifest_ops(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    c = TestClient(app)
    r = c.post("/api/assist", json={"manifest": M, "request": "red negatives"})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.text
    assert c.get("/api/health").json()["assistant"] is False
    r = c.post("/api/manifest/ops", json={"manifest": M, "ops": [{"op": "set", "slot": "transactions", "path": "options.min_rows_last_page", "value": 5}]})
    assert r.status_code == 200 and next(s for s in r.json()["manifest"]["slots"] if s["id"] == "transactions")["options"]["min_rows_last_page"] == 5
