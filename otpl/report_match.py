"""Matching an uploaded report to the data store: what fills each table, chart and typed value.

A finished report still says which client it was made for, and shows that client's figures. So the surest sign that a
table is our `holdings` isn't its headings but its figures: they are the ones the store has for that client. Where the
figures don't settle it, the headings make a guess (otpl/connect.py), which a person confirms.

`match` only looks. `apply` does what was accepted: typed values become placeholders, tables and charts get their data
connections, a typed contents table makes itself. Reads the data store; keeps nothing."""
from __future__ import annotations

import bisect
import datetime as dt
import difflib
import io
import re
from typing import Any

import yaml

from . import connect as K, estate as E, text as T
from .compare import concept, words
from .models import Manifest

_FIGURE = re.compile(r"(?<![\w.,])[-+−]?[$€£¥]?\d[\d,]*(?:\.\d+)?%?(?![\w]|[.,]\d)")
_CONTENTS = r"(table of )?contents|agenda"
_DATE_FORMS = ("%B %d, %Y", "%d %B %Y", "%b %d, %Y", "%d %b %Y", "%B %Y", "%b %Y", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d")
_NAMES = {"client.name": "The client's name", "portfolio.name": "The portfolio's name", "benchmark.name": "The benchmark's name", "period.end": "The end of the period",
          "slide.number": "The page number"}


# ------------------------------------------------------------------ a typed cell beside a value of ours
def _typed(s: str) -> tuple[str, Any, float]:
    """("n", value, how far off it may be) for a figure, by how many places it was written with; ("d", (y, m, d | 0)); ("s", words)."""
    s = " ".join(str(s).split())
    if s in K._BLANK:
        return "", None, 0
    if (v := K.number(s)) is not None:
        m = K._NUM.match(s)
        unit = 10.0 ** -len(m[2].partition(".")[2]) * K._SCALE[(m[3] or "").lower()] * (.01 if m[4] else 1)
        return "n", v, unit * .501
    for read, _ in K._DATES:
        try:
            d = dt.datetime.strptime(s, read)
            return "d", (d.year, d.month, d.day if "%d" in read else 0), 0
        except ValueError:
            continue
    return "s", s.casefold(), 0


class _Column:
    """One column of a source, ready to be looked things up in."""

    def __init__(self, values: list[Any]):
        self.numbers = sorted(float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool))
        self.days, self.months, self.words = set(), set(), set()
        for v in values:
            if isinstance(v, str):
                self.words.add(" ".join(v.split()).casefold())
                v = _day(v)
            if isinstance(v, (dt.date, dt.datetime)):
                self.days.add((v.year, v.month, v.day))
                self.months.add((v.year, v.month, 0))

    def has(self, t: tuple[str, Any, float]) -> bool:
        kind, v, off = t
        if kind == "n":
            k = bisect.bisect_left(self.numbers, v - off - 1e-12)
            return k < len(self.numbers) and self.numbers[k] <= v + off + 1e-12
        return v in (self.days | self.months if kind == "d" else self.words)


def _day(v: str) -> dt.date | str:
    try:
        return dt.date.fromisoformat(v[:10]) if re.match(r"\d{4}-\d\d-\d\d", v) else v
    except ValueError:
        return v


def _same(t: tuple[str, Any, float], v: Any) -> bool:
    return t[0] == "" and v in (None, "") or t[0] != "" and _Column([v]).has(t)


def by_figures(rows: list[dict[str, str]], names: list[str], source: dict) -> tuple[float, dict[str, str]]:
    """(how much of what is typed is in this source, {their column: ours}). `rows` hold the typed cells."""
    ours, cols = source["data"], source["cols"]
    if not ours or not rows:
        return 0, {}
    typed = [{n: _typed(r.get(n, "")) for n in names} for r in rows]
    link: dict[str, str] = {}
    for n in names:
        cells = [r[n] for r in typed if r[n][0]]
        if not cells:
            continue
        best, top = None, 0.0
        for c, col in cols.items():
            if c in link.values():
                continue
            hit = sum(col.has(x) for x in cells) / len(cells)
            if hit > top or hit == top and best and concept(c) == concept(n) != concept(best):
                best, top = c, hit
        if best and top >= .8:
            link[n] = best
    if len(link) < max(2, len(names) / 2):
        return 0, {}
    whole = sum(any(all(_same(r[n], o.get(c)) for n, c in link.items()) for o in ours) for r in typed) / len(typed)  # in the same row, not here and there
    if whole < .8:
        return 0, {}
    return whole * len(link) / len(names) - .001 * abs(len(ours) - len(rows)), link


