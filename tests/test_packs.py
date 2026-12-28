"""The four standard packs: they render cleanly from their own SQL, and their slides can be lent to each other."""
import yaml
import pytest
from fastapi.testclient import TestClient

from otpl import estate as E, inventory as I, packs, qa, shared as S
from otpl.api import app
from otpl.contract import contract_summary
from otpl.data import resolve_bindings
from otpl.models import Manifest

DAY = "2026-12-28"


def deck(slug, cid="GBP"):
    r = I.report(slug)
    data = resolve_bindings(I.bindings(slug), I.workbook(), {"portfolio_id": cid})[0]
    pages = S.Pages(doc=E.demo_doc(DAY), on=DAY, client=E.client(cid))
    return S.render_with(pages, r["template"], Manifest.model_validate(r["manifest"]), data), data


@pytest.mark.parametrize("slug", list(packs.PACKS))
@pytest.mark.parametrize("cid", ["GBP", "GGP"])
def test_a_pack_renders_from_its_own_rules(slug, cid):
    (out, rep), _ = deck(slug, cid)
    assert rep.ok and not [f for f in rep.findings if f.level != "info"]
    assert qa.structural_check(out) == []
    assert I.readiness(slug, cid)["percent"] == 100


def test_the_statements_add_up():
    d = resolve_bindings(I.bindings("accounting-pack"), I.workbook(), {"portfolio_id": "GBP"})[0]
    for f in ("net_assets", "income_statement"):
        rows = d[f]
        total = [r for r in rows if r["row_type"] == "total"]
        assert len(total) == 1 and total[0]["amount"] == sum(r["amount"] for r in rows if r["row_type"] == "detail")
        assert total[0]["change"] == total[0]["amount"] - total[0]["previous"]
    bonds = resolve_bindings(I.bindings("fixed-income-pack"), I.workbook(), {"portfolio_id": "GBP"})[0]
    assert {round(bonds[f][-1]["weight"], 3) for f in ("bond_sectors", "credit_quality", "maturity_profile")} == {1.0}


def test_a_field_means_the_same_in_every_report():
    """A slide lent to another report brings its data along, so a field may not have other columns or SQL elsewhere."""
    seen = {}
    for r in I.REPORTS:
        m = Manifest.model_validate(I.report(r["slug"])["manifest"])
        rules = yaml.safe_load(I.bindings(r["slug"]))["fields"]
        for slot in m.slots:
            if slot.type != "table" or slot.repeat_columns or slot.id not in rules:
                continue
            first = seen.setdefault(slot.id, (r["slug"], set(slot.columns), " ".join(rules[slot.id]["query"].split())))
            assert (set(slot.columns), " ".join(rules[slot.id]["query"].split())) == first[1:], (slot.id, r["slug"], first[0])
        assert contract_summary(m)


def test_missing_data_is_reported_per_pack():
    assert I.readiness("fixed-income-pack", "CPF")["percent"] == 100  # a pension fund with bonds
    gaps = I.readiness("sustainability-pack", "FCT")["gaps"]
    assert {g["field"] for g in gaps} == {"carbon_trend", "carbon_chart"} and all(g["tables"] == ["carbon"] for g in gaps)
    r = TestClient(app).get("/api/clients/FCT/data?report=sustainability-pack").json()
    assert set(r["missing"]) == {"carbon_trend", "carbon_chart"}


def test_a_pack_opens_with_its_own_numbers_and_rules():
    r = TestClient(app).get("/api/demo/report/accounting-pack").json()
    assert r["payload"]["net_assets"] and "holdings" not in yaml.safe_load(r["bindings"])["fields"]
    assert r["slides"][2] == "Statement of net assets"


def test_a_title_about_markets_is_not_mistaken_for_a_date():
    from otpl.analyze import _DATAISH

    assert not any(_DATAISH.search(t) for t in ("What moved markets", "Market value", "Decisions made"))
    assert all(_DATAISH.search(t) for t in ("March", "Sep", "30 June", "Q3 results"))
