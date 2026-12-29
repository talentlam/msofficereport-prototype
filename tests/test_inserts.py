"""Standard with inserts: a client on a standard report with a few pages of their own put in."""
import base64
import io
import json

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches

from otpl import estate as E
from otpl import inserts as X
from otpl import inventory as I
from otpl import qa
from otpl import sample_requests as Q
from otpl import shared as S
from otpl.api import app
from otpl.models import Manifest

ACC, ON = "accounting-pack", "2027-04-01"
http = TestClient(app)


def rep_of(slug=ACC):
    r = I.report(slug)
    return r["template"], Manifest.model_validate(r["manifest"])


def page_id(slug, title):
    return next(p["id"] for p in I.pages(slug) if p["title"] == title)


def make(**form):
    files = {"template": ("s.pptx", form.pop("file"))} if "file" in form else None
    r = http.post("/api/requests/insert", data=form, files=files)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def lent():
    return make(report="equity-pack", page=page_id("equity-pack", "Sector weights"), into=ACC)


@pytest.fixture(scope="module")
def theirs():
    sample = Q.build(Q.OFFERED["accounting"][0])
    titles = [next((s.text_frame.text for s in sl.shapes if s.has_text_frame), "") for sl in Presentation(io.BytesIO(sample)).slides]
    return make(page=titles.index("Tax lots still held"), title="Tax lots still held", file=sample, into=ACC)


def deck(inserts, off=(), slug=ACC, drop=()):
    tpl, m = rep_of(slug)
    c = {**E.client("GBP"), "off": {slug: list(off)}, "inserts": {slug: inserts}}
    data = {k: v for k, v in E.data_for(c).items() if k not in drop}
    pages = S.Pages(doc=E.demo_doc("2027-01-01"), on=ON, client=c, report=slug, data=E.insert_data)
    out, rep = S.render_with(pages, tpl, m, data, validate_ooxml=True)
    qa.structural_check(out)
    texts = [" ".join(s.text_frame.text for s in sl.shapes if s.has_text_frame) for sl in Presentation(io.BytesIO(out)).slides]
    return texts, rep, out


def where(texts, title):
    return next(i for i, t in enumerate(texts) if title in t and "Contents" not in t)


def test_our_page_goes_in_after_its_page_with_its_own_data_and_the_reports_footer(lent):
    after = page_id(ACC, "Transactions")
    texts, rep, out = deck([{**lent, "after": after}], drop=["sector_weights", "sector_weights_chart"])  # the report's own data doesn't have it
    assert rep.ok, rep.findings
    i = where(texts, "Sector weights")
    assert where(texts, "Transactions") < i < where(texts, "Realised gains")
    assert "Accounting report" in texts[i] and "Equity investment pack" not in texts[i] and f"{i + 1} / {len(texts)}" in texts[i]
    table = next(s.table for s in Presentation(io.BytesIO(out)).slides[i].shapes if s.has_table)
    assert table.cell(1, 0).text  # filled, though the report's data never sent it


def test_the_standard_pages_stay_the_standard_ones_and_contents_list_the_insert(lent):
    plain, _, a = deck([])
    texts, _, b = deck([{**lent, "after": page_id(ACC, "Transactions")}])
    i = where(texts, "Sector weights")
    assert len(texts) == len(plain) + 1
    names = lambda d, skip=None: [[s.name for s in sl.shapes] for k, sl in enumerate(Presentation(io.BytesIO(d)).slides) if k != skip]  # noqa: E731
    assert names(a) == names(b, i)
    toc = next(s for sl in Presentation(io.BytesIO(b)).slides for s in sl.shapes if "Sector weights" in (" ".join(c.text for r in s.table.rows for c in r.cells) if s.has_table else s.text_frame.text if s.has_text_frame else ""))
    assert toc is not None and "Sector weights" in http_text(b, 1)


def http_text(data, n):
    sl = Presentation(io.BytesIO(data)).slides[n]
    return " ".join([s.text_frame.text for s in sl.shapes if s.has_text_frame] + [c.text for s in sl.shapes if s.has_table for r in s.table.rows for c in r.cells])


