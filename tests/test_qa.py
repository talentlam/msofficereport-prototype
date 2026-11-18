import pytest

from otpl.engine import render
from otpl.qa import qa_check, soffice

pytestmark = [pytest.mark.soffice, pytest.mark.skipif(not soffice(), reason="LibreOffice not installed")]


def test_rendered_deck_has_no_overflow(t1, m1, payload):
    data, _ = render(t1, m1, payload)
    res = qa_check(data)
    assert res["available"] and res["pages"] == 8
    assert res["overflow"] == [], res["overflow"]
