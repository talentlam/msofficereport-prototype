"""Font library endpoints (Setup → Fonts): upload .ttf/.otf files once; the estimator, LibreOffice/Gotenberg and the
browser preview all use them. See fontlib.py."""
from __future__ import annotations

import base64
import hmac
import os
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response

from . import fontlib

router = APIRouter(prefix="/api/fonts", tags=["fonts"])


def _store():
    s = fontlib.default_store()
    if s is None:
        raise HTTPException(503, "fonts need storage on this deployment: connect a Vercel Blob store")
    return s


def _key(x_api_key: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("OTPL_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(401, "missing or wrong x-api-key header")


def _renderer_auth(authorization: Optional[str] = Header(default=None), x_api_key: Optional[str] = Header(default=None)) -> None:
    """The download list is for the renderer: it signs in with the same user/password the app uses for Gotenberg."""
    user, pw = os.environ.get("OTPL_GOTENBERG_USER"), os.environ.get("OTPL_GOTENBERG_PASSWORD")
    if not (user and pw):
        return _key(x_api_key)
    want = "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()
    if not hmac.compare_digest((authorization or "").encode(), want.encode()):
        raise HTTPException(401, "sign in with the Gotenberg user and password", headers={"WWW-Authenticate": "Basic"})


@router.get("", dependencies=[Depends(_key)])
async def list_fonts():
    """Uploaded fonts, where they're stored, and what the renderer needs to fetch them."""
    store = fontlib.default_store()
    # The Setup page: at most a minute behind fonts added on another instance (the read is a cheap index file).
    return {"fonts": await fontlib.listed(store, 60) if store else [], "storage": store.kind if store else None,
            "renderer_auth": bool(os.environ.get("OTPL_GOTENBERG_USER") and os.environ.get("OTPL_GOTENBERG_PASSWORD")),
            "list_path": "/api/fonts/list.txt"}


@router.post("", dependencies=[Depends(_key)])
async def add_font(file: UploadFile | None = File(None), file_blob: str = Form("")):
    """Add a .ttf/.otf font. Returns its family and style as the font itself names them (the name PowerPoint uses)."""
    from .api import _read

    data = await _read(file, "font", blob_ref=file_blob)
    try:
        return await fontlib.add(_store(), data, file.filename if file else file_blob.rsplit("/", 1)[-1])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/{fid}", dependencies=[Depends(_key)])
async def delete_font(fid: str):
    try:
        return await fontlib.remove(_store(), fid)
    except KeyError as exc:
        raise HTTPException(404, "no such font") from exc


@router.get("/list.txt", dependencies=[Depends(_renderer_auth)], response_class=PlainTextResponse)
async def font_list():
    """For the renderer's start command: one `<file name> <download path>` per line."""
    store = fontlib.default_store()
    rows = await fontlib.listed(store) if store else []
    return "".join(f"{fontlib.safe_filename(m)} /api/fonts/{m['id']}/file\n" for m in rows)


@router.get("/{fid}/file", dependencies=[Depends(_key)])
async def font_file(fid: str):
    """The font file (browser previews load it as a web font; the renderer downloads it at start-up)."""
    store = _store()
    try:
        m = await fontlib.find(store, fid)
    except KeyError as exc:
        raise HTTPException(404, "no such font") from exc
    return Response(await store.read(m), media_type="font/otf" if m["ext"] == "otf" else "font/ttf",
                    headers={"Cache-Control": "private, max-age=86400", "Content-Disposition": f'inline; filename="{fontlib.safe_filename(m)}"'})
