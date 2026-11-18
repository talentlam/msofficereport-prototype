"""Open XML schema/semantic validation (openxml-audit): the LibreOffice-free check for PowerPoint's repair prompt."""
import io
import zipfile

import pytest

from otpl.engine import render
from otpl.qa import ooxml_validate

pytest.importorskip("openxml_audit")


def _corrupt(data: bytes, part: str, old: bytes, new: bytes) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for item in zin.infolist():
            body = zin.read(item)
            if item.filename == part:
                assert old in body
                body = body.replace(old, new, 1)
            z.writestr(item, body)
    return out.getvalue()


def test_sample_render_is_schema_valid(t1, m1, payload):
    _, rep = render(t1, m1, payload, validate_ooxml=True)
    v = rep.ooxml_validation
    assert v is not None and v["valid"], v["errors"][:5]
    assert not any(f.code == "ooxml_invalid" for f in rep.findings)


def test_merged_paginated_table_is_schema_valid():
    from test_formatting import build_flat_template, flat_manifest, flat_rows

    tpl = build_flat_template()
    m = flat_manifest(tpl, merge={"columns": ["region", "product"]},
                      rules=[{"cell": "margin", "scale": {"stops": [[0, "#F8696B"], [0.4, "#63BE7B"]]}}])
    p = flat_rows(regions=("North", "South"), products=[f"P{k}" for k in range(12)])
    for k, row in enumerate(p["sales"]["rows"][:-1]):
        row["cells"]["product"] = f"Product {k // 3}"
    data, rep = render(tpl, m, p, validate_ooxml=True)
    assert rep.slides_out > 1 and rep.ooxml_validation["valid"], rep.ooxml_validation["errors"][:5]


def test_chart_axis_ids_in_schema_range(t1, m1, payload):
    """Microsoft's Open XML SDK allows 0..2147483647 (openxml-audit only checks the lower bound)."""
    import re

    data, _ = render(t1, m1, payload)
    z = zipfile.ZipFile(io.BytesIO(data))
    charts = [n for n in z.namelist() if n.startswith("ppt/charts/chart") and n.endswith(".xml")]
    assert charts
    for n in charts:
        xml = z.read(n).decode()
        ax = re.findall(r'<c:axId val="(-?\d+)"', xml)
        cross = re.findall(r'<c:crossAx val="(-?\d+)"', xml)
        vals = [int(v) for v in ax + cross]
        assert vals and all(0 <= v <= 2147483647 for v in vals), (n, vals)
        assert set(cross) <= set(ax), "every crossAx must still point at an axis"


def test_normalize_chart_ids_avoids_collisions():
    from lxml import etree

    from otpl.render import C, normalize_chart_ids

    xml = (f'<c:chartSpace xmlns:c="{C[1:-1]}"><c:axId val="-5"/><c:axId val="{2**31 - 5}"/>'
           f'<c:crossAx val="-5"/><c:axId val="-7"/></c:chartSpace>')

    class FakeChart:
        _chartSpace = etree.fromstring(xml)

    normalize_chart_ids(FakeChart)
    vals = [int(e.get("val")) for e in FakeChart._chartSpace]
    assert vals[0] == vals[2] and vals[0] != vals[1] and len({vals[0], vals[1], vals[3]}) == 3
    assert all(0 <= v <= 2147483647 for v in vals)


def test_validator_catches_corruption(t1, m1, payload):
    data, _ = render(t1, m1, payload)
    bad = _corrupt(data, "ppt/slides/slide1.xml", b"<p:spTree>", b"<p:spTree><p:bogus/>")
    res = ooxml_validate(bad)
    assert res is not None and not res["valid"]
    assert any("bogus" in (e["message"] + str(e["node"])) for e in res["errors"])


def test_api_validate_reports_ooxml(t1, m1, payload):
    import json

    from fastapi.testclient import TestClient

    from otpl.api import app

    r = TestClient(app).post("/api/validate", files={"template": ("t.pptx", t1)},
                             data={"manifest": m1.model_dump_json(), "payload": json.dumps(payload)})
    assert r.status_code == 200, r.text
    body = r.json()
    rep = body.get("report", body)
    assert rep["ooxml_validation"]["valid"] is True
