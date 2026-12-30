"""HTTP API (FastAPI), deployed as a Vercel function.

Authoring, validate, render and diff are stateless: every call carries its files. The template library
(/api/templates/..., api_library.py) adds saved templates and versions on Postgres + Blob.

The web UI uses only these endpoints, so anything the UI does, an agent or a low-code flow can do too.
OpenAPI docs: /api/docs
"""
from __future__ import annotations

import base64
import json
import os
import re
import zipfile
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ValidationError

from . import __version__
from .models import Manifest

from . import blobstore

from . import hosting
from . import workspace

HOSTED = hosting.hosted()
# Platforms with a body limit (Vercel: ~4.5 MB) take bigger files through the file store (blobstore.py).
REQUEST_LIMIT = hosting.request_limit()
LIMITED = REQUEST_LIMIT is not None
MAX_UPLOAD = REQUEST_LIMIT if LIMITED else blobstore.MAX_BLOB_BYTES
MAX_INLINE_OUTPUT = int(REQUEST_LIMIT * 0.66) if LIMITED else 1 << 62  # base64 + report must fit the response limit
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
                   expose_headers=["X-Render-Ok", "X-Render-Errors", "X-Render-Slides", "X-Template-Version"])


class _VercelHeaders:
    """Expose each request's headers to the vercel SDK, which reads the OIDC token (x-vercel-oidc-token) from them."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            from vercel.headers import set_headers

            set_headers({k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])})
        await self.inner(scope, receive, send)


# Endpoints that lay a deck out (and so measure text with the uploaded fonts). The others, called while typing
# (format, journey, bindings...), never trigger a font sync, so they cost no Blob operations.
LAYOUT_PATHS = ("/api/analyze", "/api/template/", "/api/preview/", "/api/components/", "/api/run", "/api/validate",
                "/api/render", "/api/batch", "/api/diff", "/api/templates", "/api/shared/try", "/api/shared/page", "/api/requests/compare", "/api/store/apply")


class _UserFonts:
    """Before anything lays a deck out, make the uploaded fonts (Setup → Fonts) available to the estimator and a
    local LibreOffice. Only on endpoints that lay a deck out, and throttled in fontlib.sync (each sync lists the
    font folder, a billed Blob operation), so this is a no-op on most requests. Added before _VercelHeaders,
    so it runs inside it (the Blob SDK needs the request's OIDC header)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] == "http" and scope.get("method") == "POST" and path.startswith(LAYOUT_PATHS):
            from . import fontlib

            try:
                await fontlib.sync()
            except Exception:  # noqa: BLE001 - fonts are an improvement, never a reason to fail
                pass
        await self.inner(scope, receive, send)


app.add_middleware(_UserFonts)
app.add_middleware(_VercelHeaders)
app.add_middleware(workspace.Middleware)  # whose reports, clients and shared pages a request is about




def require_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    expected = os.environ.get("OTPL_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(401, "missing or wrong x-api-key header")


async def _read(f: UploadFile | None, what: str, required: bool = True, blob_ref: str = "") -> bytes | None:
    """A file arrives either inline (multipart) or as a pathname of a Blob client upload (`<field>_blob`)."""
    if blob_ref:
        if not blobstore.enabled():
            raise HTTPException(400, "Blob storage is not connected to this deployment")
        try:
            return await blobstore.read_upload(blob_ref)
        except ValueError as exc:
            raise HTTPException(400, f"{what}: {exc}") from exc
    if f is None:
        if required:
            raise HTTPException(400, f"{what} file is required")
        return None
    data = await f.read()
    if len(data) > MAX_UPLOAD:
        hint = ("upload it through /api/blob/upload (the web UI does this automatically)" if blobstore.enabled()
                else "connect a Vercel Blob store to the project to raise the limit to 30 MB, or run locally")
        raise HTTPException(413, f"{what} is {len(data) / 1e6:.1f} MB; direct uploads are limited to {MAX_UPLOAD // 1024 // 1024} MB here: {hint}")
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


async def _payload(manifest: Manifest, payload: str | None, payload_file: UploadFile | None, payload_file_blob: str = "") -> dict:
    if payload_file is not None or payload_file_blob:
        from .data import payload_from_excel

        return payload_from_excel(await _read(payload_file, "payload workbook", blob_ref=payload_file_blob), manifest)
    p = _json(payload, "payload")
    if not isinstance(p, dict):
        raise HTTPException(400, "send `payload` (JSON object) or `payload_file` (Excel payload workbook)")
    return p


# ------------------------------------------------------------------ meta + sample
@app.get("/api/health")
def health():
    from .qa import soffice

    return {"ok": True, "version": __version__, "libreoffice": bool(soffice()), "hosted": HOSTED,
            "blob": blobstore.enabled(), "blob_mode": blobstore.mode(), "library": _library_backend(), "direct_upload_mb": MAX_UPLOAD // 1024 // 1024,
            "renderer": _renderer(), "assistant": _assistant_ready(), "build": _build(),
            "max_upload_mb": (blobstore.MAX_BLOB_BYTES if blobstore.enabled() or not LIMITED else MAX_UPLOAD) // 1024 // 1024}


def _build() -> dict:
    """Which code is running: the deployed commit (OTPL_BUILD_* or Vercel's), else the local checkout."""
    b = hosting.build()
    sha, ref = b["commit"] or "", b["branch"] or ""
    if not sha:
        try:
            import subprocess

            here = os.path.dirname(os.path.abspath(__file__))
            sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, timeout=2).stdout.strip()
            ref = ref or subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=here, capture_output=True, text=True, timeout=2).stdout.strip()
        except Exception:  # noqa: BLE001 - no git: just leave it out
            pass
    return {"commit": sha[:7] or None, "branch": ref or None, "env": b["env"]}


def _renderer() -> str | None:
    from .preview import renderer

    return renderer()


def _assistant_ready() -> bool:
    from .assist import available

    return available()


def _library_backend() -> str | None:
    from .library import default_library
    from .store import backend

    try:
        return backend() if default_library() is not None else None
    except Exception:  # noqa: BLE001 - a misconfigured database must not take health down
        return None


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


# ------------------------------------------------------------------ demo report inventory (guided-journey prototypes)
@app.get("/api/demo/inventory")
def demo_inventory():
    """A demo inventory of reports (generated from the sample) and clients, two of them new with partial data."""
    from .inventory import inventory

    return inventory()


@app.get("/api/demo/recommend/{client_id}")
def demo_recommend(client_id: str, settings: str = Query("", description="What was chosen for them, as JSON: {parameter: value}")):
    """Every inventory report ranked for a client: how much of it the client's data fills, and who else receives it."""
    from .inventory import recommend

    try:
        return recommend(client_id, _json(settings, "settings", {}))
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/demo/report/{slug}")
def demo_report(slug: str):
    """One inventory report, shaped like /api/sample: its manifest, bindings and files (template, data workbook)."""
    from .inventory import bindings, report, workbook
    from .data import resolve_bindings
    from .packs import PACKS
    from .sample import sample_bundle

    try:
        r = report(slug)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if slug in PACKS:
        payload = resolve_bindings(bindings(slug), workbook(), {"portfolio_id": "GBP"})[0]
    else:
        payload = sample_bundle()["payload"]
    return {"manifest": r["manifest"], "bindings": bindings(slug), "slides": r["slides"], "payload": payload,
            "files": {"template": base64.b64encode(r["template"]).decode(), "data": base64.b64encode(workbook()).decode()}}


# ------------------------------------------------------------------ authoring
@app.post("/api/analyze", dependencies=[Depends(require_key)])
async def analyze_ep(template: UploadFile | None = File(None), name: str = Form(""), base_manifest: str = Form(""),
                     template_blob: str = Form("")):
    """Detect slots in a .pptx and return a draft manifest, slide geometry, warnings and suggestions.
    Pass `base_manifest` (the previous version's manifest) to carry slot settings over to a re-uploaded template."""
    from .analyze import analyze

    data = await _read(template, "template", blob_ref=template_blob)
    base = _manifest(base_manifest) if base_manifest else None
    fname = (template.filename if template else template_blob.rsplit("/", 1)[-1]) or "template"
    try:
        return analyze(data, name or fname.rsplit(".", 1)[0], base)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"could not read the PowerPoint file: {exc}") from exc


