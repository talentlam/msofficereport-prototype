"""Tokens, formatters, path lookup, split-run-safe token replacement and Markdown-lite rich text.

Templates are logic-less: `{{path|formatter:arg|formatter}}` only. Nothing is ever eval'd.
"""
from __future__ import annotations

import copy
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

TOKEN_RE = re.compile(r"\{\{\s*([@.]?[A-Za-z_][\w.\[\]-]*|\.)\s*((?:\|[^|}]*)*)\}\}")
MISSING = object()


# ------------------------------------------------------------------ path lookup
_PATH_PART = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def lookup(data: Any, path: str, default: Any = MISSING) -> Any:
    cur = data
    for name, idx in _PATH_PART.findall(path):
        try:
            if idx:
                cur = cur[int(idx)]
            elif isinstance(cur, dict):
                cur = cur[name]
            else:
                return default
        except (KeyError, IndexError, TypeError):
            return default
    return cur


# ------------------------------------------------------------------ formatters
_LOCALES = {
    "en-US": (",", "."), "en-GB": (",", "."), "en-CA": (",", "."),
    "de-DE": (".", ","), "fr-FR": (" ", ","), "fr-CA": (" ", ","), "es-ES": (".", ","),
}
_CURRENCY = {"USD": "$", "CAD": "CA$", "EUR": "€", "GBP": "£", "JPY": "¥", "AUD": "A$", "KRW": "₩"}
_SUFFIX_CURRENCY_LOCALES = {"de-DE", "fr-FR", "fr-CA", "es-ES"}


def _num(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value).replace(",", ""))


def _group(n: float, decimals: int, locale: str) -> str:
    thou, dec = _LOCALES.get(locale, (",", "."))
    s = f"{abs(n):,.{decimals}f}"
    whole, _, frac = s.partition(".")
    whole = whole.replace(",", thou)
    out = whole + (dec + frac if frac else "")
    return ("-" if n < 0 else "") + out


def parse_filters(spec: str) -> list[tuple[str, str | None]]:
    out = []
    for part in [p.strip() for p in spec.split("|") if p.strip()]:
        name, _, arg = part.partition(":")
        arg = arg.strip()
        if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in "'\"":
            arg = arg[1:-1]
        out.append((name.strip(), arg if _ else None))
    return out


_QUARTER_WORDS = ["first", "second", "third", "fourth"]


def _strftime(d, fmt: str) -> str:
    """strftime plus quarter codes: %Q -> 2, %K -> Second, %k -> second, %O -> 2nd (quarters of the calendar year).
    So one date (2026-06-30) can show as "Q2 2026" (Q%Q %Y), "Second quarter 2026" (%K quarter %Y), "June" (%B)."""
    q = (d.month - 1) // 3 + 1
    out, i = [], 0
    while i < len(fmt):
        if fmt[i] == "%" and i + 1 < len(fmt):
            c = fmt[i + 1]
            if c == "Q":
                out.append(str(q))
            elif c == "K":
                out.append(_QUARTER_WORDS[q - 1].capitalize())
            elif c == "k":
                out.append(_QUARTER_WORDS[q - 1])
            elif c == "O":
                out.append(["1st", "2nd", "3rd", "4th"][q - 1])
            elif c == "%":
                out.append("%")
            else:
                out.append(d.strftime("%" + c))
            i += 2
        else:
            out.append(fmt[i])
            i += 1
    return "".join(out)


