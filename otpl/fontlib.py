"""Your own fonts: upload them once in the app (Setup → Fonts) and every place a deck is laid out uses them.

- the overflow estimator (fonts.py) measures with them: uploaded files are synced into a local folder that is
  registered with fonts.add_font_dir (on Vercel: /tmp, refreshed at most every SYNC_SECONDS);
- a local LibreOffice gets that folder through FONTCONFIG_FILE (qa.to_pdf);
- a Gotenberg service downloads them when it starts: GET /api/fonts/list.txt (basic auth with the Gotenberg
  credentials) lists one font file per line (see docs/rendering.md for the start command);
- the browser preview loads them as web fonts from GET /api/fonts/{id}/file.

Storage: the Vercel Blob store under `fonts/` when one is connected, else a local folder (OTPL_FONT_STORE, default
.otpl/fonts). Each font's name and style are kept in its file name. On Blob, `fonts/index.json` also lists them:
reading it is a cheap "simple operation", while listing the folder is a billed "advanced operation" (2,000 a month
on Hobby), so the folder is listed only when a font is added or removed (or the index is missing).
Every reader (font files, the Setup list, the renderer's list, the sync before a layout) shares one cached list
per instance (`listed`). Orchestration only: the engine never imports this.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import tempfile
import time
from pathlib import Path

from PIL import ImageFont

from . import blobstore, fonts

MAX_FONT_BYTES = 40 * 1024 * 1024
# How often an instance re-lists the uploaded fonts. Each list is a billed Blob "advanced operation", so keep it
# rare: adding or removing a font refreshes the instance that did it at once; others catch up within this time.
SYNC_SECONDS = float(os.environ.get("OTPL_FONT_SYNC_SECONDS", "900"))
_NAME = re.compile(r"^(?:fonts/)?([0-9a-f]{16})\.([A-Za-z0-9_-]+)\.(ttf|otf)$")


def inspect_font(data: bytes, filename: str = "") -> dict:
    """Family, style and kind of a font file; ValueError for anything that isn't a usable .ttf/.otf."""
    if len(data) > MAX_FONT_BYTES:
        raise ValueError(f"font files are limited to {MAX_FONT_BYTES // 1048576} MB")
    head = data[:4]
    if head in (b"wOFF", b"wOF2"):
        raise ValueError(f"{filename or 'this file'} is a web font (WOFF): upload the .ttf or .otf file instead")
    if head == b"ttcf":
        raise ValueError(f"{filename or 'this file'} is a font collection (.ttc): upload the individual .ttf files")
    if head not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        raise ValueError(f"{filename or 'this file'} isn't a TrueType or OpenType font (.ttf / .otf)")
    try:
        family, style = ImageFont.truetype(io.BytesIO(data), 10).getname()
    except OSError as exc:
        raise ValueError(f"{filename or 'this file'} couldn't be read as a font: {exc}") from exc
    s = (style or "Regular").lower()
    return {"family": family, "style": style or "Regular", "bold": "bold" in s or "black" in s or "heavy" in s,
            "italic": "italic" in s or "oblique" in s, "ext": "otf" if head == b"OTTO" else "ttf"}


def _encode(meta: dict) -> str:
    raw = json.dumps({"f": meta["family"], "s": meta["style"], "n": meta.get("filename", ""), "z": meta["size"]},
                     separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode(name: str) -> dict | None:
    m = _NAME.match(name)
    if not m:
        return None
    fid, enc, ext = m.groups()
    try:
        d = json.loads(base64.urlsafe_b64decode(enc + "=" * (-len(enc) % 4)))
    except ValueError:
        return None
    s = str(d.get("s", "Regular")).lower()
    return {"id": fid, "family": d.get("f", ""), "style": d.get("s", "Regular"), "filename": d.get("n", ""),
            "size": d.get("z", 0), "ext": ext, "bold": "bold" in s or "black" in s or "heavy" in s,
            "italic": "italic" in s or "oblique" in s, "key": f"{fid}.{enc}.{ext}"}


def safe_filename(meta: dict) -> str:
    """A plain file name for the font (no spaces or slashes), used in the Gotenberg download list."""
    base = re.sub(r"[^A-Za-z0-9]+", "-", f"{meta['family']}-{meta['style']}").strip("-") or "font"
    return f"{base}-{meta['id'][:6]}.{meta['ext']}"


class LocalFonts:
    kind = "local"

    def __init__(self, root: str | os.PathLike | None = None):
        self.root = Path(root or os.environ.get("OTPL_FONT_STORE", ".otpl/fonts"))

    async def list(self) -> list[dict]:
        if not self.root.exists():
            return []
        return [m for m in (_decode(p.name) for p in sorted(self.root.iterdir())) if m]

    async def put(self, key: str, data: bytes) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / key).write_bytes(data)

    async def read(self, meta: dict) -> bytes:
        return (self.root / meta["key"]).read_bytes()

    async def remove(self, meta: dict) -> None:
        (self.root / meta["key"]).unlink(missing_ok=True)


INDEX = "fonts/index.json"


