"""Table of contents, section page numbers and {{slide.number}} / {{slide.count}}: computed after pagination."""
import io

from pptx import Presentation

from otpl.contract import contract_schema, contract_summary
from otpl.engine import render, section_pages
from otpl.qa import structural_check
from otpl.sample import build_template, sample_manifest, sample_payload

T1 = build_template("v1")
M1 = sample_manifest(T1)


def _texts(data: bytes) -> list[list[str]]:
    prs = Presentation(io.BytesIO(data))
    out = []
    for s in prs.slides:
        t = []
        for sh in s.shapes:
            if sh.has_text_frame:
                t.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                t += [c.text for r in sh.table.rows for c in r.cells]
        out.append(t)
    return out


def _toc(data: bytes) -> list[tuple[str, str]]:
    prs = Presentation(io.BytesIO(data))
    table = next(sh for sh in prs.slides[1].shapes if getattr(sh, "has_table", False) and sh.has_table).table
    return [(table.cell(r, 0).text, table.cell(r, 1).text) for r in range(1, len(table.rows))]


def test_section_pages_is_pure_and_handles_ranges():
    # output slides: cover, toc, summary, tx, tx(cont), tx(cont), holdings
    origins = [1, 2, 3, 4, 4, 4, 5]
    entries = section_pages(origins, {3: "Summary", 4: "Transactions", 5: "Holdings", 9: "Dropped"})
    assert [(e["title"], e["pages"]) for e in entries] == [("Summary", "3"), ("Transactions", "4–6"), ("Holdings", "7")]
    assert entries[1]["page"] == 4 and entries[1]["last_page"] == 6 and entries[1]["slides"] == 3


def test_sample_toc_and_page_numbers():
    data, rep = render(T1, M1, sample_payload(), validate_ooxml=True)
    assert rep.ok and rep.ooxml_validation["valid"] and structural_check(data) == []
    # transactions and the grouped funds table spill downwards, the fund comparison sideways (8 funds, 5 per slide)
    assert rep.slides_out == 13
    assert _toc(data) == [("Portfolio summary", "3"), ("Transactions", "4–5"), ("Top 10 holdings", "6"),
                          ("Performance", "7"), ("Funds by asset class", "8–9"), ("Fund comparison", "10–11"),
                          ("Market commentary", "12"), ("Important information", "13")]
    texts = _texts(data)
    for i, t in enumerate(texts[1:], start=2):  # the cover has no footer
        assert f"{i} / 13" in t, (i, t)
    assert not any("{{" in x for t in texts for x in t), "no placeholder may survive the render"


def test_dropped_section_disappears_and_pages_shift():
    data, rep = render(T1, M1, sample_payload(transactions=0))
    assert rep.ok and rep.slides_out == 11
    toc = _toc(data)
    assert "Transactions" not in [t for t, _ in toc]
    assert toc[1] == ("Top 10 holdings", "4") and toc[-1] == ("Important information", "11")
    assert "11 / 11" in _texts(data)[-1]


def test_long_transaction_list_spans_several_slides():
    data, rep = render(T1, M1, sample_payload(transactions=70))
    assert rep.ok, [f.message for f in rep.findings if f.level == "error"]
    toc = dict(_toc(data))
    first, last = (int(x) for x in toc["Transactions"].split("–"))
    assert last - first + 1 >= 4
    assert toc["Top 10 holdings"] == str(last + 1)
    assert int(toc["Important information"]) == rep.slides_out


def test_reserved_tokens_and_toc_are_not_in_the_contract():
    schema = contract_schema(M1)
    assert "slide" not in schema["properties"] and "toc" not in schema["properties"]
    assert "toc" not in contract_summary(M1)
    assert not any(t.startswith("slide.") for t in M1.tokens)


def test_blank_cells_keep_the_row_height():
    """An emptied cell keeps the template's font size (no 18pt fallback that makes rows taller)."""
    data, _ = render(T1, M1, sample_payload())
    prs = Presentation(io.BytesIO(data))
    table = next(sh for sh in prs.slides[3].shapes if getattr(sh, "has_table", False) and sh.has_table).table
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    blank = [tc for tr in table._tbl.tr_lst[1:] for tc in tr.findall(f"{a}tc") if not "".join(t.text or "" for t in tc.iter(f"{a}t"))]
    assert blank, "fixture should have empty cells (dividends have no quantity or price)"
    for tc in blank:
        end = tc.find(f"{a}txBody/{a}p/{a}endParaRPr")
        assert end is not None and end.get("sz") == "1100"
        assert tc.find(f"{a}txBody/{a}p/{a}r") is None