def apply_filters(value: Any, filters: list[tuple[str, str | None]], locale: str = "en-US") -> str:
    for name, arg in filters:
        if name == "default":
            if value is None or value is MISSING or value == "":
                value = arg or ""
            continue
        if value is None or value is MISSING:
            continue
        if name == "currency":
            code = (arg or "USD").upper()
            sym = _CURRENCY.get(code, code + " ")
            n = _num(value)
            body = _group(abs(n), 0 if code in {"JPY", "KRW"} else (0 if float(n).is_integer() else 2), locale)
            value = (f"{body} {sym}" if locale in _SUFFIX_CURRENCY_LOCALES else f"{sym}{body}")
            value = ("-" + value) if n < 0 else value
        elif name == "number":
            value = _group(_num(value), int(arg or 0), locale)
        elif name == "pct":
            value = _group(_num(value) * 100, int(arg or 0), locale) + "%"
        elif name == "signed_pct":
            n = _num(value) * 100
            value = ("+" if n > 0 else "") + _group(n, int(arg or 0), locale) + "%"
        elif name == "arrow":  # icon-set style trend marker: ▲ above, ▼ below, ▬ within ±arg of zero
            n, band = _num(value), float(arg or 0)
            value = "▲" if n > band else "▼" if n < -band else "▬"
        elif name == "date":
            d = value if isinstance(value, (dt.date, dt.datetime)) else dt.date.fromisoformat(str(value)[:10])
            value = _strftime(d, arg or "%b %d, %Y")
        elif name == "upper":
            value = str(value).upper()
        elif name == "lower":
            value = str(value).lower()
        elif name == "title":
            value = str(value).title()
        else:
            raise ValueError(f"unknown formatter '{name}'")
    if value is None or value is MISSING:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


KNOWN_FILTERS = {"default", "currency", "number", "pct", "signed_pct", "arrow", "date", "upper", "lower", "title"}


def find_tokens(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2) or "") for m in TOKEN_RE.finditer(text)]


def token_has_default(filters: str) -> bool:
    return any(n == "default" for n, _ in parse_filters(filters))


# ------------------------------------------------------------------ paragraph replace
RESERVED_PREFIXES = ("slide.",)


def is_reserved(path: str) -> bool:
    """Tokens the engine fills itself after layout, e.g. {{slide.number}} and {{slide.count}}: not payload fields."""
    return path.startswith(RESERVED_PREFIXES)


@dataclass
class FillContext:
    data: dict
    locale: str = "en-US"
    missing: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    defer_reserved: bool = True

    def resolve(self, path: str, filters: str) -> str:
        if self.defer_reserved and is_reserved(path):
            return "{{" + path + filters + "}}"  # filled after pagination (page numbers)
        value = lookup(self.data, path)
        flist = parse_filters(filters)
        if value is MISSING and not any(n == "default" for n, _ in flist):
            self.missing.append(path)
        try:
            return apply_filters(value, flist, self.locale)
        except (ValueError, TypeError) as exc:
            self.errors.append(f"{path}: {exc}")
            return "" if value is MISSING else str(value)


def replace_tokens_in_paragraph(p, resolver, dot: bool = False) -> int:
    """Replace tokens even when PowerPoint split them across runs.

    The value is written into the run where the token starts (so it inherits that run's style),
    token characters are removed from the other runs, and runs left empty are pruned.
    """
    runs = list(p.runs)
    if not runs:
        return 0
    text = "".join(r.text for r in runs)
    if dot:
        matches = [m for m in TOKEN_RE.finditer(text) if m.group(1).startswith(".") and len(m.group(1)) > 1]
    else:
        matches = [m for m in TOKEN_RE.finditer(text) if not m.group(1).startswith((".", "@"))]
    if not matches:
        return 0
    owner: list[tuple[int, int]] = []
    for i, r in enumerate(runs):
        owner += [(i, k) for k in range(len(r.text))]
    chars = [list(r.text) for r in runs]
    for m in reversed(matches):
        s, e = m.span()
        for pos in range(s, e):
            ri, off = owner[pos]
            chars[ri][off] = None
        ri, off = owner[s]
        path = m.group(1)[1:] if dot else m.group(1)
        chars[ri][off] = resolver(path, m.group(2) or "")
    for r, cs in zip(runs, chars):
        r.text = "".join(c for c in cs if c is not None)
    for r in runs:
        if r.text == "" and len(p.runs) > 1:
            r._r.getparent().remove(r._r)
    keep_empty_paragraph_size(p._p)
    return len(matches)