# ------------------------------------------------------------------ whose report it is
def _ask(sql: str, params: dict) -> list[dict]:
    with E._LOCK:  # one connection for everyone
        return E._tables()[0].run(sql, params)


def _texts(prs) -> list[str]:
    return [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]


def whose(prs) -> str | None:
    """The client, or one of their portfolios, the report was made for: the one whose name is written in it."""
    from .portfolios import portfolios

    said = " \n ".join(_texts(prs)).casefold()
    known = {r["portfolio_id"]: r for r in _ask("SELECT portfolio_id, name, client FROM portfolios", {})}
    found = []
    for c in (c for c in E.clients() if c["id"] in known or portfolios(c)):
        for pid in [p["id"] for p in portfolios(c)] or [c["id"]]:
            r = known.get(pid)
            if r:
                found.append((2 * (r["name"].casefold() in said) + 2 * (r["client"].casefold() in said), pid))
    best = max(found, default=(0, None), key=lambda x: x[0])
    return best[1] if best[0] else None


# ------------------------------------------------------------------ looking
def _sources(c: dict) -> list[dict]:
    data, out = E._all_data(c), []
    for s in E.sources(c):
        kind, _, name = s["id"].partition(":")
        if kind == "text":
            continue
        rows = [r for r in data.get(name) or [] if (r.get("row_type") or "detail") == "detail"] if kind == "field" else E.table_rows(c, name) if s["rows"] <= 400 else []
        cols = {k: _Column([r.get(k) for r in rows]) for k in dict.fromkeys(k for r in rows for k in r if k not in ("row_type", "portfolio_id", "sort", "month_idx"))}
        out.append({**s, "data": rows, "cols": cols, "sum": next((r for r in data.get(name) or [] if isinstance(r, dict) and r.get("row_type") == "total"), None) if kind == "field" else None})
    return out


def _values(c: dict) -> dict[str, Any]:
    """Every single value the store has for the client, by the name a placeholder would use."""
    out: dict[str, Any] = {}

    def walk(v: Any, path: str) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, f"{path}.{k}" if path else k)
        elif not isinstance(v, list) and v not in (None, "") and "." in path:
            out[path] = v

    walk({k: v for k, v in E._all_data(c).items() if isinstance(v, dict)}, "")
    return out


def _label(path: str) -> str:
    said = path.rpartition(".")[2].replace("_", " ")
    for short, full in (("qtd", "quarter's"), ("ytd", "year-to-date"), ("pct", "%")):
        said = re.sub(rf"\b{short}\b", full, said)
    return _NAMES.get(path) or said[:1].upper() + said[1:]


