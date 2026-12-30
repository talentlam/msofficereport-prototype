"""Shared pages: covers and disclosures kept once and inserted into every report that uses them.

A report holds a *place* (``manifest.shared``): "this slide is the shared cover", "this box takes the disclosures".
What goes there is worked out per run from the shared set, the client, the report and the day it goes out:

    resolve(doc, manifest, client, on)      which cover and which statements apply, and why (or why it can't tell)
    compose(template, manifest, payload, r) the same report with those pages in place, ready for engine.render()

Each page has versions with an effective date. A version is a *draft* (only trials use it) or *approved* (in force
from its date until the next one starts). Who receives a statement is part of the version, so changing the audience
is dated, tested and approved like changing the words. ``impact()`` says which clients a change reaches and groups
them by what they would see, so testing one client per group covers all of them.

Everything here is a pure function of its arguments: no storage, no clock (the caller passes the date). The set of
shared pages is a plain JSON document:

    {"pages": [{"id", "kind": "cover"|"disclosure", "name", "owner", "about", "order",
                "versions": [{"v", "effective", "status": "draft"|"approved", "note", "withdrawn",
                              "text", "audience",               # disclosure
                              "design", "color", "footer",      # cover
                              "tested", "approved_by", "approved_on"}]}]}
    audience: {"rules": [{"field": "region", "in": ["UK", "EU"]}, ...], "clients": ["GBP"]}   (no rules: everyone)
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import io
import json
import re
from typing import Any, Iterable

from .models import EMU_PER_INCH, Manifest, SlideSpec

# What a rule can look at. The first three describe the client; "shows" describes the report.
FIELDS: dict[str, dict[str, Any]] = {
    "region": {"label": "Region", "about": "client", "words": "clients in", "values": ["US", "Canada", "UK", "EU", "Asia Pacific"]},
    "type": {"label": "Client type", "about": "client", "words": "client type is",
             "values": ["Retail", "Family office", "Foundation", "Pension", "Institution"]},
    "holds": {"label": "Invests in", "about": "client", "words": "invests in",
              "values": ["Equities", "Bonds", "Funds", "Alternatives", "Derivatives"]},
    "shows": {"label": "The report shows", "about": "report", "words": "the report shows",
              "values": ["Performance", "Benchmark", "Funds", "Commentary"]},
}
CLIENT_FIELDS = [k for k, f in FIELDS.items() if f["about"] == "client"]
DESIGNS = {"band": "Dark, full page", "light": "White with an accent bar", "split": "Colour panel on the left"}
COVER_LINES = ("report", "title", "client", "date")
MIN_PT = 9.0  # small print never goes below this: it continues on another page instead


# ------------------------------------------------------------------ versions and dates
def page(doc: dict, pid: str) -> dict:
    for p in doc.get("pages", []):
        if p["id"] == pid:
            return p
    raise KeyError(f"no shared page '{pid}'")


def version(p: dict, v: int) -> dict:
    for x in p["versions"]:
        if x["v"] == v:
            return x
    raise KeyError(f"{p['name']} has no version {v}")


def in_force(p: dict, on: str, trial: dict[str, int] | None = None) -> dict | None:
    """The version used on a day (ISO date): the latest approved one that has started. `trial` {page id: version}
    puts one version (a draft, say) in force as if it had been approved; it still starts on its own date."""
    t = (trial or {}).get(p["id"])
    ok = [x for x in p["versions"] if x["effective"] <= on and (x["status"] == "approved" or x["v"] == t)]
    best = max(ok, key=lambda x: (x["effective"], x["v"]), default=None)
    return None if best is None or best.get("withdrawn") else best


def upcoming(p: dict, on: str) -> list[dict]:
    return sorted((x for x in p["versions"] if x["effective"] > on or x["status"] == "draft"), key=lambda x: (x["effective"], x["v"]))


def content_sha(v: dict) -> str:
    """What a test run vouches for: the words, the look, who gets it and when it starts."""
    keys = ("text", "audience", "design", "color", "footer", "withdrawn", "effective")
    return hashlib.sha256(json.dumps({k: v.get(k) for k in keys}, sort_keys=True).encode()).hexdigest()[:16]


# ------------------------------------------------------------------ who gets a statement
def topics(m: Manifest) -> list[str]:
    """What the report shows, read from its parts and section names (for rules such as "reports that show performance")."""
    words = " ".join([*(s.id for s in m.slots), *m.tokens, *(s.section or "" for s in m.slides)]).lower().replace("_", " ")
    out = []
    for name, pat in (("Performance", r"perform|return"), ("Benchmark", r"benchmark"), ("Funds", r"\bfund"), ("Commentary", r"commentar|outlook")):
        if re.search(pat, words):
            out.append(name)
    return out


def _listed(xs: Iterable[str]) -> str:
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " or " + xs[-1] if xs else "nothing"


def audience_text(a: dict | None) -> str:
    """The audience in words: "clients in UK or EU, and the report shows Performance"."""
    a = a or {}
    if a.get("clients") is not None:
        n = len(a["clients"])
        return f"{n} named client{'' if n == 1 else 's'}"
    rules = [r for r in a.get("rules") or [] if r.get("in")]
    return ", and ".join(f"{FIELDS[r['field']]['words']} {_listed(r['in'])}" for r in rules) or "every client"


def applies(a: dict | None, client: dict | None, shows: list[str]) -> tuple[str, str]:
    """("yes" | "no" | "unknown", why). A client detail that isn't filled in is "unknown", never a silent "no":
    leaving out a statement someone should have had is the one mistake this must not make."""
    a = a or {}
    if a.get("clients") is not None:  # an empty list is nobody, never everybody
        if client is None:
            return "unknown", "depends on the client"
        return ("yes", "named client") if client.get("id") in a["clients"] else ("no", "for named clients only")
    why, missing = [], []
    for r in a.get("rules") or []:
        want = r.get("in") or []
        if not want:
            continue
        f = FIELDS[r["field"]]
        have = shows if f["about"] == "report" else (client or {}).get(r["field"])
        have = [have] if isinstance(have, str) and have else list(have or [])
        if not have and f["about"] == "client":
            missing.append(f["label"].lower())
            continue
        hit = [x for x in have if x in want]
        if not hit:
            return "no", f"{f['label'].lower()} is {_listed(have)}" if have else f"{f['words']} nothing like that"
        why.append(f"{f['label'].lower()}: {', '.join(hit)}")
    if missing:
        return "unknown", ("depends on the client's " if client is None else "not filled in: ") + ", ".join(missing)
    return "yes", "; ".join(why) or "every client"


# ------------------------------------------------------------------ pages switched off for a client
def fixed_pages(m: Manifest) -> dict[int, str]:
    """The pages nobody can switch off: {slide id: "cover" | "contents" | "disclosures"}."""
    out: dict[int, str] = {m.slides[0].slide_id: "cover"} if m.slides else {}
    disclosures = m.shared.disclosures.slot if m.shared and m.shared.disclosures else "disclosures"
    for s in m.slots:
        if s.type == "toc" or s.id == disclosures:
            out[s.locator.slide_id] = "contents" if s.type == "toc" else "disclosures"
    for x in m.slides[1:]:
        if x.legal:  # a disclaimer of the report's own, at the front or the back
            out.setdefault(x.slide_id, "disclosures")
    if m.shared and m.shared.cover:
        out[m.shared.cover.slide_id] = "cover"
    return out


def pages_off(client: dict | None, report: str | None, m: Manifest) -> tuple[int, ...]:
    """The pages of this report a client doesn't get. They are kept with the client, by slide id: ``off: {report: [ids]}``.
    Ids the report no longer has, and pages that can't be switched off, are ignored."""
    want = set(((client or {}).get("off") or {}).get(report or "") or [])
    fixed = fixed_pages(m) if want else {}
    return tuple(s.slide_id for s in m.slides if s.slide_id in want and s.slide_id not in fixed)