@app.post("/api/template/edit", dependencies=[Depends(require_key)])
async def template_edit_ep(template: UploadFile | None = File(None), ops: str = Form(...), manifest: str = Form(""),
                           name: str = Form(""), template_blob: str = Form(""), cover: UploadFile | None = File(None),
                           cover_blob: str = Form("")):
    """Edit the template file in place: change a label, turn text into a {{placeholder}} or a placeholder back
    into fixed text, rename a shape, or switch a shape between fixed and component (see otpl/template_edit.py).

    Returns the analysis of the new file, with `manifest`'s settings carried over, and the file as `template_b64`
    (or `download` when it's too big to return inline). `cover` is the slide for an "own_cover" op, as
    /api/shared/cover/read returned it."""
    from .template_edit import edit_and_analyze

    data = await _read(template, "template", blob_ref=template_blob)
    m = _manifest(manifest) if manifest else None
    op_list = _json(ops, "ops")
    if not isinstance(op_list, list) or not op_list:
        raise HTTPException(400, "ops must be a non-empty JSON list")
    fname = name or ((template.filename if template else template_blob.rsplit("/", 1)[-1]) or "template").rsplit(".", 1)[0]
    try:
        out = edit_and_analyze(data, m, op_list, fname, await _read(cover, "cover", required=False, blob_ref=cover_blob))
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return await with_file(out, fname)


async def with_file(out: dict, fname: str) -> dict:
    """An edited template as the caller gets it: inline, or a link when it is too big for that."""
    new = out.pop("template")
    if LIMITED and len(new) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the template is too big to return inline here; connect a Vercel Blob store, or run locally")
        out["download"] = "/api/blob/download?pathname=" + await blobstore.store_output(fname, new)
    else:
        out["template_b64"] = base64.b64encode(new).decode()
    out["filename"] = f"{fname}.pptx"
    return out