def keep_empty_paragraph_size(p_el) -> None:
    """An empty paragraph takes its line height from a:endParaRPr, not from its (empty) runs; without one,
    PowerPoint and LibreOffice fall back to 18pt, so a table row whose value is blank grows taller than the
    template's other rows. Copy the first run's formatting there so the line keeps the template's size."""
    from copy import deepcopy

    from pptx.oxml.ns import qn

    rs = p_el.findall(qn("a:r"))
    if not rs or any((r.findtext(qn("a:t")) or "") for r in rs):
        return
    rPr = rs[0].find(qn("a:rPr"))
    if rPr is None:
        return
    existing = p_el.find(qn("a:endParaRPr"))
    if existing is not None:  # often just lang="en-US": add the size/weight it is missing
        for k, v in rPr.attrib.items():
            existing.attrib.setdefault(k, v)
    else:
        end = deepcopy(rPr)
        end.tag = qn("a:endParaRPr")
        for child in list(end):  # endParaRPr may carry run properties but not a hyperlink
            if child.tag in (qn("a:hlinkClick"), qn("a:hlinkMouseOver")):
                end.remove(child)
        p_el.append(end)
    # an empty run is drawn at the renderer's default size by LibreOffice: leave only the paragraph end
    for r in rs:
        p_el.remove(r)


def iter_text_frames(shapes):
    """Yield every text frame in a shape tree, including table cells and grouped shapes."""
    for sh in shapes:
        if sh.shape_type is not None and sh.shape_type == 6:  # GROUP
            yield from iter_text_frames(sh.shapes)
            continue
        if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
            yield sh, sh.text_frame
        if getattr(sh, "has_table", False) and sh.has_table:
            for row in sh.table.rows:
                for cell in row.cells:
                    yield sh, cell.text_frame


# ------------------------------------------------------------------ rich text
@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    link: str | None = None
    style: str | None = None


@dataclass
class Para:
    runs: list[Run]
    level: int = 0
    bullet: bool = False


_INLINE = re.compile(
    r"(\*\*(?P<b>.+?)\*\*)|(?<![\w*])(?:\*|_)(?P<i>[^*_\s][^*_]*?)(?:\*|_)(?![\w*])|(\[(?P<lt>[^\]]+)\]\((?P<lu>[^)\s]+)\))"
)
_AUTOLINK = re.compile(r"(?P<email>[\w.+-]+@[\w-]+(?:\.[\w-]+)+)|(?P<url>https?://[^\s<>()]+[^\s<>().,;:!?])")
SAFE_SCHEMES = ("http://", "https://", "mailto:", "tel:")


def _safe_link(url: str) -> str | None:
    return url if url.lower().startswith(SAFE_SCHEMES) else None