def without(m: Manifest, off: Iterable[int]) -> Manifest:
    """The report's manifest without some pages (their parts too, so their data isn't asked for)."""
    off = set(off)
    if not off:
        return m
    out = m.model_copy(deep=True)
    out.slides = [s for s in out.slides if s.slide_id not in off]
    out.slots = [s for s in out.slots if s.locator.slide_id not in off]
    return out


def leave_out(template: bytes, m: Manifest, off: Iterable[int]) -> tuple[bytes, Manifest]:
    """The report without some pages: the same report, minus the slides, before anything is filled in."""
    from pptx import Presentation

    from .ooxml import delete_slide

    off = set(off)
    if not off:
        return template, m
    out = without(m, off)
    prs = Presentation(io.BytesIO(template))
    gone: set[str] = set()
    for s in list(prs.slides):
        if s.slide_id in off:
            gone |= _tokens(s)
            delete_slide(prs, s)
    still = {t for s in prs.slides for t in _tokens(s)}
    out.tokens = [t for t in m.tokens if t not in gone or t in still]
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), out


# ------------------------------------------------------------------ what goes into one deck
def resolve(doc: dict, m: Manifest, client: dict | None, on: str, trial: dict[str, int] | None = None,
            shows: list[str] | None = None) -> dict:
    """The shared pages of one deck that goes out on a day."""
    shows = topics(m) if shows is None else shows
    out: dict[str, Any] = {"on": on, "client": client, "cover": None, "disclosures": [], "left_out": [], "unknown": []}
    sp = m.shared
    if sp and sp.cover:
        try:
            p = page(doc, sp.cover.page)
        except KeyError:
            p = None
        v = in_force(p, on, trial) if p else None
        out["cover"] = ({"id": p["id"], "name": p["name"], "owner": p["owner"], "v": v["v"], "effective": v["effective"],
                         "design": v.get("design", "band"), "color": v.get("color"), "footer": v.get("footer", "")} if v
                        else {"id": sp.cover.page, "name": p["name"] if p else sp.cover.page, "missing": True})
    if sp and sp.disclosures:
        for p in sorted((p for p in doc["pages"] if p["kind"] == "disclosure"), key=lambda p: (p.get("order", 0), p["id"])):
            v = in_force(p, on, trial)
            if v is None:
                continue
            verdict, why = applies(v.get("audience"), client, shows)
            row = {"id": p["id"], "name": p["name"], "owner": p["owner"], "v": v["v"], "effective": v["effective"], "why": why}
            if verdict == "yes":
                out["disclosures"].append({**row, "text": v.get("text", "")})
            else:
                out["unknown" if verdict == "unknown" else "left_out"].append(row)
    return out


