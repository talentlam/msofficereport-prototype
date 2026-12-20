"""An uploaded deck's example data is its own: tables keep their example rows and text boxes their text, so the
preview looks like the design (charts already did)."""
import io

from pptx import Presentation
from pptx.util import Inches

from otpl.analyze import analyze
from otpl.contract import sample_payload, validate_payload
from otpl.engine import render
from otpl.models import Manifest


def _deck(rows, commentary="Markets rallied in Q3.") -> bytes:
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    t = s.shapes.add_table(len(rows) + 1, 3, 0, 0, Inches(6), Inches(2))
    t.name = "slot:holdings"
    for c, h in enumerate(["Security", "Weight", "Return"]):
        t.table.cell(0, c).text = h
    for r, row in enumerate(rows, 1):
        for c, v in enumerate(row):
            t.table.cell(r, c).text = v
    tb = s.shapes.add_textbox(0, Inches(3), Inches(5), Inches(1))
    tb.name = "slot:commentary"
    tb.text_frame.text = commentary
    b = io.BytesIO()
    prs.save(b)
    return b.getvalue()


def test_the_preview_shows_the_decks_own_table_rows_and_text():
    deck = _deck([["Contoso", "12.0%", "+3.1%"], ["Fabrikam", "8.5%", "-1.2%"], ["Total", "20.5%", "+1.4%"]])
    m = Manifest.model_validate(analyze(deck, "x")["manifest"])
    assert list(m.slot("holdings").row_types) == ["detail"]  # same look on every row: one kind, even with a "Total" row
    p = sample_payload(m)
    assert p["commentary"] == "Markets rallied in Q3."
    assert [r["security"] for r in p["holdings"]] == ["Contoso", "Fabrikam", "Total"]
    assert not validate_payload(m, p)
    out, rep = render(deck, m, p)
    assert rep.ok
    table = next(sh for sh in Presentation(io.BytesIO(out)).slides[0].shapes if sh.has_table).table
    assert [[c.text for c in r.cells] for r in table.rows][1:] == [["Contoso", "12.0%", "+3.1%"], ["Fabrikam", "8.5%", "-1.2%"], ["Total", "20.5%", "+1.4%"]]


def test_a_table_of_placeholders_has_no_example_rows_of_its_own():
    deck = _deck([["{{.security}}", "{{.weight|pct}}", "{{.return|signed_pct}}"]], commentary="{{note}}")
    m = Manifest.model_validate(analyze(deck, "x")["manifest"])
    assert m.slot("holdings").sample is None and m.slot("commentary").sample is None
    assert sample_payload(m)["holdings"]  # generated examples instead
