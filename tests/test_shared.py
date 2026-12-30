"""Shared pages: covers and disclosures kept once, dated, and put into every report when it runs."""
import copy
import io
import json

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches, Pt

from otpl import api_shared
from otpl import estate as E
from otpl import qa
from otpl import shared as S
from otpl.analyze import analyze
from otpl.api import app
from otpl.contract import diff_contracts
from otpl.inventory import report as inventory_report
from otpl.models import DisclosurePlace, Manifest, SharedPages

TODAY = "2026-11-02"
http = TestClient(app)


@pytest.fixture
def no_database(monkeypatch):
    """As on a host without a database: the caller keeps the document and sends it along."""
    monkeypatch.setattr(api_shared, "_engine", lambda: None)


@pytest.fixture
def doc():
    return copy.deepcopy(E.demo_doc(TODAY))


def quarterly():
    r = next(r for r in E.reports() if r["slug"] == "quarterly-investment-report")
    return r["slug"], inventory_report(r["slug"])["template"], r["manifest"]


def words(deck: bytes) -> list[str]:
    return ["\n".join(sh.text_frame.text for sh in s.shapes if sh.has_text_frame) for s in Presentation(io.BytesIO(deck)).slides]


def a_page(*versions):
    return {"id": "p", "kind": "disclosure", "name": "P", "owner": "Compliance", "order": 1,
            "versions": [{"v": n + 1, "status": "approved", "text": f"t{n + 1}", **v} for n, v in enumerate(versions)]}


# ---------------------------------------------------------------- dates
def test_the_version_used_is_the_one_in_force_on_the_day():
    p = a_page({"effective": "2026-01-01"}, {"effective": "2027-01-01"}, {"effective": "2027-04-01", "status": "draft"})
    assert S.in_force(p, "2025-12-31") is None
    assert S.in_force(p, "2026-12-31")["v"] == 1
    assert S.in_force(p, "2027-01-01")["v"] == 2  # starts on its day, not the day after
    assert S.in_force(p, "2027-06-01")["v"] == 2  # a draft never goes out by itself
    assert S.in_force(p, "2027-04-01", {"p": 3})["v"] == 3  # but it can be tried


def test_a_withdrawn_page_stops_on_its_day():
    p = a_page({"effective": "2026-01-01"}, {"effective": "2027-01-01", "withdrawn": True})
    assert S.in_force(p, "2026-12-31")["v"] == 1 and S.in_force(p, "2027-01-01") is None


# ---------------------------------------------------------------- who gets it
def test_audiences_say_yes_no_or_cannot_tell():
    eu = {"rules": [{"field": "region", "in": ["UK", "EU"]}]}
    assert S.applies(eu, {"id": "a", "region": "EU"}, [])[0] == "yes"
    assert S.applies(eu, {"id": "a", "region": "US"}, [])[0] == "no"
    verdict, why = S.applies(eu, {"id": "a", "region": None}, [])
    assert verdict == "unknown" and "region" in why  # never a silent "no"
    assert S.applies(None, None, [])[0] == "yes"


def test_an_empty_list_of_clients_is_nobody_not_everybody():
    assert S.applies({"clients": []}, {"id": "a"}, [])[0] == "no"
    assert S.applies({"clients": ["a"]}, {"id": "a"}, [])[0] == "yes"


# ---------------------------------------------------------------- the workflow: draft, try, approve
def draft(doc, pid, **kw):
    d = S.apply_op(doc, {"op": "draft", "page": pid, "effective": "2027-01-01", **kw}, TODAY)
    return d, S.page(d, pid)["versions"][-1]


@pytest.fixture
def pid(doc):
    """A disclosure every client gets, with one version."""
    return next(p["id"] for p in doc["pages"] if p["kind"] == "disclosure" and len(p["versions"]) == 1 and not p["versions"][0].get("audience"))


