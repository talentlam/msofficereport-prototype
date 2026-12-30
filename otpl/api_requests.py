"""A client's request: their sample beside our reports, page by page (otpl/compare.py). Nothing is stored."""
from __future__ import annotations

import json
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import compare as C, sample_requests as Q

router = APIRouter(prefix="/api/requests", tags=["client requests"])
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def _key():
    from .api import require_key

    return Depends(require_key)


@router.get("/samples")
def samples():
    """Made-up samples to try the comparison with."""
    return {"samples": [{"id": k, "name": label, "client": Q.R[name]["client"]} for k, (name, label) in Q.OFFERED.items()]}


@router.get("/samples/{sample_id}")
def sample(sample_id: str):
    if sample_id not in Q.OFFERED:
        raise HTTPException(404, f"no sample '{sample_id}'")
    return Response(Q.build(Q.OFFERED[sample_id][0]), media_type=PPTX, headers={"Content-Disposition": f'attachment; filename="{sample_id}.pptx"'})


@router.post("/compare", dependencies=[_key()])
async def compare_ep(template: UploadFile | None = File(None), template_blob: str = Form("")):
    """A sample's pages, each with the closest three of ours and what both show. `match`: "sure", "check" or "none"
    (nothing close found). Suggestions for a person to decide on; the sample isn't kept."""
    from .api import _read
    from .api_shared import current, today

    data = await _read(template, "sample", blob_ref=template_blob)
    try:
        return C.compare(data, current(), today())
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with an uploaded file, say so
        raise HTTPException(400, f"could not read the PowerPoint file: {exc}") from exc


@router.get("/pages")
def pages_ep() -> dict[str, Any]:
    """Every different page of our reports, once: what a custom report can take without a sample to compare."""
    return {"ours": C.public_pages()}


@router.get("/reports/{slug}")
def report_deck(slug: str):
    """One of our reports filled with made-up data (.pptx), to show its pages beside the client's."""
    try:
        deck, _ = C.sample_deck(slug)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    return Response(deck, media_type=PPTX, headers={"Cache-Control": "public, max-age=300"})


@router.post("/insert", dependencies=[_key()])
async def insert_ep(report: str = Form("", description="One of our reports, to take a page from"), page: int = Form(..., description="Its slide id; for a client's file, the page counted from 0"),
                    title: str = Form(""), into: str = Form("", description="The standard report it goes into, or custom for a report of their own: checks that it fits"),
                    template: UploadFile | None = File(None), template_blob: str = Form("")) -> dict[str, Any]:
    """One page made into an insert for one client. The caller keeps it with the client's details and sends it along
    (`inserts: {report: [insert + after]}`); nothing is stored here."""
    from . import inserts as X, inventory as I
    from .api import _read
    from .models import Manifest
    from .packs import frame

    def checked(ins: dict) -> dict:
        if into == "custom":
            tpl, m = frame("Custom")
            X.put_in(tpl, Manifest.model_validate(m), [ins])
        elif into:
            r = I.report(into)
            X.put_in(r["template"], Manifest.model_validate(r["manifest"]), [ins])
        return ins

    try:
        if report:
            r = I.report(report)
            name = next(x["name"] for x in I.REPORTS if x["slug"] == report)
            t = next((p["title"] for p in I.pages(report) if p["id"] == page), "")
            return checked(X.from_report(r["template"], Manifest.model_validate(r["manifest"]), page, title or t, name))
        data = await _read(template, "sample", blob_ref=template_blob)
        return checked(X.from_file(data, page, title or f"Page {page + 1}", "the client's file"))
    except KeyError as exc:
        raise HTTPException(404, f"no report '{report or into}'") from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ConnectBody(BaseModel):
    client: str
    title: str = Field("", description="The page's title: helps to guess the source")
    part: dict[str, Any] = Field(description="One of the insert's `parts`")
    link: Optional[dict[str, Any]] = Field(None, description="{source, columns: {their column: ours, or null to leave it blank}, where?: {column, value}, total?: [their columns]}. Without it, the best guess is made")


