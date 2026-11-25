"""In-place template edits: change a label, make a placeholder, hard-code it, switch fixed <-> component."""
import io
import json

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Pt

from otpl.analyze import analyze
from otpl.api import app
from otpl.engine import render
from otpl.models import Manifest
from otpl.sample import build_template, sample_manifest, sample_payload
from otpl.template_edit import edit_and_analyze, edit_template, splice_paragraph

T = build_template("v1")
M = sample_manifest(T)
COVER, SUMMARY = 256, 258


def _id(name: str, slide_id: int = COVER) -> int:
    """Shape id by name, so tests don't depend on how many shapes come before it."""
    prs = Presentation(io.BytesIO(T))
    return next(sh.shape_id for sh in prs.slides.get(slide_id).shapes if sh.name == name)


KICKER, CLIENT, DATE, NOTE = (_id(n) for n in ("cover_kicker", "cover_client", "cover_date", "cover_note"))


def _shape(data: bytes, slide_id: int, shape_id: int):
    prs = Presentation(io.BytesIO(data))
    return next(sh for sh in prs.slides.get(slide_id).shapes if sh.shape_id == shape_id)


def test_splice_keeps_formatting_of_untouched_runs():
    prs = Presentation()
    tb = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, 100, 100)
    p = tb.text_frame.paragraphs[0]
    a, b = p.add_run(), p.add_run()
    a.text, b.text = "Prepared for ", "Acme Corp"
    a.font.size, b.font.bold = Pt(12), True
    splice_paragraph(p, 13, 22, "{{client.name}}")
    assert [r.text for r in p.runs] == ["Prepared for ", "{{client.name}}"]
    assert p.runs[1].font.bold and p.runs[0].font.size == Pt(12)
    splice_paragraph(p, 9, 15, "")  # across both runs: "for {{" -> ""
    assert "".join(r.text for r in p.runs) == "Prepared client.name}}" and p.runs[-1].font.bold


def test_edit_label_and_make_placeholder_then_render():
    data = edit_template(T, [
        {"op": "replace_text", "slide_id": COVER, "shape_id": KICKER, "find": "QUARTERLY", "replace": "ANNUAL"},
        {"op": "replace_range", "slide_id": COVER, "shape_id": NOTE, "frame": 0, "para": 0, "start": 0, "end": 4, "text": "{{note.kind}}"},
    ])
    assert _shape(data, COVER, KICKER).text_frame.text == "ANNUAL INVESTMENT REPORT"
    a = analyze(data, "x", M)
    assert "note.kind" in a["manifest"]["tokens"]
    m = Manifest.model_validate(a["manifest"])
    payload = {**sample_payload(), "note": {"kind": "Sample"}}
    out, rep = render(data, m, payload)
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    assert _shape(out, COVER, NOTE).text_frame.text == "Sample data for illustration only"


def test_hard_code_a_placeholder():
    data = edit_template(T, [{"op": "replace_text", "slide_id": COVER, "shape_id": CLIENT, "find": "{{client.name}}", "replace": "Acme Corp"}])
    assert _shape(data, COVER, CLIENT).text_frame.text == "Prepared for Acme Corp"
    assert "{{" not in _shape(data, COVER, CLIENT).text_frame.text


def test_make_fixed_and_back_survives_reupload():
    out = edit_and_analyze(T, M, [{"op": "make_fixed", "slide_id": SUMMARY, "shape_id": 15}])
    ids = [s["id"] for s in out["manifest"]["slots"]]
    assert "allocation" not in ids and "allocation_chart" in ids
    assert out["manifest"]["static_shapes"][0]["shape_id"] == 15 and out["manifest"]["version"] == M.version
    shape = next(s for s in out["slides"][2]["shapes"] if s["shape_id"] == 15)
    assert shape["fixed"] and shape["slot_id"] is None
    # re-uploading the original file keeps it fixed
    m2 = Manifest.model_validate(out["manifest"])
    again = analyze(T, "x", m2)
    assert "allocation" not in [s["id"] for s in again["manifest"]["slots"]]
    # and it renders with the table left as designed
    _, rep = render(out["template"], m2, sample_payload())
    assert rep.ok
    back = edit_and_analyze(out["template"], m2, [{"op": "make_component", "slide_id": SUMMARY, "shape_id": 15}])
    assert "allocation" in [s["id"] for s in back["manifest"]["slots"]] and not back["manifest"]["static_shapes"]


