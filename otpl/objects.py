"""Durable file storage for the template library: content-addressed objects.

Template files are stored once under their SHA-256 (`templates/<sha>.pptx`), so versions that only change
the manifest share one file, and re-uploading an identical deck costs nothing.

- Hosted: the connected Vercel Blob store (private). The `templates/` prefix is outside `uploads/` and
  `outputs/`, so the 24-hour cleanup cron never deletes it.
- Local / tests: a directory (OTPL_OBJECTS_DIR, default .otpl/objects).
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from . import blobstore

_KEY = re.compile(r"^(templates|payloads)/[0-9a-f]{64}\.(pptx|json)$")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def template_key(sha: str) -> str:
    return f"templates/{sha}.pptx"


def _check(key: str) -> None:
    if not _KEY.match(key):
        raise ValueError(f"invalid object key '{key}'")


class LocalObjects:
    kind = "local"

    def __init__(self, root: str | os.PathLike | None = None):
        self.root = Path(root or os.environ.get("OTPL_OBJECTS_DIR", ".otpl/objects"))

    async def put(self, key: str, data: bytes, content_type: str = "") -> None:
        _check(key)
        p = self.root / key
        if p.exists():
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    async def get(self, key: str) -> bytes:
        _check(key)
        p = self.root / key
        if not p.exists():
            raise KeyError(key)
        return p.read_bytes()


class BlobObjects:
    kind = "vercel-blob"

    async def put(self, key: str, data: bytes, content_type: str = "") -> None:
        from vercel import blob

        _check(key)
        # Content-addressed: same key = same bytes, so overwriting is harmless and avoids a HEAD round trip.
        await blob.put_blob(key, data, access="private", add_random_suffix=False, allow_overwrite=True,
                            content_type=content_type or None)

    async def get(self, key: str) -> bytes:
        from vercel import blob

        _check(key)
        try:
            res = await blob.get_blob(key, access="private")
        except Exception as exc:  # noqa: BLE001 - the SDK raises its own not-found errors
            raise KeyError(key) from exc
        return res.body


def default_objects():
    """Blob store when one is connected (hosted), else a local directory. None when hosted without a store."""
    if blobstore.enabled():
        return BlobObjects()
    from .hosting import durable_disk

    if not durable_disk():
        return None  # a function's disk is ephemeral: never pretend to persist there
    return LocalObjects()
