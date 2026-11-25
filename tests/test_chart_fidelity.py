"""Chart fidelity: every chart family in tests/chart_gallery.py must decompose, render and round-trip exactly.

1. decomposition: the analyzer reads each chart (no crash on bubble / stock / of-pie), with the right kind and the
   chart's own data as its sample, so previews look like the design;
2. data: new data (same shape, more, fewer) lands in the chart caches, and the embedded workbook agrees with them
   (otherwise PowerPoint's "Edit Data" would change the chart);
3. pixels: rendering the template's own data gives the template back, pixel for pixel (LibreOffice; skipped
   without it). The bar is 99.5% of the chart area at zero tolerance; today every chart is 100%.
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import zipfile

import openpyxl
import pytest
from lxml import etree
from PIL import Image, ImageChops
from pptx import Presentation

from otpl.analyze import analyze
from otpl.chartdata import NS, read_chart
from otpl.contract import sample_payload, validate_payload
from otpl.engine import render
from otpl.models import Manifest

from chart_gallery import GALLERY, build  # tests/ is on sys.path (rootdir conftest)

KINDS = {"scatter_lines": "xy", "bubble": "bubble", "waterfall": "waterfall"}


@pytest.fixture(scope="module")
def gallery():
    data, expected = build()
    m = Manifest.model_validate(analyze(data, "gallery")["manifest"])
    return data, expected, m


def _charts(pptx: bytes) -> dict[str, etree._Element]:
    prs = Presentation(io.BytesIO(pptx))
    return {sh.name.removeprefix("slot:"): sh.chart_part._element for s in prs.slides for sh in s.shapes if sh.has_chart}


def _close(a, b):
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-9
    return a == b


def test_every_chart_decomposes_with_its_own_data(gallery):
    _, expected, m = gallery
    slots = {s.id: s for s in m.slots if s.type == "chart"}
    assert set(slots) == {name for name, _, _ in GALLERY}
    for name, exp in expected.items():
        assert slots[name].chart_kind == KINDS.get(name, "category"), name
        assert _close(slots[name].sample, exp), name
    p = sample_payload(m)
    assert validate_payload(m, p) == []
    for name, exp in expected.items():
        assert isinstance(p[name], list), name  # the contract is flat: a list of rows
        from otpl.flat import chart_to_internal

        assert _close(chart_to_internal(slots[name], p[name]), exp), name


def _variant(exp: dict, how: str, name: str = "") -> dict:
    if "rows" in exp:  # waterfall steps: change the values, keep the total reconciled
        rows = [dict(r) for r in exp["rows"]]
        if how == "more":
            rows[-1:-1] = [{"label": "Tax", "value": -2, "kind": "change"}, {"label": "FX", "value": 3, "kind": "change"}]
        if how == "fewer":
            rows = [r for r in rows if r["label"] != "Growth"]
        run = 0
        for r in rows:
            if r["kind"] == "start":
                r["value"] = round(r["value"] * 1.5, 2); run = r["value"]
            elif r["kind"] == "change":
                r["value"] = round(r["value"] * 1.5, 2); run += r["value"]
            else:
                r["value"] = round(run, 2)
        return {"rows": rows}
    if "categories" in exp:
        cats = [f"Item {chr(65 + i)}" for i in range(len(exp["categories"]))]
        series = [{"name": s["name"], "values": [round(v * 1.3 + i * 0.7, 2) for i, v in enumerate(s["values"])]} for s in exp["series"]]
        if how == "more":
            cats += ["Item X", "Item Y"]
            series = [{**s, "values": s["values"] + [1.5, 2.5]} for s in series] + ([] if name.startswith("stock") else [{"name": "Extra", "values": [1.0] * len(cats)}])
        if how == "fewer":
            cats = cats[:-1]
            series = [{**s, "values": s["values"][:-1]} for s in series[:max(1, len(series) - 1)]]
        return {"categories": cats, "series": series}
    series = [{"name": s["name"], "points": [[p[0], p[1] * 1.5] + p[2:] for p in s["points"]]} for s in exp["series"]]
    if how == "more":
        series.append({"name": "Extra", "points": [[p[0] + 0.5, p[1] + 1] + p[2:] for p in series[0]["points"]]})
    if how == "fewer":
        series = series[:1]
    return {"series": series}


def _workbook_agrees(chart_space, pptx: bytes, part_name: str) -> None:
    z = zipfile.ZipFile(io.BytesIO(pptx))
    rels = etree.fromstring(z.read(part_name.replace("charts/", "charts/_rels/") + ".rels"))
    target = next(r.get("Target") for r in rels if r.get("Type", "").endswith("/package"))
    ws = openpyxl.load_workbook(io.BytesIO(z.read("ppt/" + target.replace("../", "")))).worksheets[0]
    for f in chart_space.iterfind(".//c:f", NS):
        cache = f.getnext()
        rng = f.text.split("!")[-1].replace("$", "")
        cells = [c for row in ws[rng] for c in row] if ":" in rng else [ws[rng]]
        pts = {int(p.get("idx")): p.findtext("c:v", namespaces=NS) for p in cache.iterfind("c:pt", NS)}
        for i, cell in enumerate(cells):
            v = pts.get(i)
            if v is None:
                assert cell.value in (None, ""), (f.text, i)
            elif isinstance(cell.value, (int, float)):
                assert abs(float(v) - cell.value) < 1e-9, (f.text, i)
            else:
                assert str(cell.value) == v, (f.text, i)


@pytest.mark.parametrize("how", ["same", "more", "fewer"])
def test_new_data_lands_in_the_chart_and_its_workbook(gallery, how):
    template, expected, m = gallery
    payload = {name: _variant(exp, how, name) for name, exp in expected.items()}
    out, rep = render(template, m, payload, qa=False, validate_ooxml=False)
    assert not [f for f in rep.findings if f.level == "error"], [f.message for f in rep.findings if f.level == "error"]
    prs = Presentation(io.BytesIO(out))
    for s in prs.slides:
        for sh in s.shapes:
            if not sh.has_chart:
                continue
            name = sh.name.removeprefix("slot:")
            got = read_chart(sh.chart_part._element)["data"]
            assert _close(got, payload[name]), (name, how)
            _workbook_agrees(sh.chart_part._element, out, sh.chart_part.partname.lstrip("/"))


def test_stock_chart_rejects_the_wrong_number_of_series(gallery):
    template, expected, m = gallery
    bad = {**expected["stock_ohlc"], "series": expected["stock_ohlc"]["series"] + [{"name": "Volume", "values": [1] * 5}]}
    _, rep = render(template, m, {**expected, "stock_ohlc": bad}, qa=False, validate_ooxml=False)
    assert [f.code for f in rep.findings if f.level == "error"] == ["stock_series"]


@pytest.mark.parametrize("how", ["same", "more", "fewer"])
def test_rendering_adds_no_ooxml_errors(gallery, how):
    from otpl.qa import ooxml_validate

    template, expected, m = gallery
    out, _ = render(template, m, {n: _variant(e, how, n) for n, e in expected.items()}, qa=False, validate_ooxml=False)
    errs = lambda d: {(e["part"], e["message"]) for e in ooxml_validate(d).get("errors", []) if "less than minimum 0" not in e["message"]}  # noqa: E731
    assert errs(out) - errs(template) == set()


@pytest.mark.skipif(not shutil.which("soffice") or not shutil.which("pdftoppm"), reason="needs LibreOffice and poppler")
def test_pixels_round_trip(gallery, tmp_path):
    template, _, m = gallery
    out, _ = render(template, m, sample_payload(m), qa=False, validate_ooxml=False)
    (tmp_path / "t.pptx").write_bytes(template)
    (tmp_path / "r.pptx").write_bytes(out)
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(tmp_path / "t.pptx"), str(tmp_path / "r.pptx")],
                   check=True, capture_output=True, timeout=600)
    prs = Presentation(io.BytesIO(template))
    for k, s in enumerate(prs.slides, 1):
        sh = next(x for x in s.shapes if x.has_chart)
        imgs = []
        for stem in ("t", "r"):
            base = tmp_path / f"{stem}{k}"
            subprocess.run(["pdftoppm", "-r", "72", "-png", "-singlefile", "-f", str(k), "-l", str(k), str(tmp_path / f"{stem}.pdf"), str(base)], check=True)
            imgs.append(Image.open(f"{base}.png").convert("RGB"))
        W, H = imgs[0].size
        box = (int(sh.left / prs.slide_width * W), int(sh.top / prs.slide_height * H),
               int((sh.left + sh.width) / prs.slide_width * W), int((sh.top + sh.height) / prs.slide_height * H))
        r, g, bl = ImageChops.difference(imgs[0].crop(box), imgs[1].crop(box)).split()
        worst = ImageChops.lighter(ImageChops.lighter(r, g), bl)  # largest channel difference per pixel
        same = worst.histogram()[0] / (worst.width * worst.height)
        assert same >= 0.995, f"{sh.name}: {same:.2%} of the chart's pixels match"


def test_waterfall_bars_take_their_kinds_look_wherever_they_are(gallery):
    """Falls moved to other positions still get the fall colour; start and total keep theirs."""
    from otpl.chartdata import write_waterfall  # noqa: F401  (the path under test)

    template, expected, m = gallery
    steps = [{"label": "Open", "value": 50, "kind": "start"}, {"label": "Fees", "value": -5, "kind": "change"},
             {"label": "Income", "value": 8, "kind": "change"}, {"label": "Tax", "value": -2, "kind": "change"},
             {"label": "Close", "value": 51, "kind": "total"}]
    out, rep = render(template, m, {**expected, "waterfall": {"rows": steps}}, qa=False, validate_ooxml=False)
    assert not [f for f in rep.findings if f.level == "error"]
    cs = _charts(out)["waterfall"]
    vser = cs.findall(".//c:barChart/c:ser", NS)[1]
    fills = {int(d.find("c:idx", NS).get("val")): d.find(".//{http://schemas.openxmlformats.org/drawingml/2006/main}schemeClr").get("val")
             for d in vser.findall("c:dPt", NS)}
    assert fills == {0: "accent1", 1: "accent3", 3: "accent3", 4: "accent1"}  # rises (2) keep the series colour
    assert read_chart(cs)["data"]["rows"] == steps


def test_waterfall_reports_a_total_that_does_not_add_up(gallery):
    template, expected, m = gallery
    bad = [dict(r) for r in expected["waterfall"]["rows"]]
    bad[-1]["value"] = 99
    _, rep = render(template, m, {**expected, "waterfall": {"rows": bad}}, qa=False, validate_ooxml=False)
    assert [f.code for f in rep.findings if f.level == "error"] == ["waterfall_data"]


def test_waterfall_steps_from_snowflake_style_rows():
    from otpl.data import _shape_steps

    rows = [{"LABEL": "Opening value", "VALUE": 100, "KIND": "START"}, {"LABEL": "Fees", "VALUE": -1, "KIND": "CHANGE"}]
    assert _shape_steps(rows, {}) == [{"label": "Opening value", "value": 100, "kind": "start"}, {"label": "Fees", "value": -1, "kind": "change"}]
    assert _shape_steps([{"STEP": "Fees", "AMT": -1}], {"label": "STEP", "value": "AMT"}) == [{"label": "Fees", "value": -1}]


# ------------------------------------------------------------------ data sources: wiring query columns to the chart
def test_chart_columns_wired_by_name_whatever_their_case_or_order():
    from otpl.data import _shape_chart

    rows = [{"DAY": "D1", "CL": 11, "OP": 10, "HI": 12, "LO": 9}, {"DAY": "D2", "CL": 13, "OP": 12, "HI": 14, "LO": 11}]
    m = {"category": "day", "series": {"Open": "op", "High": "hi", "Low": "lo", "Close": "cl"}}
    assert _shape_chart(rows, {"map": m}) == {"categories": ["D1", "D2"], "series": [
        {"name": "Open", "values": [10, 12]}, {"name": "High", "values": [12, 14]}, {"name": "Low", "values": [9, 11]}, {"name": "Close", "values": [11, 13]}]}
    # no map: by position, as before
    assert _shape_chart([{"a": "x", "b": 1, "c": 2}], {})["series"] == [{"name": "b", "values": [1]}, {"name": "c", "values": [2]}]


def test_named_series_land_where_the_template_has_them(gallery):
    """Sent in any order, a series named like a template series takes that series' place: its look and, in a combo, its plot."""
    template, expected, m = gallery
    combo = expected["combo_column_line"]
    flipped = {**combo, "series": list(reversed(combo["series"]))}  # "Peer group" (the line) sent first
    out, _ = render(template, m, {**expected, "combo_column_line": flipped}, qa=False, validate_ooxml=False)
    cs = _charts(out)["combo_column_line"]
    line = cs.find(".//c:lineChart", NS)
    assert [s.findtext("c:tx//c:v", namespaces=NS) for s in line.findall("c:ser", NS)] == ["Peer group"]
    assert _close(read_chart(cs)["data"], combo)


