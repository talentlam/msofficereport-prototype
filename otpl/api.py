"""HTTP API (FastAPI). Stateless: every call carries its files, so it runs as a Vercel function.

The web UI uses only these endpoints, so anything the UI does, an agent or a low-code flow can do too.
OpenAPI docs: /api/docs
"""
from __future__ import annotations

import base64
import json
import os
import zipfile
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError

from . import __version__
from .models import Manifest

MAX_UPLOAD = 4 * 1024 * 1024  # Vercel functions accept ~4.5 MB request bodies
PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

app = FastAPI(
    title="MS Office Report prototype",
    version=__version__,
    description="Turn an Office file into a template + manifest, publish a data contract, render new decks from data, "
                "and regression-test template changes. PowerPoint first.",
    docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Render-Ok", "X-Render-Errors", "X-Render-Slides"])


def require_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("OTPL_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(401, "missing or wrong x-api-key header")


async def _read(f: UploadFile | None, what: str, required: bool = True) -> bytes | None:
    if f is None:
        if required:
            raise HTTPException(400, f"{what} file is required")
        return None
    data = await f.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"{what} is {len(data) / 1e6:.1f} MB; the hosted prototype accepts up to 4 MB (run locally for bigger files)")
    return data


def _manifest(text: str | dict) -> Manifest:
    try:
        return Manifest.model_validate_json(text) if isinstance(text, str) else Manifest.model_validate(text)
    except ValidationError as exc:
        raise HTTPException(422, {"message": "manifest is invalid", "errors": json.loads(exc.json())}) from exc


def _json(text: str | None, what: str, default: Any = None) -> Any:
    if text is None or text == "":
        return default
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"{what} is not valid JSON: {exc}") from exc


async def _payload(manifest: Manifest, payload: str | None, payload_file: UploadFile | None) -> dict:
    if payload_file is not None:
        from .data import payload_from_excel

        return payload_from_excel(await _read(payload_file, "payload workbook"), manifest)
    p = _json(payload, "payload")
    if not isinstance(p, dict):
        raise HTTPException(400, "send `payload` (JSON object) or `payload_file` (Excel payload workbook)")
    return p


# ------------------------------------------------------------------ meta + sample
@app.get("/api/health")
def health():
    from .qa import soffice

    return {"ok": True, "version": __version__, "libreoffice": bool(soffice())}


@app.get("/api/sample")
def sample():
    """Everything the UI needs for the demo: two template versions, manifest, payload, data workbook, bindings."""
    from .sample import sample_bundle

    b = sample_bundle()
    return {"manifest": b["manifest"], "payload": b["payload"], "bindings": b["bindings"],
            "files": {k: base64.b64encode(b[k]).decode() for k in ("template_v1", "template_v2", "data")}}


@app.get("/api/sample/{name}")
def sample_file(name: str):
    from .sample import sample_bundle

    b = sample_bundle()
    files = {"template_v1.pptx": (b["template_v1"], PPTX_MIME), "template_v2.pptx": (b["template_v2"], PPTX_MIME),
             "data.xlsx": (b["data"], XLSX_MIME), "manifest.json": (json.dumps(b["manifest"], indent=2).encode(), "application/json"),
             "payload.json": (json.dumps(b["payload"], indent=2).encode(), "application/json"),
             "bindings.yaml": (b["bindings"].encode(), "text/yaml")}
    if name not in files:
        raise HTTPException(404, f"unknown sample file; choose one of {', '.join(files)}")
    data, mime = files[name]
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ authoring
@app.post("/api/analyze", dependencies=[Depends(require_key)])
async def analyze_ep(template: UploadFile = File(...), name: str = Form(""), base_manifest: str = Form("")):
    """Detect slots in a .pptx and return a draft manifest, slide geometry, warnings and suggestions.
    Pass `base_manifest` (the previous version's manifest) to carry slot settings over to a re-uploaded template."""
    from .analyze import analyze

    data = await _read(template, "template")
    base = _manifest(base_manifest) if base_manifest else None
    try:
        return analyze(data, name or (template.filename or "template").rsplit(".", 1)[0], base)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"could not read the PowerPoint file: {exc}") from exc


class ManifestBody(BaseModel):
    manifest: dict


@app.post("/api/contract")
def contract_ep(body: ManifestBody):
    """JSON Schema for the payload this manifest expects, plus a flat summary."""
    from .contract import contract_schema, contract_summary

    m = _manifest(body.manifest)
    return {"schema": contract_schema(m), "summary": contract_summary(m)}


@app.post("/api/sample-payload")
def sample_payload_ep(body: ManifestBody, format: str = Query("json", pattern="^(json|xlsx)$")):
    """A payload that satisfies the contract (JSON), or an Excel workbook in the payload convention to fill in."""
    m = _manifest(body.manifest)
    if format == "xlsx":
        from .data import excel_payload_template

        return Response(excel_payload_template(m), media_type=XLSX_MIME,
                        headers={"Content-Disposition": f'attachment; filename="{m.template}-payload.xlsx"'})
    from .contract import sample_payload

    return sample_payload(m)