def compose(template: bytes, m: Manifest, payload: dict | None, r: dict) -> tuple[bytes, Manifest, dict]:
    """Put the resolved pages into the report: the cover slide is redrawn, and the disclosures box gets the
    statements (continuing on more pages rather than shrinking below MIN_PT). Returns (template, manifest, payload)
    for engine.render(), with no shared places left."""
    from pptx import Presentation

    sp = m.shared
    out, data = m.model_copy(deep=True), copy.deepcopy(payload or {})
    out.shared = None
    if sp is None:
        return template, out, data
    prs = Presentation(io.BytesIO(template))
    by_id = {s.slide_id: s for s in prs.slides}
    if sp.cover and r.get("cover") and not r["cover"].get("missing") and sp.cover.slide_id in by_id:
        draw_cover(prs, by_id[sp.cover.slide_id], r["cover"], sp.cover.fields)
        out.slots = [s for s in out.slots if s.locator.slide_id != sp.cover.slide_id]
        used = {t for s in prs.slides for t in _tokens(s)}
        out.tokens = sorted({*(t for t in m.tokens if t in used), *(t for t in _tokens(by_id[sp.cover.slide_id]) if not t.startswith("slide."))})
    if sp.disclosures:
        slot = out.slot(sp.disclosures.slot)
        texts = [f"**{d['name']}.** {d['text']}" for d in r["disclosures"]]
        data.pop(sp.disclosures.slot, None)
        if slot is not None and slot.locator.slide_id in by_id:
            pages = _paginate(by_id[slot.locator.slide_id], slot, texts)
            slot.options.min_font_pt = min(slot.options.min_font_pt, MIN_PT)
            data[slot.id] = "\n\n".join(pages[0]) if pages else ""
            _add_pages(prs, out, slot, pages[1:], data)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), out, data


def _tokens(slide) -> set[str]:
    from . import text as T

    return {path for _sh, tf in T.iter_text_frames(slide.shapes) for p in tf.paragraphs for path, _ in T.find_tokens("".join(x.text for x in p.runs))
            if not path.startswith(".")}


def _paginate(slide, slot, texts: list[str]) -> list[list[str]]:
    """Statements per page: as many whole statements as fit the box at MIN_PT (or its own size, if smaller)."""
    from . import text as T
    from .fonts import FontResolver, text_frame_height_pt
    from .ooxml import find_shape

    sh = find_shape(slide, slot.locator.shape_id, slot.locator.shape_name)
    if sh is None or not sh.has_text_frame or not texts:
        return [texts] if texts else []
    el = copy.deepcopy(sh._element)
    sh._element.getparent().append(el)  # measured on a scratch copy of the box
    scratch = next(x for x in slide.shapes if x._element is el)
    resolver = FontResolver(slide.part.package.presentation_part.presentation)

    def fits(items: list[str]) -> bool:
        T.fill_rich_text(scratch.text_frame, T.to_paragraphs("\n\n".join(items), autolink=False, markup="markdown"))
        sizes = [f.size.pt for p in scratch.text_frame.paragraphs for f in [x.font for x in p.runs] if f.size] or [11.0]
        need, avail = text_frame_height_pt(scratch, resolver, min(1.0, MIN_PT / max(sizes)))
        return need <= avail * 0.97

    pages: list[list[str]] = [[]]
    try:
        for t in texts:
            if pages[-1] and not fits([*pages[-1], t]):
                pages.append([])
            pages[-1].append(t)
    finally:
        el.getparent().remove(el)
    return pages


def _add_pages(prs, m: Manifest, slot, more: list[list[str]], data: dict) -> None:
    from .engine import _title_shape
    from .ooxml import clone_slide, slide_index

    src = next(s for s in prs.slides if s.slide_id == slot.locator.slide_id)
    base_at = next(k for k, s in enumerate(m.slides) if s.slide_id == src.slide_id) if m.slides else 0
    spec = next((s for s in m.slides if s.slide_id == src.slide_id), SlideSpec(slide_id=src.slide_id))
    at = slide_index(prs, src)
    for k, texts in enumerate(more, 1):
        dst = clone_slide(prs, src, insert_at=at + k)
        title = _title_shape(dst, None)
        if title is not None and title.has_text_frame and title.text_frame.paragraphs and title.text_frame.paragraphs[0].runs:
            run = title.text_frame.paragraphs[0].runs[-1]
            run.text += " (continued)"
        extra = slot.model_copy(deep=True)
        extra.id = f"{slot.id}_{k + 1}"
        extra.locator.slide_id = dst.slide_id
        m.slots.append(extra)
        m.slides.insert(base_at + k, spec.model_copy(update={"slide_id": dst.slide_id, "section": None}))
        data[extra.id] = "\n\n".join(texts)


# ------------------------------------------------------------------ cover designs (drawn in code, in the deck's fonts)
def _hex(c: str | None, default: str) -> str:
    c = (c or default).lstrip("#")
    return c.upper() if re.fullmatch(r"[0-9A-Fa-f]{6}", c) else default.lstrip("#").upper()


