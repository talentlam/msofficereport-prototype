import random

from otpl.layout import plan_pages


def _check(heights, types, cap1, cap2, keep, min_last):
    pages, warnings = plan_pages(heights, types, cap1, cap2, keep, min_last)
    flat = [i for p in pages for i in p]
    assert flat == list(range(len(heights))), "rows lost, duplicated or reordered"
    for k, p in enumerate(pages):
        cap = cap1 if k == 0 else cap2
        used = sum(heights[i] for i in p)
        assert used <= cap + 1e-6 or len(p) == 1 or warnings, (k, used, cap)
        if k < len(pages) - 1 and len(p) > 1:
            assert types[p[-1]] not in keep, "page ends with a keep-with-next row"
    return pages


def test_random_property():
    rng = random.Random(7)
    for _ in range(500):
        n = rng.randint(1, 60)
        types = [rng.choice(["group0", "detail", "detail", "detail", "subtotal"]) for _ in range(n)]
        heights = [rng.choice([20, 24, 28, 34]) for _ in range(n)]
        _check(heights, types, rng.choice([120, 200, 300]), rng.choice([250, 400]), {"group0"}, rng.choice([0, 2, 3]))


def test_orphan_control_moves_rows_to_last_page():
    types = ["detail"] * 10 + ["total"]
    pages, _ = plan_pages([20] * 11, types, 200, 200, set(), 3)
    assert [len(p) for p in pages] == [8, 3]


def test_group_header_carried_to_next_page():
    types = ["detail", "detail", "group0", "detail"]
    pages, _ = plan_pages([20, 20, 20, 20], types, 60, 100, {"group0"}, 0)
    assert pages == [[0, 1], [2, 3]]