@app.post("/api/template/display", dependencies=[Depends(require_key)])
async def template_display_ep(template: UploadFile | None = File(None), template_blob: str = Form(""),
                              payload: str = Form(""), locale: str = Form("en-US"), manifest: str = Form(""),
                              shared: str = Form("", description="Show the report's shared cover and disclosures in place, JSON {client, on, doc}"),
                              format: str = Query("json", pattern="^(json|pptx)$")):
    """A preview copy of the template where each {{placeholder}} shows as a coloured ‹name›, so it's easy to see
    what is filled from data and what is fixed text. With `payload` (JSON), placeholders show their formatted
    sample values instead, still coloured. For display only."""
    from .template_edit import display_copy

    p = _json(payload, "payload") if payload else None
    m = _manifest(manifest) if manifest else None
    try:
        tpl = await _read(template, "template", blob_ref=template_blob)
        pages = _shared(m, shared) if shared and m else None
        if pages:
            from .shared import resolve, show_in_template

            tpl = show_in_template(tpl, m, resolve(pages.doc, m, pages.client, pages.on, pages.trial))
        data = display_copy(tpl, p if isinstance(p, dict) else None, locale, m)
    except Exception as exc:  # noqa: BLE001 - the UI says what went wrong instead of silently showing raw slides
        raise HTTPException(400, f"could not build the preview copy: {type(exc).__name__}: {exc}") from exc
    if format == "pptx":
        return Response(data, media_type=PPTX_MIME)
    # JSON with the file in base64, like /api/render: the form every hosted client already handles
    if LIMITED and len(data) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the template is too big for a preview copy here; the slides show the raw placeholders")
        return {"download": "/api/blob/download?pathname=" + await blobstore.store_output("preview", data), "values": p is not None}
    return {"file_b64": base64.b64encode(data).decode(), "values": p is not None}


@app.post("/api/datamap", dependencies=[Depends(require_key)])
async def datamap_ep(manifest: str = Form(...), bindings: str = Form(""), params: str = Form(""), payload: str = Form(""),
                     run: bool = Form(True), data: UploadFile | None = File(None), data_blob: str = Form("")):
    """For every field the template needs: where its value comes from (SQL rule, fixed value, or typed in the
    data form) and, with `run`, what each rule returns for the test parameters against the data file. Returns the
    rows, rules no field uses, and the complete output payload (rules over typed values) with its validation."""
    import yaml

    from .datamap import data_map

    m = _manifest(manifest)
    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    try:
        return data_map(m, bindings, wb, _json(params, "params", {}), _json(payload, "payload", {}), run)
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/preview/pdf", dependencies=[Depends(require_key)])
async def preview_pdf_ep(file: UploadFile | None = File(None), file_blob: str = Form("")):
    """A .pptx laid out by LibreOffice (locally, or the Gotenberg service in OTPL_GOTENBERG_URL), as a PDF for the
    browser to draw with pdf.js. 503 when no renderer is configured: the UI then draws the .pptx itself."""
    from .preview import renderer, to_pdf_report

    if renderer() is None:
        raise HTTPException(503, "no high-fidelity renderer configured (OTPL_GOTENBERG_URL) and no local LibreOffice")
    data = await _read(file, "deck", blob_ref=file_blob)
    try:
        pdf, fidelity = to_pdf_report(data)
    except Exception as exc:  # noqa: BLE001 - renderer down or the file can't be laid out
        raise HTTPException(502, f"the renderer failed: {type(exc).__name__}: {exc}") from exc
    if LIMITED and len(pdf) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the preview PDF is too big to return inline here")
        return {"download": "/api/blob/download?pathname=" + await blobstore.store_output("preview", pdf, "pdf"), "renderer": renderer(),
                "fidelity": fidelity}
    return {"pdf_b64": base64.b64encode(pdf).decode(), "renderer": renderer(), "fidelity": fidelity}


@app.get("/api/preview/check", dependencies=[Depends(require_key)])
async def preview_check_ep(fonts: str = ""):
    """Setup check for the high-fidelity renderer: lays out a one-slide deck and reports ok / seconds / error, and
    for each font family (comma-separated `fonts`, default: the uploaded fonts and Calibri) whether the renderer
    has it or substitutes another."""
    from starlette.concurrency import run_in_threadpool

    from . import fontlib
    from .preview import check

    fams = [f.strip() for f in fonts.split(",") if f.strip()]
    if not fams:
        store = fontlib.default_store()
        fams = list(dict.fromkeys([m["family"] for m in (await store.list() if store else [])] + ["Calibri"]))
    return await run_in_threadpool(check, fams)


class FieldsBody(BaseModel):
    manifest: dict
    payload: Optional[dict] = None
    bindings: Optional[str] = None


@app.post("/api/fields", dependencies=[Depends(require_key)])
def fields_ep(body: FieldsBody):
    """What each data field is for: description, type, how to send it, an example (from `payload` when given),
    notes. Suggested from the template; what people wrote (`manifest.fields`, set with the `set_field` manifest op)
    wins. `suggested` lists the values still suggested."""
    from .fieldinfo import HOW_TO_SEND, effective
    from .models import FIELD_TYPES

    return {"fields": effective(_manifest(body.manifest), body.payload, body.bindings), "types": list(FIELD_TYPES), "how": HOW_TO_SEND}


@app.get("/api/components")
def components_ep():
    """The component menu (Template → slide editor → + Add component): tables, charts, KPI tiles and text common in
    financial reports, with their options, example data and the fields they add. Insert one with the template edit
    op `add_component`."""
    from .components import CATALOG, COLORS, DEFAULTS, catalog

    return {"components": catalog(), "colors": COLORS, "defaults": DEFAULTS, "order": [c["id"] for c in CATALOG]}


