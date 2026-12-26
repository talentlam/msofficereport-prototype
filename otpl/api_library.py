"""Template library endpoints: saved templates, versions, golden payloads, the regression gate, channels,
client pins and pinned renders. State lives in Postgres (or SQLite locally) + the object store; see library.py.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .library import Conflict, Library, NotFound, default_library

router = APIRouter(prefix="/api/templates", tags=["template library"])


def lib() -> Library:
    L = default_library()
    if L is None:
        raise HTTPException(503, "the template library isn't configured on this deployment: connect a Postgres database "
                                 "(DATABASE_URL) and a Vercel Blob store. Locally it uses SQLite under .otpl/.")
    return L


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


async def _acall(coro):
    try:
        return await coro
    except NotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


def _key():
    from .api import require_key

    return Depends(require_key)


# ------------------------------------------------------------------ templates and versions
@router.get("")
def list_templates(L: Library = Depends(lib)):
    """All saved templates with their latest version and channels."""
    return L.list_templates()


@router.post("", dependencies=[_key()], status_code=201)
async def create_template(name: str = Form(...), template: UploadFile | None = File(None), template_blob: str = Form(""),
                          slug: str = Form(""), manifest: str = Form(""), note: str = Form(""), L: Library = Depends(lib)):
    """Save a template: the .pptx (or a Blob upload) plus, optionally, the manifest you configured. Creates draft v1."""
    from .api import _manifest, _read

    data = await _read(template, "template", blob_ref=template_blob)
    m = _manifest(manifest).model_dump(mode="json") if manifest else None
    return await _acall(L.create_template(name, data, m, slug or None, note))


@router.get("/{slug}")
def get_template(slug: str, L: Library = Depends(lib)):
    """Versions (newest first), channels, client pins and golden payload names."""
    return _call(L.get_template, slug)


@router.post("/{slug}/versions", dependencies=[_key()], status_code=201)
async def new_draft(slug: str, base_version: Optional[int] = Form(None), template: UploadFile | None = File(None),
                    template_blob: str = Form(""), manifest: str = Form(""), note: str = Form(""), L: Library = Depends(lib)):
    """Start a draft from `base_version` (default: latest). With a new .pptx, slots are re-matched and their settings
    carried over; renamed shapes become migrations. `mapping` in the response shows matched / renamed / new / missing."""
    from .api import _manifest, _read

    data = await _read(template, "template", required=False, blob_ref=template_blob) if (template or template_blob) else None
    m = _manifest(manifest).model_dump(mode="json") if manifest else None
    return await _acall(L.new_draft(slug, base_version, data, m, note))


@router.get("/{slug}/versions/{version}")
def get_version(slug: str, version: int, L: Library = Depends(lib)):
    """Manifest, migrations, compatibility vs the parent, last regression (and whether it's stale), edit log."""
    return _call(L.get_version, slug, version)


@router.get("/{slug}/versions/{version}/file")
async def version_file(slug: str, version: int, L: Library = Depends(lib)):
    """The version's .pptx (large files are streamed through the Blob store)."""
    from . import api, blobstore

    name = f"{slug}-v{version}.pptx"
    if getattr(L.objects, "kind", "") == "vercel-blob":
        # already in the store: stream it from there (one read), never copy it to outputs/ first
        from fastapi.responses import RedirectResponse

        from .objects import template_key

        sha = _call(L.get_version, slug, version)["template_sha"]
        return RedirectResponse(f"/api/blob/download?pathname={template_key(sha)}&name={name}", status_code=303)
    data = await _acall(L.template_bytes(slug, version))
    if api.LIMITED and len(data) > api.MAX_INLINE_OUTPUT:
        from fastapi.responses import RedirectResponse

        return RedirectResponse("/api/blob/download?pathname=" + await blobstore.store_output(f"{slug}-v{version}", data), status_code=303)
    return Response(data, media_type=api.PPTX_MIME, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/{slug}/versions/{version}/contract")
def version_contract(slug: str, version: int, L: Library = Depends(lib)):
    from .contract import contract_schema, contract_summary
    from .models import Manifest

    m = Manifest.model_validate(_call(L.get_version, slug, version)["manifest"])
    return {"schema": contract_schema(m), "summary": contract_summary(m)}


class ManifestPut(BaseModel):
    manifest: dict


@router.put("/{slug}/versions/{version}/manifest", dependencies=[_key()])
def put_manifest(slug: str, version: int, body: ManifestPut, L: Library = Depends(lib)):
    """Replace a draft's whole manifest (agents may prefer this; the UI sends ops)."""
    return _call(L.put_manifest, slug, version, body.manifest)


class OpsBody(BaseModel):
    ops: list[dict] = Field(description="See otpl/manifest_ops.py: set, unset, add_rule, remove_rule, set_merge, set_style, remove_style, set_slide, rename_slot")


@router.post("/{slug}/versions/{version}/ops", dependencies=[_key()])
def apply_ops(slug: str, version: int, body: OpsBody, L: Library = Depends(lib)):
    """Apply small edits to a draft (all or nothing). Returns the updated version with its new compatibility class."""
    return _call(L.apply_ops, slug, version, body.ops)


@router.delete("/{slug}/versions/{version}", dependencies=[_key()], status_code=204)
def delete_draft(slug: str, version: int, L: Library = Depends(lib)):
    _call(L.delete_draft, slug, version)


# ------------------------------------------------------------------ regression gate and publishing
class RegressBody(BaseModel):
    acknowledged: list[dict] = Field(default_factory=list, description="Layout changes you accept: [{kind, slot}]")


@router.post("/{slug}/versions/{version}/regress", dependencies=[_key()])
async def regress(slug: str, version: int, body: RegressBody | None = None, L: Library = Depends(lib)):
    """Render this version and its parent against every golden payload: contract, validation, layout and
    Open XML validity. The verdict (pass / review / fail) gates publishing."""
    return await _acall(L.regress(slug, version, (body or RegressBody()).acknowledged))


class PublishBody(BaseModel):
    approve_review: bool = False
    channel: str = "published"


@router.post("/{slug}/versions/{version}/publish", dependencies=[_key()])
def publish(slug: str, version: int, body: PublishBody | None = None, L: Library = Depends(lib)):
    """Freeze the draft and point a channel at it. Needs a regression run on exactly this state:
    'pass', or 'review' with approve_review=true. 'fail' always blocks."""
    b = body or PublishBody()
    return _call(L.publish, slug, version, b.approve_review, b.channel)


class ChannelBody(BaseModel):
    version: int


@router.put("/{slug}/channels/{name}", dependencies=[_key()])
def set_channel(slug: str, name: str, body: ChannelBody, L: Library = Depends(lib)):
    """Point a channel at a published version (canary rollout, or rollback)."""
    return _call(L.set_channel, slug, name, body.version)


class ClientBody(BaseModel):
    channel: Optional[str] = None
    version: Optional[int] = None


@router.put("/{slug}/clients/{client_key}", dependencies=[_key()])
def set_client(slug: str, client_key: str, body: ClientBody, L: Library = Depends(lib)):
    """Make a client follow a channel, or pin it to one published version."""
    return _call(L.set_client, slug, client_key, body.channel, body.version)


@router.delete("/{slug}/clients/{client_key}", dependencies=[_key()], status_code=204)
def delete_client(slug: str, client_key: str, L: Library = Depends(lib)):
    _call(L.delete_client, slug, client_key)


# ------------------------------------------------------------------ golden payloads
@router.get("/{slug}/golden/{name}")
def get_golden(slug: str, name: str, L: Library = Depends(lib)):
    return _call(L.get_golden, slug, name)


class GoldenBody(BaseModel):
    payload: dict


@router.put("/{slug}/golden/{name}", dependencies=[_key()])
def put_golden(slug: str, name: str, body: GoldenBody, L: Library = Depends(lib)):
    """Save (or replace) a golden payload: real or edge-case data every new version is regression-tested against."""
    return _call(L.put_golden, slug, name, body.payload)


@router.delete("/{slug}/golden/{name}", dependencies=[_key()], status_code=204)
def delete_golden(slug: str, name: str, L: Library = Depends(lib)):
    _call(L.delete_golden, slug, name)


# ------------------------------------------------------------------ renders
class RenderBody(BaseModel):
    payload: dict
    version: Optional[int] = Field(None, description="Pin an exact version (drafts allowed, for previews)")
    channel: Optional[str] = Field(None, description="Default 'published'")
    client: Optional[str] = Field(None, description="Use this client's pin (channel or version)")
    on: Optional[str] = Field(None, description="The day the deck goes out (ISO date): decides which version of the shared pages is used. Default today")
    save_golden: Optional[str] = Field(None, description="Also save this payload as a golden payload under this name")


@router.post("/{slug}/render", dependencies=[_key()])
async def render(slug: str, body: RenderBody, format: str = Query("json", pattern="^(json|pptx)$"),
                 preview: bool = Query(True), L: Library = Depends(lib)):
    """Render with a stored version: explicit version > client pin > channel. Recorded in the render history."""
    from .api import render_response

    data, rep, version, how = await _acall(L.render(slug, body.payload, version=body.version, channel=body.channel,
                                                    client=body.client, save_golden=body.save_golden, on=body.on))
    out: Any = await render_response(data, rep, f"{slug}-v{version}", format, preview)
    if isinstance(out, dict):
        out.update({"version": version, "resolved_by": how})
    else:
        out.headers["X-Template-Version"] = str(version)
    return out


@router.get("/{slug}/renders")
def list_renders(slug: str, limit: int = Query(50, ge=1, le=500), L: Library = Depends(lib)):
    return _call(L.list_renders, slug, limit)