def test_points_from_rows_and_from_excel(gallery):
    from otpl.data import _shape_points, excel_payload_template, payload_from_excel

    rows = [{"FUND": "A", "RISK": 1, "RET": 2, "AUM": 5}, {"FUND": "A", "RISK": 2, "RET": 3, "AUM": 6}, {"FUND": "B", "RISK": 1.5, "RET": 1, "AUM": 4}]
    assert _shape_points(rows, {"series": "fund", "x": "risk", "y": "ret", "size": "aum"}) == {"series": [
        {"name": "A", "points": [[1, 2, 5], [2, 3, 6]]}, {"name": "B", "points": [[1.5, 1, 4]]}]}
    assert _shape_points([{"x": 1, "y": 2}], {}) == {"series": [{"name": "Series 1", "points": [[1, 2]]}]}
    _, expected, m = gallery
    back = payload_from_excel(excel_payload_template(m), m)
    from otpl.flat import chart_to_internal

    slots = {s.id: s for s in m.slots}
    for name in ("scatter_lines", "bubble", "waterfall"):
        assert isinstance(back[name], list), name  # flat rows
        assert _close(chart_to_internal(slots[name], back[name]), expected[name]), name


# ------------------------------------------------------------------ colours by name
def _fills(ser) -> dict[int, str]:
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    out = {}
    for d in ser.findall("c:dPt", NS):
        c = d.find(f"c:spPr/{a}solidFill/*", NS)
        if c is not None:
            out[int(d.find("c:idx", NS).get("val"))] = c.get("val")
    return out


