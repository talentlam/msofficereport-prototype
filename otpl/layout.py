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


def plan_merges(
    values: list[list[str | None]],
    row_types: list[str],
    merge_cols: list[int],
    allowed: set[str],
    within: list[int] | tuple[int, ...] = (),
) -> list[tuple[int, int, int]]:
    """Plan vertical merges of repeated values for the rows of one page.

    values[r][c] is the displayed text of row r, column c (None = the cell can't merge, e.g. part of a
    horizontal span). merge_cols are hierarchical: a run in a later column never crosses a run boundary of an
    earlier one. Only rows whose type is in `allowed` and whose text is non-empty take part.
    `within` columns bound the runs without merging: a run breaks wherever one of them changes value.
    Returns (column, first row, row count) for every run of 2+ rows.
    """
    spans: list[tuple[int, int, int]] = []
    parent = [0] * len(values)  # run id per row in the previous merge column (all equal = no constraint yet)
    for c in within:  # boundaries only: a new id wherever the value (or the parent run) changes
        run_id, nxt = [0] * len(values), 0
        for r in range(len(values)):
            if r == 0 or parent[r] != parent[r - 1] or values[r][c] != values[r - 1][c]:
                nxt += 1
            run_id[r] = nxt
        parent = run_id
    for c in merge_cols:
        run_id = [0] * len(values)
        start: int | None = None
        nxt = 0
        for r in range(len(values) + 1):
            ok = r < len(values) and row_types[r] in allowed and values[r][c] not in (None, "")
            same = ok and start is not None and parent[r] == parent[start] and values[r][c] == values[start][c]
            if same:
                run_id[r] = run_id[start]
                continue
            if start is not None and r - start >= 2:
                spans.append((c, start, r - start))
            start = r if ok else None
            if r < len(values):
                nxt += 1
                run_id[r] = nxt
        parent = run_id
    return spans