def test_approval_needs_a_passing_trial_of_exactly_this_content(doc, pid):
    d, v = draft(doc, pid, text="New words.")
    ok = {"op": "approve", "page": pid, "v": v["v"], "by": "A. Reviewer"}
    with pytest.raises(S.Refused, match="try it first"):
        S.apply_op(d, ok, TODAY)
    failed = S.apply_op(d, {"op": "tested", "page": pid, "v": v["v"], "decks": 3, "ok": False}, TODAY)
    with pytest.raises(S.Refused, match="problems"):
        S.apply_op(failed, ok, TODAY)
    tried = S.apply_op(d, {"op": "tested", "page": pid, "v": v["v"], "decks": 3, "ok": True}, TODAY)
    changed = S.apply_op(tried, {"op": "draft", "page": pid, "text": "Other words."}, TODAY)
    with pytest.raises(S.Refused, match="try it first"):  # the test was of something else
        S.apply_op(changed, ok, TODAY)
    with pytest.raises(S.Refused, match="who approves"):
        S.apply_op(tried, {**ok, "by": " "}, TODAY)
    done = S.page(S.apply_op(tried, ok, TODAY), pid)
    assert done["versions"][-1]["status"] == "approved"
    assert S.in_force(done, "2026-12-31")["text"] != "New words." and S.in_force(done, "2027-01-01")["text"] == "New words."


@pytest.mark.parametrize("change, says", [({"text": "  "}, "empty"), ({"audience": {"clients": []}}, "at least one client"),
                                          ({"effective": "2026-10-01"}, "has passed")])
def test_what_cannot_be_approved(doc, pid, change, says):
    d, v = draft(doc, pid, **change)
    d = S.apply_op(d, {"op": "tested", "page": pid, "v": v["v"], "decks": 1, "ok": True}, TODAY)
    with pytest.raises(S.Refused, match=says):
        S.apply_op(d, {"op": "approve", "page": pid, "v": v["v"], "by": "A"}, TODAY)


def test_a_scheduled_version_can_be_taken_back_until_it_starts(doc, pid):
    d, v = draft(doc, pid, text="New words.")
    for op in ({"op": "tested", "decks": 1, "ok": True}, {"op": "approve", "by": "A"}):
        d = S.apply_op(d, {**op, "page": pid, "v": v["v"]}, TODAY)
    back = S.apply_op(d, {"op": "unapprove", "page": pid, "v": v["v"]}, TODAY)
    assert S.page(back, pid)["versions"][-1]["status"] == "draft"
    with pytest.raises(S.Refused):
        S.apply_op(d, {"op": "unapprove", "page": pid, "v": v["v"]}, "2027-01-01")


def test_a_new_change_starts_from_the_one_already_scheduled(doc, pid):
    d, v = draft(doc, pid, text="Scheduled words.")
    for op in ({"op": "tested", "decks": 1, "ok": True}, {"op": "approve", "by": "A"}):
        d = S.apply_op(d, {**op, "page": pid, "v": v["v"]}, TODAY)
    d = S.apply_op(d, {"op": "draft", "page": pid, "effective": "2027-04-01"}, TODAY)
    assert S.page(d, pid)["versions"][-1]["text"] == "Scheduled words."


def test_changes_leave_the_original_document_alone(doc, pid):
    before = json.dumps(doc)
    draft(doc, pid, text="x")
    assert json.dumps(doc) == before


# ---------------------------------------------------------------- in the deck
def test_a_run_puts_in_the_pages_in_force_on_the_day_it_goes_out(doc):
    slug, tpl, m = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and c["region"] == "EU")
    pid = next(p["id"] for p in doc["pages"] if p["kind"] == "disclosure" and not p["versions"][0].get("audience"))
    d, v = draft(doc, pid, text="Brand new sentence for the new year.")
    for op in ({"op": "tested", "decks": 1, "ok": True}, {"op": "approve", "by": "A"}):
        d = S.apply_op(d, {**op, "page": pid, "v": v["v"]}, TODAY)
    out = {}
    for on in ("2026-12-31", "2027-01-01"):
        deck, rep = S.render_with(S.Pages(doc=d, on=on, client=c), tpl, m, E.data_for(c))
        assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
        assert not [f for f in qa.structural_check(deck) if f.level == "error"]
        out[on] = "\n".join(words(deck))
        assert c["name"] in words(deck)[0]
    assert "Brand new sentence" not in out["2026-12-31"] and "Brand new sentence" in out["2027-01-01"]