class BlobFonts:
    kind = "vercel-blob"

    async def list(self) -> list[dict]:
        """The fonts, from the index file (one simple operation). Rebuilt from the folder only if it's missing."""
        from vercel import blob

        try:
            res = await blob.get_blob(INDEX, access="private")
        except blob.BlobNotFoundError:
            return await self.reindex()
        try:
            keys = json.loads(res.body)
        except ValueError:
            return await self.reindex()
        return _sorted(m for m in (_decode(k) for k in keys if isinstance(k, str)) if m)

    async def reindex(self) -> list[dict]:
        """List the folder (an advanced operation) and rewrite the index (another). Only after a change."""
        from vercel import blob

        out = []
        async for item in blob.query_blobs(prefix="fonts/"):
            m = _decode(item.pathname)
            if m:
                out.append(m)
        out = _sorted(out)
        await blob.put_blob(INDEX, json.dumps([m["key"] for m in out]).encode(), access="private",
                            allow_overwrite=True, content_type="application/json")
        return out

    async def put(self, key: str, data: bytes) -> None:
        from vercel import blob

        await blob.put_blob(f"fonts/{key}", data, access="private", allow_overwrite=True,
                            content_type="font/otf" if key.endswith(".otf") else "font/ttf")

    async def read(self, meta: dict) -> bytes:
        from vercel import blob

        return (await blob.get_blob(f"fonts/{meta['key']}", access="private")).body

    async def remove(self, meta: dict) -> None:
        from vercel import blob

        await blob.delete_blob([f"fonts/{meta['key']}"])


def _sorted(rows) -> list[dict]:
    return sorted(rows, key=lambda m: (m["family"].lower(), m["style"]))


def default_store():
    """Blob store when connected (hosted), else a local folder. None when hosted without a store."""
    if blobstore.enabled():
        return BlobFonts()
    from .hosting import durable_disk

    if not durable_disk():
        return None
    return LocalFonts()


# ------------------------------------------------------------------ one cached list per instance
_listed: dict = {"at": float("-inf"), "rows": None}
# A font id not in the cached list may have been added on another instance: look again, but at most this often,
# so requests for unknown ids can't drive up Blob operations.
MISS_RECHECK_SECONDS = 60.0


async def listed(store, max_age: float | None = None) -> list[dict]:
    """The uploaded fonts, re-read from the store at most every `max_age` seconds (default SYNC_SECONDS).
    A local folder is always read directly: it costs nothing."""
    if not isinstance(store, BlobFonts):
        return await store.list()
    age = SYNC_SECONDS if max_age is None else max_age
    if _listed["rows"] is None or time.monotonic() - _listed["at"] >= age:
        _remember(await store.list())
    return _listed["rows"]


def _remember(rows: list[dict]) -> None:
    _listed.update(at=time.monotonic(), rows=rows)


def _changed(rows: list[dict] | None = None) -> None:
    """After an add or remove on this instance: refresh the cache and the local copies right away."""
    if rows is None:
        _listed.update(at=float("-inf"), rows=None)
    else:
        _remember(rows)
    _synced["at"] = 0.0


async def add(store, data: bytes, filename: str = "") -> dict:
    info = inspect_font(data, filename)
    fid = hashlib.sha256(data).hexdigest()[:16]
    for m in await store.list():
        if m["id"] == fid:
            return {**m, "duplicate": True}
    meta = {**info, "id": fid, "filename": os.path.basename(filename or "")[:80], "size": len(data)}
    key = f"{fid}.{_encode(meta)}.{info['ext']}"
    await store.put(key, data)
    _changed(await store.reindex() if isinstance(store, BlobFonts) else None)
    return {**(_decode(key) or {}), "duplicate": False}


async def find(store, fid: str) -> dict:
    rows = await listed(store)
    if not any(m["id"] == fid for m in rows) and isinstance(store, BlobFonts):
        rows = await listed(store, MISS_RECHECK_SECONDS)
    for m in rows:
        if m["id"] == fid:
            return m
    raise KeyError(fid)


async def remove(store, fid: str) -> dict:
    m = next((r for r in await store.list() if r["id"] == fid), None)
    if m is None:
        raise KeyError(fid)
    await store.remove(m)
    _changed(await store.reindex() if isinstance(store, BlobFonts) else None)
    return m


# ------------------------------------------------------------------ local copies for measurement and LibreOffice
_synced = {"at": 0.0}


def local_dir() -> Path:
    return Path(os.environ.get("OTPL_FONT_CACHE") or Path(tempfile.gettempdir()) / "otpl-fonts")


async def sync(force: bool = False) -> Path | None:
    """Make the uploaded fonts available to the estimator and a local LibreOffice. Cheap when nothing changed."""
    store = default_store()
    if store is None:
        return None
    if isinstance(store, LocalFonts):  # already on disk: measure straight from the store folder
        if store.root.exists():
            fonts.add_font_dir(store.root)
        return store.root
    if not force and time.monotonic() - _synced["at"] < SYNC_SECONDS:
        return local_dir()
    d = local_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        wanted = {m["key"]: m for m in await listed(store, 0 if force else None)}
    except Exception:  # noqa: BLE001 - never fail a render because the font list is unreachable
        return d
    have = {p.name for p in d.iterdir()}
    for key, m in wanted.items():
        if key not in have:
            try:
                (d / key).write_bytes(await store.read(m))
            except Exception:  # noqa: BLE001
                continue
    for name in have - set(wanted):
        (d / name).unlink(missing_ok=True)
    fonts.add_font_dir(d)
    _synced["at"] = time.monotonic()
    return d