@app.post("/api/components/preview", dependencies=[Depends(require_key)])
async def components_preview_ep(template: UploadFile | None = File(None), template_blob: str = Form(""),
                                component: str = Form(""), options: str = Form("")):
    """Previews in the deck's own theme: every component, one per slide in `order` (no `component`), or one component
    with `options` (to try a colour or header style before adding it). Filled with example data by the engine."""
    from .analyze import analyze
    from .components import BY_ID, CATALOG, gallery
    from .engine import render

    data = await _read(template, "template", required=False, blob_ref=template_blob) if (template or template_blob) else None
    only = [component] if component else None
    if component and component not in BY_ID:
        raise HTTPException(404, f"no component '{component}'")
    try:
        boxes: list = []
        deck, payload = gallery(data, only=only, options=_json(options, "options", {}) if options else None, boxes=boxes)
        m = analyze(deck, "components")["manifest"]
        out, rep = render(deck, Manifest.model_validate(m), payload)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"could not build the previews: {type(exc).__name__}: {exc}") from exc
    order = only or [c["id"] for c in CATALOG]
    if LIMITED and len(out) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the previews are too big to return inline here")
        return {"download": "/api/blob/download?pathname=" + await blobstore.store_output("components", out), "order": order, "boxes": boxes}
    return {"file_b64": base64.b64encode(out).decode(), "order": order, "boxes": boxes}


class CatalogBody(BaseModel):
    manifest: Optional[dict] = None
    analysis: Optional[dict] = None
    bindings: Optional[str] = None
    name: Optional[str] = None


_ANALYSIS_CACHE: dict[str, dict] = {}


async def _library_entries() -> tuple[list[dict], str | None]:
    """Every live (channel) version and the latest draft of each template in the library, with its slide analysis."""
    from .analyze import analyze
    from .library import default_library

    try:
        lib = default_library()
    except Exception as exc:  # noqa: BLE001
        return [], f"template library unavailable: {exc}"
    if lib is None:
        return [], "the template library isn't connected on this deployment (templates saved there would be included)"
    out = []
    try:
        for t in lib.list_templates():
            info = lib.get_template(t["slug"])
            chans: dict[int, list[str]] = {}
            for ch, ver in (info.get("channels") or {}).items():
                chans.setdefault(ver, []).append(ch)
            wanted = set(chans) | ({info["versions"][0]["version"]} if info["versions"] else set())
            for vn in sorted(wanted):
                v = lib.get_version(t["slug"], vn)
                sha = v["template_sha"]
                if sha not in _ANALYSIS_CACHE:
                    _ANALYSIS_CACHE[sha] = analyze(await lib.template_bytes(t["slug"], vn), t["slug"])
                    if len(_ANALYSIS_CACHE) > 64:
                        _ANALYSIS_CACHE.pop(next(iter(_ANALYSIS_CACHE)))
                status = ", ".join(sorted(chans[vn])) if vn in chans else v.get("status", "draft")
                out.append({"template": t["slug"], "name": t["name"], "version": vn, "status": status,
                            "manifest": v["manifest"], "analysis": _ANALYSIS_CACHE[sha]})
    except Exception as exc:  # noqa: BLE001 - a broken library entry must not hide the rest of the catalog
        return out, f"some library templates could not be read: {type(exc).__name__}: {exc}"
    return out, None