def test_a_missing_client_detail_stops_the_deck_but_only_warns_in_a_preview(doc):
    slug, tpl, m = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and not c["region"])
    _, rep = S.render_with(S.Pages(doc=doc, on=TODAY, client=c), tpl, m, E.data_for(c))
    assert not rep.ok and any(f.code == "shared_unknown" and c["name"] in f.message for f in rep.findings)
    _, rep = S.render_with(S.Pages(doc=doc, on=TODAY, client=None), tpl, m, E.data_for(c))
    assert rep.ok and len([f for f in rep.findings if f.code == "shared_unknown"]) == 1  # one line, not one per statement


def test_long_disclosures_continue_on_another_slide_instead_of_shrinking(doc):
    slug, tpl, m = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and c["region"] == "EU")
    data = E.data_for(c)
    _, short = S.render_with(S.Pages(doc=doc, on=TODAY, client=c), tpl, m, data)
    d = copy.deepcopy(doc)
    long = [p for p in d["pages"] if p["kind"] == "disclosure" and not p["versions"][0].get("audience")]
    for p in long:
        for v in p["versions"]:
            v["text"] = " ".join([v["text"]] * 30)
    deck, rep = S.render_with(S.Pages(doc=d, on=TODAY, client=c), tpl, m, data)
    assert rep.ok and rep.slides_out > short.slides_out
    assert not [f for f in qa.structural_check(deck) if f.level == "error"]
    assert any("(continued)" in w and "nformation" in w for w in words(deck))
    everything = " ".join(" ".join(words(deck)).split())
    for p in long:  # nothing is cut off
        v = S.in_force(p, TODAY)
        assert everything.count(" ".join(v["text"].split())[:60]) >= 30


def test_a_report_without_shared_places_is_untouched():
    slug, tpl, m = quarterly()
    plain = m.model_copy(deep=True)
    plain.shared = None
    out, m2, data = S.compose(tpl, plain, {"a": 1}, {"cover": None, "disclosures": []})
    assert out is tpl and data == {"a": 1} and m2.shared is None


# ---------------------------------------------------------------- the data contract
def test_the_data_no_longer_has_to_send_what_the_shared_pages_fill():
    _, _, m = quarterly()
    own = m.model_copy(deep=True)
    own.shared = None
    d = diff_contracts(own, m)
    assert d["level"] == "none"  # nobody has to change their data
    assert any("shared" in json.dumps(c) for c in d["changes"])


# ---------------------------------------------------------------- how far a change reaches
def test_starting_from_a_report_shows_who_gets_it():
    use = {r["slug"]: r["clients"] for r in http.post("/api/reports/usage", json={}).json()["reports"]}
    assert len(use) == 14 and use["quarterly-investment-report"] == 5000 and use["fund-review"] == 1 and use["equity-pack"] == 0
    ask = lambda **k: http.post("/api/reports/clients", json={"report": "quarterly-investment-report", **k})  # noqa: E731
    r = ask(check=["GBP", "CPF"]).json()
    assert r["total"] == r["matching"] == 5000 and len(r["items"]) == 25 and r["among"] == ["GBP"]
    assert sum(x["clients"] for x in r["types"]) == sum(x["clients"] for x in r["regions"]) == 5000
    assert r["regions"][-1]["value"] == "Not filled in"  # listed last, whatever its size
    assert "Quarterly investment report" not in r["items"][0]["also"]
    # a breakdown's number is what choosing it shows, with the other filter on too
    uk = ask(region="UK").json()
    n = next(x["clients"] for x in uk["types"] if x["value"] == "Pension")
    both = ask(region="UK", type="Pension", limit=200).json()
    assert both["matching"] == n and all(c["region"] == "UK" and c["type"] == "Pension" for c in both["items"])
    unset = ask(region="Not filled in").json()
    who = unset["items"][0]
    assert who["region"] is None
    assert ask(region="Not filled in", details={who["id"]: {"region": "US"}}).json()["matching"] == unset["matching"] - 1
    assert ask(q="northwind").json()["items"][0]["id"] == "GBP"