def test_a_page_from_the_clients_file_is_held_back_until_someone_says_it_never_changes(theirs):
    assert not theirs["ready"] and [p["name"] for p in theirs["parts"]] == ["Table"]
    at = {"after": page_id(ACC, "Transactions")}
    texts, rep, _ = deck([{**theirs, **at}])
    assert where(texts, "Tax lots still held") and not rep.ok
    assert [f.code for f in rep.findings if f.level == "error"] == ["insert_typed"]
    assert deck([{**theirs, **at, "parts": [{**theirs["parts"][0], "use": "stays"}]}])[1].ok


def test_an_insert_keeps_its_place_when_the_page_before_it_is_off(lent, theirs):
    after = page_id(ACC, "Transactions")
    texts, _, _ = deck([{**lent, "after": after}, {**theirs, "after": after}], off=[after])
    assert where(texts, "Income and expenses") < where(texts, "Sector weights") < where(texts, "Tax lots still held") < where(texts, "Realised gains")


def test_when_our_page_before_it_is_removed_the_insert_comes_last_and_the_release_says_so(lent):
    texts, rep, _ = deck([{**lent, "after": 99999}])
    assert rep.ok and [f.code for f in rep.findings if f.level == "warning"] == ["insert_moved"]
    assert where(texts, "Fees and charges") < where(texts, "Sector weights") < where(texts, "Important information")


def test_a_page_with_parts_of_the_same_name_gets_its_own_and_both_are_filled():
    slug = "quarterly-investment-report"
    twin = make(report="portfolio-snapshot", page=260, into=slug)  # the same holdings page as the report already has
    texts, rep, out = deck([{**twin, "after": 261}], slug=slug)
    assert rep.ok and sum("Top 10 holdings" in t for t in texts) == 2


def test_the_disclosures_follow_what_the_insert_shows_and_the_release_agrees():
    page = make(report="quarterly-investment-report", page=264, into=ACC)  # commentary has a disclosure of its own
    tpl, m = rep_of()
    c = {**E.client("GBP"), "reports": [ACC], "inserts": {ACC: [{**page, "after": page_id(ACC, "Transactions")}]}}
    p = S.Pages(doc=E.demo_doc("2027-01-01"), on=ON, client=c, report=ACC, data=E.insert_data)
    S.render_with(p, tpl, m, E.data_for(c))
    got = [d["name"] for d in p.used["disclosures"]]
    assert "Commentary and outlook" in got
    im = S.impact(p.doc, [{"slug": ACC, "name": "A", "kind": "standard", "manifest": m}], [c, {**E.client("GGP"), "reports": [ACC]}], ON, same_words=True)
    mine = next(g for g in im["groups"] if g["inserts"])
    assert mine["pages"] == got and mine["clients"] == 1 and len(im["groups"]) == 2
    assert im["inserts"] == [{"id": "GBP", "name": c["name"], "pages": ["Market commentary"], "lost": [], "waiting": []}]


def test_a_change_to_the_report_is_tested_on_the_deck_with_its_insert(lent, theirs):
    details = {"GBP": {"reports": [ACC], "inserts": {ACC: [{**theirs, "after": 99999}]}}}
    im = http.post("/api/shared/impact", json={"report": ACC, "on": ON, "details": details}).json()
    assert im["inserts"][0]["lost"] == im["inserts"][0]["waiting"] == ["Tax lots still held"]
    assert http.post("/api/reports/clients", json={"report": ACC, "details": details, "off": True}).json()["matching"] == 1
    c = {**E.client("GBP"), "inserts": {ACC: [{**lent, "after": page_id(ACC, "Transactions")}]}}
    got = http.post("/api/shared/try", data={"client": json.dumps(c), "report": ACC, "on": ON}).json()
    plain = http.post("/api/shared/try", data={"client": "GBP", "report": ACC, "on": ON}).json()
    assert got["ok"] and got["slides"] == plain["slides"] + 1


