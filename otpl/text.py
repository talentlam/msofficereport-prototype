"""Tokens, formatters, path lookup, split-run-safe token replacement and Markdown-lite rich text.

Templates are logic-less: `{{path|formatter:arg|formatter}}` only. Nothing is ever eval'd.
"""
from __future__ import annotations

import copy
import datetime as dt
import re
import dataclasses
from dataclasses import dataclass, field
from html.parser import HTMLParser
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
    defaults: dict[str, str] = field(default_factory=dict)   # path -> text shown when the data has no value
    defaulted: list[str] = field(default_factory=list)

    def resolve(self, path: str, filters: str) -> str:
        if self.defer_reserved and is_reserved(path):
            return "{{" + path + filters + "}}"  # filled after pagination (page numbers)
        value = lookup(self.data, path)
        flist = parse_filters(filters)
        if path in self.defaults and (value is MISSING or value is None or value == ""):
            self.defaulted.append(path)
            return self.defaults[path]  # the set text, as written (no formatter: it isn't a number or date)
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
    color: str | None = None        # '#RRGGBB' or a theme name (accent1, tx1, ...)
    size: float | None = None       # points
    font: str | None = None         # typeface name
    strike: bool = False
    baseline: str | None = None     # "super" or "sub"
    highlight: str | None = None    # '#RRGGBB' or a theme name


@dataclass
class Para:
    runs: list[Run]
    level: int = 0
    bullet: bool = False
    align: str | None = None        # left, center, right, justify
    numbered: bool = False


RUN_MARKS = ("color", "size", "font", "strike", "baseline", "highlight")
ALIGNS = {"left": "l", "center": "ctr", "centre": "ctr", "right": "r", "justify": "just"}


def _with(r: Run, text: str, link: str | None = None) -> Run:
    """A copy of run `r` (all its marks) holding other text."""
    return dataclasses.replace(r, text=text, link=link)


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
                out.append(_with(r, r.text[pos:m.start()]))
            target = ("mailto:" + m.group("email")) if m.group("email") else m.group("url")
            out.append(_with(r, m.group(0), target))
            pos = m.end()
        if pos < len(r.text):
            out.append(_with(r, r.text[pos:]))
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


def _run_from(x: dict, autolink: bool) -> list[Run]:
    """One run object from the data: {text, bold, italic, underline, strike, link, style, color, size, font,
    superscript / subscript, highlight}. Unknown keys are ignored."""
    size = x.get("size")
    try:
        size = float(size) if size not in (None, "") else None
    except (TypeError, ValueError):
        size = None
    base = "super" if x.get("superscript") else "sub" if x.get("subscript") else None
    r = Run(str(x.get("text", "")), bool(x.get("bold")), bool(x.get("italic")), bool(x.get("underline")),
            _safe_link(str(x["link"])) if x.get("link") else None, x.get("style"),
            (css_color(str(x["color"])) or str(x["color"])) if x.get("color") else None, size,
            str(x["font"]) if x.get("font") else None, bool(x.get("strike")), base,
            (css_color(str(x["highlight"])) or str(x["highlight"])) if x.get("highlight") else None)
    return _autolink([r]) if autolink else [r]


def _para_marks(p: Para, x: dict) -> Para:
    if x.get("align") and str(x["align"]).lower() in ALIGNS:
        p.align = str(x["align"]).lower()
    if x.get("bullet"):
        p.bullet = True
    if x.get("numbered"):
        p.numbered = True
    if isinstance(x.get("level"), int):
        p.level = max(0, min(int(x["level"]), 4))
    return p


HTML_TAG = re.compile(r"</?(?:b|strong|i|em|u|s|strike|del|a|br|p|div|ul|ol|li|span|font|sup|sub|mark|h[1-6])\b[^>]*>", re.I)


def looks_like_html(text: str) -> bool:
    return bool(HTML_TAG.search(text))


