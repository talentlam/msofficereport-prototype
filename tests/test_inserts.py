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
    assert not theirs["ready"] and theirs["typed"] == ["1 table"]
    at = {"after": page_id(ACC, "Transactions")}
    texts, rep, _ = deck([{**theirs, **at}])
    assert where(texts, "Tax lots still held") and not rep.ok
    assert [f.code for f in rep.findings if f.level == "error"] == ["insert_typed"]
    assert deck([{**theirs, **at, "ready": True}])[1].ok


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
    _, rep, out = deck([{**ins, "after": page_id(ACC, "Transactions"), "ready": True}])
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