def test_what_cannot_be_inserted_is_refused_when_it_is_added():
    ask = lambda files=None, **d: http.post("/api/requests/insert", data=d, files=files)  # noqa: E731
    assert ask(report=ACC, page=I.pages(ACC)[0]["id"]).status_code == 400  # the cover is shared
    assert ask(report="nope", page=1).status_code == 404
    prs = Presentation()  # 4:3
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(2), Inches(1)).text_frame.text = "Old size"
    buf = io.BytesIO()
    prs.save(buf)
    r = ask({"template": ("a.pptx", buf.getvalue())}, page=0, into=ACC, title="Old size")
    assert r.status_code == 400 and "another page size" in r.json()["detail"]
    with pytest.raises(X.InsertError):
        X.put_in(*rep_of(), [{"id": "x", "title": "Broken", "after": None, "deck": "!!", "manifest": {}}])


def test_a_picture_and_a_link_come_along_and_a_placeholder_keeps_its_place():
    from PIL import Image

    prs = Presentation()
    prs.slide_width, prs.slide_height = 12191695, 6858000
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Our logo page"
    pic = io.BytesIO()
    Image.new("RGB", (40, 20), "red").save(pic, "PNG")
    s.shapes.add_picture(io.BytesIO(pic.getvalue()), Inches(1), Inches(3))
    run = s.shapes.add_textbox(0, 0, Inches(2), Inches(1)).text_frame.paragraphs[0].add_run()
    run.text, run.hyperlink.address = "site", "https://example.com/"
    want = (s.shapes.title.left, s.shapes.title.top)
    buf = io.BytesIO()
    prs.save(buf)
    ins = make(page=0, title="Our logo page", file=buf.getvalue(), into=ACC)
    assert [p["kind"] for p in ins["parts"]] == ["picture"]  # the heading and the link aren't data
    _, rep, out = deck([{**ins, "after": page_id(ACC, "Transactions"), "parts": [{**ins["parts"][0], "use": "stays"}]}])
    assert rep.ok, rep.findings
    page = next(sl for sl in Presentation(io.BytesIO(out)).slides if any(sh.has_text_frame and sh.text_frame.text == "Our logo page" for sh in sl.shapes))
    kinds = {sh.shape_type: sh for sh in page.shapes}
    assert any(getattr(sh, "image", None) is not None for sh in page.shapes if sh.shape_type == 13), kinds
    title = next(sh for sh in page.shapes if sh.has_text_frame and sh.text_frame.text == "Our logo page")
    assert (title.left, title.top) == want
    assert any(r.hyperlink.address == "https://example.com/" for sh in page.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs)


def test_an_insert_is_small_enough_to_travel_with_the_client(lent, theirs):
    assert all(len(base64.b64decode(i["deck"])) < 80_000 for i in (lent, theirs))


def test_an_insert_still_waiting_holds_back_only_that_client(lent, theirs):
    after = page_id(ACC, "Transactions")
    details = {"GBP": {"reports": [ACC], "inserts": {ACC: [{**theirs, "after": after}]}}, "GGP": {"reports": [ACC], "inserts": {ACC: [{**lent, "after": after}]}}}
    im = http.post("/api/shared/impact", json={"report": ACC, "on": ON, "details": details}).json()
    assert im["clients"] == 1 and [g["sample"][0]["id"] for g in im["groups"]] == ["GGP"]
    assert {x["id"]: x["waiting"] for x in im["inserts"]} == {"GBP": ["Tax lots still held"], "GGP": []}


def test_the_comparison_says_what_to_insert_and_where():
    from otpl.compare import suggest

    use = [{"slide": 2, "use": "ours", "key": "accounting-pack/statement-of-net-assets"}, {"slide": 3, "use": "theirs"},
           {"slide": 4, "use": "ours", "key": "accounting-pack/income-and-expenses"}, {"slide": 5, "use": "ours", "key": "equity-pack/sector-weights"}, {"slide": 6, "use": "out"}]
    got = suggest(use)
    assert got["start"] == "ours" and got["report"]["slug"] == ACC
    assert got["inserts"] == [{"slide": 3, "report": None, "page": 3, "after": page_id(ACC, "Statement of net assets")},
                              {"slide": 5, "report": "equity-pack", "page": page_id("equity-pack", "Sector weights"), "after": page_id(ACC, "Income and expenses")}]
    first = suggest([{"slide": 1, "use": "theirs"}, *use[:1]])["inserts"][0]
    assert first["after"] == next(p["id"] for p in I.pages(ACC) if p["fixed"] == "contents")
    assert suggest(use[:1])["inserts"] == []


