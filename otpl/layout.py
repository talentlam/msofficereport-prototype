"""Pagination planning: pure functions over row heights, so they are easy to property-test."""
from __future__ import annotations


def plan_pages(
    heights: list[float],
    row_types: list[str],
    first_capacity: float,
    cont_capacity: float,
    keep_with_next: set[str] | None = None,
    min_rows_last_page: int = 0,
) -> tuple[list[list[int]], list[str]]:
    """Split data rows into pages.

    - Page 1 holds up to `first_capacity` points of rows, later pages `cont_capacity` (header already subtracted).
    - A row whose type is in `keep_with_next` never ends a page (it moves to the next page with its follower).
    - Orphan control pulls rows back from the previous page so the last page has >= min_rows_last_page rows.
    Returns (pages as lists of row indexes, warnings).
    """
    keep = keep_with_next or set()
    warnings: list[str] = []
    pages: list[list[int]] = []
    cur: list[int] = []
    used = 0.0

    def cap() -> float:
        return first_capacity if not pages else cont_capacity

    for i, h in enumerate(heights):
        if used + h > cap() + 1e-6 and cur:
            carry: list[int] = []
            while len(cur) > 1 and row_types[cur[-1]] in keep:
                carry.insert(0, cur.pop())
            pages.append(cur)
            cur = carry
            used = sum(heights[k] for k in cur)
        if h > cap() + 1e-6:
            warnings.append(f"row {i} is taller ({h:.0f}pt) than the space available ({cap():.0f}pt)")
        cur.append(i)
        used += h
    pages.append(cur)

    # orphan control on the last page
    if len(pages) > 1 and min_rows_last_page > 0:
        last, prev = pages[-1], pages[-2]
        last_h = sum(heights[k] for k in last)
        while len(last) < min_rows_last_page and len(prev) > 1:
            k = prev[-1]
            if last_h + heights[k] > cont_capacity + 1e-6:
                break
            prev.pop()
            last.insert(0, k)
            last_h += heights[k]
        # never leave a keep-with-next row dangling at the end of the previous page
        while len(prev) > 1 and row_types[prev[-1]] in keep and last_h + heights[prev[-1]] <= cont_capacity + 1e-6:
            k = prev.pop()
            last.insert(0, k)
            last_h += heights[k]
    if not pages[0] and len(pages) > 1:
        pages.pop(0)
    return pages, warnings


def fits(heights: list[float], capacity: float) -> bool:
    return sum(heights) <= capacity + 1e-6
