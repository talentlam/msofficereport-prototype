"""High-fidelity previews: LibreOffice lays the deck out as PDF for pdf.js; without a renderer the API says so."""
import base64

import pytest
from fastapi.testclient import TestClient

from otpl import preview
from otpl.api import app
from otpl.qa import soffice
from otpl.sample import build_template

T = build_template("v1")


def test_no_renderer_is_503(monkeypatch):
    monkeypatch.delenv("OTPL_GOTENBERG_URL", raising=False)
    monkeypatch.setattr(preview, "soffice", lambda: None)
    assert preview.renderer() is None
    r = TestClient(app).post("/api/preview/pdf", files={"file": ("t.pptx", T)})
    assert r.status_code == 503


def test_gotenberg_is_preferred_when_configured(monkeypatch):
    monkeypatch.setenv("OTPL_GOTENBERG_URL", "https://render.example.com/")
    seen = {}

    def fake(pptx, timeout=90):
        seen["deck"] = pptx
        return b"%PDF-1.7 fake"
    monkeypatch.setattr(preview, "_gotenberg_pdf", fake)
    assert preview.renderer() == "gotenberg" and preview.gotenberg_url() == "https://render.example.com"
    r = TestClient(app).post("/api/preview/pdf", files={"file": ("t.pptx", T)}).json()
    assert base64.b64decode(r["pdf_b64"]).startswith(b"%PDF") and r["renderer"] == "gotenberg"
    # Gotenberg gets a copy with PowerPoint's automatic chart choices written out; the API says what was filled in
    from pptx import Presentation
    import io

    assert len(Presentation(io.BytesIO(seen["deck"])).slides) == len(Presentation(io.BytesIO(T)).slides)
    assert set(r["fidelity"]) == {"filled", "risks"}


@pytest.mark.soffice
@pytest.mark.skipif(not soffice(), reason="LibreOffice not installed")
def test_local_libreoffice_pdf(monkeypatch):
    monkeypatch.delenv("OTPL_GOTENBERG_URL", raising=False)
    r = TestClient(app).post("/api/preview/pdf", files={"file": ("t.pptx", T)})
    assert r.status_code == 200 and r.json()["renderer"] == "libreoffice"
    pdf = base64.b64decode(r.json()["pdf_b64"])
    import pypdfium2 as pdfium

    assert pdf.startswith(b"%PDF") and len(pdfium.PdfDocument(pdf)) == 10  # one page per template slide


def test_gotenberg_basic_auth_and_check(monkeypatch):
    """A real HTTP round trip: the request carries Gotenberg basic auth, and /api/preview/check reports ok."""
    import http.server
    import threading

    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen["auth"] = self.headers.get("Authorization")
            seen["path"] = self.path
            self.rfile.read(int(self.headers["Content-Length"]))
            ok = seen["auth"] == "Basic " + base64.b64encode(b"otpl:s3cret").decode()
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(b"%PDF-1.7 fake" if ok else b"unauthorized")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("OTPL_GOTENBERG_URL", f"http://127.0.0.1:{srv.server_port}")
        monkeypatch.setenv("OTPL_GOTENBERG_USER", "otpl")
        monkeypatch.setenv("OTPL_GOTENBERG_PASSWORD", "s3cret")
        r = TestClient(app).get("/api/preview/check").json()
        assert r["ok"] and r["renderer"] == "gotenberg" and r["auth"]
        assert seen["path"] == "/forms/libreoffice/convert"
        monkeypatch.setenv("OTPL_GOTENBERG_PASSWORD", "wrong")
        r = TestClient(app).get("/api/preview/check").json()
        assert not r["ok"] and "401" in r["error"]
    finally:
        srv.shutdown()