def test_who_gets_a_report_follows_assignments_and_versions_of_their_own():
    ask = lambda **k: http.post("/api/reports/clients", json=k)  # noqa: E731
    assert ask(report="equity-pack").json()["total"] == 0
    got = ask(report="equity-pack", details={"CPF": {"reports": ["equity-pack"]}}).json()
    assert [c["id"] for c in got["items"]] == ["CPF"] and got["items"][0]["also"] == []
    assert ask(report="quarterly-investment-report", without=[{"clients": ["GBP"]}]).json()["total"] == 4999
    assert [c["id"] for c in ask(audience={"clients": ["GGP"]}).json()["items"]] == ["GGP"]
    assert ask(audience={"clients": []}).json()["total"] == 0
    assert ask().status_code == 400 and ask(report="nope").status_code == 404


def test_the_demo_estate_has_a_standard_report_for_5000_and_custom_ones_for_a_few():
    kinds = {r["slug"]: (r["kind"], r["clients"]) for r in E.reports()}
    assert max(n for k, n in kinds.values() if k == "standard") == 5000
    assert kinds["fund-review"] == ("custom", 1) and kinds["market-letter"][1] <= 5


def test_one_test_per_group_covers_every_client_a_change_reaches(doc, pid):
    d, v = draft(doc, pid, text="New words.")
    i = S.impact(d, E.reports(), E.clients(), "2027-01-01", {pid: v["v"]}, base=doc)
    assert i["clients"] > 1000 and len(i["groups"]) < 100
    assert sum(g["clients"] for g in i["groups"]) == i["decks"]
    # clients nobody can decide for are named, in no group, and hold up nobody else
    assert i["cannot_tell"]["count"] > 0 and all(x["missing"] for x in i["cannot_tell"]["sample"])
    stuck = {x["id"] for x in i["cannot_tell"]["sample"]}
    assert not stuck & {s["id"] for g in i["groups"] for s in g["sample"]}


def test_a_change_for_one_client_reaches_one_client(doc, pid):
    c = next(c for c in E.clients() if c["region"] and c["reports"])
    d = S.apply_op(doc, {"op": "new_page", "kind": "disclosure", "name": "Additional information", "text": "For them only.",
                         "effective": "2027-01-01", "audience": {"clients": [c["id"]]}}, TODAY)
    new = d["pages"][-1]
    i = S.impact(d, E.reports(), E.clients(), "2027-01-01", {new["id"]: 1}, base=doc)
    assert i["clients"] == 1 and {s["id"] for g in i["groups"] for s in g["sample"]} == {c["id"]}