def to_paragraphs(value: Any, autolink: bool = True, markup: str = "auto") -> list[Para]:
    """Normalise the accepted rich-text inputs into the IR: plain text, Markdown-lite, a safe subset of HTML,
    a list of run objects, or {paragraphs: [...]} (items: text, run lists or {text|runs, align, bullet, numbered, level}).
    `markup` decides how a string is read: auto (HTML when it has HTML tags, else Markdown-lite), html, markdown, plain."""
    if value is None:
        return [Para([Run("")])]
    if isinstance(value, (int, float)):
        value = str(value)
    if isinstance(value, str):
        if markup == "html" or (markup == "auto" and looks_like_html(value)):
            return parse_html(value, autolink)
        paras = []
        for line in value.split("\n"):
            if markup == "plain":
                paras.append(Para([Run(line)]))
                continue
            bullet = False
            level = 0
            m = re.match(r"^(\s*)[-*•]\s+(.*)$", line)
            if m:
                bullet, level, line = True, min(len(m.group(1)) // 2, 4), m.group(2)
            paras.append(Para(parse_inline(line, autolink), level, bullet))
        return paras
    if isinstance(value, dict) and "paragraphs" in value:
        return [p for item in value["paragraphs"] for p in to_paragraphs(item, autolink, markup)]
    if isinstance(value, dict) and ("runs" in value or "text" in value):  # one paragraph with its own marks
        if "runs" in value:
            runs = [r for x in (value.get("runs") or []) if isinstance(x, dict) for r in _run_from(x, autolink)]
            paras = [Para(runs)]
        elif any(k in value for k in (*RUN_MARKS, "bold", "italic", "underline", "link", "style", "superscript", "subscript")):
            paras = [Para(_run_from(value, autolink))]
        else:
            paras = to_paragraphs(str(value.get("text", "")), autolink, markup)
        return [_para_marks(p, value) for p in paras]
    if isinstance(value, list):
        if value and all(isinstance(x, dict) and "text" in x and "runs" not in x for x in value) \
                and not any(k in x for x in value for k in ("align", "bullet", "numbered", "level")):
            return [Para([r for x in value for r in _run_from(x, autolink)])]
        return [p for item in value for p in to_paragraphs(item, autolink, markup)]
    return [Para([Run(str(value))])]


# ------------------------------------------------------------------ HTML (a safe subset, nothing is executed)
_CSS_NAMES = {"black": "#000000", "white": "#FFFFFF", "red": "#FF0000", "green": "#008000", "blue": "#0000FF",
              "gray": "#808080", "grey": "#808080", "orange": "#FFA500", "yellow": "#FFFF00", "purple": "#800080",
              "navy": "#000080", "teal": "#008080", "maroon": "#800000", "silver": "#C0C0C0"}
_RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)")


def css_color(v: str) -> str | None:
    """#RGB, #RRGGBB, rgb(r,g,b), a few CSS names, or a theme name (accent1, tx1, ...): '#RRGGBB' or the theme name."""
    v = v.strip().strip("'\"").lower()
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return v.upper()
    if re.fullmatch(r"#[0-9a-f]{3}", v):
        return "#" + "".join(c * 2 for c in v[1:]).upper()
    m = _RGB.match(v)
    if m:
        return "#" + "".join(f"{min(int(x), 255):02X}" for x in m.groups())
    if v in _CSS_NAMES:
        return _CSS_NAMES[v]
    if re.fullmatch(r"(accent[1-6]|tx[12]|bg[12]|dk[12]|lt[12]|hlink|folhlink)", v):
        return v
    return None


def _css_size(v: str) -> float | None:
    m = re.fullmatch(r"\s*([\d.]+)\s*(pt|px)?\s*", v)
    if not m:
        return None
    n = float(m.group(1))
    return round(n * 0.75, 1) if m.group(2) == "px" else n


def _style_marks(style: str) -> dict:
    out: dict = {}
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        k, raw = (x.strip() for x in decl.split(":", 1))
        k, v = k.lower(), raw.lower()
        if k == "color" and css_color(v):
            out["color"] = css_color(v)
        elif k in ("background-color", "background") and css_color(v):
            out["highlight"] = css_color(v)
        elif k == "font-size" and _css_size(v):
            out["size"] = _css_size(v)
        elif k == "font-family":
            out["font"] = raw.split(",")[0].strip().strip("'\"")
        elif k == "font-weight":
            out["bold"] = v in ("bold", "bolder") or (v.isdigit() and int(v) >= 600)
        elif k == "font-style":
            out["italic"] = v in ("italic", "oblique")
        elif k == "text-decoration" or k == "text-decoration-line":
            if "underline" in v:
                out["underline"] = True
            if "line-through" in v:
                out["strike"] = True
        elif k == "vertical-align" and v in ("super", "sub"):
            out["baseline"] = v
        elif k == "text-align" and v in ALIGNS:
            out["align"] = v
    return out


