"""A client's request: their sample beside our reports, page by page (otpl/compare.py). Nothing is stored."""
from __future__ import annotations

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
                    title: str = Form(""), into: str = Form("", description="The standard report it goes into: checks that it fits"),
                    template: UploadFile | None = File(None), template_blob: str = Form("")) -> dict[str, Any]:
    """One page made into an insert for one client. The caller keeps it with the client's details and sends it along
    (`inserts: {report: [insert + after]}`); nothing is stored here."""
    from . import inserts as X, inventory as I
    from .api import _read
    from .models import Manifest

    def checked(ins: dict) -> dict:
        if into:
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
