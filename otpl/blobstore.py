"""Large-file path for the hosted API (Vercel Blob, private store).

Vercel functions accept ~4.5 MB request bodies, so bigger files go browser -> Blob directly
(client upload), and the API reads them from the store by pathname. Outputs too big to return
inline are written back to the store and streamed to the browser.

Two ways a store can be connected, both detected from the environment:
- read-write token (older stores): BLOB_READ_WRITE_TOKEN. Browser uploads use client tokens
  signed with it (`client_token`, a port of @vercel/blob's generateClientTokenFromReadWriteToken).
- OIDC (newer stores, no token): BLOB_STORE_ID plus the per-request Vercel OIDC token. Browser
  uploads use presigned URLs: the server asks the Blob API for a signed token and signs the URL
  (`presign`, a port of @vercel/blob's presign / handleUploadPresigned).
Server-side reads/writes go through the `vercel` SDK, which handles both credential kinds.
Without either, everything stays on the direct-upload path.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time

MAX_BLOB_BYTES = int(float(os.environ.get("OTPL_MAX_UPLOAD_MB", "30")) * 1024 * 1024)
ALLOWED_TYPES = [
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/json",
    "application/octet-stream",
]
UPLOAD_PATH = re.compile(r"^uploads/[A-Za-z0-9._\-/]{1,200}\.(pptx|xlsx|json)$")
OUTPUT_PATH = re.compile(r"^outputs/[A-Za-z0-9._\-/]{1,200}\.(pptx|zip)$")


API_URL = os.environ.get("VERCEL_BLOB_API_URL", "https://vercel.com/api/blob")
API_VERSION = "13"


def _token() -> str | None:
    return os.environ.get("BLOB_READ_WRITE_TOKEN") or None


def _store_id() -> str | None:
    return (os.environ.get("BLOB_STORE_ID") or "").strip() or None


def mode() -> str | None:
    """'read_write', 'oidc' or None (no store connected, or OTPL_BLOB=off to leave a connected store unused)."""
    if os.environ.get("OTPL_BLOB", "").strip().lower() in ("off", "0", "false", "no"):
        return None
    if _token():
        return "read_write"
    if _store_id():
        return "oidc"
    return None


def enabled() -> bool:
    return mode() is not None


def client_token(pathname: str, valid_seconds: int = 900) -> str:
    """Port of @vercel/blob's generateClientTokenFromReadWriteToken (HMAC-SHA256 over a base64 JSON payload)."""
    rw = _token()
    if not rw:
        raise RuntimeError("Blob storage is not connected to this deployment")
    parts = rw.split("_")
    store_id = parts[3] if len(parts) > 3 else ""
    if not store_id:
        raise RuntimeError("BLOB_READ_WRITE_TOKEN has an unexpected format")
    payload_obj = {
        "pathname": pathname,
        "allowedContentTypes": ALLOWED_TYPES,
        "maximumSizeInBytes": MAX_BLOB_BYTES,
        "addRandomSuffix": True,
        "validUntil": int((time.time() + valid_seconds) * 1000),
    }
    payload = base64.b64encode(json.dumps(payload_obj, separators=(",", ":")).encode()).decode()
    signature = hmac.new(rw.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"vercel_blob_client_{store_id}_" + base64.b64encode(f"{signature}.{payload}".encode()).decode()


# ------------------------------------------------------------------ presigned uploads (OIDC stores)
_PRESIGN_KEYS = [  # canonical order of @vercel/blob's PRESIGN_CANONICAL_QUERY_KEYS
    "vercel-blob-add-random-suffix", "vercel-blob-allow-overwrite", "vercel-blob-allowed-content-types",
    "vercel-blob-cache-control-max-age", "vercel-blob-callback-token-payload", "vercel-blob-callback-url",
    "vercel-blob-if-match", "vercel-blob-maximum-size-in-bytes", "vercel-blob-ttl-days", "vercel-blob-valid-until",
]


def _b64url_decode(seg: str) -> bytes:
    return base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))