# ---------------------------------------------------------------- over HTTP
def post(path, **body):
    r = http.post(f"/api/shared/{path}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_api_without_a_database_changes_the_document_it_is_sent(doc, pid, no_database):
    r = post("change", doc=doc, on=TODAY, op={"op": "draft", "page": pid, "effective": "2027-01-01", "text": "New"})
    assert not r["saved"] and S.page(r["doc"], pid)["versions"][-1]["text"] == "New"
    bad = http.post("/api/shared/change", json={"doc": r["doc"], "on": TODAY, "op": {"op": "approve", "page": pid, "v": 2, "by": "A"}})
    assert bad.status_code == 400 and "try it first" in bad.json()["detail"]


def test_api_with_a_database_keeps_it_and_refuses_a_change_made_on_an_old_copy(pid):
    rev = http.get("/api/shared").json()["rev"]
    op = {"op": "draft", "page": pid, "effective": "2030-01-01", "text": "Saved"}
    r = post("change", op=op, rev=rev)
    assert r["saved"] and r["rev"] == rev + 1
    assert S.page(http.get("/api/shared").json()["doc"], pid)["versions"][-1]["text"] == "Saved"
    late = http.post("/api/shared/change", json={"op": {**op, "text": "Late"}, "rev": rev})
    assert late.status_code == 409 and "someone else" in late.json()["detail"]
    assert S.page(http.get("/api/shared").json()["doc"], pid)["versions"][-1]["text"] == "Saved"


def test_api_impact_of_a_report_change_can_be_limited_to_some_clients(doc):
    slug, _, m = quarterly()
    everyone = post("impact", doc=doc, report=slug, manifest=m.model_dump(), on="2027-01-01")
    one = next(s["id"] for s in everyone["groups"][0]["sample"])
    few = post("impact", doc=doc, report=slug, manifest=m.model_dump(), on="2027-01-01", audience={"clients": [one]})
    assert everyone["clients"] > 4900 and few["clients"] == 1


def test_api_impact_of_a_new_report_counts_the_clients_chosen(doc):
    _, _, m = quarterly()
    assert post("impact", doc=doc, manifest=m.model_dump(), audience={}, on="2027-01-01")["clients"] > 4900  # "every client"
    assert post("impact", doc=doc, manifest=m.model_dump(), audience={"clients": []}, on="2027-01-01")["clients"] == 0
    assert post("impact", doc=doc, manifest=m.model_dump(), on="2027-01-01")["clients"] == 0  # nobody chosen yet


def test_api_a_client_still_being_set_up_never_shows_someone_elses_numbers():
    r = http.get("/api/clients/FCT/data").json()  # a new client: no benchmark chosen yet
    assert r["data"]["client"]["name"] == r["client"]["name"]
    assert {"benchmark.name", "returns", "performance_chart"} <= set(r["missing"])
    assert "returns" not in r["data"] and "benchmark" not in r["data"]
    whole = http.get("/api/clients/GBP/data").json()
    assert whole["missing"] == [] and whole["data"]["returns"]


def attempt(files=None, **data):
    r = http.post("/api/shared/try", data=data, files=files)
    assert r.status_code == 200, r.text
    return r.json()


def test_api_trying_a_change_shows_which_slides_differ_and_marks_the_deck(doc, pid):
    slug, _, _ = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and c["region"] == "EU")
    d, v = draft(doc, pid, text="New words.")
    r = http.post("/api/shared/try?files=true", data={"client": c["id"], "report": slug, "on": "2027-01-01", "doc": json.dumps(d), "trial": json.dumps({pid: v["v"]})}).json()
    assert r["ok"] and [x["how"] for x in r["changed"]] == ["changed"]
    import base64
    assert "do not send" in "\n".join(words(base64.b64decode(r["after"]["file_b64"])))


def test_api_a_colour_change_counts_as_a_change(doc):
    slug, _, m = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and c["region"] == "EU")
    cover = m.shared.cover.page
    d, v = draft(doc, cover, color="#7A1FA2", effective="2027-06-01")
    r = attempt(client=c["id"], report=slug, on="2027-06-01", doc=json.dumps(d), trial=json.dumps({cover: v["v"]}))
    assert len(r["changed"]) == 1 and r["changed"][0]["after"] == 0