def test_make_text_box_a_component():
    out = edit_and_analyze(T, M, [{"op": "make_component", "slide_id": COVER, "shape_id": NOTE, "slot_id": "Cover note"}])
    slot = next(s for s in out["manifest"]["slots"] if s["id"] == "cover_note")
    assert slot["type"] == "rich_text" and _shape(out["template"], COVER, NOTE).name == "slot:cover_note"
    assert out["mapping"]["new"] == ["cover_note"]


def test_api_template_edit():
    c = TestClient(app)
    r = c.post("/api/template/edit", files={"template": ("t.pptx", T)},
               data={"manifest": M.model_dump_json(), "ops": json.dumps([{"op": "replace_text", "slide_id": 256, "shape_id": KICKER, "find": "QUARTERLY", "replace": "HALF-YEAR"}])})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["template_b64"] and body["filename"] == "t.pptx"
    cover = next(s for s in body["slides"][0]["shapes"] if s["shape_id"] == KICKER)
    assert cover["paragraphs"][0]["text"] == "HALF-YEAR INVESTMENT REPORT"
    bad = c.post("/api/template/edit", files={"template": ("t.pptx", T)},
                 data={"ops": json.dumps([{"op": "replace_text", "slide_id": 256, "shape_id": KICKER, "find": "nope", "replace": "x"}])})
    assert bad.status_code == 400 and "not found" in bad.text


def test_replace_all_and_retoken_across_the_deck():
    data = edit_template(T, [{"op": "replace_all", "find": "Quarterly investment report", "replace": "{{report.title}}"}])
    a = analyze(data)
    assert "report.title" in a["manifest"]["tokens"]
    footers = [p["text"] for s in a["slides"] for sh in s["shapes"] if sh["name"] == "footer" for p in sh["paragraphs"]]
    assert footers and all("{{report.title}}" in f for f in footers)
    renamed = edit_template(data, [{"op": "retoken", "path": "period.end", "to": "period.close"}])
    toks = analyze(renamed)["manifest"]
    assert "period.end" not in toks["tokens"] and "period.close" in toks["tokens"]
    cover = _shape(renamed, COVER, DATE).text_frame.text
    assert cover == "Period ending {{period.close|date:%B %d, %Y}}"  # filters kept


def test_paragraphs_carry_font_hints():
    a = analyze(T)
    kicker = next(sh for sh in a["slides"][0]["shapes"] if sh["name"] == "cover_kicker")
    assert kicker["paragraphs"][0]["size"] > 0 and "bold" in kicker["paragraphs"][0]


def test_format_endpoint():
    c = TestClient(app)
    r = c.post("/api/format", json={"value": 524400, "formats": ["currency", "number", "pct:1", "date:%B %Y", ""]}).json()["results"]
    assert r["currency"] == "$524,400" and r["number"] == "524,400" and r[""] == "524400" and r["date:%B %Y"] is None


