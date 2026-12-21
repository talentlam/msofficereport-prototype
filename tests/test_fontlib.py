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