@app.post("/api/catalog", dependencies=[Depends(require_key)])
async def catalog_ep(body: CatalogBody, format: str = Query("json", pattern="^(json|csv)$")):
    """The data catalog: every data model column and report field the templates use, and what each one impacts
    (templates and versions, slides, components, how: shown / formatted / highlighting rule / merge / slide
    condition). Covers the template library (live and latest draft versions) plus the template open in the editor
    (`manifest`, `analysis`, `bindings`). `?format=csv` returns one line per use."""
    from .catalog import build, rows_csv

    entries, note = ([], "") if workspace.said() == "demo" else await _library_entries()  # what is saved belongs to a firm's own workspace
    if body.manifest:
        m = _manifest(body.manifest)
        entries.insert(0, {"template": m.template, "name": body.name or m.template, "version": m.version,
                           "status": "open in the editor", "manifest": m, "analysis": body.analysis, "bindings": body.bindings})
    cat = build(entries)
    if format == "csv":
        return Response(rows_csv(cat), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="data-catalog.csv"'})
    return {**cat, "note": note}


class AssistBody(BaseModel):
    manifest: dict
    request: str
    slot: Optional[str] = None
    payload: Optional[dict] = None


@app.post("/api/assist", dependencies=[Depends(require_key)])
def assist_ep(body: AssistBody):
    """Natural-language settings (AI): describe a change ("negative amounts in red, bold totals"); Claude proposes
    validated operations with plain-language explanations. Nothing is applied: apply the ones you want with
    /api/manifest/ops (and /api/template/edit for template formats). Needs ANTHROPIC_API_KEY on the server."""
    import anthropic

    from .assist import available, suggest

    if not available():
        raise HTTPException(503, "the AI assistant isn't set up here: add ANTHROPIC_API_KEY to the server's environment")
    try:
        return suggest(body.manifest, body.request, body.slot, body.payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(422, str(exc)) from exc
    except anthropic.AuthenticationError as exc:
        raise HTTPException(503, "the AI assistant's API key was rejected") from exc
    except anthropic.RateLimitError as exc:
        raise HTTPException(429, "the AI assistant is busy; try again in a minute") from exc
    except anthropic.APIStatusError as exc:
        raise HTTPException(502, f"the AI service returned an error ({exc.status_code})") from exc
    except anthropic.APIConnectionError as exc:
        raise HTTPException(502, "couldn't reach the AI service") from exc


class OpsBody(BaseModel):
    manifest: dict
    ops: list[dict]


@app.post("/api/manifest/ops")
def manifest_ops_ep(body: OpsBody):
    """Apply manifest operations (see otpl/manifest_ops.py) to a manifest and return the result. All or nothing."""
    from .manifest_ops import apply_ops

    try:
        m, migrations = apply_ops(body.manifest, body.ops)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"manifest": m, "migrations": migrations}


class FormatBody(BaseModel):
    value: Any = None
    formats: list[str] = []
    locale: str = "en-US"


@app.post("/api/format")
def format_ep(body: FormatBody):
    """How a value looks with each formatter chain (e.g. ["currency", "pct:1", "date:%B %Y"]): for live examples
    while choosing a placeholder's format. Unusable combinations come back as null."""
    from .text import apply_filters, parse_filters

    out: dict[str, Any] = {}
    for f in body.formats[:40]:
        try:
            out[f] = apply_filters(body.value, parse_filters(f), body.locale) if f else ("" if body.value is None else str(body.value))
        except Exception:  # noqa: BLE001 - e.g. a date format on text
            out[f] = None
    return {"results": out}


class BindingFieldBody(BaseModel):
    bindings: str = ""
    path: str
    set: Optional[dict] = None
    remove: bool = False
    rename_to: Optional[str] = None


@app.post("/api/bindings/field")
def bindings_field_ep(body: BindingFieldBody):
    """Point one data field at a SQL query (`set`), back to typed data (`remove`), or rename it; with none of
    these, just report which binding supplies the field. Returns the new YAML and the field's binding."""
    import yaml

    from .bindings_edit import binding_for, set_field

    try:
        text = body.bindings
        if body.set is not None or body.remove or body.rename_to:
            text = set_field(text, body.path, None if body.remove else body.set, body.rename_to)
        return {"bindings": text, "binding": binding_for(text, body.rename_to or body.path)}
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


class BindingMapBody(BaseModel):
    bindings: str = ""
    path: str
    column: str | None = None
    param: str | None = None
    table_column: str | None = None
    columns: list[str] | None = None


@app.post("/api/bindings/map")
def bindings_map_ep(body: BindingMapBody):
    """Fix a name mismatch between the data and the data contract: fill the contract field `path` (or one column of
    it, `table_column`) from a column of the query that supplies it, or from a parameter. The contract's names
    stay as they are; the bindings get a `map:`. Returns the new YAML."""
    import yaml

    from .bindings_edit import set_mapping

    try:
        return {"bindings": set_mapping(body.bindings, body.path, column=body.column, param=body.param,
                                        table_column=body.table_column, columns=body.columns)}
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


class BindingParamBody(BaseModel):
    bindings: str = ""
    name: str
    step: dict | None = None
    rename_to: str | None = None


@app.post("/api/bindings/param")
def bindings_param_ep(body: BindingParamBody):
    """Add, change or remove a step before the queries (`step`: {kind: input|query|formula, ...}, or null to
    remove; see `bindings_edit.set_param`). Such a step can feed other steps without reaching the report.
    Returns the new YAML; a step that can't be read (a typo in a formula, a loop) is refused with the reason."""
    import yaml

    from .bindings_edit import set_param

    try:
        return {"bindings": set_param(body.bindings, body.name, body.step, rename_to=body.rename_to)}
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


class BindingIndexBody(BaseModel):
    bindings: str = ""


@app.post("/api/bindings/fields")
def bindings_fields_ep(body: BindingIndexBody):
    """Every field the bindings supply ({fields: {path: {query?, shape?, value?, source?, plain?}}}), so a client can
    tell where any field's value comes from without asking per field (rule: `bindings_edit.lookup`)."""
    import yaml

    from .bindings_edit import binding_index

    try:
        return {"fields": binding_index(body.bindings)}
    except (ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


class ManifestBody(BaseModel):
    manifest: dict


class ContractDiffBody(BaseModel):
    base: dict
    manifest: dict


@app.post("/api/contract/diff")
def contract_diff_ep(body: ContractDiffBody):
    """How an edit changed the data contract: {level, changes: [{path, change, level, detail}], renames}.
    Renames are guessed when unambiguous, so renaming a component reads as one change."""
    from .contract import diff_contracts, guess_renames

    base, cand = _manifest(body.base), _manifest(body.manifest)
    renames = guess_renames(base, cand)
    return {**diff_contracts(base, cand, renames), "renames": renames}


@app.post("/api/contract")
def contract_ep(body: ManifestBody):
    """JSON Schema for the payload this manifest expects, plus a flat summary."""
    from .contract import contract_schema, contract_summary

    from .fieldinfo import effective

    m = _manifest(body.manifest)
    return {"schema": contract_schema(m), "summary": contract_summary(m), "fields": effective(m)}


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
async def payload_from_excel_ep(manifest: str = Form(...), file: UploadFile | None = File(None), file_blob: str = Form("")):
    from .contract import validate_payload
    from .data import payload_from_excel

    m = _manifest(manifest)
    p = payload_from_excel(await _read(file, "workbook", blob_ref=file_blob), m)
    return {"payload": p, "errors": validate_payload(m, p)}


@app.post("/api/resolve", dependencies=[Depends(require_key)])
async def resolve_ep(bindings: str = Form(...), params: str = Form(""), data: UploadFile | None = File(None), manifest: str = Form(""),
                     data_blob: str = Form("")):
    """Pull mode: run SQL bindings against the uploaded workbook (each sheet is a table) and return the payload."""
    from .data import resolve_bindings

    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    trace: list[dict] = []
    try:
        payload, log = resolve_bindings(bindings, wb, _json(params, "params", {}), trace=trace)
    except Exception as exc:  # noqa: BLE001 - surface SQL / YAML errors to the caller
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc
    out: dict[str, Any] = {"payload": payload, "log": log, "params": trace}
    if manifest:
        from .contract import validate_payload

        out["errors"] = validate_payload(_manifest(manifest), payload)
    return out


# ------------------------------------------------------------------ parameters
@app.post("/api/params/resolve", dependencies=[Depends(require_key)])
async def params_resolve_ep(bindings: str = Form(""), params: str = Form(""), data: UploadFile | None = File(None),
                            data_blob: str = Form("")):
    """Dry run of the parameter step: what the run is configured with (`params`, JSON) -> every parameter, each
    with where it came from (configured, looked up, computed), how, from what, and where it goes (SQL fields,
    report fields, other parameters). Looked-up values query the data workbook. Nothing else runs; a problem
    is reported on its parameter and the rest still resolve."""
    from .data import DuckDBSource
    from .params import ParamError, flow, load_spec, resolve_params

    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    try:
        spec = load_spec(bindings)
        values, trace = resolve_params(spec, _json(params, "params", {}), {"workbook": DuckDBSource(wb)}, strict=False)
        f = flow(spec)
    except (ParamError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    info = {p["name"]: p for p in f["params"]}
    for t in trace:
        p = info.get(t["name"], {})
        t["used_by"] = p.get("used_by", {"sql": [], "report": [], "params": []})
        if "input" in p:
            t.update(input=p["input"], example=p["example"])
    return {"params": trace, "problems": f["problems"], "ok": all(t["status"] == "ok" for t in trace)}


# ------------------------------------------------------------------ the data journey (the whole pipeline)
@app.post("/api/journey", dependencies=[Depends(require_key)])
async def journey_ep(manifest: str = Form(...), bindings: str = Form(""), params: str = Form(""), payload: str = Form(""),
                     data: UploadFile | None = File(None), data_blob: str = Form("")):
    """The pipeline a run goes through, for these run settings (`params`, JSON): run settings -> enrichment
    (looked-up and computed parameters, in rounds) -> queries -> report data (JSON) -> render. Returns nodes
    (each with its value or output, status, and `from_settings`: the run settings it comes from), edges, the steps
    in words, and the report data. A dry run: nothing is rendered, and a problem is reported where it happens."""
    import yaml

    from .params import ParamError
    from .pipeline import journey

    m = _manifest(manifest)
    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    try:
        return journey(m, bindings, wb, _json(params, "params", {}), _json(payload, "payload", {}))
    except (ParamError, ValueError, yaml.YAMLError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/run", dependencies=[Depends(require_key)])
async def run_ep(template: UploadFile | None = File(None), manifest: str = Form(...), bindings: str = Form(...),
                 params: str = Form(""), payload: str = Form(""), data: UploadFile | None = File(None),
                 template_blob: str = Form(""), data_blob: str = Form(""), shared: str = Form(""),
                 format: str = Query("json", pattern="^(json|pptx)$"), preview: bool = Query(True)):
    """One report, end to end: run settings (`params`, JSON) -> parameters (looked up, computed) -> SQL queries ->
    report data -> rendered deck. The first problem stops the run and is returned as a 400 naming its step.
    `payload` holds values typed in the data form (rules replace them). The JSON response adds `run`: the
    parameter trace, the query log, and the report data that was rendered."""
    from .pipeline import run

    m = _manifest(manifest)
    tpl = await _read(template, "template", blob_ref=template_blob)
    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    try:
        pages = _shared(m, shared)
        deck, rep, record = run(tpl, m, bindings, wb, _json(params, "params", {}), _json(payload, "payload", {}), pages=pages)
    except Exception as exc:  # noqa: BLE001 - parameter, SQL and YAML problems go back to the caller
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc
    out = await render_response(deck, rep, m.template, format, preview)
    if isinstance(out, dict):
        out["run"] = record
        if pages:
            out["shared"] = pages.used
    return out


@app.get("/api/params/functions")
def params_functions_ep():
    """Every function a computed parameter's formula can use, with an example and its result
    (for people and agents writing rules; see docs/PARAMETERS.md)."""
    from .formula import catalog

    return {"functions": catalog(),
            "frequencies": ["monthly", "quarterly", "semiannual", "annual"],
            "notes": ["Dates are calendar dates; month-ends are calendar month-ends (no business-day shifting).",
                      "There is no TODAY(): every date comes from a parameter, so a past period re-runs the same.",
                      "Formulas are read, never run as code. Text compares ignoring case. date ± number moves by days."]}


# ------------------------------------------------------------------ render
@app.post("/api/validate", dependencies=[Depends(require_key)])
async def validate_ep(template: UploadFile | None = File(None), manifest: str = Form(...), payload: str = Form(""),
                      payload_file: UploadFile | None = File(None), template_blob: str = Form(""), payload_file_blob: str = Form(""),
                      shared: str = Form("")):
    """Dry run: contract validation + full render in memory; returns the report (page plans, warnings) without the file."""
    from .shared import render_with

    m = _manifest(manifest)
    p = await _payload(m, payload, payload_file, payload_file_blob)
    _, rep = render_with(_shared(m, shared), await _read(template, "template", blob_ref=template_blob), m, p, validate_ooxml=True)
    return rep.model_dump(mode="json")


@app.post("/api/render", dependencies=[Depends(require_key)])
async def render_ep(template: UploadFile | None = File(None), manifest: str = Form(...), payload: str = Form(""),
                    payload_file: UploadFile | None = File(None), template_blob: str = Form(""), payload_file_blob: str = Form(""),
                    shared: str = Form("", description="For a report with shared pages, JSON {client, on, trial, doc}: who the deck is for and the day it goes out (default today)"),
                    format: str = Query("json", pattern="^(json|pptx)$"), qa: bool = Query(False), preview: bool = Query(True)):
    """Render a deck.

    format=json returns {report, preview, file_b64 | download}: outputs too big to inline are stored in Blob and
    `download` is a URL to stream them. format=pptx returns the file (or redirects to the Blob download).
    """
    from .shared import render_with

    m = _manifest(manifest)
    p = await _payload(m, payload, payload_file, payload_file_blob)
    pages = _shared(m, shared)
    data, rep = render_with(pages, await _read(template, "template", blob_ref=template_blob), m, p, qa=qa, validate_ooxml=True)
    out = await render_response(data, rep, m.template, format, preview)
    if pages and isinstance(out, dict):
        out["shared"] = pages.used
    return out


def _shared(m: Manifest, spec: str):
    """The shared pages of a run (shared.Pages), or None when the report has none of its own places for them."""
    from .api_shared import pages_for

    return pages_for(m, _json(spec, "shared", {}))


async def render_response(data: bytes, rep, name: str, format: str, preview: bool):
    """The response for a rendered deck: JSON {report, preview, file_b64 | download}, or the .pptx itself."""
    filename = f"{name}.pptx"
    too_big = len(data) > MAX_INLINE_OUTPUT and LIMITED
    download = None
    if too_big:
        if not blobstore.enabled():
            raise HTTPException(413, f"the rendered deck is {len(data) / 1e6:.1f} MB, too big to return inline here; "
                                     "connect a Vercel Blob store to the project, or run locally")
        download = "/api/blob/download?pathname=" + await blobstore.store_output(name, data)
    if format == "pptx":
        if download:
            from fastapi.responses import RedirectResponse

            return RedirectResponse(download, status_code=303)
        errors = sum(1 for f in rep.findings if f.level == "error")
        return Response(data, media_type=PPTX_MIME, headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "X-Render-Ok": str(rep.ok).lower(),
            "X-Render-Errors": str(errors), "X-Render-Slides": str(rep.slides_out)})
    out: dict[str, Any] = {"report": rep.model_dump(mode="json"), "filename": filename}
    if download:
        out["download"] = download
    else:
        out["file_b64"] = base64.b64encode(data).decode()
    if preview:
        from .analyze import analyze

        a = analyze(data, name)
        out["preview"] = {"slides": a["slides"], "slide_size": a["slide_size"]}
    return out


# ------------------------------------------------------------------ production-style batch runs
@app.post("/api/batch/plan", dependencies=[Depends(require_key)])
async def batch_plan(bindings: str = Form(...), data: UploadFile | None = File(None), data_blob: str = Form("")):
    """Which :parameters the SQL bindings use, and the values found for each in the data workbook
    (e.g. every portfolio_id), so a run can be done per client."""
    from .batch import discover_params

    wb = await _read(data, "data workbook", required=False, blob_ref=data_blob)
    try:
        return {"params": discover_params(bindings, wb)}
    except Exception as exc:  # noqa: BLE001 - YAML / workbook problems go back to the caller
        raise HTTPException(400, f"{type(exc).__name__}: {exc}") from exc


@app.post("/api/batch", dependencies=[Depends(require_key)])
async def batch_ep(template: UploadFile | None = File(None), manifest: str = Form(...), bindings: str = Form(...),
                   data: UploadFile | None = File(None), param: str = Form(...), values: str = Form(...),
                   template_blob: str = Form(""), data_blob: str = Form(""), shared: str = Form(""),
                   format: str = Query("json", pattern="^(json|zip)$")):
    """Production-style run: for each value of `param` (e.g. each portfolio), run the SQL bindings against the
    data workbook (standing in for the warehouse), validate and render. Returns per-run results and a zip of
    the decks (failed ones under failed/), or the zip itself with format=zip."""
    from .batch import batch_render

    m = _manifest(manifest)
    vals = _json(values, "values")
    if not isinstance(vals, list):
        raise HTTPException(400, "values must be a JSON list, e.g. [\"GBP\", \"GGP\"]")
    tpl = await _read(template, "template", blob_ref=template_blob)
    wb = await _read(data, "data workbook", blob_ref=data_blob)
    try:
        zbytes, runs = batch_render(tpl, m, bindings, wb, param, vals, pages=_shared(m, shared))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    name = f"{m.template}-batch"
    download = None
    if LIMITED and len(zbytes) > MAX_INLINE_OUTPUT:
        if not blobstore.enabled():
            raise HTTPException(413, "the batch is too big to return inline here; connect a Vercel Blob store, or render fewer decks")
        download = "/api/blob/download?pathname=" + await blobstore.store_output(name, zbytes, "zip")
    if format == "zip":
        if download:
            from fastapi.responses import RedirectResponse

            return RedirectResponse(download, status_code=303)
        return Response(zbytes, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})
    out: dict[str, Any] = {"runs": runs, "filename": f"{name}.zip", "ok": sum(r["ok"] for r in runs), "failed": sum(not r["ok"] for r in runs)}
    if download:
        out["download"] = download
    else:
        out["zip_b64"] = base64.b64encode(zbytes).decode()
    return out


# ------------------------------------------------------------------ large files (Vercel Blob)
@app.post("/api/blob/upload", dependencies=[Depends(require_key)])
async def blob_upload(body: dict):
    """Handshake for browser uploads straight to Blob (@vercel/blob/client `upload()` with handleUploadUrl)."""
    if not blobstore.enabled():
        raise HTTPException(400, "Blob storage is not connected to this deployment")
    try:
        return await blobstore.handle_upload_event(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/blob/download")
async def blob_download(pathname: str, name: str = ""):
    """Stream a rendered deck that was too big to return inline."""
    from contextlib import AsyncExitStack

    from fastapi.responses import StreamingResponse
    from starlette.background import BackgroundTask

    if not blobstore.enabled():
        raise HTTPException(404, "Blob storage is not connected")
    stack = AsyncExitStack()
    try:
        dl = await stack.enter_async_context(blobstore.stream_output(pathname))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - not found / expired
        await stack.aclose()
        raise HTTPException(404, "not found (outputs are kept for 24 hours)") from exc
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:120] if name.endswith(".pptx") else pathname.rsplit("/", 1)[-1]
    return StreamingResponse(dl, media_type="application/zip" if name.endswith(".zip") else PPTX_MIME, background=BackgroundTask(stack.aclose),
                             headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Content-Type-Options": "nosniff"})


@app.get("/api/blob/cleanup", include_in_schema=False)
async def blob_cleanup(authorization: Optional[str] = Header(default=None)):
    """Daily Vercel cron: delete uploads and outputs older than 24 hours."""
    secret = os.environ.get("CRON_SECRET")
    if secret and authorization != f"Bearer {secret}":
        raise HTTPException(401, "unauthorized")
    if not blobstore.enabled():
        return {"enabled": False, "deleted": 0}
    return {"enabled": True, "deleted": await blobstore.cleanup()}


# ------------------------------------------------------------------ change management
@app.post("/api/diff", dependencies=[Depends(require_key)])
async def diff_ep(base_template: UploadFile | None = File(None), base_manifest: str = Form(...), cand_template: UploadFile | None = File(None),
                  cand_manifest: str = Form(""), payloads: str = Form(...), renames: str = Form(""), acknowledged: str = Form(""),
                  base_template_blob: str = Form(""), cand_template_blob: str = Form(""), visual: bool = Query(True)):
    """Regression: render baseline and candidate versions against the same payloads and compare contract, layout and pixels.
    Without `cand_manifest`, the candidate is analyzed and the baseline's settings are carried over automatically."""
    from .analyze import analyze
    from .diff import regress

    bm = _manifest(base_manifest)
    ct = await _read(cand_template, "candidate template", blob_ref=cand_template_blob)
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
    result = regress(await _read(base_template, "baseline template", blob_ref=base_template_blob), bm, ct, cm, plist, rn or {}, visual=visual,
                     acknowledged=_json(acknowledged, "acknowledged", []))
    result["candidate_manifest"] = cm.model_dump(mode="json")
    result["mapping"] = mapping
    return result


from .api_library import router as _library_router  # noqa: E402 - routes are registered after the helpers they use

app.include_router(_library_router)
from .api_fonts import router as _fonts_router  # noqa: E402

app.include_router(_fonts_router)
from .api_shared import router as _shared_router  # noqa: E402

app.include_router(_shared_router)
from .api_requests import router as _requests_router  # noqa: E402

app.include_router(_requests_router)
from .api_store import router as _store_router  # noqa: E402

app.include_router(_store_router)


@app.exception_handler(ValueError)
async def value_error(_, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(zipfile.BadZipFile)
async def bad_zip(_, exc: Exception):
    return JSONResponse(status_code=400, content={"detail": "that file is not a valid Office (.pptx/.xlsx) file"})


@app.get("/", include_in_schema=False)
def root(request: Request):
    # On Vercel the CDN serves public/index.html; this only runs if a request for "/" reaches the function.
    from fastapi.responses import RedirectResponse

    q = request.url.query  # which workspace a link is into
    return RedirectResponse("/index.html" + (f"?{q}" if q else ""), status_code=307)


# Serve the built web UI (local, Azure, containers). On Vercel, public/ is served by the CDN instead.
if hosting.serve_ui():
    from pathlib import Path

    _public = Path(__file__).resolve().parent.parent / "public"
    if _public.exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=_public, html=True), name="ui")