def test_api_a_report_started_here_is_compared_with_its_own_last_version(doc):
    slug, tpl, m = quarterly()
    c = next(c for c in E.clients() if slug in c["reports"] and c["region"] == "EU")
    same = {"template": ("a.pptx", tpl), "before_template": ("b.pptx", tpl)}
    r = attempt(files=same, client=c["id"], on="2027-01-01", doc=json.dumps(doc), manifest=m.model_dump_json(), before_manifest=m.model_dump_json())
    assert r["ok"] and r["changed"] == [] and r["slides_before"] == r["slides"]


# ---------------------------------------------------------------- an uploaded deck
def own_deck() -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def box(slide, y, text, size):
        tf = slide.shapes.add_textbox(Inches(1), Inches(y), Inches(11), Inches(0.8)).text_frame
        tf.word_wrap = True
        for n, line in enumerate(text.split("\n")):
            p = tf.paragraphs[0] if n == 0 else tf.add_paragraph()
            r = p.add_run()
            r.text, r.font.size = line, Pt(size)

    s = prs.slides.add_slide(prs.slide_layouts[6])
    box(s, 2, "Endowment Growth Portfolio", 40)
    box(s, 4, "Prepared for Example Endowment", 18)
    box(s, 5, "Period ending 30 September 2026", 14)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    box(s, 0.5, "Performance", 28)
    box(s, 2, "Some words about the quarter.", 14)
    s = prs.slides.add_slide(prs.slide_layouts[6])
    box(s, 0.5, "Important information", 28)
    box(s, 2, "Past performance is not a reliable indicator of future results. The value of investments can fall as well as rise.\n"
              "This document is confidential to the Example Endowment investment committee.", 10)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_an_uploaded_decks_cover_and_disclosures_are_recognised(doc):
    deck = own_deck()
    m = Manifest.model_validate(analyze(deck, "own")["manifest"])
    r = http.post("/api/shared/detect", data={"manifest": m.model_dump_json(), "doc": json.dumps(doc)}, files={"template": ("d.pptx", deck)}).json()
    assert r["cover"]["slide"] == 1 and r["cover"]["fields"]["client"] == "Prepared for Example Endowment"
    assert r["cover"]["fields"]["title"] == "Endowment Growth Portfolio"
    assert r["disclosures"]["slide"] == 3
    own = {o["text"][:12]: o["match"] for o in r["disclosures"]["own"]}
    assert own["Past perform"] and own["This documen"] is None  # what the shared ones don't say is pointed out


def test_a_reuploaded_deck_keeps_its_shared_pages_and_what_the_cover_asks_for():
    deck = own_deck()
    a = analyze(deck, "own")
    m = Manifest.model_validate(a["manifest"])
    m.tokens = ["client.name", "period.end"]
    m = Manifest.model_validate({**m.model_dump(), "shared": {"cover": {"page": "house-cover", "slide_id": m.slides[0].slide_id,
                                 "fields": {"client": "Prepared for {{client.name}}", "date": "{{period.end|date:%B %Y}}"}}}})
    out = Manifest.model_validate(analyze(deck, "own", m)["manifest"])
    assert out.shared.cover.page == "house-cover" and {"client.name", "period.end"} <= set(out.tokens)


# ---------------------------------------------------------------- disclaimers at the front, at the back, or both
FRONT = "This document is confidential. It is intended solely for the recipient and is not investment advice. It must not be reproduced or distributed."
BACK = "Past performance is not a reliable indicator of future results. The value of investments can fall as well as rise. This is not an offer or solicitation."


def pages_deck(*pages) -> bytes:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    for head, body in pages:
        s = prs.slides.add_slide(prs.slide_layouts[6])
        for y, t, size in ((0.5, head, 28), (2, body, 12), (7, "See important information at the back", 8)):
            if t:
                b = s.shapes.add_textbox(Inches(1), Inches(y), Inches(11), Inches(0.4))
                b.text_frame.word_wrap = True
                r = b.text_frame.paragraphs[0].add_run()
                r.text, r.font.size = t, Pt(size)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