def show_in_template(template: bytes, m: Manifest, r: dict) -> bytes:
    """The template with its shared pages visible, for the design view: {{placeholders}} stay, no slide is added."""
    from pptx import Presentation

    from . import text as T
    from .ooxml import find_shape

    sp = m.shared
    if sp is None:
        return template
    prs = Presentation(io.BytesIO(template))
    by_id = {s.slide_id: s for s in prs.slides}
    if sp.cover and r.get("cover") and not r["cover"].get("missing") and sp.cover.slide_id in by_id:
        draw_cover(prs, by_id[sp.cover.slide_id], r["cover"], sp.cover.fields)
    slot = m.slot(sp.disclosures.slot) if sp.disclosures else None
    if slot is not None and slot.locator.slide_id in by_id:
        s = by_id[slot.locator.slide_id]
        sh = find_shape(s, slot.locator.shape_id, slot.locator.shape_name)
        pages = _paginate(s, slot, [f"**{d['name']}.** {d['text']}" for d in r["disclosures"]])
        if sh is not None and pages:
            T.fill_rich_text(sh.text_frame, T.to_paragraphs("\n\n".join(pages[0]), autolink=False, markup="markdown"))
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def draw_cover(prs, slide, cover: dict, lines: dict[str, str]) -> None:
    """Redraw a slide as a shared cover. `lines` are the report's own words: report name, title, client, date."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu, Pt

    from .cover import clear

    clear(slide)  # also what a cover of its own left behind the shapes
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = RGBColor.from_string("FFFFFF")
    W, H = prs.slide_width, prs.slide_height
    u = W / 13.333 / EMU_PER_INCH  # sizes below are for a 13.33 in wide slide
    color, ink, grey, white = _hex(cover.get("color"), "#1B2A41"), "1F2937", "6B7280", "FFFFFF"
    design = cover.get("design") if cover.get("design") in DESIGNS else "band"

    def rect(x, y, w, h, c, name):
        s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h)))
        s.name = name
        s.fill.solid()
        s.fill.fore_color.rgb = RGBColor.from_string(c)
        s.line.fill.background()
        s.shadow.inherit = False

    def text(name, x, y, w, h, t, size, c, bold=False):
        if not t:
            return
        b = slide.shapes.add_textbox(Emu(int(x * EMU_PER_INCH * u)), Emu(int(y / 7.5 * H)), Emu(int(w * EMU_PER_INCH * u)), Emu(int(h / 7.5 * H)))
        b.name = name
        b.text_frame.word_wrap = True
        r = b.text_frame.paragraphs[0].add_run()
        r.text = t
        r.font.size, r.font.bold, r.font.color.rgb = Pt(round(size * min(u, 1.0), 1)), bold, RGBColor.from_string(c)

    if design == "band":
        rect(0, 0, W, H, color, "cover_background")
        x, w, main, soft = 0.8, 11.5, white, "CBD5E1"
    elif design == "light":
        rect(0, 0, 0.28 * EMU_PER_INCH * u, H, color, "cover_bar")
        rect(0.9 * EMU_PER_INCH * u, 0.62 * H, 1.6 * EMU_PER_INCH * u, 0.05 * EMU_PER_INCH, color, "cover_rule")
        x, w, main, soft = 0.8, 11.5, ink, grey
    else:
        rect(0, 0, W * 0.36, H, color, "cover_panel")
        x, w, main, soft = 5.4, 7.4, ink, grey
    text("cover_report", x if design != "split" else 0.6, 1.4, w if design != "split" else 3.9, 1.4, lines.get("report", ""),
         14 if design != "split" else 20, soft if design != "split" else white, True)
    text("title", x, 2.4, w, 1.3, lines.get("title", ""), 40 if design != "split" else 34, main, True)
    text("cover_client", x, 3.75, w, 0.6, lines.get("client", ""), 20, main)
    text("cover_date", x, 4.75 if design == "light" else 4.35, w, 0.5, lines.get("date", ""), 16, soft)
    text("cover_footer", x, 6.7, w, 0.4, cover.get("footer") or "", 10, soft)


def stamp(deck: bytes, label: str) -> bytes:
    """Mark every slide of a trial deck so it can't be mistaken for the real one."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu, Pt

    prs = Presentation(io.BytesIO(deck))
    w, h = int(4.4 * EMU_PER_INCH), int(0.28 * EMU_PER_INCH)
    for s in prs.slides:
        b = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(prs.slide_width - w), Emu(0), Emu(w), Emu(h))
        b.name = "trial_stamp"
        b.fill.solid()
        b.fill.fore_color.rgb = RGBColor.from_string("C0182C")
        b.line.fill.background()
        b.shadow.inherit = False
        tf = b.text_frame
        tf.margin_top = tf.margin_bottom = 0
        r = tf.paragraphs[0].add_run()
        r.text, r.font.size, r.font.bold, r.font.color.rgb = label, Pt(10), True, RGBColor.from_string("FFFFFF")
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ reading a newly uploaded report
_LEGAL = re.compile(r"disclos|disclaim|important (information|notice)|risk warning|legal (notice|information)", re.I)
_LEGAL_BODY = re.compile(r"past performance|not (a )?(guarantee|reliable)|investment advice|informational purposes|may lose value", re.I)
_LEGAL_WORDS = re.compile(r"past performance|guarant|\badvice\b|informational|lose value|fall as well as rise|\boffer\b|solicit|reliable|warrant|liab|prospectus|"
                          r"regulat|registered|confidential|intended (solely|only|for)|distribut|reproduc|\brisks?\b|not be (used|relied)|accura", re.I)


def legal_page(slide, height: int) -> dict | None:
    """The slide's legal wording, if that is what the slide is for: {title, text, shape_id}. A deck may have one at the
    front, at the back, or both. It says so in its heading, or most of what it says is legal wording: one line about past
    performance under a summary doesn't make the summary a disclaimer, and nor does a footer that points to the disclosures."""
    from .ooxml import iter_shapes

    shapes = list(iter_shapes(slide.shapes))
    texts = [(sh, sh.text_frame.text.strip()) for sh in shapes if sh.has_text_frame and sh.text_frame.text.strip()]
    heads = [t for sh, t in texts if len(t) < 80 and (sh.top or 0) < 0.45 * height]
    body = max(texts, key=lambda x: len(x[1]), default=(None, ""))
    title = next((t for t in heads if _LEGAL.search(t)), None)
    named = any(re.match(r"slot:", sh.name) and _LEGAL.search(sh.name) for sh, _ in texts)
    if title is None and not named:
        said = [x for x in re.split(r"(?<=[.!?])\s+|[\n\v]+", body[1]) if len(x) > 15]
        data = any(getattr(sh, "has_table", False) and sh.has_table or getattr(sh, "has_chart", False) and sh.has_chart for sh in shapes)
        if data or not _LEGAL_BODY.search(body[1]) or sum(bool(_LEGAL_WORDS.search(x)) for x in said) * 2 < len(said):
            return None
    elif title is not None and re.match(r"see\b|please (see|refer)", title, re.I):
        return None
    return {"title": title or "Legal wording", "text": body[1], "shape_id": body[0].shape_id if body[0] is not None else None}


