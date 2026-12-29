"""Putting a custom report together: our cover, contents and disclosures around the pages one client asked for.

The pages are the same as inserts (otpl/inserts.py): a page of one of our reports, named by {report, page}, or one of
the client's file with its `parts` decided (otpl/connect.py). The difference is what comes out: a report of its own, with a template, a manifest and
data connections like any other, so everything in it can be edited. Only the cover and the disclosures stay shared.

A part nobody connected yet becomes an empty field of the report, so its deck is held back until it has data."""
from __future__ import annotations

from typing import Any

import yaml

from .analyze import slugify
from .connect import linked, settled
from .inserts import InsertError, from_report, put_in
from .models import Manifest


def _ours(slug: str, page_id: int) -> dict:
    from . import inventory as I

    r = I.report(slug)
    title = next((p["title"] for p in I.pages(slug) if p["id"] == page_id), "")
    return from_report(r["template"], Manifest.model_validate(r["manifest"]), page_id, title, slug)


def _named(page: dict, taken: set[str]) -> tuple[dict, list[str]]:
    """The page with its parts named after it ("tax_lots_still_held"), and which of them nobody connected yet."""
    parts, still = [], []
    fill = [p for p in page.get("parts") or [] if p.get("slot") and p.get("use") in ("data", None)]
    for p in page.get("parts") or []:
        if p in fill:
            base = slugify(page["title"])[:40] + (f"_{p['kind']}" if len(fill) > 1 else "")
            name = next(n for n in (base, *(f"{base}_{k}" for k in range(2, 99))) if n not in taken)
            taken.add(name)
            p = {**p, "id": name, "slot": {**p["slot"], "id": name}}
            if not settled(p):
                still.append(name)
        elif not settled(p):
            raise InsertError(f"“{page['title']}”: say whether the {p['name'].lower()} stays as it is or comes off the page")
        parts.append(p)
    m = page["manifest"]
    slots = [p["slot"] for p in parts if p["id"] in still]
    return {**page, "parts": parts, "manifest": {**m, "slots": [*(m.get("slots") or []), *slots]}}, still


def assemble(name: str, pages: list[dict], cover: str = "house-cover") -> dict[str, Any]:
    """{template: bytes, manifest, bindings: YAML, todo: the fields still without a data connection}."""
    from . import estate as E
    from .inventory import shared_pages
    from .packs import frame

    if not name.strip():
        raise InsertError("give the report a name")
    if not pages:
        raise InsertError("choose at least one page")
    template, d = frame(name.strip())
    d["shared"] = shared_pages(d, name.strip(), cover)
    m = Manifest.model_validate(d)
    contents = next(s.locator.slide_id for s in m.slots if s.type == "toc")
    pages = [p if "deck" in p else _ours(p["report"], p["page"]) for p in pages]
    every = E.report_rules()
    # their parts never take a name our own data goes by: a report's data is looked up by name
    roots = {t.split(".")[0] for p in pages for t in p["manifest"].get("tokens") or []}
    taken, named, todo = {s.id for s in m.slots} | {k.split(".")[0] for k in every["fields"]} | roots, [], []
    for p in pages:
        q, still = _named({**p, "after": contents}, taken)
        named.append(q)
        todo += still
    template, m, renamed, _ = put_in(template, m, named)
    fields: dict[str, dict] = {}
    for t in m.tokens:  # {{summary.income}} is filled by the connection called summary, {{period.end}} by one of its own
        key = t if t in every["fields"] else t.split(".")[0]
        if key in every["fields"]:
            fields[key] = every["fields"][key]
    for s in m.slots:
        if (was := renamed.get(s.id, s.id)) in every["fields"] and s.id not in todo:
            fields[s.id] = every["fields"][was]
    for q in named:
        for p in linked(q):
            fields[p["id"]] = E.link_rule(p, p["link"])
    return {"template": template, "manifest": m.model_dump(mode="json"), "todo": todo,
            "bindings": yaml.safe_dump({"params": every["params"], "fields": fields}, sort_keys=False, width=110, allow_unicode=True)}