# ------------------------------------------------------------------ data
@app.post("/api/payload/from-excel", dependencies=[Depends(require_key)])
async def payload_from_excel_ep(manifest: str = Form(...), file: UploadFile = File(...)):
    from .contract import validate_payload
    from .data import payload_from_excel

    m = _manifest(manifest)
    p = payload_from_excel(await _read(file, "workbook"), m)
    return {"payload": p, "errors": validate_payload(m, p)}


@app.post("/api/resolve", dependencies=[Depends(require_key)])
async def resolve_ep(bindings: str = Form(...), params: str = Form(""), data: UploadFile | None = File(None), manifest: str = Form("")):
    """Pull mode: run SQL bindings against the uploaded workbook (each sheet is a table) and return the payload."""
    from .data import resolve_bindings

    wb = await _read(data, "data workbook", required=False)
    try:
        payload, log = resolve_bindings(bindings, wb, _json(params, "params", {}))
    except Exception as exc:  # noqa: BLE001 - surface SQL / YAML errors to the caller
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc
    out: dict[str, Any] = {"payload": payload, "log": log}
    if manifest:
        from .contract import validate_payload

        out["errors"] = validate_payload(_manifest(manifest), payload)
    return out


# ------------------------------------------------------------------ render
@app.post("/api/validate", dependencies=[Depends(require_key)])
async def validate_ep(template: UploadFile = File(...), manifest: str = Form(...), payload: str = Form(""),
                      payload_file: UploadFile | None = File(None)):
    """Dry run: contract validation + full render in memory; returns the report (page plans, warnings) without the file."""
    from .engine import render

    m = _manifest(manifest)
    p = await _payload(m, payload, payload_file)
    _, rep = render(await _read(template, "template"), m, p)
    return rep.model_dump(mode="json")


@app.post("/api/render", dependencies=[Depends(require_key)])
async def render_ep(template: UploadFile = File(...), manifest: str = Form(...), payload: str = Form(""),
                    payload_file: UploadFile | None = File(None), format: str = Query("json", pattern="^(json|pptx)$"),
                    qa: bool = Query(False)):
    """Render a deck. format=json returns {report, file_b64, filename}; format=pptx returns the file itself."""
    from .engine import render

    m = _manifest(manifest)
    p = await _payload(m, payload, payload_file)
    data, rep = render(await _read(template, "template"), m, p, qa=qa)
    filename = f"{m.template}.pptx"
    if format == "pptx":
        errors = sum(1 for f in rep.findings if f.level == "error")
        return Response(data, media_type=PPTX_MIME, headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "X-Render-Ok": str(rep.ok).lower(),
            "X-Render-Errors": str(errors), "X-Render-Slides": str(rep.slides_out)})
    return {"report": rep.model_dump(mode="json"), "file_b64": base64.b64encode(data).decode(), "filename": filename}


# ------------------------------------------------------------------ change management
@app.post("/api/diff", dependencies=[Depends(require_key)])
async def diff_ep(base_template: UploadFile = File(...), base_manifest: str = Form(...), cand_template: UploadFile = File(...),
                  cand_manifest: str = Form(""), payloads: str = Form(...), renames: str = Form(""), acknowledged: str = Form(""),
                  visual: bool = Query(True)):
    """Regression: render baseline and candidate versions against the same payloads and compare contract, layout and pixels.
    Without `cand_manifest`, the candidate is analyzed and the baseline's settings are carried over automatically."""
    from .analyze import analyze
    from .diff import regress

    bm = _manifest(base_manifest)
    ct = await _read(cand_template, "candidate template")
    mapping = None
    rn = _json(renames, "renames", None)
    if cand_manifest:
        cm = _manifest(cand_manifest)
    else:
        res = analyze(ct, bm.template, bm)
        cm = Manifest.model_validate(res["manifest"])
        mapping = res["mapping"]
        if rn is None:
            rn = mapping["renamed"]
    plist = _json(payloads, "payloads")
    if isinstance(plist, dict):
        plist = [plist]
    if not plist:
        raise HTTPException(400, "send at least one golden payload")
    result = regress(await _read(base_template, "baseline template"), bm, ct, cm, plist, rn or {}, visual=visual,
                     acknowledged=_json(acknowledged, "acknowledged", []))
    result["candidate_manifest"] = cm.model_dump(mode="json")
    result["mapping"] = mapping
    return result


@app.exception_handler(ValueError)
async def value_error(_, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(zipfile.BadZipFile)
async def bad_zip(_, exc: Exception):
    return JSONResponse(status_code=400, content={"detail": "that file is not a valid Office (.pptx/.xlsx) file"})


@app.get("/", include_in_schema=False)
def root():
    # On Vercel the CDN serves public/index.html; this only runs if a request for "/" reaches the function.
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/index.html", status_code=307)


# Local dev convenience: serve the built web UI. On Vercel, public/ is served by the CDN instead.
if not os.environ.get("VERCEL"):
    from pathlib import Path

    _public = Path(__file__).resolve().parent.parent / "public"
    if _public.exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=_public, html=True), name="ui")