# ---------------------------------------------------------------- their page filled from our data
def connect(part, client="GBP", link=None, title="", status=200):
    r = http.post("/api/requests/connect", json={"client": client, "title": title, "part": part, "link": link})
    assert r.status_code == status, r.text
    return r.json()


def with_link(ins, link, k=0, **kw):
    parts = [{**p, "use": "data", "link": {**link, "guess": False}} if i == k else p for i, p in enumerate(ins["parts"])]
    return {**ins, "parts": parts, "after": page_id(ACC, "Transactions"), **kw}


def page_of(name, title):
    sample = Q.build(name)
    titles = [next((s.text_frame.text for s in sl.shapes if s.has_text_frame), "") for sl in Presentation(io.BytesIO(sample)).slides]
    return make(page=titles.index(title), title=title, file=sample, into=ACC)


def table_on(out, texts, title):
    return [[c.text for c in r.cells] for r in next(s.table for s in Presentation(io.BytesIO(out)).slides[where(texts, title)].shapes if s.has_table).rows]


def test_their_table_is_matched_to_ours_and_filled_every_run(theirs):
    part = theirs["parts"][0]
    got = connect(part, title=theirs["title"])
    assert got["link"]["source"] == "table:tax_lots" == got["sources"][0]["id"]
    assert got["link"]["columns"] == {"security": "security", "acquired": "bought", "quantity": "quantity", "cost": "cost", "unrealised_gain": "unrealised_gain"}
    assert got["rows"] == 8 and not got["wrong"] and got["shows"]["cost"].startswith("$")
    guess = {**theirs, "after": page_id(ACC, "Transactions"), "parts": [{**part, "use": "data", "link": got["link"]}]}
    assert [f.code for f in deck([guess])[1].findings if f.level == "error"] == ["insert_typed"]  # nobody looked at it yet
    texts, rep, out = deck([with_link(theirs, got["link"])])
    assert rep.ok, rep.findings
    rows = table_on(out, texts, "Tax lots still held")
    assert rows[0] == ["Security", "Acquired", "Quantity", "Cost", "Unrealised gain"] and len(rows) == 9
    assert "Litware" not in str(rows) or "$8k" not in str(rows)
    assert rows[1][3] == got["shows"]["cost"]


def test_a_source_someone_chooses_gets_its_columns_matched_and_blank_columns_are_a_choice(theirs):
    part = theirs["parts"][0]
    got = connect(part, link={"source": "field:realised_gains"})
    assert got["link"]["columns"]["acquired"] == "bought" and "quantity" not in got["link"]["columns"]
    half = with_link(theirs, got["link"])
    assert [f.code for f in deck([half])[1].findings if f.level == "error"] == ["insert_typed"]  # quantity isn't decided
    done = with_link(theirs, {**got["link"], "columns": {**got["link"]["columns"], "quantity": None, "unrealised_gain": None}})
    texts, rep, out = deck([done])
    rows = table_on(out, texts, "Tax lots still held")
    assert rep.ok and {r[2] for r in rows[1:]} == {""} and not any("Total" in r[0] for r in rows)


def test_a_client_without_the_data_is_held_back_and_told_why(theirs):
    link = connect(theirs["parts"][0], title=theirs["title"])["link"]
    assert connect(theirs["parts"][0], client="CPF", link=link)["rows"] == 0
    tpl, m = rep_of()
    c = {**E.client("CPF"), "region": "UK", "inserts": {ACC: [with_link(theirs, link)]}}
    rep = S.render_with(S.Pages(doc=E.demo_doc("2027-01-01"), on=ON, client=c, report=ACC, data=E.insert_data), tpl, m, E.data_for(E.client("GBP")))[1]
    assert "insert_no_data" in [f.code for f in rep.findings]


