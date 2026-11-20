"""Conditional formatting (rules re-evaluated on every render) and vertical merging of repeated values."""
import io
import random

import pytest
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

from otpl.engine import render
from otpl.layout import plan_merges
from otpl.models import Manifest, Rule
from otpl.qa import structural_check
from otpl.styles import evaluate_rules, scale_color

COLS = ["region", "product", "units", "revenue", "margin"]


def build_flat_template() -> bytes:
    """One slide, one flat table: header, a detail prototype row and a total prototype row."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Sales by region"
    gf = slide.shapes.add_table(3, 5, Inches(0.5), Inches(1.3), Inches(12.3), Inches(1.2))
    gf.name = "slot:sales"
    t = gf.table
    for c, (h, d) in enumerate(zip(["Region", "Product", "Units", "Revenue", "Margin"],
                                   ["{{.region}}", "{{.product}}", "{{.units|number}}", "{{.revenue|currency}}", "{{.margin|pct:1}}"])):
        t.cell(0, c).text, t.cell(1, c).text = h, d
        t.cell(2, c).text = {0: "Total", 2: "{{.units|number}}", 3: "{{.revenue|currency}}"}.get(c, "")
        for r in range(3):
            for p in t.cell(r, c).text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(12)
                    run.font.bold = r != 1
        t.cell(1, c).fill.solid()
        t.cell(1, c).fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def flat_manifest(template: bytes, **slot_extra) -> Manifest:
    prs = Presentation(io.BytesIO(template))
    slide = prs.slides[0]
    shape = next(s for s in slide.shapes if s.name == "slot:sales")
    slot = {"id": "sales", "type": "table", "locator": {"slide_id": slide.slide_id, "shape_id": shape.shape_id, "shape_name": shape.name},
            "columns": COLS, "row_types": {"detail": {"proto_row": 1}, "total": {"proto_row": 2}},
            "options": {"overflow": "paginate", "keep_with_next": [], "min_rows_last_page": 0}, **slot_extra}
    return Manifest.model_validate({"template": "flat", "slots": [slot],
                                    "style_map": {"negative": {"font_color": "#C00000"}, "best": {"bold": True, "fill": "#DDEBF7"},
                                                  "above_avg": {"font_color": "#1F6F3F"}}})


def flat_rows(regions=("North", "South"), products=("Widgets", "Gadgets", "Gizmos"), seed=1):
    rng = random.Random(seed)
    rows, tu, tr = [], 0, 0
    for reg in regions:
        for prod in products:
            u, rev = rng.randint(100, 2000), rng.randint(-2000, 90000)
            rows.append({"row_type": "detail", "cells": {"region": reg, "product": prod, "units": u, "revenue": rev,
                                                         "margin": round(rng.uniform(-0.05, 0.45), 3)}})
            tu, tr = tu + u, tr + rev
    rows.append({"row_type": "total", "cells": {"units": tu, "revenue": tr}})
    return {"sales": {"rows": rows}}


def _table_cells(data: bytes):
    prs = Presentation(io.BytesIO(data))
    return [[sh for sh in s.shapes if getattr(sh, "has_table", False) and sh.has_table][0].table._tbl for s in prs.slides]


# ------------------------------------------------------------------ pure rule evaluation
def _rows(vals, rt="detail", field="revenue"):
    return [(rt, {field: v}) for v in vals]


def test_aggregate_rule_uses_only_matching_row_types():
    rows = _rows([10, 20, 30]) + [("total", {"revenue": 60})]
    acts, errs = evaluate_rules([Rule(when="revenue > @avg", style="hi")], rows, {"detail", "total"})
    assert not errs
    assert [bool(a) for a in acts] == [False, False, True, False], "avg is over detail rows (20), the total row is excluded"


def test_top_n_per_group_includes_ties():
    rows = _rows([5, 9, 9]) + [("subtotal", {"revenue": 23})] + _rows([1, 2])
    acts, _ = evaluate_rules([Rule(top=1, by="revenue", scope="group", style="best")], rows, {"detail", "subtotal"})
    assert [bool(a) for a in acts] == [False, True, True, False, False, True]


def test_top_n_per_group_by_column_on_flat_rows():
    rows = [("detail", {"region": r, "revenue": v}) for r, v in [("N", 1), ("N", 3), ("S", 2), ("S", 1), ("N", 0)]]
    acts, _ = evaluate_rules([Rule(top=1, by="revenue", scope="group", group_by="region", style="best")], rows)
    assert [bool(a) for a in acts] == [False, True, True, False, True], "a new group starts whenever region changes"


def test_rule_reevaluates_when_data_changes():
    rule = [Rule(top=1, by="revenue", style="best", cells=["product"])]
    a1, _ = evaluate_rules(rule, _rows([1, 5, 3]))
    a2, _ = evaluate_rules(rule, _rows([7, 5, 3]))
    assert [bool(a) for a in a1] == [False, True, False]
    assert [bool(a) for a in a2] == [True, False, False]
    assert a2[0] == [(["product"], "best")]


def test_colour_scale_interpolates_and_clamps():
    from otpl.models import ColorScale

    s = ColorScale(stops=[(0, "#FF0000"), (1, "#0000FF")])
    assert scale_color(s, -5) == "#FF0000" and scale_color(s, 5) == "#0000FF"
    assert scale_color(s, 0.5) == "#800080"


def test_rule_model_validation():
    with pytest.raises(ValueError):
        Rule(when="x > 1")  # no style or scale
    with pytest.raises(ValueError):
        Rule(scale={"stops": [[0, "#FF0000"], [1, "#00FF00"]]})  # scale without a cell
    with pytest.raises(ValueError):
        Rule(cell="x", scale={"stops": [[0, "accent1"], [1, "#00FF00"]]})  # theme colours can't interpolate
    _, errs = evaluate_rules([Rule(when="x > @mean", style="s")], _rows([1]))
    assert errs and "unknown aggregate" in errs[0]


# ------------------------------------------------------------------ pure merge planning (property test)
def test_plan_merges_properties():
    rng = random.Random(11)
    for _ in range(400):
        n = rng.randint(0, 25)
        types = [rng.choice(["detail", "detail", "detail", "total"]) for _ in range(n)]
        vals = [[rng.choice(["A", "B", ""]), rng.choice(["x", "y", None]), "z"] for _ in range(n)]
        cols = rng.sample([0, 1, 2], rng.randint(1, 3))
        spans = plan_merges(vals, types, cols, {"detail"})
        seen = set()
        by_col = {c: [] for c in cols}
        for c, start, k in spans:
            assert k >= 2 and 0 <= start and start + k <= n
            rows = range(start, start + k)
            assert all(types[r] == "detail" and vals[r][c] not in (None, "") and vals[r][c] == vals[start][c] for r in rows)
            assert all((r, c) not in seen for r in rows), "overlapping spans"
            seen.update((r, c) for r in rows)
            by_col[c].append((start, start + k))
            # maximal: the run can't be extended by a neighbouring equal row (unless an earlier column breaks it)
        for depth, c in enumerate(cols[1:], start=1):
            for a, b in by_col[c]:
                for p in cols[:depth]:
                    # nested: either the parent column merges a superset of rows, or the parent values are all equal
                    # and unmergeable on their own (impossible here since equal mergeable runs always merge)
                    assert any(pa <= a and b <= pb for pa, pb in by_col[p]), (vals, cols, spans)


def test_plan_merges_within_property():
    """`within` columns never merge themselves, and no span crosses a change in them."""
    rng = random.Random(23)
    for _ in range(400):
        n = rng.randint(0, 25)
        types = [rng.choice(["detail", "detail", "total"]) for _ in range(n)]
        vals = [[rng.choice(["N", "S"]), rng.choice(["Eq", "FI", ""]), "z"] for _ in range(n)]
        spans = plan_merges(vals, types, [1], {"detail"}, within=[0])
        for c, start, k in spans:
            assert c == 1 and k >= 2
            rows = range(start, start + k)
            assert len({vals[r][0] for r in rows}) == 1, "span crosses a change in the bounding column"
            assert all(types[r] == "detail" and vals[r][1] == vals[start][1] != "" for r in rows)


def test_plan_merges_within_example():
    v = [["North", "Equity"], ["North", "Equity"], ["South", "Equity"], ["South", "Equity"]]
    assert plan_merges(v, ["detail"] * 4, [1], {"detail"}) == [(1, 0, 4)]  # crosses regions
    assert plan_merges(v, ["detail"] * 4, [1], {"detail"}, within=[0]) == [(1, 0, 2), (1, 2, 2)]


def test_plan_merges_hierarchy():
    v = [["N", "W"], ["N", "W"], ["S", "W"], ["S", "W"]]
    assert sorted(plan_merges(v, ["detail"] * 4, [0, 1], {"detail"})) == [(0, 0, 2), (0, 2, 2), (1, 0, 2), (1, 2, 2)]
    assert plan_merges(v, ["detail"] * 4, [1], {"detail"}) == [(1, 0, 4)]


# ------------------------------------------------------------------ end to end
def test_flat_table_merges_and_formats():
    tpl = build_flat_template()
    m = flat_manifest(tpl, merge={"columns": ["region"]}, rules=[
        {"when": "revenue < 0", "cell": "revenue", "style": "negative"},
        {"top": 1, "by": "revenue", "scope": "group", "group_by": "region", "cells": ["product", "revenue"], "style": "best"},
        {"cell": "margin", "scale": {"stops": [[0, "#F8696B"], [0.2, "#FFEB84"], [0.4, "#63BE7B"]]}},
    ])
    data, rep = render(tpl, m, flat_rows())
    assert rep.ok, [f.message for f in rep.findings]
    assert structural_check(data) == []
    (tbl,) = _table_cells(data)
    trs = tbl.tr_lst
    region = [tr.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}tc")[0] for tr in trs]
    assert region[1].get("rowSpan") == "3" and region[2].get("vMerge") == "1" and region[3].get("vMerge") == "1"
    assert region[4].get("rowSpan") == "3"
    assert region[7].get("rowSpan") is None and "Total" in "".join(t.text for t in region[7].iter() if t.tag.endswith("}t"))
    assert next(s for s in rep.slots if s.slot == "sales").details["merged_spans"] == 2
    # colour scale: every detail margin cell gets a computed fill
    prs = Presentation(io.BytesIO(data))
    table = [sh for sh in prs.slides[0].shapes if sh.has_table][0].table
    fills = [str(table.cell(r, 4).fill.fore_color.rgb) for r in range(1, 7)]
    assert len(set(fills)) > 1 and all(len(f) == 6 for f in fills)
    best = [r for r in range(1, 7) if table.cell(r, 1).text_frame.paragraphs[0].runs[0].font.bold]
    assert len(best) == 2, "one best product per region"


def test_merges_restart_on_continuation_slides():
    tpl = build_flat_template()
    m = flat_manifest(tpl, merge={"columns": ["region", "product"]})
    payload = flat_rows(regions=("North",), products=[f"Product {k}" for k in range(30)])
    # make product repeat in pairs so the second column merges too
    for k, row in enumerate(payload["sales"]["rows"][:-1]):
        row["cells"]["product"] = f"Product {k // 2}"
    data, rep = render(tpl, m, payload)
    assert rep.ok and structural_check(data) == []
    tables = _table_cells(data)
    assert len(tables) > 1, "fixture should paginate"
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    for tbl in tables:
        first = tbl.tr_lst[1].findall(f"{a}tc")[0]
        assert first.get("vMerge") is None, "every page starts with a visible region anchor"
        assert "North" in "".join(t.text or "" for t in first.iter(f"{a}t"))


def test_blank_mode_keeps_cells():
    tpl = build_flat_template()
    m = flat_manifest(tpl, merge={"columns": ["region"], "mode": "blank"})
    data, rep = render(tpl, m, flat_rows())
    assert rep.ok and structural_check(data) == []
    prs = Presentation(io.BytesIO(data))
    table = [sh for sh in prs.slides[0].shapes if sh.has_table][0].table
    assert [table.cell(r, 0).text for r in range(1, 7)] == ["North", "", "", "South", "", ""]
    assert 'vMerge' not in str(table._tbl.xml)


def test_structural_check_catches_broken_merge():
    tpl = build_flat_template()
    m = flat_manifest(tpl, merge={"columns": ["region"]})
    data, _ = render(tpl, m, flat_rows())
    import zipfile

    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            body = zin.read(item)
            if item.filename == "ppt/slides/slide1.xml":
                body = body.replace(b'rowSpan="3"', b'rowSpan="5"', 1)
            zout.writestr(item, body)
    assert any("rowSpan=5" in p for p in structural_check(out.getvalue()))


def test_arrow_formatter():
    from otpl.text import apply_filters, parse_filters

    assert [apply_filters(v, parse_filters("|arrow:0.01")) for v in (0.05, -0.2, 0.004)] == ["▲", "▼", "▬"]
