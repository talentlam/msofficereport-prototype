"""Effective-font resolution and text measurement (the layout estimator).

Row height = max(prototype row height, wrapped lines x line height + cell margins). In the
feasibility spike this matched LibreOffice's rendered row positions within 1pt.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from pptx.oxml.ns import qn

from .models import EMU_PER_PT

FONT_DIR = Path(__file__).parent / "fonts"
DEFAULT_SIZE_PT = 18.0
LINE_FACTOR = 1.2

# family (lowercase) -> (regular, bold, italic, bold-italic) file stems
FAMILIES = {
    "carlito": ("Carlito-Regular", "Carlito-Bold", "Carlito-Italic", "Carlito-BoldItalic"),
    "caladea": ("Caladea-Regular", "Caladea-Bold", "Caladea-Regular", "Caladea-Bold"),
    "liberation sans": ("LiberationSans-Regular", "LiberationSans-Bold", "LiberationSans-Italic", "LiberationSans-BoldItalic"),
}
ALIASES = {
    "calibri": "carlito", "calibri light": "carlito", "segoe ui": "carlito",
    # Aptos (the Office default since 2024) has no open metric clone; Arial's metrics are close and slightly wider,
    # so overflow estimates err on the safe side
    "aptos": "liberation sans", "aptos display": "liberation sans", "aptos narrow": "carlito",
    "cambria": "caladea", "georgia": "caladea", "times new roman": "caladea",
    "arial": "liberation sans", "helvetica": "liberation sans", "helvetica neue": "liberation sans",
    "arial narrow": "liberation sans", "verdana": "liberation sans", "tahoma": "liberation sans",
}
EXACT = {"carlito", "caladea", "liberation sans", "calibri", "cambria", "arial", "helvetica",  # metric-compatible
         "aptos", "aptos display"}  # close enough (see ALIASES), no warning


_USER_DIRS: dict[Path, tuple] = {}


def add_font_dir(path: str | os.PathLike) -> None:
    """Measure with the fonts in `path` too (the font library syncs uploaded fonts there). Call it again after the
    folder's contents change; the font tables are only rebuilt when they did."""
    p = Path(path)
    sig = tuple(sorted(f.name for f in p.glob("*.[ot]tf"))) if p.exists() else ()
    if _USER_DIRS.get(p) == sig:
        return
    _USER_DIRS[p] = sig
    _extra_fonts.cache_clear()
    _pil.cache_clear()


def user_font_dirs() -> list[Path]:
    d = os.environ.get("OTPL_FONT_DIR")
    return ([Path(d)] if d else []) + list(_USER_DIRS)


@lru_cache(maxsize=None)
def _extra_fonts() -> dict[tuple[str, bool, bool], str]:
    out: dict[tuple[str, bool, bool], str] = {}
    for folder in [FONT_DIR] + user_font_dirs():
        if not folder.exists():
            continue
        for f in folder.glob("*.[ot]tf"):
            try:
                fam, style = ImageFont.truetype(str(f), 10).getname()
            except OSError:
                continue
            s = style.lower()
            out[(fam.lower(), "bold" in s, "italic" in s or "oblique" in s)] = str(f)
    return out


def font_file(family: str, bold: bool, italic: bool) -> tuple[str, bool]:
    """Return (path, exact) where exact=False means a fallback was used."""
    fam = (family or "calibri").lower()
    extra = _extra_fonts()
    if (fam, bold, italic) in extra:
        return extra[(fam, bold, italic)], True
    target = ALIASES.get(fam, fam)
    if target in FAMILIES:
        stems = FAMILIES[target]
        stem = stems[(1 if bold else 0) + (2 if italic else 0)]
        return str(FONT_DIR / f"{stem}.ttf"), fam in EXACT
    stem = FAMILIES["carlito"][(1 if bold else 0) + (2 if italic else 0)]
    return str(FONT_DIR / f"{stem}.ttf"), False


