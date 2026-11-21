"""The component menu: every component builds, analyses and renders cleanly in any deck's theme; adding one to a deck
(also on a new slide) keeps every other setting where it was."""
import io

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn

from otpl.analyze import analyze
from otpl.components import BY_ID, CATALOG, add_component, gallery
from otpl.engine import render
from otpl.models import Manifest
from otpl.qa import structural_check
from otpl.sample import build_template, sample_manifest, sample_payload
from otpl.template_edit import edit_and_analyze


def test_catalog_is_a_menu_of_financial_components():
    ids = [c["id"] for c in CATALOG]
    assert 10 <= len(ids) <= 40 and len(set(ids)) == len(ids)
    cats = {c["category"] for c in CATALOG}
    assert cats == {"Tables", "Charts", "KPIs & text"}
    assert all(c["description"] and c["name"] for c in CATALOG)


@pytest.mark.parametrize("theme", [None, "sample"])
def test_every_component_renders_with_its_example_data(theme):
    deck, payload = gallery(build_template() if theme else None)
    m = Manifest.model_validate(analyze(deck, "gallery")["manifest"])
    out, rep = render(deck, m, payload)
    assert rep.ok, [f.message for f in rep.findings if f.level != "info"]
    assert structural_check(out) == []
    prs = Presentation(io.BytesIO(out))
    assert len(prs.slides) == len(CATALOG)
    for sl in prs.slides:
        for sh in sl.shapes:
            text = sh.text_frame.text if sh.has_text_frame else " ".join(c.text for r in sh.table.rows for c in r.cells) if sh.has_table else ""
            assert "{{" not in text and "@row" not in text, (sh.name, text[:80])


def test_components_use_the_deck_theme_and_options():
    prs = Presentation(io.BytesIO(build_template()))
    add_component(prs, prs.slides[1], "top_holdings", "big_holdings", options={"color": "accent3", "header": "filled"})
    sh = next(s for s in prs.slides[1].shapes if s.name == "slot:big_holdings")
    fill = sh.table._tbl.tr_lst[0].findall(qn("a:tc"))[0].find(qn("a:tcPr")).find(qn("a:solidFill"))
    assert fill[0].tag == qn("a:schemeClr") and fill[0].get("val") == "accent3"  # follows the deck's theme colours
    with pytest.raises(ValueError, match="already used"):
        add_component(prs, prs.slides[1], "top_holdings", "big_holdings")
    with pytest.raises(ValueError, match="unknown component"):
        add_component(prs, prs.slides[1], "nope", "x")


def test_add_component_on_a_new_slide_keeps_every_setting_in_place():
    m = sample_manifest()
    sections_before = {s.slide_id: s.section for s in m.slides}
    out = edit_and_analyze(build_template(), m, [{"op": "add_component", "slide_id": m.slides[2].slide_id, "component": "allocation_doughnut",
                                                  "slot_id": "alloc_donut", "new_slide": True, "title": "Allocation at a glance",
                                                  "options": {"color": "accent2"}}])
    new = out["manifest"]
    assert out["added"] == ["alloc_donut"] and len(new["slides"]) == len(m.slides) + 1
    assert new["slides"][3]["slide_id"] not in sections_before  # inserted after slide 3
    for s in new["slides"]:  # sections, conditions and repeats stay with their slides (matched by id, not position)
        if s["slide_id"] in sections_before:
            assert s["section"] == sections_before[s["slide_id"]]
    slot = next(s for s in new["slots"] if s["id"] == "alloc_donut")
    assert slot["type"] == "chart" and slot["description"].startswith("Share of each asset class")
    prs = Presentation(io.BytesIO(out["template"]))
    titles = [sh.text_frame.text for sh in prs.slides[3].shapes if sh.has_text_frame]
    assert "Allocation at a glance" in titles

    # the new component renders with its example data next to the sample's own
    p = {**sample_payload(), "alloc_donut": BY_ID["allocation_doughnut"] and {"categories": ["A", "B"], "series": [{"name": "Weight", "values": [0.6, 0.4]}]}}
    deck, rep = render(out["template"], Manifest.model_validate(new), p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    assert structural_check(deck) == []


def test_added_table_gets_its_rules_and_styles():
    m = sample_manifest()
    out = edit_and_analyze(build_template(), m, [{"op": "add_component", "slide_id": m.slides[1].slide_id, "component": "returns_by_period",
                                                  "slot_id": "period_returns", "box": [457200, 4800000, 7000000, 1500000]}])
    slot = next(s for s in out["manifest"]["slots"] if s["id"] == "period_returns")
    assert slot["columns"] == ["period", "portfolio", "benchmark", "excess"] and list(slot["row_types"]) == ["detail"]
    assert slot["style_map"]["negative"]["font_color"] == "#C0182C"
    assert {r["cell"] for r in slot["rules"]} == {"portfolio", "benchmark", "excess"}


def test_sql_table_rows_use_row_type_column_not_as_a_cell():
    from otpl.data import _shape_table

    rows = _shape_table([{"a": 1, "row_type": "detail"}, {"a": 2, "row_type": "total"}], {"row_type": "row_type"})
    assert rows == [{"cells": {"a": 1}, "row_type": "detail"}, {"cells": {"a": 2}, "row_type": "total"}]