def test_slices_keep_their_colour_whatever_the_order(gallery):
    template, expected, m0 = gallery
    m = m0.model_copy(update={"name_colors": {"Equity": "accent4", "Cash": "#808080"}})
    pie = {"categories": ["CASH", "Real estate", "equity", "Fixed income"], "series": [{"name": "Weight", "values": [10, 35, 30, 25]}]}
    out, _ = render(template, m, {**expected, "pie_exploded": pie}, qa=False, validate_ooxml=False)
    fills = _fills(_charts(out)["pie_exploded"].find(".//c:ser", NS))
    assert fills[0] == "808080" and fills[2] == "accent4"  # by name, ignoring case
    assert {fills[1], fills[3]} <= {"accent1", "accent2", "accent3", "accent5", "accent6"} and fills[1] != fills[3]  # others: unused theme colours


def test_series_take_their_colour_by_name_and_unlisted_charts_are_untouched(gallery):
    template, expected, m0 = gallery
    m = m0.model_copy(update={"name_colors": {"benchmark": "#112233"}})
    out, _ = render(template, m, expected, qa=False, validate_ooxml=False)
    plain, _ = render(template, m0, expected, qa=False, validate_ooxml=False)
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    col = _charts(out)["column_clustered"]
    bench = next(s for s in col.findall(".//c:ser", NS) if s.findtext("c:tx//c:v", namespaces=NS) == "Benchmark")
    assert bench.find(f"c:spPr/{a}solidFill/{a}srgbClr", NS).get("val") == "112233"
    line = next(s for s in _charts(out)["line_markers"].findall(".//c:ser", NS) if s.findtext("c:tx//c:v", namespaces=NS) == "Benchmark")
    assert line.find(f"c:spPr/{a}ln/{a}solidFill/{a}srgbClr", NS).get("val") == "112233"  # a line is coloured by its stroke
    pie_a, pie_b = (etree.tostring(_charts(x)["doughnut"]) for x in (out, plain))
    assert pie_a == pie_b  # no "Benchmark" in it: left exactly as designed