def detect(template: bytes, m: Manifest, doc: dict, on: str) -> dict:
    """Which slides of a deck look like a cover, a contents page and disclosures, with what each would become.
    `disclosures` is the page the shared ones would go on, `notices` the other pages of legal wording, wherever they are.
    Suggestions only; nothing is changed until someone accepts them."""
    from pptx import Presentation

    prs = Presentation(io.BytesIO(template))
    slides = list(prs.slides)
    out: dict[str, Any] = {"cover": None, "contents": None, "disclosures": None, "notices": [], "shows": topics(m)}
    toc = next((s for s in m.slots if s.type == "toc"), None)
    legal: list[dict] = []
    for k, s in enumerate(slides):
        heads = [t for sh in s.shapes if sh.has_text_frame and 0 < len(t := sh.text_frame.text.strip()) < 80]
        if toc is not None and toc.locator.slide_id == s.slide_id:
            out["contents"] = {"slide": k + 1, "slide_id": s.slide_id, "automatic": True}
            continue
        if toc is None and out["contents"] is None and k <= 3 and any(re.fullmatch(r"(table of )?contents|agenda", t, re.I) for t in heads):
            out["contents"] = {"slide": k + 1, "slide_id": s.slide_id, "automatic": False}
            continue
        slot = next((x for x in m.slots if x.locator.slide_id == s.slide_id and x.type in ("rich_text", "text")), None)
        page = legal_page(s, prs.slide_height) if k > 0 else None
        if k > 0 and page is None and slot is not None and _LEGAL.search(slot.id):
            page = {"title": "Legal wording", "text": slot.sample or "", "shape_id": slot.locator.shape_id}
        if page:
            empty = slot is not None and (slot.sample or page["text"]).strip().lower().endswith("placeholder") or len(page["text"]) <= 60
            legal.append({"slide": k + 1, "slide_id": s.slide_id, "slot": slot.id if slot else None, "shape_id": page["shape_id"],
                          "title": page["title"], "own": covered("" if empty else page["text"], doc, on), "size": 0 if empty else len(page["text"])})
    if legal:
        chosen = m.shared.disclosures.slot if m.shared and m.shared.disclosures else None
        # the page they are on; else a box made for them; else the page that says most, the later one when they say the same
        main = max(legal, key=lambda x: (x["slot"] is not None and x["slot"] == chosen, x["slot"] is not None and bool(_LEGAL.search(x["slot"])), x["size"], x["slide"]))
        out["disclosures"], out["notices"] = main, [x for x in legal if x is not main]
    if slides:
        out["cover"] = _read_cover(slides[0], m)
    return out


def _read_cover(slide, m: Manifest) -> dict | None:
    """The first slide's lines, if it looks like a cover: little text, no tables or charts."""
    from .cover import is_own, names_someone

    own, boxes = is_own(slide), []
    for sh in slide.shapes:
        if getattr(sh, "has_table", False) and sh.has_table or getattr(sh, "has_chart", False) and sh.has_chart:
            return None
        if sh.has_text_frame and sh.text_frame.text.strip():
            size = max([r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs if r.font.size] or
                       [44.0 if sh.is_placeholder and "itle" in sh.name and "Sub" not in sh.name else 18.0])
            boxes.append({"text": " ".join(sh.text_frame.text.split()), "size": size, "top": sh.top or 0})
    if not own and (not boxes or len(boxes) > 9 or sum(len(b["text"]) for b in boxes) > 500):
        return None
    left = sorted(boxes, key=lambda b: b["top"])
    lines: dict[str, str] = {}

    def take(key, cands):
        b = next(iter(cands), None)
        if b is not None:
            lines[key] = b["text"]
            left.remove(b)

    take("title", sorted(left, key=lambda b: -b["size"])[:1])
    take("date", [b for b in left if re.search(r"\|date|period|as of|quarter|q[1-4]\b|20\d\d", b["text"], re.I) and b["size"] < 30])
    take("client", [b for b in left if re.search(r"client|prepared for|presented to", b["text"], re.I)])
    take("report", [b for b in left if b["size"] >= 12])
    if "client" not in lines:  # in one box with the title or the date
        who = next((t for sh in slide.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs if names_someone(t := p.text.strip())), None)
        if who:
            lines["client"] = who
            when = next((t for sh in slide.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs
                         if (t := p.text.strip()) != who and t and who in lines.get("date", "") and t in lines["date"]), None)
            if when:
                lines["date"] = when
    return {"slide": 1, "slide_id": slide.slide_id, "fields": lines, "not_carried": [b["text"] for b in left], "uploaded": own}


_WORD = re.compile(r"[a-z]{4,}")


def covered(own: str, doc: dict, on: str) -> list[dict]:
    """The deck's own legal text, paragraph by paragraph: which shared statement says the same, if any."""
    live = [(p, in_force(p, on)) for p in doc["pages"] if p["kind"] == "disclosure"]
    out = []
    for para in [x.strip() for x in re.split(r"[\n\v]+", own) if len(x.strip()) > 25]:
        words = set(_WORD.findall(para.lower()))
        best, score = None, 0.0
        for p, v in live:
            if v is None:
                continue
            theirs = set(_WORD.findall(f"{p['name']} {v['text']}".lower()))
            s = len(words & theirs) / max(1, len(words))
            if s > score:
                best, score = p, s
        out.append({"text": para, "match": best["name"] if best and score >= 0.45 else None, "score": round(score, 2)})
    return out


