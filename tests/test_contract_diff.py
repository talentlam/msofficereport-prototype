"""Live contract diffs: what an edit in the app changes for the people who send the data."""
from fastapi.testclient import TestClient

from otpl.api import app
from otpl.contract import diff_contracts, guess_renames
from otpl.models import Manifest
from otpl.sample import sample_manifest


def _edit(m: Manifest, fn) -> Manifest:
    d = m.model_dump(mode="json")
    fn(d)
    return Manifest.model_validate(d)


def test_renaming_a_table_reads_as_one_rename():
    base = sample_manifest()
    cand = _edit(base, lambda d: next(s for s in d["slots"] if s["id"] == "holdings").update(id="top_holdings"))
    assert guess_renames(base, cand) == {"holdings": "top_holdings"}
    changes = diff_contracts(base, cand, guess_renames(base, cand))["changes"]
    assert [(c["path"], c["change"]) for c in changes] == [("holdings", "renamed")]


def test_a_new_column_is_additive_and_a_removed_one_breaking():
    base = sample_manifest()

    def add(d):
        next(s for s in d["slots"] if s["id"] == "holdings")["columns"].append("isin")
    added = diff_contracts(base, _edit(base, add))
    assert added["level"] == "additive" and added["changes"][0]["change"] == "columns_added"
    removed = diff_contracts(_edit(base, add), base)
    assert removed["level"] == "breaking" and removed["changes"][0]["change"] == "columns_removed"


def test_ambiguous_pairs_are_not_guessed():
    base = sample_manifest()
    tokens = [t for t in base.tokens if "." in t][:2]
    cand = _edit(base, lambda d: d.update(tokens=[t for t in d["tokens"] if t not in tokens] + ["x.a", "x.b"]))
    assert guess_renames(base, cand) == {}


def test_endpoint():
    base = sample_manifest()
    cand = _edit(base, lambda d: next(s for s in d["slots"] if s["id"] == "holdings").update(optional=True))
    r = TestClient(app).post("/api/contract/diff", json={"base": base.model_dump(mode="json"), "manifest": cand.model_dump(mode="json")}).json()
    assert r["renames"] == {} and r["level"] in ("none", "additive")
