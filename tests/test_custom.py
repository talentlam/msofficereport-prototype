"""A custom report: our cover, contents and disclosures around the pages one client asked for."""
import base64
import io
import json

import pytest
import yaml
from fastapi.testclient import TestClient
from pptx import Presentation

from otpl import connect as K
from otpl import estate as E
from otpl import inventory as I
from otpl import qa
from otpl import sample_requests as Q
from otpl import shared as S
from otpl.api import app
from otpl.models import Manifest

http = TestClient(app)


def ours(slug, title):
    return {"report": slug, "page": next(p["id"] for p in I.pages(slug) if p["title"] == title)}


def theirs(kind, index, client, use=None):
    """A page of a client's file, its guesses confirmed (or every part set to `use`)."""
    page = http.post("/api/requests/insert", data={"into": "custom", "page": index, "title": Q.R[kind]["slides"][index - 1]["t"]}, files={"template": ("s.pptx", Q.build(kind))})
    assert page.status_code == 200, page.text
    page = page.json()
    for p in page["parts"]:
        link = K.suggested(p, page["title"], E.sources(E.client(client))) if not use and p["slot"] else None
        p.update(use=use or (link and "data"), link=link and {k: v for k, v in link.items() if k != "guess"})
    return page


def assemble(pages, name="Investment committee pack", client="GBP", status=200):
    r = http.post("/api/requests/assemble", data={"name": name, "client": client}, files={"pages": ("pages.json", json.dumps(pages))})
    assert r.status_code == status, r.text
    return r.json()


def deck_for(r, client):
    c, m = E.client(client), Manifest.model_validate(r["manifest"])
    data = E.data_for(c, r["bindings"], base64.b64decode(r["data_b64"]))
    return S.render_with(S.Pages(doc=http.get("/api/shared").json()["doc"], on="2026-12-31", client=c, data=E.insert_data), base64.b64decode(r["template_b64"]), m, data)


def words(deck):
    out = []
    for s in Presentation(io.BytesIO(deck)).slides:
        t = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame]
        t += [c.text for sh in s.shapes if sh.has_table for row in sh.table.rows for c in row.cells]
        out.append(" | ".join(t))
    return out


def test_our_pages_and_theirs_between_our_cover_contents_and_disclosures():
    kind = "B equity plus sustainability"
    r = assemble([theirs(kind, 3, "GBP"), ours("quarterly-investment-report", "Fund comparison"), theirs(kind, 1, "GBP"), ours("quarterly-investment-report", "Portfolio summary")])
    assert r["todo"] == [] and r["empty"] == []
    assert set(yaml.safe_load(r["bindings"])["fields"]) >= {s["id"] for s in r["manifest"]["slots"]} - {"toc", "disclosures"}
    deck, rep, *_ = deck_for(r, "GBP")
    assert rep.ok and not [f for f in rep.findings if f.level in ("error", "warning")]
    assert not [f for f in qa.structural_check(deck) if getattr(f, "level", "error") == "error"]
    w = words(deck)
    assert "INVESTMENT COMMITTEE PACK" in w[0] and "Northwind Family Office" in w[0]
    assert [t for t in ("Ten largest positions", "Fund comparison", "Sector allocation", "Portfolio summary") if t in w[1]] and w[1].index("Ten largest") < w[1].index("Fund comparison") < w[1].index("Sector allocation")
    assert "Contoso Technology" in w[2] and "Investment committee pack" in w[2]  # our data, and this report's own footer
    assert "Past performance" in w[-1]
    assert [s["section"] for s in r["manifest"]["slides"]][2] == "Ten largest positions"


def test_the_example_data_is_what_the_report_shows_for_them():
    r = assemble([theirs("B equity plus sustainability", 3, "GGP"), ours("quarterly-investment-report", "Portfolio summary")], client="GGP")
    data = E.data_for(E.client("GGP"), r["bindings"], I.workbook())
    assert r["payload"] == json.loads(json.dumps(data, default=str)) and data["client"]["name"] == "Woodgrove Foundation"


def test_a_part_without_data_holds_the_deck_back_and_names_what_is_missing():
    page = theirs("D private markets, mostly new", 1, "GGP")
    assert page["parts"][0]["link"] is None
    r = assemble([page, ours("quarterly-investment-report", "Market commentary")], client="GGP")
    assert r["todo"] == ["commitments_and_capital_calls"] and r["todo"][0] not in r["payload"] and r["todo"][0] not in yaml.safe_load(r["bindings"])["fields"]
    _, rep, *_ = deck_for(r, "GGP")
    assert not rep.ok and any("commitments_and_capital_calls" in f.message for f in rep.findings)
    tried = http.post("/api/shared/try", data={"client": "GGP", "on": "2027-04-01", "manifest": json.dumps(r["manifest"]), "payload": json.dumps(r["payload"]), "bindings": r["bindings"]},
                      files={"template": ("t.pptx", base64.b64decode(r["template_b64"])), "data": ("d.xlsx", base64.b64decode(r["data_b64"]))}).json()
    assert not tried["ok"] and tried["problems"] == ["There is no data for commitments and capital calls"]  # in words, and once
    page["parts"][0]["use"] = "stays"
    r = assemble([page], client="GGP")
    deck, rep, *_ = deck_for(r, "GGP")
    assert r["todo"] == [] and rep.ok and "Growth Fund II" in words(deck)[2]


