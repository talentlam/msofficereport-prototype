"""Make PowerPoint's automatic chart choices explicit before LibreOffice (Gotenberg) lays a deck out.

A chart left on "automatic" (series colours, marker shapes, axis ranges) is drawn by whichever program opens it, with
its own defaults: PowerPoint takes colours from the deck's theme and scales axes its own way; LibreOffice uses its
own palette and scaling (and in some versions cuts off the last point of a scatter chart). For previews and PDFs we
write PowerPoint's choices into a *copy* of the deck, so LibreOffice draws what PowerPoint would. The .pptx people
download is never changed: opened in PowerPoint, it still adapts to its data.

    prepare(pptx) -> (pptx copy, notes)     notes: [{"slide": n, "chart": name, "what": "..."}] of what was filled in

Rules, with what they're based on (approximations of PowerPoint's behaviour; check with the PowerPoint-export
comparison in `fidelity.py`):
- series colours: theme accent 1-6 by series index, then darker (60%) and lighter (80% + 20%) variants;
  pie / doughnut / single-series "vary colours": the same rotation by point.
- automatic markers (line or scatter with markers, no symbol given): what the chart's Office 2013+ style part says
  (usually a circle, size 5, for every series); a legacy chart without one rotates diamond, square, triangle, x,
  star, circle, plus at size 7. Fill and outline in the series colour.
- automatic value axes: minimum 0 when every value is >= 0 and the range is more than 1/6 of the maximum (else
  rounded down from the data), maximum the data's maximum plus 5% headroom rounded up to the step, step the
  smallest of 1, 2, 5 x 10^n giving at most 10 intervals. 100% stacked and logarithmic axes are left alone.
Pure: bytes in, bytes out.
"""
from __future__ import annotations

import io
import math
from lxml import etree

from .chartdata import A, A_NS, NS, _cache, _el, _local, _num, plot_kinds

_FILL_TAGS = {f"{A}{t}" for t in ("solidFill", "gradFill", "pattFill", "blipFill", "noFill", "grpFill")}
_MARKERS = ["diamond", "square", "triangle", "x", "star", "circle", "plus"]
_LINE_PLOTS = {"lineChart", "line3DChart", "scatterChart", "stockChart"}
_POINT_PLOTS = {"pieChart", "pie3DChart", "doughnutChart", "ofPieChart"}
NSA = {**NS, "a": A_NS}