def font_status(family: str) -> dict:
    """How a family is measured and laid out: 'installed' (its own file: bundled or uploaded), 'twin' (an open font
    with the same glyph widths, e.g. Calibri -> Carlito; LibreOffice uses the same twin), 'similar' (close, not exact)
    or 'missing' (a fallback: upload the font)."""
    fam = (family or "").lower()
    extra = _extra_fonts()
    if any(k[0] == fam for k in extra):
        builtin = any(k[0] == fam and Path(v).parent == FONT_DIR for k, v in extra.items())
        return {"family": family, "status": "installed", "uploaded": not builtin}
    target = ALIASES.get(fam)
    if target and fam in EXACT:
        twin = {"carlito": "Carlito", "caladea": "Caladea", "liberation sans": "Liberation Sans"}[target]
        return {"family": family, "status": "similar" if fam.startswith("aptos") else "twin", "twin": twin}
    if target:
        return {"family": family, "status": "similar", "twin": target.title()}
    return {"family": family, "status": "missing"}


@lru_cache(maxsize=256)
def _pil(path: str, size_tenths: int):
    return ImageFont.truetype(path, size_tenths)


def text_width_pt(text: str, family: str, size_pt: float, bold=False, italic=False) -> float:
    path, _ = font_file(family, bold, italic)
    f = _pil(path, max(1, int(round(size_pt * 10))))
    return f.getlength(text) / 10.0


# ------------------------------------------------------------------ effective font
@dataclass
class RunFont:
    family: str
    size: float
    bold: bool
    italic: bool


class FontResolver:
    """Walks run -> paragraph -> shape list style -> master text styles -> theme for one presentation."""

    def __init__(self, prs):
        self.prs = prs
        self.minor, self.major = "Calibri", "Calibri Light"
        self.master_other_size = DEFAULT_SIZE_PT
        try:
            master = prs.slide_masters[0]
            theme_part = next(r.target_part for r in master.part.rels.values() if r.reltype.endswith("/theme"))
            from lxml import etree

            root = etree.fromstring(theme_part.blob)
            ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
            mi = root.find(".//a:fontScheme/a:minorFont/a:latin", ns)
            ma = root.find(".//a:fontScheme/a:majorFont/a:latin", ns)
            if mi is not None:
                self.minor = mi.get("typeface") or self.minor
            if ma is not None:
                self.major = ma.get("typeface") or self.major
        except Exception:  # noqa: BLE001 - theme is optional for measurement
            pass
        self.missing: set[str] = set()
        self.used: set[str] = set()

    def _typeface(self, name: str | None) -> str | None:
        if not name:
            return None
        if name.startswith("+mn"):
            return self.minor
        if name.startswith("+mj"):
            return self.major
        return name

    @staticmethod
    def _props(el):
        if el is None:
            return None, None, None, None
        sz = el.get("sz")
        latin = el.find(qn("a:latin"))
        b, i = el.get("b"), el.get("i")
        return (int(sz) / 100 if sz else None, latin.get("typeface") if latin is not None else None,
                (b in ("1", "true")) if b is not None else None, (i in ("1", "true")) if i is not None else None)

    def resolve(self, r_el, p_el, txBody, default_size: float | None = None) -> RunFont:
        chain = []
        if r_el is not None:
            chain.append(r_el.find(qn("a:rPr")))
        if p_el is not None:
            chain.append(p_el.find(qn("a:endParaRPr")))
            pPr = p_el.find(qn("a:pPr"))
            lvl = int(pPr.get("lvl", "0")) if pPr is not None else 0
            if pPr is not None:
                chain.append(pPr.find(qn("a:defRPr")))
        else:
            lvl = 0
        if txBody is not None:
            lst = txBody.find(qn("a:lstStyle"))
            if lst is not None:
                lv = lst.find(qn(f"a:lvl{lvl + 1}pPr"))
                if lv is not None:
                    chain.append(lv.find(qn("a:defRPr")))
        size = family = bold = italic = None
        for el in chain:
            s, f, b, i = self._props(el)
            size = size if size is not None else s
            family = family if family is not None else f
            bold = bold if bold is not None else b
            italic = italic if italic is not None else i
        fam = self._typeface(family) or self.minor
        self.used.add(fam)
        _, exact = font_file(fam, bool(bold), bool(italic))
        if not exact:
            self.missing.add(fam)
        return RunFont(fam, size or default_size or DEFAULT_SIZE_PT, bool(bold), bool(italic))


