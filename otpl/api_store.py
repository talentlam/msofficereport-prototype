"""The data store over HTTP: what is in it, matching an uploaded report to it, and decks to practise with."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from . import datastore as D, practice as P

router = APIRouter(prefix="/api", tags=["data store"])
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _key():
    from .api import require_key

    return Depends(require_key)


@router.get("/store")
def store():
    """The tables every report is filled from, whatever the workspace: columns, how many rows, a few of them."""
    return {"kind": "Built-in SQL database, made-up figures", "tables": D.tables()}


@router.get("/store/file")
def store_file():
    """The tables as a workbook (one sheet each), for a run that takes its data as a file."""
    return Response(D.file(), media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="data-store.xlsx"', "Cache-Control": "public, max-age=300"})


@router.get("/store/start")
def start():
    """The data connections every report starts with: who it is for, the period, the benchmark."""
    return {"bindings": D.starting_rules()}


@router.post("/store/match", dependencies=[_key()])
async def match_ep(template: UploadFile | None = File(None), template_blob: str = Form(""), manifest: str = Form(...),
                   client: str = Form("", description="Whose figures are in it; left out, the report's own text says")) -> dict[str, Any]:
    """What fills each table, chart and typed value of an uploaded report, found by the figures it shows. Nothing is changed or kept."""
    from .api import _manifest, _read
    from .report_match import match

    return await run_in_threadpool(match, await _read(template, "template", blob_ref=template_blob), _manifest(manifest), client or None)  # it takes a moment: others go on


@router.post("/store/apply", dependencies=[_key()])
async def apply_ep(template: UploadFile | None = File(None), template_blob: str = Form(""), manifest: str = Form(...), bindings: str = Form(""),
                   accepted: UploadFile | None = File(None, description="JSON, what to connect, as /match returned it: {parts, values, texts, contents, sections}"),
                   accepted_blob: str = Form(""), client: str = Form(...)) -> dict[str, Any]:
    """Connect them: typed values become placeholders, tables and charts get their data. Returns the report's analysis,
    `manifest`, `bindings`, the client's `payload`, and the file."""
    from .api import _manifest, _read, with_file
    from .report_match import apply

    m = _manifest(manifest)
    try:
        got = json.loads(await _read(accepted, "what to connect", blob_ref=accepted_blob))
        out = await run_in_threadpool(apply, await _read(template, "template", blob_ref=template_blob), m, bindings or D.starting_rules(), got, client)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return await with_file(out, m.template)


def _deck(data: bytes, name: str) -> Response:
    return Response(data, media_type=PPTX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Cache-Control": "public, max-age=300"})


@router.get("/practice")
def practice():
    """Finished reports to download and upload again as if a client had sent them."""
    return {"decks": [{k: d[k] for k in ("id", "name", "file", "level", "about")} for d in P.DECKS]}


@router.get("/practice/{deck_id}")
def practice_deck(deck_id: str):
    try:
        return _deck(P.build(deck_id), next(d["file"] for d in P.DECKS if d["id"] == deck_id))
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc


@router.get("/demo/reports/{slug}/deck")
def report_deck(slug: str, client: str = Query("", description="Whose; left out, one of the clients who get it")):
    """A report of the demo firm as a client receives it: figures typed in, nothing left of how it was made."""
    from . import estate as E, workspace
    from .inventory import REPORTS

    spec = next((r for r in REPORTS if r["slug"] == slug), None)
    if spec is None:
        raise HTTPException(404, f"no report '{slug}'")
    with workspace.use("demo"):
        who = client or next((c["id"] for c in E.clients() if slug in c["reports"] and c["region"]), "GBP")
        name = (E.find(who) or {}).get("name", who)
    try:
        return _deck(P.report_deck(slug, who), f"{spec['name']} - {name}.pptx")
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