def presign(signed: dict, pathname: str, *, allowed_content_types: list[str] | None = None,
            maximum_size_in_bytes: int | None = None, add_random_suffix: bool | None = None,
            now_ms: int | None = None) -> dict:
    """Port of @vercel/blob's presign() for a single PUT: returns {delegationToken, signature, params}."""
    deleg, key = signed.get("delegationToken"), signed.get("clientSigningToken")
    if not deleg or not key:
        raise ValueError("signed token is missing delegationToken or clientSigningToken")
    scope = json.loads(_b64url_decode(deleg.split(".", 1)[0]))
    if scope.get("pathname") not in (None, "", "*") and scope["pathname"] != pathname:
        raise ValueError("pathname does not match the signed token scope")
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if scope.get("validUntil") is not None and now_ms > scope["validUntil"]:
        raise ValueError("signed token has expired")
    if "put" not in (scope.get("operations") or []):
        raise ValueError("signed token does not allow put")
    entries: list[tuple[str, str]] = []
    if allowed_content_types is not None:
        entries.append(("vercel-blob-allowed-content-types", ",".join(sorted(allowed_content_types))))
    if maximum_size_in_bytes is not None:
        entries.append(("vercel-blob-maximum-size-in-bytes", str(int(maximum_size_in_bytes))))
    if add_random_suffix is not None:
        entries.append(("vercel-blob-add-random-suffix", "true" if add_random_suffix else "false"))
    values = dict(entries)
    lines = ["operation=put", f"pathname={pathname}"] + [f"{k}={values[k]}" for k in _PRESIGN_KEYS if values.get(k)]
    lines.sort(key=lambda x: x.encode())
    mac = hmac.new(key.encode(), "\n".join(lines).encode(), hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(mac).decode().rstrip("=")
    return {"delegationToken": deleg, "signature": signature, "params": values}


async def issue_signed_token(pathname: str, valid_seconds: int = 900) -> dict:
    """Ask the Blob API for a short-lived delegation scoped to one upload (port of issueSignedToken)."""
    import httpx
    from vercel.oidc.aio import get_vercel_oidc_token

    store = _store_id()
    if not store:
        raise RuntimeError("Blob storage is not connected to this deployment")
    oidc = await get_vercel_oidc_token()
    body = {"pathname": pathname, "operations": ["put"], "validUntil": int((time.time() + valid_seconds) * 1000),
            "maximumSizeInBytes": MAX_BLOB_BYTES, "allowedContentTypes": ALLOWED_TYPES}
    async with httpx.AsyncClient(timeout=20) as client:
        res = await client.post(f"{API_URL}/signed-token", json=body, headers={
            "authorization": f"Bearer {oidc}", "x-vercel-blob-store-id": store.removeprefix("store_"),
            "x-api-version": API_VERSION, "x-api-blob-request-id": f"{store}:{int(time.time() * 1000)}"})
    if res.status_code >= 400:
        raise RuntimeError(f"Blob API refused to issue an upload token ({res.status_code}): {res.text[:200]}")
    return res.json()


def _check_upload_path(pathname: str) -> None:
    if not UPLOAD_PATH.match(pathname) or ".." in pathname.split("/"):
        raise ValueError("uploads must be .pptx, .xlsx or .json files under uploads/")


async def handle_upload_event(body: dict) -> dict:
    """Server half of the browser upload handshake: `upload()` (token stores) or `uploadPresigned()` (OIDC stores)."""
    kind = body.get("type")
    pathname = (body.get("payload") or {}).get("pathname", "")
    if kind == "blob.generate-client-token":
        _check_upload_path(pathname)
        return {"type": kind, "clientToken": client_token(pathname)}
    if kind == "blob.generate-presigned-url":
        _check_upload_path(pathname)
        signed = await issue_signed_token(pathname)
        return {"type": kind, "presignedUrlPayload": presign(
            signed, pathname, allowed_content_types=ALLOWED_TYPES, maximum_size_in_bytes=MAX_BLOB_BYTES, add_random_suffix=True)}
    if kind == "blob.upload-completed":  # no callback URL is requested, so this is not expected
        return {"type": kind, "response": "ok"}
    raise ValueError(f"unknown upload event '{kind}'")


def _pathname(ref: str) -> str:
    """Accept a pathname, or a URL into the store, and return the pathname."""
    if "://" in ref:
        m = re.match(r"^https://[a-z0-9]+\.(?:private|public)\.blob\.vercel-storage\.com/(.+)$", ref)
        if not m:
            raise ValueError("blob reference must point at this deployment's Blob store")
        ref = m.group(1)
    return ref


async def read_upload(ref: str) -> bytes:
    from vercel import blob

    path = _pathname(ref)
    if not path.startswith("uploads/") or ".." in path.split("/"):
        raise ValueError("blob reference must be an upload made through /api/blob/upload")
    res = await blob.get_blob(path, access="private")
    if len(res.body) > MAX_BLOB_BYTES:
        raise ValueError(f"file is larger than {MAX_BLOB_BYTES // 1024 // 1024} MB")
    return res.body


async def store_output(name: str, data: bytes, ext: str = "pptx") -> str:
    from vercel import blob

    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:80] or "deck"
    ctype = {"zip": "application/zip", "pdf": "application/pdf"}.get(ext, "application/vnd.openxmlformats-officedocument.presentationml.presentation")
    res = await blob.put_blob(f"outputs/{safe}.{ext}", data, access="private", add_random_suffix=True, content_type=ctype)
    return res.pathname


TEMPLATE_PATH = re.compile(r"^templates/[0-9a-f]{64}\.pptx$")


def stream_output(pathname: str):
    """A rendered output, or a library template file (streamed where it is stored, never copied)."""
    from vercel import blob

    if not (OUTPUT_PATH.match(pathname) or TEMPLATE_PATH.match(pathname)) or ".." in pathname.split("/"):
        raise ValueError("not a rendered output")
    return blob.stream_blob(pathname, access="private")


async def cleanup(max_age_hours: float = 24) -> int:
    """Delete uploads and outputs older than max_age_hours (run daily by a Vercel cron)."""
    from vercel import blob

    cutoff = time.time() - max_age_hours * 3600
    old = []
    for prefix in ("uploads/", "outputs/"):
        async for item in blob.query_blobs(prefix=prefix):
            uploaded = getattr(item, "uploaded_at", None)
            ts = uploaded.timestamp() if hasattr(uploaded, "timestamp") else None
            if ts is not None and ts < cutoff:
                old.append(item.pathname)
    for i in range(0, len(old), 100):
        await blob.delete_blob(old[i:i + 100])
    return len(old)
