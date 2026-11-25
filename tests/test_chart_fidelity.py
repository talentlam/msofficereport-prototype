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
        got = {**p[name], **({"series": [{k: v for k, v in ser.items() if k != "style"} for ser in p[name]["series"]]} if "series" in p[name] else {})}
        assert _close(got, exp), name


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