# ------------------------------------------------------------------ who a change reaches
def impact(doc: dict, reports: list[dict], clients: list[dict], on: str, trial: dict[str, int] | None = None,
           base: dict | None = None, same_words: bool = False) -> dict:
    """Compare every deck that goes out on a day with and without a change. `reports`: [{slug, name, kind, manifest}],
    `clients`: [{id, name, region, type, holds, reports: [slug], like}]. `trial` is the version being changed;
    `base` an older set to compare with (default: the same set without the trial). With `same_words` every deck is
    listed even if its shared pages don't change (for a change to the report itself).

    Clients whose decks would show the same thing are one group; testing one client per group covers them all.
    With `same_words`, clients with pages switched off are tested apart from the rest and counted in `off`; every client
    with inserts is tested alone and listed in `inserts` (`lost`: the page an insert follows is gone; `waiting`: not ready, so that client's deck is held back and in no group).
    A client with a missing detail that decides a disclosure is in no group: their deck can't go out until it is
    filled in, with or without this change, so they are listed in `cannot_tell` and don't hold up anyone else."""
    from .connect import ready
    from .inserts import inserts_of, lost_places, manifest_with
    from .portfolios import decks_of, shown_name

    before_doc = base or doc
    rep = {r["slug"]: r for r in reports}
    shows: dict[tuple, list[str]] = {}
    old = {s: r.get("before_manifest") or r["manifest"] for s, r in rep.items()}  # an edited report: as it is today
    memo: dict[tuple, tuple] = {}

    def pages(d: dict, tr, slug: str, c: dict, m: Manifest, off: tuple, ins: list) -> tuple:
        k = (slug, off, tuple(i["id"] for i in ins))
        if k not in shows:
            shows[k] = topics(manifest_with(without(rep[slug]["manifest"], off), ins))
        r = resolve(d, m, c, on, tr, shows[k])
        cov = r["cover"]
        return ((cov["id"], cov.get("v")) if cov else None, tuple((x["id"], x["v"]) for x in r["disclosures"]), tuple(x["id"] for x in r["unknown"]))

    groups: dict[tuple, dict] = {}
    by_report: dict[str, dict] = {}
    hit: set[str] = set()
    blocked: dict[str, dict] = {}
    named = {c for d in (doc, before_doc) for p in d["pages"] for v in p["versions"] for c in (v.get("audience") or {}).get("clients") or []}
    names = {p["id"]: p["name"] for p in [*before_doc["pages"], *doc["pages"]]}
    decks = 0
    skips: dict[int, set] = {}
    skippers: set[str] = set()
    inserted: dict[tuple, dict] = {}
    for c in (x for one in clients for x in decks_of(one)):  # a client with several portfolios: a deck for each that gets the report
        for slug in c["reports"]:
            if slug not in rep:
                continue
            off = pages_off(c, slug, rep[slug]["manifest"]) if c.get("off") else ()
            ins = inserts_of(c, slug)
            mine = c["id"] if ins else None  # an insert is one client's: they are a group of their own
            k = (slug, off, c.get("region"), c.get("type"), tuple(c.get("holds") or ()), c["id"] if c["id"] in named or ins else None)
            if k not in memo:
                memo[k] = (pages(before_doc, None, slug, c, old[slug], off, ins), pages(doc, trial, slug, c, rep[slug]["manifest"], off, ins))
            a, b = memo[k]
            if b[2]:  # this deck is held back anyway until the client's details are filled in: say so, but don't test it
                if same_words or a[:2] != b[:2] or any(i in b[2] for i in trial or {}):
                    blocked.setdefault(c["id"], {"id": c["id"], "name": c["name"], "missing": [f for f in CLIENT_FIELDS if not c.get(f)]})
                continue
            if not same_words and a[:2] == b[:2]:
                continue
            if ins:
                waiting = [i["title"] for i in ins if not ready(i)]
                inserted.setdefault((c["id"], slug), {"id": c["id"], "name": c["name"], "pages": [i["title"] for i in ins], "lost": lost_places(rep[slug]["manifest"], ins), "waiting": waiting})
                if waiting:  # held back with or without this change, like a missing detail: it doesn't hold up anyone else
                    continue
            decks += 1
            hit.add(c["id"])
            br = by_report.setdefault(slug, {"slug": slug, "name": rep[slug]["name"], "kind": rep[slug]["kind"], "clients": set()})
            br["clients"].add(c["id"])
            if off:
                skippers.add(c["id"])
                for i in off:
                    skips.setdefault(i, set()).add(c["id"])
            like = c["id"] if c.get("portfolio") else c.get("like")  # a client's portfolios have the same kind of data
            g = groups.setdefault((slug, a, b, like if same_words else None, (off, mine) if same_words else ()), {"inserts": [i["title"] for i in ins] if same_words else [], "off": list(off) if same_words else [], "report": slug, "report_name": rep[slug]["name"], "clients": set(), "decks": 0, "sample": [],
                                                "changes": _describe(a, b, names), "like": c.get("like"), "pages": [names.get(i, i) for i, _ in b[1]]})
            g["clients"].add(c["id"])
            g["decks"] += 1
            if len(g["sample"]) < 5:
                g["sample"].append({"id": (c.get("portfolio") or c)["id"], "name": shown_name(c), "client": c["name"]})
    for x in (*groups.values(), *by_report.values()):
        x["clients"] = len(x["clients"])
    order = sorted(groups.values(), key=lambda g: (-g["clients"], g["report"]))
    for n, g in enumerate(order):
        g["key"] = f"g{n + 1}"
    return {"on": on, "clients": len(hit), "decks": decks, "all_clients": len(clients), "reports": sorted(by_report.values(), key=lambda r: -r["clients"]),
            "groups": order, "off": {"clients": len(skippers), "pages": {k: len(v) for k, v in skips.items()}} if same_words else None, "inserts": list(inserted.values()), "cannot_tell": {"count": len(blocked), "sample": list(blocked.values())[:8]}}