# ------------------------------------------------------------------ measurement
def _line_spacing(p_el) -> float:
    pPr = p_el.find(qn("a:pPr"))
    if pPr is not None:
        ln = pPr.find(qn("a:lnSpc"))
        if ln is not None:
            pct = ln.find(qn("a:spcPct"))
            if pct is not None:
                return int(pct.get("val", "100000")) / 100000
    return 1.0


def measure_txbody(txBody, width_pt: float, resolver: FontResolver, scale: float = 1.0, default_size: float | None = None) -> float:
    """Height in points of all paragraphs in a txBody wrapped at width_pt (insets excluded)."""
    total = 0.0
    for p_el in txBody.findall(qn("a:p")):
        words: list[tuple[str, RunFont]] = []
        max_size = 0.0
        runs = p_el.findall(qn("a:r"))
        for r_el in runs:
            rf = resolver.resolve(r_el, p_el, txBody, default_size)
            max_size = max(max_size, rf.size * scale)
            t = r_el.findtext(qn("a:t")) or ""
            for k, w in enumerate(t.split(" ")):
                words.append(((" " if k else "") + w, rf))
        if not runs:
            rf = resolver.resolve(None, p_el, txBody, default_size)
            max_size = rf.size * scale
        lines = 1
        cur = 0.0
        for w, rf in words:
            wl = text_width_pt(w, rf.family, rf.size * scale, rf.bold, rf.italic)
            if cur + wl <= width_pt or cur == 0:
                cur += wl
            else:
                lines += 1
                cur = text_width_pt(w.lstrip(), rf.family, rf.size * scale, rf.bold, rf.italic)
        total += lines * max_size * LINE_FACTOR * _line_spacing(p_el)
    return total


def cell_margins_pt(tc) -> tuple[float, float, float, float]:
    tcPr = tc.find(qn("a:tcPr"))
    g = (lambda k, d: int(tcPr.get(k, d)) / EMU_PER_PT) if tcPr is not None else (lambda k, d: int(d) / EMU_PER_PT)
    return g("marL", 91440), g("marR", 91440), g("marT", 45720), g("marB", 45720)


def row_heights_pt(graphic_frame, resolver: FontResolver, scale: float = 1.0) -> list[float]:
    tbl = graphic_frame.table._tbl
    col_w = [int(gc.get("w")) / EMU_PER_PT for gc in tbl.tblGrid.findall(qn("a:gridCol"))]
    out = []
    for tr in tbl.tr_lst:
        h = int(tr.get("h", "0")) / EMU_PER_PT
        c = 0
        for tc in tr.findall(qn("a:tc")):
            span = int(tc.get("gridSpan", "1"))
            if tc.get("hMerge") in ("1", "true") or tc.get("vMerge") in ("1", "true"):
                c += 1
                continue
            width = sum(col_w[c:c + span])
            ml, mr, mt, mb = cell_margins_pt(tc)
            body = tc.find(qn("a:txBody"))
            if body is not None:
                h = max(h, measure_txbody(body, width - ml - mr, resolver, scale) + mt + mb)
            c += span
        out.append(h)
    return out


def text_frame_height_pt(shape, resolver: FontResolver, scale: float = 1.0) -> tuple[float, float]:
    """(needed text height incl. insets, available height) for a text shape."""
    txBody = shape.text_frame._txBody
    bodyPr = txBody.find(qn("a:bodyPr"))
    g = lambda k, d: int(bodyPr.get(k, d)) / EMU_PER_PT if bodyPr is not None else int(d) / EMU_PER_PT  # noqa: E731
    l, r, t, b = g("lIns", 91440), g("rIns", 91440), g("tIns", 45720), g("bIns", 45720)
    wrap = bodyPr is None or bodyPr.get("wrap") != "none"
    width = shape.width / EMU_PER_PT - l - r if wrap else 1e9
    return measure_txbody(txBody, width, resolver, scale) + t + b, shape.height / EMU_PER_PT