COVER, WORDS = ("Growth Portfolio", ""), ("Performance", "Shares rose this quarter.")
SUMMARY = ("Executive summary", "The portfolio returned 4.1% over the quarter. Shares led the way, helped by technology. Bonds were flat. "
           "We kept the allocation unchanged. Past performance is not a guarantee of future results.")


@pytest.mark.parametrize("deck,main,others", [
    ([COVER, ("Disclaimer", FRONT), ("Contents", ""), WORDS], 2, []),
    ([COVER, ("Contents", ""), WORDS, ("Important information", BACK)], 4, []),
    ([COVER, ("Disclaimer", FRONT[:80]), ("Contents", ""), WORDS, ("Important information", BACK)], 5, [2]),
    ([COVER, ("", FRONT), SUMMARY, WORDS], 2, []),
    ([COVER, SUMMARY, ("Contents", ""), WORDS], None, []),
    ([COVER, WORDS, ("Disclosures", BACK), ("Disclosures (continued)", BACK[:90])], 3, [4])])
def test_legal_pages_are_found_wherever_they_are(doc, deck, main, others):
    from otpl.analyze import analyze

    data = pages_deck(*deck)
    m = Manifest.model_validate(analyze(data, "d")["manifest"])
    f = S.detect(data, m, doc, "2027-01-04")
    assert (f["disclosures"] and f["disclosures"]["slide"]) == main and [x["slide"] for x in f["notices"]] == others
    legal = {k + 1 for k, s in enumerate(m.slides) if s.legal}
    assert legal == {x for x in (main, *others) if x}
    assert {m.slides[k - 1].slide_id for k in legal} == {k for k, v in S.fixed_pages(m).items() if v == "disclosures"}  # nobody can switch them off
    contents = next((k + 1 for k, (h, _) in enumerate(deck) if h == "Contents"), None)
    assert (f["contents"] and f["contents"]["slide"]) == contents


def test_the_shared_disclosures_can_go_at_the_front_and_a_page_can_be_taken_out(doc):
    from otpl.analyze import analyze
    from otpl.inserts import _place
    from otpl.template_edit import edit_and_analyze

    data = pages_deck(COVER, WORDS, SUMMARY, ("Important information", BACK))
    m = Manifest.model_validate(analyze(data, "d")["manifest"])
    d = S.detect(data, m, doc, "2027-01-04")["disclosures"]
    m = m.model_copy(update={"shared": SharedPages(disclosures=DisclosurePlace(slot="disclosures"))})
    r = edit_and_analyze(data, m, [{"op": "make_component", "slide_id": d["slide_id"], "shape_id": d["shape_id"], "slot_id": "disclosures"}, {"op": "move_slide", "slide_id": d["slide_id"], "to": 1}])
    m2 = Manifest.model_validate(r["manifest"])
    assert [s.slide_id for s in m2.slides].index(d["slide_id"]) == 1 and m2.shared.disclosures.slot == "disclosures"
    assert _place([s.slide_id for s in m2.slides], m2, None) == (4, False)  # an insert that lost its place still goes last
    client = {"id": "X", "region": "US", "type": "Foundation", "holds": ["Equities"]}
    tpl, out, _ = S.compose(r["template"], m2, {}, S.resolve(doc, m2, client, "2027-01-04"))
    assert out.slides[1].slide_id == d["slide_id"] and "Past performance" in words(tpl)[0] + " ".join(words(tpl))
    r = edit_and_analyze(r["template"], m2, [{"op": "remove_slide", "slide_id": m2.slides[2].slide_id}])
    assert len(r["manifest"]["slides"]) == 3 and "Performance" not in " ".join(words(r["template"]))
    for bad in ({"op": "remove_slide", "slide_id": m2.slides[0].slide_id}, {"op": "move_slide", "slide_id": m2.slides[2].slide_id, "to": 0}):
        with pytest.raises(ValueError, match="cover"):
            edit_and_analyze(data, m2, [bad])
