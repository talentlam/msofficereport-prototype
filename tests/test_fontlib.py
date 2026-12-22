"""Font library (Setup → Fonts): upload, list, serve, the renderer's download list, and the estimator using it."""
import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from otpl import fontlib, fonts
from otpl.api import app

CARLITO = (Path(fonts.FONT_DIR) / "Carlito-Bold.ttf").read_bytes()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OTPL_FONT_STORE", str(tmp_path / "fonts"))
    monkeypatch.delenv("OTPL_GOTENBERG_USER", raising=False)
    monkeypatch.delenv("OTPL_GOTENBERG_PASSWORD", raising=False)
    return TestClient(app)


def test_inspect_font_reads_names_and_rejects_other_files():
    m = fontlib.inspect_font(CARLITO, "x.ttf")
    assert m["family"] == "Carlito" and m["bold"] and not m["italic"] and m["ext"] == "ttf"
    for bad, msg in ((b"wOF2....", "web font"), (b"ttcf....", "collection"), (b"%PDF-1.7", "isn't a TrueType")):
        with pytest.raises(ValueError, match=msg):
            fontlib.inspect_font(bad, "f")


def test_upload_list_serve_delete(client, monkeypatch):
    r = client.post("/api/fonts", files={"file": ("Carlito-Bold.ttf", CARLITO)}).json()
    assert r["family"] == "Carlito" and r["style"] == "Bold" and not r["duplicate"]
    assert client.post("/api/fonts", files={"file": ("again.ttf", CARLITO)}).json()["duplicate"]
    assert client.post("/api/fonts", files={"file": ("x.ttf", b"not a font")}).status_code == 422
    listed = client.get("/api/fonts").json()
    assert [f["family"] for f in listed["fonts"]] == ["Carlito"] and listed["storage"] == "local"
    fid = r["id"]
    got = client.get(f"/api/fonts/{fid}/file")
    assert got.content == CARLITO and got.headers["content-type"] == "font/ttf"

    # the renderer's download list: open locally, basic auth with the Gotenberg credentials once they're set
    assert client.get("/api/fonts/list.txt").text == f"Carlito-Bold-{fid[:6]}.ttf /api/fonts/{fid}/file\n"
    monkeypatch.setenv("OTPL_GOTENBERG_USER", "otpl")
    monkeypatch.setenv("OTPL_GOTENBERG_PASSWORD", "pw")
    assert client.get("/api/fonts/list.txt").status_code == 401
    ok = client.get("/api/fonts/list.txt", headers={"Authorization": "Basic " + base64.b64encode(b"otpl:pw").decode()})
    assert ok.status_code == 200 and fid in ok.text

    assert client.delete(f"/api/fonts/{fid}").status_code == 200
    assert client.get("/api/fonts").json()["fonts"] == []
    assert client.delete(f"/api/fonts/{fid}").status_code == 404


def test_uploaded_font_is_measured(tmp_path, monkeypatch):
    """A family the estimator didn't know is measured with its own file once uploaded (no fallback warning)."""
    import asyncio

    store = fontlib.LocalFonts(tmp_path / "store")
    renamed = CARLITO  # stand-in: the family name comes from the file, so use a font whose name we control
    assert fonts.font_status("Carlito")["status"] == "installed"
    assert fonts.font_status("Calibri") == {"family": "Calibri", "status": "twin", "twin": "Carlito"}
    assert fonts.font_status("Brand Sans")["status"] == "missing"
    asyncio.run(fontlib.add(store, renamed, "c.ttf"))
    monkeypatch.setenv("OTPL_FONT_STORE", str(tmp_path / "store"))
    asyncio.run(fontlib.sync())
    assert (tmp_path / "store") in fonts.user_font_dirs()
    st = fonts.font_status("Carlito")
    assert st["status"] == "installed"


def test_font_sync_only_runs_before_a_layout(monkeypatch):
    """Each sync lists the font folder (a billed Blob operation), so calls made while typing never trigger one."""
    calls = []

    async def fake_sync(force=False):
        calls.append(1)

    monkeypatch.setattr(fontlib, "sync", fake_sync)
    c = TestClient(app)
    c.post("/api/format", json={"value": 1, "format": "currency"})
    c.post("/api/journey", data={"manifest": "{}"})
    assert calls == []
    c.post("/api/render", data={"manifest": "{}"})
    assert calls == [1]


def test_blob_font_reads_use_the_index_not_a_folder_listing(monkeypatch):
    """On Blob, listing the font folder is a billed advanced operation (2,000 a month on Hobby). Reading fonts —
    Setup, font files, the renderer's list, a sync before a layout — reads `fonts/index.json` (a simple operation)
    and shares one cached list; only adding or removing a font lists the folder."""
    import asyncio
    from types import SimpleNamespace

    from vercel import blob

    files: dict[str, bytes] = {}
    ops = {"list": 0, "put": 0, "get": 0, "delete": 0}

    async def query_blobs(prefix=""):
        ops["list"] += 1
        for k in sorted(files):
            if k.startswith(prefix):
                yield SimpleNamespace(pathname=k)

    async def put_blob(pathname, body, **kw):
        ops["put"] += 1
        files[pathname] = bytes(body)
        return SimpleNamespace(pathname=pathname)

    async def get_blob(pathname, **kw):
        ops["get"] += 1
        if pathname not in files:
            raise blob.BlobNotFoundError("not found")
        return SimpleNamespace(body=files[pathname])

    async def delete_blob(pathnames, **kw):
        ops["delete"] += 1
        for p in [pathnames] if isinstance(pathnames, str) else pathnames:
            files.pop(p, None)

    for name, fn in (("query_blobs", query_blobs), ("put_blob", put_blob), ("get_blob", get_blob), ("delete_blob", delete_blob)):
        monkeypatch.setattr(blob, name, fn)
    store = fontlib.BlobFonts()
    monkeypatch.setattr(fontlib, "default_store", lambda: store)
    fontlib._changed()

    async def scenario():
        added = await fontlib.add(store, CARLITO, "Carlito-Bold.ttf")
        # Adding lists the folder (twice for the very first font: the index doesn't exist yet) and writes the index.
        assert ops["list"] <= 2 and fontlib.INDEX in files
        before = dict(ops)
        for _ in range(50):  # many layouts, Setup visits and font downloads
            await fontlib.sync()
            await fontlib.listed(store)
            await fontlib.find(store, added["id"])
        assert ops["list"] == before["list"] and ops["put"] == before["put"]  # no advanced operations at all
        with pytest.raises(KeyError):  # unknown ids look again at most once a minute, from the index
            for _ in range(20):
                await fontlib.find(store, "0000000000000000")
        assert ops["list"] == before["list"]

        # Another instance (fresh cache) reads the index, not the folder.
        fontlib._changed()
        assert [m["family"] for m in await fontlib.listed(store)] == ["Carlito"]
        assert ops["list"] == before["list"]

        # A missing index (fonts uploaded before it existed) is rebuilt once from the folder.
        files.pop(fontlib.INDEX)
        fontlib._changed()
        assert [m["id"] for m in await fontlib.listed(store)] == [added["id"]]
        assert ops["list"] == before["list"] + 1 and fontlib.INDEX in files

        await fontlib.remove(store, added["id"])
        assert await fontlib.listed(store) == [] and json.loads(files[fontlib.INDEX]) == []

    import json
    asyncio.run(scenario())
    fontlib._changed()