def test_only_some_rows_and_their_own_total_row():
    sample = page_of("A bond client, close to ours", "Portfolio overview")
    kinds = [p["kind"] for p in sample["parts"]]
    assert kinds == ["text", "table"]
    part = sample["parts"][1]
    assert part["total"] == {"label": "Total", "adds": [], "row_type": "detail"} and part["slot"]["column_formats"] == {"market_value": "currency:USD", "weight": "pct:1", "yield": "pct:1"}
    link = {"source": "table:bonds", "columns": {c["name"]: c["name"] for c in part["columns"]}, "total": ["market_value", "weight"], "where": {"column": "sector", "value": "Corporate"}}
    got = connect(part, link=link)
    assert {"column": "sector", "values": ["Corporate", "Government", "Inflation-linked", "Securitised"]} in got["picks"]
    ins = with_link(sample, link, 1)
    assert not deck([ins])[1].ok  # the line of figures above the table is still theirs
    ins["parts"][0] = {**ins["parts"][0], "use": "off"}
    texts, rep, out = deck([ins])
    rows = table_on(out, texts, "Portfolio overview")
    assert rep.ok and "84.2" not in texts[where(texts, "Portfolio overview")]
    assert {r[0] for r in rows[1:-1]} == {"Corporate"} and len(rows) == got["rows"] + 2
    money = [int(r[1].replace("$", "").replace(",", "")) for r in rows[1:]]
    assert rows[-1][0] == "Total" and sum(money[:-1]) == money[-1] and rows[-1][3] == ""  # yields don't add up


def test_their_chart_and_commentary_are_filled_too():
    chart = page_of("B equity plus sustainability", "Carbon intensity")
    got = connect(chart["parts"][0], title="Carbon intensity")
    assert got["link"]["source"] in ("field:carbon_chart", "table:carbon", "field:carbon_trend"), got["link"]
    texts, rep, out = deck([with_link(chart, got["link"])])
    ch = next(s.chart for s in Presentation(io.BytesIO(out)).slides[where(texts, "Carbon intensity")].shapes if s.has_chart)
    assert rep.ok and list(ch.plots[0].series[0].values) == [r["portfolio"] for r in E.data_for(E.client("GBP"))["carbon_trend"]]
    words = page_of("D private markets, mostly new", "Market outlook")
    part = words["parts"][0]
    got = connect(part, title="Market outlook")
    assert part["kind"] == "text" and got["link"]["source"].startswith("text:")
    texts, rep, _ = deck([with_link(words, {"source": "text:outlook", "columns": {}})])
    assert rep.ok and E.data_for(E.client("GBP"))["outlook"][:20] in texts[where(texts, "Market outlook")]


def test_a_wrong_choice_is_said_and_a_query_is_never_taken_from_outside(theirs):
    part, cols = theirs["parts"][0], {c["name"]: "security" for c in theirs["parts"][0]["columns"]}
    wrong = connect(part, link={"source": "table:tax_lots", "columns": cols})["wrong"]
    assert any(w.startswith("Cost shows numbers") for w in wrong) and any(w.startswith("Acquired shows dates") or "Acquired" in w for w in wrong)
    connect(part, link={"source": "table:tax_lots", "columns": {"security": 'x" FROM lots --'}}, status=400)
    assert connect(part, link={"source": "table:nope", "columns": {"security": "a"}})["wrong"]
    odd = connect(part, link={"source": "table:tax_lots", "columns": {"security": "security"}, "where": {"column": "security", "value": "' OR 1=1 --"}})
    assert odd["rows"] == 0


@pytest.mark.parametrize("cells,want", [(["$20.1m", "-$3"], "currency:USD"), (["£1,200"], "currency:GBP"), (["47.6%", "3%"], "pct:1"), (["+2%", "-3%"], "signed_pct:0"), (["1,200"], "number:0"),
                                        (["2019"], None), (["Jun 2031", "Mar 2030"], "date:%b %Y"), (["31/12/2025", "01/02/2024"], "date:%d/%m/%Y"), (["01/02/2024"], "date:%d %b %Y"), (["1.5x"], None), (["AAA"], None), (["–", ""], None)])
