"""One date in the data, many ways to show it: quarters, months, years (the date formatter's quarter codes)."""
import pytest

from otpl.text import apply_filters, parse_filters


@pytest.mark.parametrize("fmt,out", [
    ("date:%K quarter %Y", "Second quarter 2026"), ("date:%k quarter of %Y", "second quarter of 2026"),
    ("date:Q%Q %Y", "Q2 2026"), ("date:Q%Q", "Q2"), ("date:%Y Q%Q", "2026 Q2"), ("date:%O quarter %Y", "2nd quarter 2026"),
    ("date:%B", "June"), ("date:%b %Y", "Jun 2026"), ("date:%Y", "2026"), ("date:%B %d, %Y", "June 30, 2026"),
    ("date:100%% by %Y", "100% by 2026"), ("date", "Jun 30, 2026"),
])
def test_one_date_many_looks(fmt, out):
    assert apply_filters("2026-06-30", parse_filters(fmt)) == out


def test_quarters_follow_the_calendar():
    assert [apply_filters(d, parse_filters("date:Q%Q")) for d in ("2026-01-01", "2026-03-31", "2026-04-01", "2026-12-31")] == ["Q1", "Q1", "Q2", "Q4"]
