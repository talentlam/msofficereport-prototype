"""A client's sample compared with our reports: the matching keeps its bar, and never claims more than it knows."""
import io

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation

from otpl.api import app
from otpl import compare as C, packs, sample_requests as Q

http = TestClient(app)


def key(slide: str) -> str:
    """Our page that a pack's slide is."""
    s = packs.SLIDES[slide]
    return next(k for k, p in C.our_pages().items() if p["title"] == s["title"] and set(p["slots"]) & set(s["fields"]))


def matches(samples: dict):
    for r in samples.values():
        for spec, s in zip(r["slides"], list(Presentation(io.BytesIO(Q.deck(r["slides"], r["title"], r["who"], False))).slides)[1:]):
            near, how = C.closest(C.read(s))
            yield spec["t"], key(spec["truth"]) if spec["truth"] else None, [n["key"] for n in near], how


def test_each_of_our_pages_is_listed_once_with_the_reports_that_hold_it():
    ours = C.our_pages()
    perf = ours[key("performance")]
    assert {"fixed-income-pack", "equity-pack", "quarterly-investment-report"} <= set(perf["reports"])
    assert len([p for p in ours.values() if p["title"] == "Portfolio summary"]) == 3  # same title, different pages
    assert not [p for p in ours.values() if p["title"] in ("Contents", "Important information")]
    deck, _ = C.sample_deck(perf["report"])  # the page shown beside the client's is the right one
    assert C.read(list(Presentation(io.BytesIO(deck)).slides)[perf["slide"]]).title == "Performance"


@pytest.mark.parametrize("samples, short_list", [({**Q.R, **Q.H}, 37), (Q.N, 9)], ids=["tuned on", "not tuned on"])
def test_the_right_page_is_on_the_short_list_and_a_sure_match_is_right(samples, short_list):
    got = list(matches(samples))
    assert sum(truth in near for _, truth, near, _ in got if truth) >= short_list
    assert [t for t, truth, near, how in got if how == "sure" and near[0] != truth] == []


def test_a_sample_is_read_page_by_page_and_its_cover_and_disclosures_are_set_aside():
    ids = [s["id"] for s in http.get("/api/requests/samples").json()["samples"]]
    assert len(ids) == 4 and http.get("/api/requests/samples/nope").status_code == 404
    deck = http.get(f"/api/requests/samples/{ids[0]}").content
    r = http.post("/api/requests/compare", files={"template": ("a.pptx", deck)}).json()
    assert [p["shared"] for p in r["pages"]] == ["cover", *[None] * 6, "disclosures"]
    rating = r["pages"][2]
    assert rating["match"] == "sure" and rating["closest"][0]["key"] == key("credit_quality") and len(rating["closest"]) == 3
    assert rating["closest"][0]["both"] == ["Rating", "Market value", "% of portfolio"]
    assert http.post("/api/requests/compare", files={"template": ("a.pptx", b"not a deck")}).status_code == 400


def suggest(*choices, client=None):
    body = [{"slide": i, "use": "ours", "key": key(c)} if c not in ("theirs", "out") else {"slide": i, "use": c} for i, c in enumerate(choices)]
    return http.post("/api/requests/suggest", json={"choices": body, "client": client}).json()


def test_the_start_depends_on_how_much_of_the_request_one_report_covers():
    all_of_it = suggest("credit_quality", "maturity_profile", "out")
    assert all_of_it["start"] == "standard" and all_of_it["report"]["slug"] == "fixed-income-pack" and all_of_it["wanted"] == 2
    assert key("bond_holdings") in all_of_it["report"]["extra"]
    half = suggest("sector_weights", "country_weights", "engagement", "theirs")
    assert half["start"] == "ours" and half["report"]["covers"] == [0, 1] and half["lend"] == [key("engagement")] and half["build"] == [3]
    assert suggest("commentary", "theirs", "theirs")["start"] == "sample"
    none = suggest("theirs")
    assert none["start"] == "sample" and none["report"] is None
    assert suggest("out")["start"] is None
    # a tie goes to the report with the fewest pages they didn't ask for
    assert suggest("commentary")["report"]["slug"] == "market-letter"
    assert http.post("/api/requests/suggest", json={"choices": [{"slide": 0, "use": "ours", "key": "nope"}]}).status_code == 400


def test_missing_data_is_named_per_chosen_page():
    r = suggest("sector_weights", "net_assets", client="CPF")
    assert key("net_assets") in {g["key"] for g in r["missing_data"]} and all(g["fields"] and g["fix"] for g in r["missing_data"])
    assert suggest("net_assets", client="GBP")["missing_data"] == [] and suggest("net_assets")["missing_data"] is None