def auto_color(i: int, palette: list | None = None) -> etree._Element:
    """PowerPoint's automatic colour for series (or point) i: the chart's colour-style part when it has one, else
    accent 1-6, then darker, then lighter variants."""
    fill = etree.Element(f"{A}solidFill")
    if palette:
        import copy

        colours, variations = palette
        clr = copy.deepcopy(colours[i % len(colours)])
        if variations:
            for mod in variations[(i // len(colours)) % len(variations)]:
                clr.append(copy.deepcopy(mod))
        fill.append(clr)
        return fill
    clr = etree.SubElement(fill, f"{A}schemeClr", val=f"accent{i % 6 + 1}")
    round_ = (i // 6) % 3
    if round_ == 1:
        etree.SubElement(clr, f"{A}lumMod", val="60000")
    elif round_ == 2:
        etree.SubElement(clr, f"{A}lumMod", val="80000")
        etree.SubElement(clr, f"{A}lumOff", val="20000")
    return fill


def _has_fill(sp) -> bool:
    return sp is not None and any(e.tag in _FILL_TAGS for e in sp)


def _has_line_fill(sp) -> bool:
    ln = sp.find(f"{A}ln") if sp is not None else None
    return ln is not None and any(e.tag in _FILL_TAGS for e in ln)


def _sp(parent, after: tuple[str, ...]):
    sp = parent.find("c:spPr", NS)
    if sp is None:
        sp = _el("spPr")
        prev = [c for c in parent if _local(c) in after]
        (prev[-1].addnext(sp) if prev else parent.insert(0, sp))
    return sp


def _set_fill(sp, i: int, palette: list | None = None) -> None:
    pos = sum(1 for e in sp if _local(e) in ("xfrm", "custGeom", "prstGeom"))
    sp.insert(pos, auto_color(i, palette))


def _set_line(sp, i: int, palette: list | None = None) -> None:
    ln = sp.find(f"{A}ln")
    if ln is None:
        ln = etree.SubElement(sp, f"{A}ln")
        fills = [e for e in sp if e.tag in _FILL_TAGS]
        if fills:
            fills[-1].addnext(ln)
    ln.insert(0, auto_color(i, palette))


# ------------------------------------------------------------------ colours and markers
def _marker_style(chart_part) -> tuple[str | None, int]:
    """(symbol for every series, size) from the chart's Office 2013+ style part; (None, 7) for a legacy chart, whose
    automatic markers rotate through _MARKERS at size 7."""
    for rel in chart_part.rels.values():
        if rel.is_external or not rel.reltype.endswith("/chartStyle"):
            continue
        el = etree.fromstring(rel.target_part.blob).find(".//{*}dataPointMarkerLayout")
        if el is not None:
            return el.get("symbol") or "circle", int(el.get("size") or 5)
    return None, 7


def _palette(chart_part) -> list | None:
    """(colours, variations) from the chart's Office 2013+ colour-style part (cs:colorStyle), if it has one."""
    for rel in chart_part.rels.values():
        if rel.is_external or not rel.reltype.endswith("/chartColorStyle"):
            continue
        root = etree.fromstring(rel.target_part.blob)
        colours = [c for c in root if c.tag.startswith(A)]
        variations = [list(v) for v in root if _local(v) == "variation"]
        if colours:
            return [colours, variations]
    return None


def _series_colours(cs, notes: list, where: str, marker: tuple[str | None, int] = (None, 7), pal: list | None = None) -> None:
    for plot in cs.find(".//c:plotArea", NS):
        name = _local(plot)
        if not name.endswith("Chart"):
            continue
        sers = plot.findall("c:ser", NS)
        vary = plot.find("c:varyColors", NS) is not None and plot.find("c:varyColors", NS).get("val") in ("1", "true")
        by_point = name in _POINT_PLOTS or (vary and len(sers) == 1 and name in ("barChart", "bar3DChart"))
        lines = name in _LINE_PLOTS or (name == "radarChart" and (plot.find("c:radarStyle", NS) is None or plot.find("c:radarStyle", NS).get("val") != "filled"))
        markers_on = name == "scatterChart" and (plot.find("c:scatterStyle", NS) is None or "Marker" in plot.find("c:scatterStyle", NS).get("val", "") or plot.find("c:scatterStyle", NS).get("val") == "marker")
        if name in ("lineChart", "radarChart"):
            m = plot.find("c:marker", NS)
            markers_on = m is not None and m.get("val") in ("1", "true") or name == "radarChart" and plot.find("c:radarStyle", NS) is not None and plot.find("c:radarStyle", NS).get("val") == "marker"
        for ser in sers:
            idx = int(ser.find("c:idx", NS).get("val"))
            if by_point:
                n = len(_cache(ser.find("c:val", NS)))
                filled = 0
                for p in range(n):
                    dpt = next((d for d in ser.findall("c:dPt", NS) if d.find("c:idx", NS).get("val") == str(p)), None)
                    if dpt is not None and _has_fill(dpt.find("c:spPr", NS)):
                        continue
                    if dpt is None:
                        from .chartdata import point_fill

                        point_fill(ser, p, f"accent{p % 6 + 1}")  # placeholder colour, replaced just below
                        dpt = next(d for d in ser.findall("c:dPt", NS) if d.find("c:idx", NS).get("val") == str(p))
                    sp = dpt.find("c:spPr", NS)
                    for f in [e for e in sp if e.tag in _FILL_TAGS]:
                        sp.remove(f)
                    _set_fill(sp, p, pal)
                    filled += 1
                if filled:
                    notes.append({**_w(where), "what": f"{filled} slice/bar colour(s) from the theme, as PowerPoint picks them"})
                continue
            sp = ser.find("c:spPr", NS)
            if lines:
                if not _has_line_fill(sp):
                    _set_line(_sp(ser, ("idx", "order", "tx")), idx, pal)
                    notes.append({**_w(where), "what": f"line colour of '{_name(ser)}' from the theme"})
            elif not _has_fill(sp):
                _set_fill(_sp(ser, ("idx", "order", "tx")), idx, pal)
                notes.append({**_w(where), "what": f"colour of '{_name(ser)}' from the theme"})
            if markers_on or name == "scatterChart":
                mk = ser.find("c:marker", NS)
                sym = mk.find("c:symbol", NS) if mk is not None else None
                if sym is not None and sym.get("val") == "none":
                    continue
                if not markers_on and mk is None:
                    continue
                if mk is None:
                    mk = _el("marker")
                    anchor = ser.find("c:spPr", NS) if ser.find("c:spPr", NS) is not None else ser.find("c:tx", NS)
                    anchor.addnext(mk)
                if sym is None:
                    shape = marker[0] or _MARKERS[idx % len(_MARKERS)]
                    mk.insert(0, _el("symbol", val=shape))
                    if mk.find("c:size", NS) is None:
                        mk.find("c:symbol", NS).addnext(_el("size", val=marker[1]))
                    notes.append({**_w(where), "what": f"marker of '{_name(ser)}' ({shape}), as PowerPoint picks it"})
                msp = mk.find("c:spPr", NS)
                if msp is None:
                    msp = _el("spPr")
                    mk.append(msp)
                if not _has_fill(msp):
                    _set_fill(msp, idx, pal)
                if not _has_line_fill(msp):
                    _set_line(msp, idx, pal)


def _name(ser) -> str:
    return ser.findtext("c:tx//c:v", namespaces=NS) or "series"


def _w(where: str) -> dict:
    slide, chart = where.split("|", 1)
    return {"slide": int(slide), "chart": chart}


# ------------------------------------------------------------------ axis scaling
def nice_scale(lo: float, hi: float, fixed_min: float | None = None, fixed_max: float | None = None) -> tuple[float, float, float]:
    """(min, max, step) for an automatic value axis over data from lo to hi, PowerPoint-style. A bound the chart
    already fixes is kept, and the rest is scaled from it."""
    if hi < lo:
        lo, hi = hi, lo
    if fixed_min is not None:
        lo = min(lo, fixed_min) if fixed_max is None else lo
    if hi == lo:
        hi, lo = (hi + 1, lo - 1) if hi == 0 else (hi * 1.1 if hi > 0 else 0, lo if lo < 0 else 0)
    base_lo = 0.0 if lo >= 0 and hi > 0 and (hi - lo) / hi > 1 / 6 else lo
    base_hi = 0.0 if hi <= 0 and lo < 0 and (hi - lo) / abs(lo) > 1 / 6 else hi
    if fixed_min is not None:
        base_lo = fixed_min
    if fixed_max is not None:
        base_hi = fixed_max
    span = (base_hi - base_lo) or 1
    top = base_hi if fixed_max is not None else base_hi + (0.05 * span if base_hi > 0 else 0)
    if fixed_min is not None:
        bottom = fixed_min
    elif base_lo > 0:
        bottom = lo - 0.05 * span
    else:
        bottom = base_lo - (0.05 * span if base_lo < 0 else 0)
    k = math.floor(math.log10((top - bottom) / 10)) if top > bottom else 0
    step = None
    for e in range(k, k + 3):
        for m in (1, 2, 5):
            s = m * 10 ** e
            if (math.ceil(top / s - 1e-9) - math.floor(bottom / s + 1e-9)) <= 10:
                step = s
                break
        if step:
            break
    step = step or 10 ** (k + 3)
    mn = fixed_min if fixed_min is not None else (math.floor(bottom / step + 1e-9) * step if bottom < 0 or base_lo > 0 else 0.0)
    mx = fixed_max if fixed_max is not None else (math.ceil(top / step - 1e-9) * step if top > 0 else 0.0)
    return _clean(mn), _clean(mx), _clean(step)


def _clean(x: float) -> float:
    r = round(x, 10)
    return int(r) if float(r).is_integer() else r


def _extent(cs, ax_id: str, kind: str) -> tuple[float, float] | None:
    """The data range drawn against value axis `ax_id` (stacked plots: the stacked totals)."""
    vals: list[float] = []
    for plot in cs.find(".//c:plotArea", NS):
        if not _local(plot).endswith("Chart") or ax_id not in [a.get("val") for a in plot.findall("c:axId", NS)]:
            continue
        g = plot.find("c:grouping", NS)
        grouping = g.get("val") if g is not None else "standard"
        if grouping == "percentStacked":
            return None
        sers = plot.findall("c:ser", NS)
        if kind == "x":
            vals += [v for s in sers for v in (_num(x) for x in _cache(s.find("c:xVal", NS))) if isinstance(v, (int, float))]
            continue
        cols = [[_num(v) for v in _cache(s.find("c:val", NS)) or _cache(s.find("c:yVal", NS))] for s in sers]
        if grouping == "stacked" and cols:
            n = max(len(c) for c in cols)
            for i in range(n):
                pos = sum(c[i] for c in cols if i < len(c) and isinstance(c[i], (int, float)) and c[i] > 0)
                neg = sum(c[i] for c in cols if i < len(c) and isinstance(c[i], (int, float)) and c[i] < 0)
                vals += [pos, neg]
        else:
            vals += [v for c in cols for v in c if isinstance(v, (int, float))]
            if _local(plot) == "bubbleChart":  # bubbles take room around their centres; leave PowerPoint's padding to it
                return None
    return (min(vals), max(vals)) if vals else None


def _axes(cs, notes: list, where: str) -> None:
    pa = cs.find(".//c:plotArea", NS)
    if pa is None:
        return
    plots = plot_kinds(cs)
    xy = "scatterChart" in plots
    for ax in pa.findall("c:valAx", NS):
        sc = ax.find("c:scaling", NS)
        if sc is None or sc.find("c:logBase", NS) is not None or (sc.find("c:min", NS) is not None and sc.find("c:max", NS) is not None):
            continue
        pos = ax.find("c:axPos", NS).get("val") if ax.find("c:axPos", NS) is not None else "l"
        is_x = xy and pos in ("b", "t")
        ext = _extent(cs, ax.find("c:axId", NS).get("val"), "x" if is_x else "y")
        if not ext:
            continue
        fmin, fmax = (_num(sc.find(f"c:{t}", NS).get("val")) if sc.find(f"c:{t}", NS) is not None else None for t in ("min", "max"))
        mn, mx, step = nice_scale(*ext, fixed_min=fmin, fixed_max=fmax)
        orient = sc.find("c:orientation", NS)
        if sc.find("c:max", NS) is None:
            (orient.addnext(_el("max", val=mx)) if orient is not None else sc.append(_el("max", val=mx)))
        if sc.find("c:min", NS) is None:
            sc.find("c:max", NS).addnext(_el("min", val=mn))
        if ax.find("c:majorUnit", NS) is None:
            from .chartdata import _VALAX_ORDER, _put_in_order

            _put_in_order(ax, _el("majorUnit", val=step), _VALAX_ORDER)
        notes.append({**_w(where), "what": f"{'x' if is_x else 'value'} axis {mn}–{mx} in steps of {step}, as PowerPoint scales it"})


# ------------------------------------------------------------------ the deck
def prepare(pptx: bytes) -> tuple[bytes, list[dict]]:
    """A copy of the deck with PowerPoint's automatic chart choices written out, and notes of what was filled in."""
    from pptx import Presentation

    prs = Presentation(io.BytesIO(pptx))
    notes: list[dict] = []
    seen: set[str] = set()
    for n, slide in enumerate(prs.slides, 1):
        for sh in slide.shapes:
            if not getattr(sh, "has_chart", False) or not sh.has_chart:
                continue
            part = sh.chart_part
            if str(part.partname) in seen:
                continue
            seen.add(str(part.partname))
            cs = part._element
            where = f"{n}|{sh.name}"
            try:
                _series_colours(cs, notes, where, _marker_style(part), _palette(part))
                _axes(cs, notes, where)
            except Exception as exc:  # noqa: BLE001 - a chart we can't read stays as it is
                notes.append({**_w(where), "what": f"left as is ({type(exc).__name__})"})
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue(), notes


def prepare_bytes(pptx: bytes) -> bytes:
    try:
        return prepare(pptx)[0]
    except Exception:  # noqa: BLE001 - never block a preview on this
        return pptx


# ------------------------------------------------------------------ what the preview can't match
_CHARTEX = "http://schemas.microsoft.com/office/drawing/2014/chartex"
_DGM = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_CHARTEX_NAMES = {"waterfall": "waterfall", "treemap": "treemap", "sunburst": "sunburst", "clusteredColumn": "histogram / pareto",
                  "boxWhisker": "box & whisker", "funnel": "funnel", "regionMap": "map"}


def risks(pptx: bytes) -> list[dict]:
    """Slides whose preview may not look like PowerPoint, and why: [{"slide": n, "what": "..."}].
    These are things LibreOffice draws differently or not at all; the downloaded .pptx is unaffected."""
    from pptx import Presentation

    prs = Presentation(io.BytesIO(pptx))
    out: list[dict] = []
    for n, slide in enumerate(prs.slides, 1):
        seen: set[str] = set()

        def add(what: str) -> None:
            if what not in seen:
                seen.add(what)
                out.append({"slide": n, "what": what})

        part = slide.part
        for rel in part.rels.values():
            if rel.is_external:
                continue
            tgt = rel.target_part
            ct = getattr(tgt, "content_type", "")
            if "chartex" in ct or "chartEx" in str(tgt.partname):
                kinds = {e.get("layoutId") for e in etree.fromstring(tgt.blob).iter(f"{{{_CHARTEX}}}series")}
                names = ", ".join(sorted(_CHARTEX_NAMES.get(k, k or "chart") for k in kinds)) or "chart"
                add(f"newer Office chart ({names}): LibreOffice shows the picture PowerPoint saved with the file, "
                    "so new data won't show in the preview")
            elif "diagramData" in ct or "drawingml.diagram" in ct:
                add("SmartArt: drawn from the picture PowerPoint saved, which may lag behind edits")
            elif ct.startswith("video/") or ct.startswith("audio/"):
                add("media: shows the poster frame only")
            elif "oleObject" in ct or "package" == ct.rsplit("/", 1)[-1]:
                add("embedded object: shows its saved picture")
        for sh in slide.shapes:
            if not getattr(sh, "has_chart", False) or not sh.has_chart:
                continue
            cs = sh.chart_part._element
            plots = plot_kinds(cs)
            if any("3D" in p for p in plots):
                add("3-D chart: perspective and depth are drawn differently")
            if "ofPieChart" in plots:
                add("pie-of-pie / bar-of-pie: older LibreOffice (before 24.8) draws it as a plain pie")
            if "bubbleChart" in plots:
                add("bubble chart: bubble sizes and axis padding are LibreOffice's")
            if cs.find(".//c:dTable", NS) is not None:
                add("chart data table: laid out differently")
            if cs.find(".//c:trendline", NS) is not None:
                add("trendline: labels and equations are placed differently")
            if cs.find(f".//{A}gradFill", NS) is not None or cs.find(f".//{A}pattFill", NS) is not None:
                add("gradient or pattern fill in a chart: shading is approximate")
            for ax in cs.iterfind(".//c:valAx", NS):
                sc = ax.find("c:scaling", NS)
                if sc is not None and sc.find("c:logBase", NS) is not None and (sc.find("c:min", NS) is None or sc.find("c:max", NS) is None):
                    add("logarithmic axis on automatic: range may differ")
            for g in cs.iterfind(".//c:grouping", NS):
                if g.get("val") == "percentStacked" and "lineChart" in plots:
                    add("100% stacked line: axis labels may round differently")
    return out


def report(pptx: bytes) -> dict:
    """What the preview fills in (per slide) and where it may still differ from PowerPoint."""
    try:
        filled = prepare(pptx)[1]
    except Exception as exc:  # noqa: BLE001
        filled = [{"slide": 0, "chart": "", "what": f"could not read the charts ({type(exc).__name__})"}]
    try:
        warn = risks(pptx)
    except Exception:  # noqa: BLE001
        warn = []
    return {"filled": filled, "risks": warn}


__all__ = ["prepare", "prepare_bytes", "risks", "report", "nice_scale", "auto_color"]