class _HTMLReader(HTMLParser):
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"}
    TAG_MARKS = {"b": {"bold": True}, "strong": {"bold": True}, "i": {"italic": True}, "em": {"italic": True},
                 "u": {"underline": True}, "s": {"strike": True}, "strike": {"strike": True}, "del": {"strike": True},
                 "sup": {"baseline": "super"}, "sub": {"baseline": "sub"}, "mark": {"highlight": "#FFFF00"},
                 **{f"h{n}": {"bold": True} for n in range(1, 7)}}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paras: list[Para] = []
        self.cur: Para | None = None
        self.stack: list[tuple[str, dict]] = []   # open inline/block tags and the marks they add
        self.lists: list[str] = []                # ul / ol nesting
        self.skip = 0                             # inside <script> / <style>: dropped

    def _marks(self) -> dict:
        m: dict = {}
        for _, d in self.stack:
            m.update(d)
        return m

    def _para(self) -> Para:
        if self.cur is None:
            self.cur = Para([])
            self.paras.append(self.cur)
        return self.cur

    def _break(self) -> None:
        self.cur = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style"):
            self.skip += 1
            return
        if tag == "br":
            if self.cur is None:
                self._para()
            self._break()
            return
        if tag in ("ul", "ol"):
            self.lists.append(tag)
            self._break()
            return
        marks = dict(self.TAG_MARKS.get(tag, {}))
        if tag == "a" and a.get("href"):
            marks["link"] = _safe_link(a["href"])
        if tag == "font":
            if a.get("color") and css_color(a["color"]):
                marks["color"] = css_color(a["color"])
            if a.get("face"):
                marks["font"] = a["face"].split(",")[0].strip()
        marks.update(_style_marks(a.get("style", "")))
        if tag in self.BLOCK:
            self._break()
            p = self._para()
            align = marks.pop("align", None) or (a.get("align", "").lower() if a.get("align", "").lower() in ALIGNS else None)
            if align:
                p.align = align
            if tag == "li" and self.lists:
                p.level = min(len(self.lists) - 1, 4)
                p.numbered = self.lists[-1] == "ol"
                p.bullet = not p.numbered
        else:
            marks.pop("align", None)
        self.stack.append((tag, marks))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        if tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._break()
            return
        for i in range(len(self.stack) - 1, -1, -1):  # close the nearest matching tag (forgiving of bad nesting)
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in self.BLOCK:
            self._break()

    def handle_data(self, data):
        if self.skip:
            return
        if self.cur is None and not data.strip():
            return  # whitespace between blocks
        text = re.sub(r"\s+", " ", data)
        m = self._marks()
        p = self._para()
        if not p.runs:
            text = text.lstrip()
        if text:
            p.runs.append(Run(text, bool(m.get("bold")), bool(m.get("italic")), bool(m.get("underline")), m.get("link"),
                              None, m.get("color"), m.get("size"), m.get("font"), bool(m.get("strike")),
                              m.get("baseline"), m.get("highlight")))


def parse_html(text: str, autolink: bool = True) -> list[Para]:
    """A safe subset of HTML as rich text: b/strong, i/em, u, s/del, sup/sub, mark, a href (http, https, mailto,
    tel), br, p/div/h1-h6 (with text-align), ul/ol/li, span/font with color, background-color, font-size (pt/px),
    font-family, font-weight, font-style, text-decoration. Other tags are dropped and their text kept;
    script and style are dropped with their content. Nothing is executed."""
    reader = _HTMLReader()
    reader.feed(text)
    reader.close()
    paras = []
    for p in reader.paras:
        if p.runs:
            p.runs[-1] = _with(p.runs[-1], p.runs[-1].text.rstrip(), p.runs[-1].link)
            p.runs = [r for r in p.runs if r.text]
            if autolink:
                p.runs = _autolink(p.runs)
        paras.append(p)
    while paras and not paras[-1].runs and len(paras) > 1:
        paras.pop()
    return paras or [Para([Run("")])]


