"""How close is the preview to PowerPoint? Compare PowerPoint's own PDF export with the preview, slide by slide.

    compare(reference_pdf, preview_pdf) -> [{"slide": n, "match": 0.0-1.0, "ok": bool}, ...]

The score is the share of *drawn* pixels (anything that isn't the slide background in either picture) that agree,
both pictures drawn at the same width. Blank background is left out so a mostly-white slide can't score 99% while its
chart is wrong; a pixel agrees when a pixel within one step in the other picture has every colour channel within
TOLERANCE, which forgives anti-aliasing and half-pixel shifts but not a missing point, a different colour or a
different axis. The web UI computes the same score in the browser (web/src/fidelity.ts); keep them in step.
"""
from __future__ import annotations

import io

from PIL import Image, ImageChops

WIDTH = 640
TOLERANCE = 48
BAR = 0.95


def _pages(pdf: bytes, width: int) -> list[Image.Image]:
    from .qa import thumbnails

    out = []
    for png in thumbnails(pdf, 72):
        im = Image.open(io.BytesIO(png)).convert("RGB")
        out.append(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS))
    return out


def _near(a: Image.Image, b: Image.Image) -> Image.Image:
    """Per pixel of a: the smallest difference to b at the same place or one step away (L mode, max over channels)."""
    best = None
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            d = ImageChops.difference(a, ImageChops.offset(b, dx, dy))
            r, g, bl = d.split()
            d = ImageChops.lighter(ImageChops.lighter(r, g), bl)
            best = d if best is None else ImageChops.darker(best, d)
    return best


def _ink(im: Image.Image, bg: tuple[int, int, int]) -> Image.Image:
    d = ImageChops.difference(im, Image.new("RGB", im.size, bg))
    r, g, b = d.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > TOLERANCE else 0)


def score(ref: Image.Image, prev: Image.Image) -> float:
    if prev.size != ref.size:
        prev = prev.resize(ref.size, Image.LANCZOS)
    bg = ref.getpixel((1, 1))
    ink = ImageChops.lighter(_ink(ref, bg), _ink(prev, bg))
    bad = ImageChops.lighter(_near(ref, prev), _near(prev, ref)).point(lambda v: 255 if v > TOLERANCE else 0)
    total = ink.histogram()[255]
    if not total:
        return 1.0
    wrong = ImageChops.multiply(ink, bad).histogram()[255]
    return 1 - wrong / total


def compare(reference_pdf: bytes, preview_pdf: bytes, width: int = WIDTH) -> list[dict]:
    ref, prev = _pages(reference_pdf, width), _pages(preview_pdf, width)
    out = []
    for i in range(max(len(ref), len(prev))):
        if i >= len(ref) or i >= len(prev):
            out.append({"slide": i + 1, "match": 0.0, "ok": False, "note": "missing in the " + ("preview" if i >= len(prev) else "PowerPoint export")})
            continue
        s = round(score(ref[i], prev[i]), 4)
        out.append({"slide": i + 1, "match": s, "ok": s >= BAR})
    return out