def test_values_are_written_the_way_theirs_were(cells, want):
    from otpl.connect import format_of

    assert format_of(cells) == want


def test_their_total_row_starts_with_what_adds_up_or_what_our_total_has():
    from otpl import connect as K

    rows = [{"row_type": "detail", "cells": {"a": "X", "b": "$1k", "c": "2%"}}, {"row_type": "detail", "cells": {"a": "Y", "b": "$2k", "c": "3%"}}, {"row_type": "total", "cells": {"a": "Total", "b": "$3k", "c": "2.7%"}}]
    total = K._total(rows, ["a", "b", "c"])
    assert total == {"label": "Total", "adds": ["b"], "row_type": "total"}
    part = {"id": "p", "kind": "table", "total": total, "columns": [{"name": "a", "label": "Security"}, {"name": "b", "label": "Cost"}, {"name": "c", "label": "Weight"}]}
    source = {"id": "table:x", "name": "X", "columns": ["security", "cost", "weight"]}
    assert K.totals(part, source) == ["b"] and K.totals(part, {**source, "total": ["cost", "weight"]}) == ["b", "c"]


def test_a_value_missing_in_our_data_never_leaves_the_typed_one(theirs, monkeypatch):
    link = connect(theirs["parts"][0], title=theirs["title"])["link"]
    pid = theirs["parts"][0]["id"]
    real = E.insert_data
    monkeypatch.setattr(E, "insert_data", lambda c, s: (d := real(c, s)) | {pid: [{**r, "quantity": None} for r in d[pid]]})
    texts, rep, out = deck([with_link(theirs, link)])
    assert rep.ok and {r[2] for r in table_on(out, texts, "Tax lots still held")[1:]} == {""}


def test_a_client_with_incomplete_data_still_gets_all_the_data_there_is():
    fct = E.insert_data(E.client("FCT"), ACC)
    assert fct["realised_gains"] and fct["engagement"] and fct["client"]["name"] == "Fabrikam Charitable Trust"
    assert "bond_holdings" not in fct and "performance_chart" not in fct  # no data, so not there: never another client's
    whole = E.insert_data(E.client("GBP"), ACC)
    assert fct.keys() <= whole.keys()


def test_what_fills_our_reports_can_fill_their_page_with_the_same_rows():
    """Every table and chart of ours, taken over whole: the same values in the same order, group rows aside."""
    from otpl import connect as K

    c, data = E.client("GBP"), E.data_for(E.client("GBP"))
    names = [k for k, v in E.report_rules()["fields"].items() if K.usable(v)]
    assert len(names) > 25 and "fund_comparison" not in names  # a transposed table can't
    for k in names:
        cols, chart = E._shown(k), k.endswith("_chart") or "category" in data[k][0]
        part = {"id": "p", "kind": "chart" if chart else "table", "total": None if chart else {"label": "All", "adds": [], "row_type": "total"}, "columns": [{"name": f"x {n}", "label": n} for n in cols], "slot": {}}
        link = {"source": f"field:{k}", "columns": {f"x {n}": n for n in cols}, "total": [f"x {n}" for n in cols if all(isinstance(r.get(n), (int, float, type(None))) for r in data[k])]}
        got = E.link_value(c, part, link)
        rows = [r for r in data[k] if (r.get("row_type") or "detail") in ("detail", "total")]
        assert len(got) == len(rows) or not any(r.get("row_type") == "total" for r in rows), k  # one without a total gets one
        for g, r in zip(got, rows):
            assert (g.get("row_type") == "total") == (r.get("row_type") == "total"), k
            for n in cols[1:]:
                if n in r and (r.get("row_type") != "total" or f"x {n}" in link["total"]):
                    assert g[f"x {n}"] == r[n], (k, n)
            assert str(g[f"x {cols[0]}"]) == ("All" if r.get("row_type") == "total" else str(r.get(cols[0], g[f"x {cols[0]}"]))), k
