"""A client on a standard report with some of its pages switched off: they stay on the report, and only the pages go."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation

from otpl import estate as E
from otpl import inventory as I
from otpl import shared as S
from otpl.api import app
from otpl.models import Manifest

QIR, ON = "quarterly-investment-report", "2027-04-01"
FUNDS, COMMENTARY, TERMS = 263, 264, 265
http = TestClient(app)


@pytest.fixture(scope="module")
def report():
    r = I.report(QIR)
    return r["template"], Manifest.model_validate(r["manifest"])


def deck(report, off, client="GBP", drop=()):
    tpl, m = report
    c = {**E.client(client), "off": {QIR: off}}
    data = {k: v for k, v in E.data_for(c).items() if k not in drop}
    out, rep = S.render_with(S.Pages(doc=E.demo_doc("2027-01-01"), on=ON, client=c, report=QIR), tpl, m, data, validate_ooxml=True)
    texts = [" ".join(s.text_frame.text for s in sl.shapes if s.has_text_frame) for sl in Presentation(io.BytesIO(out)).slides]
    return texts, rep


def test_the_page_its_contents_line_and_its_data_all_go(report):
    full, _ = deck(report, [])
    texts, rep = deck(report, [FUNDS], drop=["fund_comparison"])  # its data is missing: nobody asks for it
    assert rep.ok, rep.findings
    gone = [t for t in full if "Fund comparison" in t and "Contents" not in t]
    assert len(gone) == 2 and len(texts) == len(full) - len(gone)  # its long table continues on a second slide
    assert not any("Fund comparison" in t for t in texts)
    assert [f.message for f in rep.findings if f.code == "pages_off"] == ["left out for Northwind Family Office: Fund comparison"]


def test_a_disclosure_about_a_page_goes_with_the_page_and_impact_agrees(report):
    tpl, m = report
    c = {**E.client("GBP"), "off": {QIR: [COMMENTARY]}}
    pages = S.Pages(doc=E.demo_doc("2027-01-01"), on=ON, client=c, report=QIR)
    S.render_with(pages, tpl, m, E.data_for(c))
    got = [d["name"] for d in pages.used["disclosures"]]
    assert "Commentary and outlook" not in got and "Past performance" in got
    im = S.impact(pages.doc, [{"slug": QIR, "name": "Q", "kind": "standard", "manifest": m}], [{**c, "reports": [QIR]}], ON, same_words=True)
    assert im["groups"][0]["pages"] == got


def test_cover_contents_and_disclosures_cannot_be_switched_off(report):
    assert S.fixed_pages(report[1]) == {256: "cover", 257: "contents", TERMS: "disclosures"}
    assert S.pages_off({"off": {QIR: [256, 257, TERMS, 99999, FUNDS]}}, QIR, report[1]) == (FUNDS,)


def test_a_report_with_every_page_off_is_not_sent(report):
    texts, rep = deck(report, [p["id"] for p in I.pages(QIR)])
    assert not rep.ok and any("every page" in f.message for f in rep.findings)


def test_the_choice_is_per_report_and_leaves_other_clients_alone(report):
    c = {**E.client("GBP"), "off": {"portfolio-snapshot": [FUNDS]}}
    assert S.pages_off(c, QIR, report[1]) == () and S.pages_off(E.client("GGP"), QIR, report[1]) == ()


def test_a_release_says_who_has_pages_off_and_tests_them_apart():
    got = http.post("/api/shared/impact", json={"report": QIR, "on": ON}).json()
    assert got["clients"] + got["cannot_tell"]["count"] == 5000  # switched-off pages never take a client off the report
    assert got["off"] == {"clients": 40, "pages": {str(COMMENTARY): 26, str(FUNDS): 14}}
    assert sum(g["clients"] for g in got["groups"] if g["off"]) == 40
    mine = http.post("/api/shared/impact", json={"report": QIR, "on": ON, "details": {"GBP": {"off": {QIR: [260]}}}}).json()
    assert mine["off"]["clients"] == 41


def test_a_page_added_to_the_standard_report_reaches_them_too(report):
    tpl, m = report
    fewer = S.leave_out(tpl, m, [262])[1]  # the report before "Funds by asset class" was added
    c = {"off": {QIR: [FUNDS]}}
    assert S.pages_off(c, QIR, fewer) == S.pages_off(c, QIR, m) == (FUNDS,)
    assert 262 in {s.slide_id for s in S.without(m, S.pages_off(c, QIR, m)).slides}


def test_who_gets_a_report_can_be_narrowed_to_those_with_pages_off():
    ask = lambda **kw: http.post("/api/reports/clients", json={"report": QIR, **kw}).json()  # noqa: E731
    assert ask()["with_off"] == 40
    some = ask(off=True)
    assert some["matching"] == 40 and some["total"] == 5000 and all(c["off"][QIR] for c in some["items"])


def test_trying_a_report_leaves_the_pages_out_of_both_decks():
    c = {**E.client("GBP"), "off": {QIR: [FUNDS]}}
    got = http.post("/api/shared/try", data={"client": json.dumps(c), "report": QIR, "on": ON}).json()
    assert got["ok"] and got["slides"] == got["slides_before"] and got["changed"] == []
    full = http.post("/api/shared/try", data={"client": "GBP", "report": QIR, "on": ON}).json()
    assert got["slides"] == full["slides"] - 2  # the fund comparison and its second slide


def test_a_report_of_their_own_started_from_a_standard_one_keeps_the_pages_off():
    m = I.report(QIR)["manifest"]
    body = {"manifest": m, "audience": {"clients": ["GBP"]}, "on": ON, "details": {"GBP": {"off": {QIR: [FUNDS]}}}}
    assert http.post("/api/shared/impact", json={**body, "base": QIR}).json()["off"]["clients"] == 1
    assert http.post("/api/shared/impact", json=body).json()["off"]["clients"] == 0


def test_a_run_for_many_clients_uses_the_pages_switched_off_in_the_browser(report):
    from otpl.api_shared import pages_for

    p = pages_for(report[1], {"report": QIR, "on": ON, "details": {"GBP": {"off": {QIR: [FUNDS]}}}})
    assert S.pages_off(p.for_client("GBP").client, p.report, report[1]) == (FUNDS,)
    assert S.pages_off(p.for_client("GGP").client, p.report, report[1]) == ()