def _autolink(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for r in runs:
        if r.link:
            out.append(r)
            continue
        pos = 0
        for m in _AUTOLINK.finditer(r.text):
            if m.start() > pos:
                out.append(Run(r.text[pos:m.start()], r.bold, r.italic, r.underline, None, r.style))
            target = ("mailto:" + m.group("email")) if m.group("email") else m.group("url")
            out.append(Run(m.group(0), r.bold, r.italic, r.underline, target, r.style))
            pos = m.end()
        if pos < len(r.text):
            out.append(Run(r.text[pos:], r.bold, r.italic, r.underline, None, r.style))
    return out


def parse_inline(text: str, autolink: bool = True) -> list[Run]:
    runs: list[Run] = []
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            runs.append(Run(text[pos:m.start()]))
        if m.group("b") is not None:
            runs += [Run(r.text, True, r.italic, r.underline, r.link) for r in parse_inline(m.group("b"), False)]
        elif m.group("i") is not None:
            runs.append(Run(m.group("i"), italic=True))
        else:
            runs.append(Run(m.group("lt"), link=_safe_link(m.group("lu"))))
        pos = m.end()
    if pos < len(text):
        runs.append(Run(text[pos:]))
    return _autolink(runs) if autolink else runs


def to_paragraphs(value: Any, autolink: bool = True) -> list[Para]:
    """Normalise the three accepted rich-text inputs (string / markdown-lite / run list) into the IR."""
    if value is None:
        return [Para([Run("")])]
    if isinstance(value, (int, float)):
        value = str(value)
    if isinstance(value, str):
        paras = []
        for line in value.split("\n"):
            bullet = False
            level = 0
            m = re.match(r"^(\s*)[-*•]\s+(.*)$", line)
            if m:
                bullet, level, line = True, min(len(m.group(1)) // 2, 4), m.group(2)
            paras.append(Para(parse_inline(line, autolink), level, bullet))
        return paras
    if isinstance(value, dict) and "paragraphs" in value:
        return [p for item in value["paragraphs"] for p in to_paragraphs(item, autolink)]
    if isinstance(value, list):
        if value and all(isinstance(x, dict) and "text" in x for x in value):
            runs = [Run(str(x["text"]), bool(x.get("bold")), bool(x.get("italic")), bool(x.get("underline")),
                        _safe_link(x["link"]) if x.get("link") else None, x.get("style")) for x in value]
            return [Para(_autolink(runs) if autolink else runs)]
        return [p for item in value for p in to_paragraphs(item, autolink)]
    return [Para([Run(str(value))])]


def plain_text(paras: list[Para]) -> str:
    return "\n".join("".join(r.text for r in p.runs) for p in paras)


def fill_rich_text(text_frame, paras: list[Para], style_lookup=None) -> None:
    """Rewrite a text frame from IR paragraphs, inheriting the template's first paragraph/run style."""
    from pptx.oxml.ns import qn

    txBody = text_frame._txBody
    p_elems = txBody.findall(qn("a:p"))
    proto_p = p_elems[0] if p_elems else None
    proto_pPr = proto_p.find(qn("a:pPr")) if proto_p is not None else None
    proto_r = proto_p.find(qn("a:r")) if proto_p is not None else None
    proto_rPr = proto_r.find(qn("a:rPr")) if proto_r is not None else None
    if proto_rPr is None and proto_p is not None:
        proto_rPr = proto_p.find(qn("a:endParaRPr"))
    for p in p_elems:
        txBody.remove(p)
    for para in paras or [Para([Run("")])]:
        p_el = txBody.makeelement(qn("a:p"), {})
        txBody.append(p_el)
        if proto_pPr is not None:
            pPr = copy.deepcopy(proto_pPr)
            p_el.append(pPr)
        if para.level or para.bullet:
            pPr = p_el.find(qn("a:pPr"))
            if pPr is None:
                pPr = p_el.makeelement(qn("a:pPr"), {})
                p_el.insert(0, pPr)
            if para.level:
                pPr.set("lvl", str(para.level))
            if para.bullet and pPr.find(qn("a:buChar")) is None and pPr.find(qn("a:buAutoNum")) is None:
                indent = 228600
                pPr.set("marL", str(indent * (para.level + 1)))
                pPr.set("indent", str(-indent))
                for tag in ("a:buNone",):
                    for el in pPr.findall(qn(tag)):
                        pPr.remove(el)
                bu = pPr.makeelement(qn("a:buChar"), {"char": "•"})
                # buChar must come after lnSpc/spcBef/spcAft/buClr/buSzX/buFont and before tabLst/defRPr/extLst
                tail = next((ch for ch in pPr if ch.tag in (qn("a:tabLst"), qn("a:defRPr"), qn("a:extLst"))), None)
                if tail is not None:
                    tail.addprevious(bu)
                else:
                    pPr.append(bu)
        for run in para.runs:
            r_el = p_el.makeelement(qn("a:r"), {})
            if proto_rPr is not None:
                rPr = copy.deepcopy(proto_rPr)
                rPr.tag = qn("a:rPr")
                for child in list(rPr):
                    if child.tag in (qn("a:hlinkClick"),):
                        rPr.remove(child)
            else:
                rPr = r_el.makeelement(qn("a:rPr"), {"lang": "en-US"})
            r_el.append(rPr)
            t = r_el.makeelement(qn("a:t"), {})
            t.text = run.text
            r_el.append(t)
            p_el.append(r_el)
        # python-pptx run wrappers to set marks
        from pptx.text.text import _Paragraph

        pw = _Paragraph(p_el, text_frame)
        for run, rw in zip(para.runs, pw.runs):
            if run.bold:
                rw.font.bold = True
            if run.italic:
                rw.font.italic = True
            if run.underline:
                rw.font.underline = True
            if run.link:
                rw.hyperlink.address = run.link
            if run.style and style_lookup:
                style_lookup(run.style, rw.font)
        if not para.runs and proto_rPr is not None:
            end = copy.deepcopy(proto_rPr)
            end.tag = qn("a:endParaRPr")
            p_el.append(end)