def test_colouring_adds_no_ooxml_errors(gallery):
    from otpl.qa import ooxml_validate

    template, expected, m0 = gallery
    m = m0.model_copy(update={"name_colors": {"Equity": "accent4", "Benchmark": "#112233", "Fund A": "accent2", "Weight": "accent6"}})
    out, _ = render(template, m, expected, qa=False, validate_ooxml=False)
    errs = lambda d: {(e["part"], e["message"]) for e in ooxml_validate(d).get("errors", []) if "less than minimum 0" not in e["message"]}  # noqa: E731
    assert errs(out) - errs(template) == set()


# ------------------------------------------------------------------ axis, label formats, highlight rules, title placeholders
@pytest.fixture(scope="module")
def styled():
    """The gallery with a {{placeholder}} in the column chart's title and data labels on."""
    data, expected = build()
    prs = Presentation(io.BytesIO(data))
    for s in prs.slides:
        for sh in s.shapes:
            if sh.has_chart and sh.name == "slot:column_clustered":
                sh.chart.has_title = True
                sh.chart.chart_title.text_frame.text = "Returns to {{report.period}}"
                sh.chart.plots[0].has_data_labels = True
    buf = io.BytesIO()
    prs.save(buf)
    t = buf.getvalue()
    return t, expected, Manifest.model_validate(analyze(t, "styled")["manifest"])


