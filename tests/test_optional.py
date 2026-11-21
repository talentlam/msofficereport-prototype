"""Optional components and placeholders with no data: the deck is still made, nothing from the template shows through."""
import io

from pptx import Presentation

from otpl.engine import render
from otpl.qa import structural_check
from otpl.sample import build_template, sample_manifest, sample_payload

ABSENT = ("returns", "allocation_chart", "outlook")


def test_optional_absent_components_are_cleared_not_left_as_examples():
    m = sample_manifest()
    for s in m.slots:
        if s.id in ABSENT:
            s.optional = True
    m.optional_tokens = [*m.optional_tokens, "client.name"]
    p = sample_payload()
    for k in ABSENT:
        p.pop(k)
    p["client"].pop("name")
    out, rep = render(build_template(), m, p)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    how = {f.slot: f.message for f in rep.findings if f.code == "slot_absent"}
    assert how == {"returns": "optional, no data: header only", "allocation_chart": "optional, no data: removed",
                   "outlook": "optional, no data: emptied"}
    assert any(f.code == "optional_token_blank" for f in rep.findings)
    prs = Presentation(io.BytesIO(out))
    names = [sh.name for sl in prs.slides for sh in sl.shapes]
    assert "slot:allocation_chart" not in names
    for sl in prs.slides:
        for sh in sl.shapes:
            if sh.has_text_frame:
                assert "{{" not in sh.text_frame.text, sh.name
            if sh.has_table:
                assert not any("{{" in c.text for r in sh.table.rows for c in r.cells), sh.name
            if sh.name == "slot:returns":
                assert len(sh.table.rows) == 1
            if sh.name == "slot:outlook":
                assert sh.text_frame.text == ""
    assert structural_check(out) == []


def test_required_absent_is_still_an_error():
    m = sample_manifest()
    p = sample_payload()
    p.pop("returns")
    _, rep = render(build_template(), m, p)
    assert any(f.code == "slot_missing" and f.slot == "returns" for f in rep.findings)