def plain_text(paras: list[Para]) -> str:
    return "\n".join("".join(r.text for r in p.runs) for p in paras)


def fill_rich_text(text_frame, paras: list[Para], style_lookup=None, warn=None) -> None:
    """Rewrite a text frame from IR paragraphs, inheriting the template's first paragraph/run style.
    Marks from the data (bold, colour, size, ...) are applied over it; `warn(msg)` hears about ones that can't be."""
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
        if para.level or para.bullet or para.numbered or para.align:
            pPr = p_el.find(qn("a:pPr"))
            if pPr is None:
                pPr = p_el.makeelement(qn("a:pPr"), {})
                p_el.insert(0, pPr)
            if para.level:
                pPr.set("lvl", str(para.level))
            if para.align:
                pPr.set("algn", ALIGNS[para.align])
            if (para.bullet or para.numbered) and pPr.find(qn("a:buChar")) is None and pPr.find(qn("a:buAutoNum")) is None:
                indent = 228600 if para.bullet else 342900
                pPr.set("marL", str(indent * (para.level + 1)))
                pPr.set("indent", str(-indent))
                for tag in ("a:buNone",):
                    for el in pPr.findall(qn(tag)):
                        pPr.remove(el)
                bu = (pPr.makeelement(qn("a:buChar"), {"char": "•"}) if para.bullet
                      else pPr.makeelement(qn("a:buAutoNum"), {"type": "arabicPeriod"}))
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
            _apply_marks(run, rw, warn)
        if not para.runs and proto_rPr is not None:
            end = copy.deepcopy(proto_rPr)
            end.tag = qn("a:endParaRPr")
            p_el.append(end)


_RPR_AFTER_HIGHLIGHT = ("a:uLnTx", "a:uLn", "a:uFillTx", "a:uFill", "a:latin", "a:ea", "a:cs", "a:sym",
                        "a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst")


def _apply_marks(run: Run, rw, warn=None) -> None:
    """Colour, size, font, strike, super/subscript and highlight from the data, on a python-pptx run."""
    from pptx.oxml.ns import qn
    from pptx.util import Pt

    from .styles import set_color

    def bad(what, v):
        if warn:
            warn(f"{what} '{v}' isn't a colour (use #RRGGBB or a theme name like accent1): left as the template has it")

    if run.color:
        try:
            set_color(rw.font.color, run.color)
        except ValueError:
            bad("colour", run.color)
    if run.size and 1 <= run.size <= 400:
        rw.font.size = Pt(run.size)
    if run.font:
        rw.font.name = run.font
    rPr = rw._r.get_or_add_rPr()
    if run.strike:
        rPr.set("strike", "sngStrike")
    if run.baseline:
        rPr.set("baseline", "30000" if run.baseline == "super" else "-25000")
    if run.highlight:
        from .styles import _HEX
        m = _HEX.match(run.highlight.strip())
        if m:
            clr = rPr.makeelement(qn("a:srgbClr"), {"val": m.group(1).upper()})
        elif run.highlight.strip().lower() in ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                                               "tx1", "tx2", "bg1", "bg2", "dk1", "dk2", "lt1", "lt2", "hlink", "folhlink"):
            clr = rPr.makeelement(qn("a:schemeClr"), {"val": run.highlight.strip().lower()})
        else:
            bad("highlight", run.highlight)
            return
        for old in rPr.findall(qn("a:highlight")):
            rPr.remove(old)
        hl = rPr.makeelement(qn("a:highlight"), {})
        hl.append(clr)
        nxt = next((ch for ch in rPr if ch.tag in {qn(t) for t in _RPR_AFTER_HIGHLIGHT}), None)
        if nxt is not None:
            nxt.addprevious(hl)
        else:
            rPr.append(hl)