def test_a_client_without_the_data_is_told_which_parts():
    r = assemble([ours("quarterly-investment-report", "Fund comparison"), ours("accounting-pack", "Statement of net assets")], client="FCT")
    assert r["empty"] and set(r["empty"]) <= {"fund_comparison", "net_assets"} and not set(r["empty"]) & set(r["payload"])


def test_a_part_never_takes_the_name_of_our_own_data():
    page = theirs("B equity plus sustainability", 3, "GBP")
    page["title"] = "Holdings"  # our own table goes by this name
    r = assemble([page, ours("quarterly-investment-report", "Top 10 holdings")])
    ids = [s["id"] for s in r["manifest"]["slots"]]
    assert "holdings_2" in ids and "holdings" in ids and len(ids) == len(set(ids))
    rules = yaml.safe_load(r["bindings"])["fields"]
    assert rules["holdings"] == E.report_rules()["fields"]["holdings"] and rules["holdings_2"] != rules["holdings"]


def test_the_same_page_twice_shows_the_same_data():
    page = ours("quarterly-investment-report", "Fund comparison")
    r = assemble([page, page])
    deck, rep, *_ = deck_for(r, "GBP")
    assert rep.ok and sum("Fabrikam Global Equity" in w for w in words(deck)) == 2


def test_what_cannot_be_made_is_said():
    picture = theirs("B equity plus sustainability", 1, "GBP")
    picture["parts"][0].update(slot=None, use=None, link=None, name="Picture")
    assert "stays as it is or comes off" in assemble([picture], status=400)["detail"]
    page = theirs("B equity plus sustainability", 1, "GBP")
    page["parts"][0]["link"]["source"] = "table:nope"
    assert "nope" in assemble([page], status=400)["detail"]
    assert "at least one page" in assemble([], status=400)["detail"]
    assert "name" in assemble([ours("quarterly-investment-report", "Fund comparison")], name=" ", status=400)["detail"]
    cover = next(p["id"] for p in I.pages("accounting-pack") if p["fixed"] == "cover")
    assemble([{"report": "accounting-pack", "page": cover}], status=400)
    assemble([{"report": "nope", "page": 1}], status=400)


@pytest.mark.parametrize("kind,client", [(k, r["client"]) for k, r in Q.R.items()])
def test_every_sample_can_be_made_a_custom_report(kind, client):
    pages = [theirs(kind, i + 1, client, use="stays") for i in range(len(Q.R[kind]["slides"]))]
    deck, rep, *_ = deck_for(assemble(pages, client="GBP"), "GBP")
    assert rep.ok, [f.message for f in rep.findings]
    assert len(Presentation(io.BytesIO(deck)).slides) == len(pages) + 3


def test_the_suggestion_lists_the_pages_in_the_clients_order():
    key = {p["title"]: k for k, p in __import__("otpl.compare", fromlist=["x"]).our_pages().items()}
    ch = [{"slide": 4, "use": "ours", "key": key["Sector weights"]}, {"slide": 1, "use": "theirs"}, {"slide": 2, "use": "ours", "key": key["Sector weights"]}, {"slide": 3, "use": "out"}]
    pages = http.post("/api/requests/suggest", json={"choices": ch}).json()["pages"]
    assert [(p["slide"], bool(p["report"])) for p in pages] == [(1, False), (2, True)] and pages[0]["page"] == 1
    assert pages[1]["page"] == next(p["id"] for p in I.pages(pages[1]["report"]) if p["title"] == "Sector weights")


def test_a_custom_report_without_a_sample_can_use_every_page_of_ours():
    ours_ = http.get("/api/requests/pages").json()["ours"]
    assert len({p["key"] for p in ours_}) == len(ours_) > 20
    got = http.post("/api/requests/suggest", json={"choices": [{"slide": k, "use": "ours", "key": p["key"]} for k, p in enumerate(ours_)]}).json()["pages"]
    r = assemble([{"report": p["report"], "page": p["page"]} for p in got])
    deck, rep, *_ = deck_for(r, "GBP")
    assert r["todo"] == [] and r["empty"] == [] and rep.ok, [f.message for f in rep.findings if f.level == "error"]
    assert not [f for f in qa.structural_check(deck) if getattr(f, "level", "error") == "error"]