def _typed_values(prs, taken: set[tuple[int, int]], values: dict[str, Any], skip: set[int]) -> list[dict]:
    """Where a value of the client's is typed in a text: {slide, slide_id, shape_id, frame, para, start, end, typed, token, path, label}."""
    from .ooxml import iter_shapes
    from .template_edit import paragraphs

    end = values.get("period.end")
    end = _day(str(end)) if end else None
    names = [(p, str(values[p])) for p in ("client.name", "portfolio.name", "benchmark.name") if values.get(p)]
    count, out = len(prs.slides), []
    numbers = {p: float(v) for p, v in values.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    for k, s in enumerate(prs.slides):
        for sh in iter_shapes(s.shapes):
            if (s.slide_id, sh.shape_id) in taken or not getattr(sh, "has_text_frame", False) or not sh.has_text_frame:
                continue
            around = words(sh.text_frame.text)
            for p in paragraphs(sh):
                t, used = p["text"], []
                if not t.strip() or "{{" in t or len(t) > 220:
                    continue

                def put(a: int, b: int, token: str, path: str) -> None:
                    if any(a < y and x < b for x, y in used):
                        return
                    used.append((a, b))
                    out.append({"slide": k, "slide_id": s.slide_id, "shape_id": sh.shape_id, "frame": p["frame"], "para": p["para"], "start": a, "end": b, "typed": t[a:b], "token": token, "path": path, "label": _label(path)})

                page = re.fullmatch(r"\s*(?:page\s+)?(\d+)(?:\s*(?:/|of)\s*(\d+))?\s*", t, re.I)
                if page and int(page[1]) == k + 1 and (page[2] is None and (sh.top or 0) > .8 * prs.slide_height or page[2] and int(page[2]) == count):
                    if page[2]:
                        put(page.start(2), page.end(2), "{{slide.count}}", "slide.number")
                    put(page.start(1), page.end(1), "{{slide.number}}", "slide.number")
                    continue
                for path, name in names:
                    for m in re.finditer(re.escape(name), t, re.I):
                        put(m.start(), m.end(), "{{" + path + ("|upper" if m[0].isupper() else "") + "}}", path)
                if isinstance(end, dt.date):
                    for f in _DATE_FORMS:
                        for m in re.finditer(re.escape(end.strftime(f)), t):
                            put(m.start(), m.end(), "{{period.end|date:" + f + "}}", "period.end")
                if s.slide_id in skip:
                    continue
                for m in _FIGURE.finditer(t):
                    how, typed_ = K.format_of([m[0]]), _typed(m[0])
                    if not how or typed_[0] != "n":
                        continue
                    exact = [q for q, v in numbers.items() if abs(v - typed_[1]) <= typed_[2] and _shows(v, how, m[0])]
                    near = words(t[max(0, m.start() - 40):m.start()]) or around
                    named = [q for q in exact if near & words(q.rpartition(".")[2])] or [q for q in exact if around & words(q.rpartition(".")[2])]
                    digits = len(re.sub(r"\D", "", m[0]).strip("0"))
                    if named or exact and (digits >= 4 or len(exact) == 1 and re.search(r"[%.$€£¥]", m[0])):  # a short round number could be anything
                        path = (named or exact)[0]
                        put(m.start(), m.end(), "{{" + path + "|" + how + "}}", path)
    return out


def _shows(v: float, how: str, typed: str) -> bool:
    try:
        return T.apply_filters(v, T.parse_filters("|" + how)) == typed
    except (ValueError, TypeError):
        return False


def _plain(s: str) -> str:
    return " ".join(re.sub(r"[*_•]|^\s*-\s+", " ", s, flags=re.M).split()).casefold()


def _heading(slide, height: int) -> str:
    """What the slide is called: its title, or the topmost short line near the top."""
    from .engine import _title_shape

    t = _title_shape(slide, None)
    if t is not None and t.has_text_frame and t.text_frame.text.strip():
        return " ".join(t.text_frame.text.split())
    tops = [sh for sh in slide.shapes if sh.has_text_frame and 0 < len(sh.text_frame.text.strip()) < 80 and (sh.top or 0) < .25 * height]
    return " ".join(min(tops, key=lambda sh: sh.top or 0).text_frame.text.split()) if tops else ""


def match(template: bytes, m: Manifest, who: str | None = None) -> dict[str, Any]:
    """What fills each part of the report. {client: {id, name} | None, found: whether the report itself says so, parts, values, texts, contents, sections}.

    A part: {slot, slide, title, name, kind, columns, total, rows, how, link, source, shows}. `how`: "figures" (the store has these very
    figures for the client), "headings" (a guess to confirm), "chosen" (connected before) or None (nothing close)."""
    from pptx import Presentation

    from .ooxml import iter_shapes
    from .portfolios import shown_name
    from .shared import legal_page

    prs = Presentation(io.BytesIO(template))
    slides = list(prs.slides)
    found = whose(prs) if who is None else None
    c = E.find(who or found or "") or None
    heads = {s.slide_id: _heading(s, prs.slide_height) for s in slides}
    legal = {s.slide_id for k, s in enumerate(slides) if k and legal_page(s, prs.slide_height)}
    out: dict[str, Any] = {"client": {"id": (c.get("portfolio") or c)["id"], "name": shown_name(c)} if c else None, "found": bool(found), "parts": [], "values": [], "texts": [], "contents": None,
                           "sections": {s.slide_id: heads[s.slide_id] for k, s in enumerate(slides) if k and heads[s.slide_id] and not re.fullmatch(_CONTENTS, heads[s.slide_id], re.I)}}
    shapes = {(s.slide_id, sh.shape_id): sh for s in slides for sh in iter_shapes(s.shapes)}
    at = {s.slide_id: k for k, s in enumerate(slides)}
    have = _sources(c) if c else []
    taken: set[tuple[int, int]] = set()
    for slot in m.slots:
        key = (slot.locator.slide_id, slot.locator.shape_id)
        sh = shapes.get(key)
        taken.add(key)
        if sh is None or slot.type not in ("table", "chart"):
            continue
        d = K.described(sh, slot.model_dump(mode="json"))
        if d is None:
            continue
        title = heads.get(key[0], "")
        if slot.type == "table" and re.fullmatch(_CONTENTS, title, re.I):
            first = [str(r["cells"].get(slot.columns[0], "")).casefold() for r in K.body_rows(d["slot"])]
            if sum(x in {h.casefold() for h in heads.values()} for x in first) * 2 >= len(first):
                out["contents"] = {"slide": at[key[0]], "slide_id": key[0], "shape_id": key[1], "slot": slot.id}
                continue
        part = {"id": slot.id, "kind": slot.type, "name": "Table" if slot.type == "table" else "Chart", **d}
        names = [x["name"] for x in d["columns"]]
        if slot.type == "table":
            rows = [r["cells"] for r in K.body_rows(d["slot"])][:15]
        else:
            s = d["slot"]["sample"]
            rows = [{"category": str(cat), **{x["name"]: _exact(x["values"][i]) for x in s["series"]}} for i, cat in enumerate(s["categories"])][:24]
        scored = sorted(((*by_figures(rows, names, x), x) for x in have), key=lambda x: (-x[0], not x[2]["id"].startswith("field:")))
        how, link = None, None
        if scored and scored[0][0] > 0:
            _, cols, src = scored[0]
            link = {"source": src["id"], "columns": {n: cols.get(n) for n in names}, "total": _summed(d, cols, src)}
            how = "figures"
            if 3 <= len(rows) < len(src["data"]) and not link["total"] and all(_in_order(r, o, cols) for r, o in zip(rows, src["data"])):
                link["first"] = len(rows)  # "the ten largest": they show the first few of what we have
            if len(cols) < len(names):  # a column we have nothing for: someone says whether it stays blank
                link["columns"], link["guess"], how = {n: v for n, v in link["columns"].items() if v}, True, "headings"
        elif c:
            link = K.suggested(part, title, [{k: v for k, v in x.items() if k not in ("data", "cols", "sum")} for x in have])
            how = "headings" if link else None
        out["parts"].append({"slot": slot.id, "slide": at[key[0]], "title": title, **{k: part[k] for k in ("kind", "name", "columns", "total")}, "part": part, "how": how, "link": link,
                             "source": next((x["name"] for x in have if link and x["id"] == link["source"]), None)})
    if c:
        for key, sh in shapes.items():
            if key in taken or key[0] in legal or not getattr(sh, "has_text_frame", False) or not sh.has_text_frame or len(sh.text_frame.text) < 80:
                continue
            mine = _plain(sh.text_frame.text)
            for s in E.sources(c):
                if not s["id"].startswith("text:"):
                    continue
                ours = _ask("SELECT text FROM commentary WHERE portfolio_id = :p AND key = :k", {"p": c.get("like") or c["id"], "k": s["id"][5:]})
                if ours and difflib.SequenceMatcher(None, mine, _plain(ours[0]["text"]), autojunk=False).ratio() > .85:
                    taken.add(key)
                    out["texts"].append({"slide": at[key[0]], "slide_id": key[0], "shape_id": key[1], "title": heads.get(key[0], ""), "slot": s["id"][5:], "name": s["name"], "typed": " ".join(sh.text_frame.text.split())[:120]})
                    break
        out["values"] = _typed_values(prs, taken, _values(c), legal)
    return out


def _in_order(row: dict, ours: dict, cols: dict[str, str]) -> bool:
    return all(_same(_typed(row.get(n, "")), ours.get(c)) for n, c in cols.items())


def _exact(v: Any) -> str:
    """A chart's stored value as text, compared at the precision it is stored with."""
    return "" if v is None else repr(float(v)) if isinstance(v, (int, float)) else str(v)


def _summed(d: dict, cols: dict[str, str], src: dict) -> list[str]:
    """Which columns of their total row we can fill: those that add up, or that our own total has with the same figure."""
    if not d.get("total"):
        return []
    names = [c["name"] for c in d["columns"]]
    row = next((r["cells"] for r in reversed(d["slot"]["sample"]["rows"]) if K.total_in(r["cells"], names)), {})
    first = d["total"].get("column") or names[0]
    return [n for n, c in cols.items() if n != first and (_typed(row.get(n, ""))[0] and _same(_typed(row.get(n, "")), src["sum"].get(c)) if src.get("sum") else n in d["total"]["adds"])]


# ------------------------------------------------------------------ doing what was accepted
def apply(template: bytes, m: Manifest, bindings: str, accepted: dict[str, Any], who: str) -> dict[str, Any]:
    """`accepted`: {parts: [{slot, link, part}], values, texts, contents, sections}, as `match` gave them, less what was turned down.
    Returns the analysis of the report with its placeholders, `bindings`, and the client's `payload`."""
    from .bindings_edit import set_field
    from .template_edit import edit_and_analyze

    c = E.find(who)
    if c is None:
        raise ValueError(f"no client '{who}'")
    ops: list[dict] = []
    if x := accepted.get("contents"):
        ops.append({"op": "make_contents", "slide_id": x["slide_id"], "shape_id": x["shape_id"]})
    for v in sorted(accepted.get("values") or [], key=lambda v: (v["slide_id"], v["shape_id"], v["frame"], v["para"], -v["start"])):  # from the end of a line, so the rest stays where it was
        ops.append({"op": "replace_range", **{k: v[k] for k in ("slide_id", "shape_id", "frame", "para", "start", "end")}, "text": v["token"]})
    ids = {s.id for s in m.slots}
    texts = []
    for t in accepted.get("texts") or []:
        sid = next(n for n in (t["slot"], *(f"{t['slot']}_{k}" for k in range(2, 99))) if n not in ids)
        ids.add(sid)
        texts.append((sid, t["slot"]))
        ops.append({"op": "make_component", "slide_id": t["slide_id"], "shape_id": t["shape_id"], "slot_id": sid})
    where = {s.id: s.locator for s in m.slots}
    for p in accepted.get("parts") or []:
        loc, use = where.get(p["slot"]), p["part"].get("use")
        if loc is not None and use in ("stays", "off"):
            ops.append({"op": "make_fixed" if use == "stays" else "remove_shape", "slide_id": loc.slide_id, "shape_id": loc.shape_id})
    out = edit_and_analyze(template, m, ops) if ops else None
    if out is None:
        from .analyze import analyze

        out = {**analyze(template, m.template, m), "template": template}
        out["manifest"]["version"] = m.version
    new, rules, known = out["manifest"], yaml.safe_load(bindings) or {}, E.report_rules()["fields"]
    text = bindings
    for p in accepted.get("parts") or []:
        slot = next((s for s in new["slots"] if s["id"] == p["slot"]), None)
        if slot is None or not p.get("link") or p["part"].get("use") in ("stays", "off"):
            continue
        rule = E.link_rule(p["part"], {k: v for k, v in p["link"].items() if k != "guess"})
        text = set_field(text, p["slot"], {**rule, "shape": rule.get("shape", "rows")})
        if formats := (p["part"].get("slot") or {}).get("column_formats"):
            slot["column_formats"] = {**formats, **(slot.get("column_formats") or {})}
    for sid, key in texts:
        text = set_field(text, sid, E.link_rule({"kind": "text", "id": sid, "columns": []}, {"source": f"text:{key}"}))
    for path in {v["path"] for v in accepted.get("values") or []}:
        root = path.partition(".")[0]
        if not path.startswith("slide.") and path not in (rules.get("fields") or {}) and root not in (rules.get("fields") or {}) and root in known:
            text = set_field(text, root, {k: v for k, v in known[root].items()})
    for s in new["slides"]:
        s["section"] = s.get("section") or (accepted.get("sections") or {}).get(str(s["slide_id"])) or (accepted.get("sections") or {}).get(s["slide_id"])
    out["manifest"] = Manifest.model_validate(new).model_dump(mode="json")
    out["bindings"] = text
    data = E.fill(yaml.safe_load(text), E.run_params(c))
    if isinstance(data.get("client"), dict):
        data["client"]["name"] = c["name"]
    out["payload"] = data
    return out