def reach(doc: dict, reports: list[dict], clients: list[dict], on: str) -> dict[str, dict]:
    """How many clients each page reaches on a day: {page id: {clients, reports: [names]}}."""
    from .inserts import inserts_of, manifest_with
    from .portfolios import decks_of

    got: dict[str, set] = {p["id"]: set() for p in doc["pages"]}
    where: dict[str, set] = {p["id"]: set() for p in doc["pages"]}
    named = {c for p in doc["pages"] for v in p["versions"] for c in (v.get("audience") or {}).get("clients") or []}
    memo: dict[tuple, list[str]] = {}
    rep = {r["slug"]: r for r in reports}
    for c in (x for one in clients for x in decks_of(one)):
        for slug in c["reports"]:
            if slug not in rep:
                continue
            off = pages_off(c, slug, rep[slug]["manifest"]) if c.get("off") else ()
            ins = inserts_of(c, slug)
            k = (slug, off, c.get("region"), c.get("type"), tuple(c.get("holds") or ()), c["id"] if c["id"] in named or ins else None)
            if k not in memo:
                r = resolve(doc, manifest_with(without(rep[slug]["manifest"], off), ins), c, on)
                memo[k] = [x["id"] for x in ([r["cover"]] if r["cover"] else []) + r["disclosures"]]
            for i in memo[k]:
                if i in got:
                    got[i].add(c["id"])
                    where[i].add(rep[slug]["name"])
    return {i: {"clients": len(got[i]), "reports": sorted(where[i])} for i in got}


def _describe(a: tuple, b: tuple, names: dict[str, str]) -> list[dict]:
    out = []
    if a[0] != b[0]:
        out.append({"what": "cover", "how": "new look" if a[0] and b[0] and a[0][0] == b[0][0] else "different cover", "name": names.get((b[0] or a[0])[0], "")})
    da, db = dict(a[1]), dict(b[1])
    for i in db:
        if i not in da:
            out.append({"what": "disclosure", "how": "added", "name": names.get(i, i)})
        elif da[i] != db[i]:
            out.append({"what": "disclosure", "how": "reworded", "name": names.get(i, i)})
    out += [{"what": "disclosure", "how": "removed", "name": names.get(i, i)} for i in da if i not in db]
    return out


# ------------------------------------------------------------------ changing the set
class Refused(ValueError):
    """A change that isn't allowed yet, with what to do first."""


def apply_op(doc: dict, op: dict, today: str) -> dict:
    """One change to the shared set; returns a new document. Approved versions are never edited: a change is a new
    version with a date.

        {"op": "draft", "page", "effective", "note"?, "text"?, "audience"?, "design"?, "color"?, "footer"?, "withdrawn"?}
        {"op": "new_page", "kind", "name", "owner"?, "effective", ...}       a new cover or statement, as a draft
        {"op": "discard", "page", "v"}                                       drop a draft
        {"op": "tested", "page", "v", "decks", "ok", "clients"?}             record a trial run of exactly this content
        {"op": "approve", "page", "v", "by"}                                 needs a passing trial of this content
        {"op": "unapprove", "page", "v"}                                     back to a draft, before its date only
    """
    d = copy.deepcopy(doc)
    kind = op.get("op")
    content = {k: op[k] for k in ("text", "audience", "design", "color", "footer", "withdrawn", "note", "effective") if k in op}
    if "effective" in content and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(content["effective"])):
        raise Refused("the effective date must look like 2027-03-01")
    if kind == "new_page":
        name = str(op.get("name") or "").strip()
        if op.get("kind") not in ("cover", "disclosure") or not name:
            raise Refused("a new shared page needs a name and a kind (cover or disclosure)")
        pid = base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "page"
        n = 2
        while any(p["id"] == pid for p in d["pages"]):
            pid, n = f"{base}-{n}", n + 1
        d["pages"].append({"id": pid, "kind": op["kind"], "name": name, "owner": op.get("owner") or ("Compliance" if op["kind"] == "disclosure" else "Brand"),
                           "about": op.get("about", ""), "order": max([p.get("order", 0) for p in d["pages"]] or [0]) + 10,
                           "versions": [{"v": 1, "effective": today, **content, "status": "draft"}]})
        return d
    p = page(d, str(op.get("page")))
    if kind == "draft":
        draft = next((v for v in p["versions"] if v["status"] == "draft"), None)
        if draft is None:
            # start from what clients will have by then: a change already scheduled must not be undone by accident
            ok = [v for v in p["versions"] if v["status"] == "approved" and not v.get("withdrawn")]
            live = max(ok, key=lambda v: (v["effective"], v["v"])) if ok else max(p["versions"], key=lambda v: v["v"])
            draft = {k: copy.deepcopy(live[k]) for k in ("text", "audience", "design", "color", "footer") if k in live}
            draft |= {"v": max(v["v"] for v in p["versions"]) + 1, "effective": today, "status": "draft", "note": ""}
            p["versions"].append(draft)
        draft.update(content)
        if (draft.get("tested") or {}).get("sha") != content_sha(draft):
            draft.pop("tested", None)
        return d
    v = version(p, int(op.get("v", 0)))
    if kind == "discard":
        if v["status"] != "draft":
            raise Refused("only a draft can be discarded; to stop an approved page, make a new version that withdraws it")
        p["versions"].remove(v)
        if not p["versions"]:
            d["pages"].remove(p)
    elif kind == "tested":
        v["tested"] = {"sha": content_sha(v), "on": today, "decks": int(op.get("decks", 0)), "clients": int(op.get("clients", 0)), "ok": bool(op.get("ok"))}
    elif kind == "approve":
        t = v.get("tested") or {}
        if v["status"] != "draft":
            raise Refused("this version is already approved")
        if t.get("sha") != content_sha(v):
            raise Refused("try it first: approving needs a test run of exactly this wording, audience and date")
        if not t.get("ok"):
            raise Refused("the test run had problems: fix them and run it again")
        if (v.get("audience") or {}).get("clients") == []:
            raise Refused("choose at least one client, or it reaches nobody")
        if p["kind"] == "disclosure" and not v.get("withdrawn") and not str(v.get("text") or "").strip():
            raise Refused("the wording is empty")
        if v["effective"] < today:
            raise Refused("the effective date has passed: choose today or a later day")
        if not str(op.get("by") or "").strip():
            raise Refused("say who approves it")
        clash = next((x for x in p["versions"] if x["status"] == "approved" and x["effective"] == v["effective"]), None)
        if clash:
            raise Refused(f"version {clash['v']} already starts on that day: choose another day, or cancel that one first")
        v |= {"status": "approved", "approved_by": str(op["by"]).strip(), "approved_on": today}
    elif kind == "unapprove":
        if v["status"] != "approved" or v["effective"] <= today:
            raise Refused("only a version that hasn't started can be taken back; to undo one in force, make a new version")
        v["status"] = "draft"
        v.pop("approved_by", None)
        v.pop("approved_on", None)
    else:
        raise Refused(f"unknown change '{kind}'")
    return d