@router.post("/connect")
def connect_ep(body: ConnectBody) -> dict[str, Any]:
    """What a part of a client's own page can be filled from, and what it would show. `link` comes back as given or
    guessed (null: nothing of ours is close). Nothing is stored: the caller keeps the link in the insert's part."""
    from . import connect as K, estate as E

    c, part = E.find(body.client), body.part
    if not c:
        raise HTTPException(404, f"no client '{body.client}'")
    if not part.get("slot"):
        raise HTTPException(400, "this can't be filled from data: leave it as it is, or take it off the page")
    try:
        have = E.sources(c)
        link = body.link or K.suggested(part, body.title, have)
        src = next((s for s in have if s["id"] == link["source"]), None) if link else None
        if link and body.link and not link.get("columns") and src and part["kind"] != "text":  # another source was chosen: match its columns
            link = {"total": K.totals(part, src), **link, "columns": K.match(part, body.title, src)}
        out: dict[str, Any] = {"sources": [{k: v for k, v in s.items() if k not in ("columns", "total")} for s in K.ranked(part, body.title, have)], "link": link,
                               "columns": src["columns"] if src else [], "picks": E.picks(c, link["source"]) if src else [], "rows": 0, "shows": {}, "wrong": []}
        if link and not src:
            out["wrong"] = [f"{c['name']} has no data in it"] if link["source"].startswith(("field:", "text:")) else ["we no longer have this data"]
        elif link:
            value = E.link_value(c, part, link) if part["kind"] == "text" or any((link.get("columns") or {}).values()) else []
            shows, wrong = K.check(part, value)
            total = (part.get("total") or {}).get("label") if link.get("total") else None
            first = (part.get("total") or {}).get("column") or (part["columns"][0]["name"] if part["columns"] else "")
            out.update(shows=shows, wrong=wrong, rows=1 if isinstance(value, str) else sum(r.get("row_type", "detail") != "total" and not (total and r.get(first) == total) for r in value or []))
        return out
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/assemble", dependencies=[_key()])
async def assemble_ep(name: str = Form(..., description="What the report is called: on the cover and in the footer"), client: str = Form("", description="Whose data to fill it with"),
                      cover: str = Form("house-cover", description="Which shared cover"),
                      pages: UploadFile | None = File(None, description="JSON: the pages in order, each {report, page} (one of ours, by slide id) or one of theirs as /insert returned it, with its parts decided"),
                      pages_blob: str = Form("")) -> dict[str, Any]:
    """A custom report: our cover, contents and disclosures around these pages, with their data connections. `todo` are
    the parts still without one, `empty` those we have no data for with this client. Nothing is stored."""
    import base64

    import yaml

    from . import blobstore, custom, estate as E
    from .api import LIMITED, MAX_INLINE_OUTPUT, _read
    from .inventory import workbook

    c = E.client(client or "GBP")
    if not c:
        raise HTTPException(404, f"no client '{client}'")
    try:
        r = custom.assemble(name, json.loads(await _read(pages, "the pages", blob_ref=pages_blob)), cover)
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    spec = yaml.safe_load(r["bindings"])
    data = E.fill(spec, E.run_params(c))
    if isinstance(data.get("client"), dict):
        data["client"]["name"] = c["name"]
    out = {"manifest": r["manifest"], "bindings": r["bindings"], "payload": data, "data_b64": base64.b64encode(workbook()).decode(), "todo": r["todo"],
           "empty": [s["id"] for s in r["manifest"]["slots"] if s["id"] in spec["fields"] and s["id"] not in data]}
    if LIMITED and len(r["template"]) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the report is too big to return here: use smaller pictures on their pages")
        return {**out, "download": "/api/blob/download?pathname=" + await blobstore.store_output("custom-report", r["template"])}
    return {**out, "template_b64": base64.b64encode(r["template"]).decode()}


class Choice(BaseModel):
    slide: int = Field(description="The page of the sample, counted from 0")
    use: Literal["ours", "theirs", "out"]
    key: Optional[str] = Field(None, description="Which of our pages, when use is ours")


class SuggestBody(BaseModel):
    choices: list[Choice]
    client: Optional[str] = Field(None, description="Also say which data this client is missing for the chosen pages")


@router.post("/suggest")
def suggest_ep(body: SuggestBody) -> dict[str, Any]:
    """What to start from, once each page is decided: `start` is standard, ours or sample (None: no page is wanted)."""
    try:
        return C.suggest([c.model_dump() for c in body.choices], body.client)
    except KeyError as exc:
        raise HTTPException(400, str(exc.args[0])) from exc
