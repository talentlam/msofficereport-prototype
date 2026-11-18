"""Large-file path for the hosted API (Vercel Blob, private store).

Vercel functions accept ~4.5 MB request bodies, so bigger files go browser -> Blob directly
(client upload), and the API reads them from the store by pathname. Outputs too big to return
inline are written back to the store and streamed to the browser.

Switched on by the BLOB_READ_WRITE_TOKEN environment variable, which Vercel adds when a Blob
store is connected to the project. Without it, everything stays on the direct-upload path.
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
OUTPUT_PATH = re.compile(r"^outputs/[A-Za-z0-9._\-/]{1,200}\.pptx$")


def _token() -> str | None:
    return os.environ.get("BLOB_READ_WRITE_TOKEN") or None


def enabled() -> bool:
    return _token() is not None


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


def handle_upload_event(body: dict) -> dict:
    """Server half of the @vercel/blob/client `upload()` handshake."""
    kind = body.get("type")
    if kind == "blob.generate-client-token":
        pathname = (body.get("payload") or {}).get("pathname", "")
        if not UPLOAD_PATH.match(pathname) or ".." in pathname.split("/"):
            raise ValueError("uploads must be .pptx, .xlsx or .json files under uploads/")
        return {"type": kind, "clientToken": client_token(pathname)}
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


async def store_output(name: str, data: bytes) -> str:
    from vercel import blob

    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)[:80] or "deck"
    res = await blob.put_blob(f"outputs/{safe}.pptx", data, access="private", add_random_suffix=True,
                              content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    return res.pathname


def stream_output(pathname: str):
    from vercel import blob

    if not OUTPUT_PATH.match(pathname) or ".." in pathname.split("/"):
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