# ------------------------------------------------------------------ around the render
@dataclasses.dataclass
class Pages:
    """The shared pages of a run: which set, for which client, on which day. `find` looks a client up by id; `report`
    says which report this is, so the pages switched off for the client are left out and their inserts put in."""
    doc: dict
    on: str
    client: dict | None = None
    trial: dict[str, int] | None = None
    find: Any = None
    report: str | None = None
    params: Any = None  # (client, report slug) -> what the report's data is asked for with: their portfolio and settings
    data: Any = None  # (client, report slug) -> values for the client's inserts, which the report's own data doesn't have
    used: dict | None = None

    def for_client(self, cid: Any) -> "Pages":
        return dataclasses.replace(self, client=(self.find(str(cid)) if self.find else None) or {"id": str(cid), "name": str(cid)}, used=None)


def render_with(pages: Pages | None, template: bytes, m: Manifest, payload: dict, **kw):
    """engine.render(), with the shared pages put in first. A deck for a named client whose details don't say which
    disclosures apply is an error (it must not go out); without a client it is only a preview, so a warning."""
    from .engine import render

    if pages is None:
        return render(template, m, payload, **kw)
    from .connect import linked, ready
    from .inserts import inserts_of, manifest_with, put_in, with_insert_data

    off, ins = pages_off(pages.client, pages.report, m), inserts_of(pages.client, pages.report)
    names = [s.section or "a page" for s in m.slides if s.slide_id in off]
    shows = topics(manifest_with(without(m, off), ins))  # the same answer impact() gives, which only has the manifest
    template, m, renamed, moved = put_in(template, m, ins)  # first, so an insert keeps its place when the page before it is off
    template, m = leave_out(template, m, off)
    if ins:
        extra = pages.data(pages.client, pages.report) if pages.data else {}
        empty = [i["title"] for i in ins if any(p["id"] not in extra for p in linked(i))]
        payload = with_insert_data(payload, extra, ins, renamed)
    r = pages.used = resolve(pages.doc, m, pages.client, pages.on, pages.trial, shows)
    tpl, m2, data = compose(template, m, payload, r)
    deck, rep = render(tpl, m2, data, **kw)
    if off:
        rep.add("info", "pages_off", f"left out for {pages.client['name']}: {', '.join(names)}")
        if not any(s.slide_id not in fixed_pages(m) for s in m.slides):
            rep.add("error", "pages_off", f"every page of this report is switched off for {pages.client['name']}")
    if ins:
        rep.add("info", "inserts", f"inserted for {pages.client['name']}: {', '.join(i['title'] for i in ins)}")
    for i in ins:
        if not ready(i):
            rep.add("error", "insert_typed", f"the insert '{i['title']}' still shows what was typed in the client's file: connect it to data, or say what stays as typed")
        elif i["title"] in empty:
            rep.add("error", "insert_no_data", f"the insert '{i['title']}' has no data for {pages.client['name']}")
    for t in moved:
        rep.add("warning", "insert_moved", f"the page before the insert '{t}' is no longer in the report: the insert comes last, before the disclosures")
    if r["cover"] and r["cover"].get("missing"):
        rep.add("error", "shared_cover", f"the cover '{r['cover']['name']}' has no approved version for {pages.on}: the report's own cover is shown")
    if r["unknown"] and not pages.client:
        n = len(r["unknown"])
        rep.add("warning", "shared_unknown", f"{n} more disclosure{'s depend' if n > 1 else ' depends'} on who the client is ({', '.join(d['name'] for d in r['unknown'])}): choose a client to see which apply")
    for d in r["unknown"] if pages.client else []:
        rep.add("error", "shared_unknown", f"can't tell whether the disclosure '{d['name']}' applies to {pages.client['name']} ({d['why']}): fill in the client's details")
    return deck, rep