def test_bindings_field_set_rename_remove():
    from otpl.sample import SAMPLE_BINDINGS

    c = TestClient(app)
    covered = c.post("/api/bindings/field", json={"bindings": SAMPLE_BINDINGS, "path": "client.name"}).json()["binding"]
    assert covered["field"] == "client" and not covered["exact"] and "SELECT client" in covered["query"]
    q = "SELECT 'Annual' AS kind"
    r = c.post("/api/bindings/field", json={"bindings": SAMPLE_BINDINGS, "path": "report.kind", "set": {"query": q}}).json()
    assert r["binding"] == {"field": "report.kind", "exact": True, "query": q, "shape": "value"}
    assert r["bindings"].startswith(SAMPLE_BINDINGS.rstrip("\n"))  # appended: comments kept
    from otpl.data import resolve_bindings
    from otpl.sample import sample_data_workbook

    payload, _ = resolve_bindings(r["bindings"], sample_data_workbook())
    assert payload["report"]["kind"] == "Annual" and payload["client"]["name"]
    ren = c.post("/api/bindings/field", json={"bindings": r["bindings"], "path": "report.kind", "rename_to": "report.type"}).json()
    assert ren["binding"]["field"] == "report.type"
    gone = c.post("/api/bindings/field", json={"bindings": ren["bindings"], "path": "report.type", "remove": True}).json()
    assert gone["binding"] is None and "report.type" not in gone["bindings"]
    bad = c.post("/api/bindings/field", json={"bindings": "", "path": "x", "set": {"query": " "}})
    assert bad.status_code == 400


def test_display_copy_marks_placeholders():
    from otpl.template_edit import display_copy

    data = display_copy(T)
    sh = _shape(data, COVER, CLIENT)
    assert sh.text_frame.text == "Prepared for ‹client.name›"
    runs = sh.text_frame.paragraphs[0].runs
    label = next(r for r in runs if r.text == "‹client.name›")
    other = next(r for r in runs if r is not label)
    from pptx.enum.text import MSO_UNDERLINE

    assert label.font.underline == MSO_UNDERLINE.DOTTED_LINE and not other.font.underline
    assert label.font.bold and str(label.font.color.rgb) == str(other.font.color.rgb)  # its own style, not recoloured
    assert "{{" not in _shape(data, COVER, DATE).text_frame.text
    r = TestClient(app).post("/api/template/display", files={"template": ("t.pptx", T)})
    assert r.status_code == 200 and r.json()["file_b64"] and r.json()["values"] is False
    raw = TestClient(app).post("/api/template/display?format=pptx", files={"template": ("t.pptx", T)})
    assert raw.headers["content-type"].startswith("application/vnd.openxmlformats")


def test_display_copy_with_values():
    from otpl.template_edit import display_copy

    data = display_copy(T, sample_payload(), "en-US")
    assert _shape(data, COVER, CLIENT).text_frame.text.startswith("Prepared for ") and "‹" not in _shape(data, COVER, CLIENT).text_frame.text
    cover_date = _shape(data, COVER, DATE).text_frame.text
    assert cover_date.startswith("Period ending ") and "{{" not in cover_date and "‹" not in cover_date
    page = [sh for sh in Presentation(io.BytesIO(data)).slides[1].shapes if sh.name == "page_number"][0]
    assert page.text_frame.text == "‹slide.number› / ‹slide.count›"  # filled at render time
    missing = display_copy(T, {}, "en-US")
    assert _shape(missing, COVER, CLIENT).text_frame.text == "Prepared for ‹client.name›"


def test_display_copy_fills_components_with_values():
    from otpl.template_edit import display_copy

    pl = sample_payload()
    data = display_copy(T, pl, "en-US", M)
    prs = Presentation(io.BytesIO(data))
    returns = next(sh for sh in prs.slides.get(261).shapes if sh.name == "slot:returns")
    texts = [c.text for r in returns.table.rows for c in r.cells]
    assert not any("{{" in t or "‹" in t for t in texts) and len(returns.table.rows) == len(_shape(T, 261, returns.shape_id).table.rows)
    first = pl["returns"][0]  # flat rows
    assert (first.get("cells") or first)["period"] in texts
    commentary = next(sh for s in prs.slides for sh in s.shapes if sh.name == "slot:market_commentary")
    assert "Global equities" in commentary.text_frame.text