def test_placeholders_in_chart_titles(styled):
    template, expected, m = styled
    assert "report.period" in m.tokens  # part of the data contract
    out, rep = render(template, m, {**expected, "report": {"period": "Q3 2026"}}, qa=False, validate_ooxml=False)
    cs = _charts(out)["column_clustered"]
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    assert "".join(t.text for t in cs.iterfind(f".//c:title//{a}t", NS)) == "Returns to Q3 2026"


def test_axis_label_format_and_rules(styled):
    from otpl.qa import ooxml_validate

    template, expected, m0 = styled
    slots = [s.model_validate({**s.model_dump(), "axis": {"min": -5, "max": 10, "major_unit": 2.5, "number_format": "0.0"}, "label_format": "0.0%",
                                  "rules": [{"when": "negative", "color": "#C00000"}, {"when": "max", "series": "Benchmark", "color": "accent6"}]})
             if s.id == "column_clustered" else s for s in m0.slots]
    m = Manifest.model_validate({**m0.model_dump(), "slots": [s.model_dump() for s in slots]})
    col = {**expected["column_clustered"], "series": [{"name": "Portfolio", "values": [4.3, -2.5, 3.5, -1.0]}, *expected["column_clustered"]["series"][1:]]}
    out, rep = render(template, m, {**expected, "column_clustered": col, "report": {"period": "Q3"}}, qa=False, validate_ooxml=False)
    cs = _charts(out)["column_clustered"]
    ax = cs.find(".//c:valAx", NS)
    assert (ax.find("c:scaling/c:min", NS).get("val"), ax.find("c:scaling/c:max", NS).get("val"), ax.find("c:majorUnit", NS).get("val")) == ("-5", "10", "2.5")
    assert ax.find("c:numFmt", NS).get("formatCode") == "0.0"
    assert {d.find("c:numFmt", NS).get("formatCode") for d in cs.iterfind(".//c:dLbls", NS)} == {"0.0%"}
    sers = cs.findall(".//c:ser", NS)
    assert _fills(sers[0]) == {1: "C00000", 3: "C00000"}  # the negative bars
    assert _fills(sers[1]) == {1: "accent6"}  # Benchmark's largest value (4.4)
    errs = lambda d: {(e["part"], e["message"]) for e in ooxml_validate(d).get("errors", []) if "less than minimum 0" not in e["message"]}  # noqa: E731
    assert errs(out) - errs(template) == set()


# ------------------------------------------------------------------ decomposition: names and plain chart types
def test_plain_chart_type_names(gallery):
    from otpl.chartdata import describe_chart

    template, _, _ = gallery
    labels = {k: describe_chart(cs) for k, cs in _charts(template).items()}
    assert labels["column_clustered"] == "Clustered column" and labels["bar_stacked_100"] == "100% stacked bar"
    assert labels["line_markers"] == "Line with markers" and labels["waterfall"] == "Waterfall"
    assert labels["combo_column_line"].startswith("Combo: clustered column + line")
    assert labels["stock_ohlc"] == "Stock (open-high-low-close)" and labels["bar_of_pie"] == "Bar of pie"
    assert labels["scatter_lines"] == "Scatter with straight lines" and labels["radar_filled"] == "Filled radar"


def test_charts_are_named_after_their_slide_and_keep_their_name_on_re_upload():
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    from otpl.analyze import carry_over

    def deck(title: str) -> bytes:
        prs = Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = title
        cd = CategoryChartData()
        cd.categories = ["A", "B"]
        cd.add_series("S", [1, 2])
        s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1.5), Inches(6), Inches(4), cd)
        b = io.BytesIO()
        prs.save(b)
        return b.getvalue()

    a1 = analyze(deck("Performance vs benchmark"), "t")
    assert [s["id"] for s in a1["manifest"]["slots"]] == ["performance_vs_benchmark_chart"]
    assert [s["id"] for s in analyze(deck(""), "t")["manifest"]["slots"]] == ["chart_s1"]
    # the slide was retitled: the chart's id, and so its bindings and data, stay the same
    a2 = analyze(deck("Returns"), "t")
    merged, _ = carry_over(Manifest.model_validate(a1["manifest"]), Manifest.model_validate(a2["manifest"]), a2["slides"])
    assert [s.id for s in merged.slots] == ["performance_vs_benchmark_chart"]
