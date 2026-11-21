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
        seen["n"] = len(pptx)
        return b"%PDF-1.7 fake"
    monkeypatch.setattr(preview, "_gotenberg_pdf", fake)
    assert preview.renderer() == "gotenberg" and preview.gotenberg_url() == "https://render.example.com"
    r = TestClient(app).post("/api/preview/pdf", files={"file": ("t.pptx", T)}).json()
    assert base64.b64decode(r["pdf_b64"]).startswith(b"%PDF") and r["renderer"] == "gotenberg" and seen["n"] == len(T)


@pytest.mark.soffice
@pytest.mark.skipif(not soffice(), reason="LibreOffice not installed")
def test_local_libreoffice_pdf(monkeypatch):
    monkeypatch.delenv("OTPL_GOTENBERG_URL", raising=False)
    r = TestClient(app).post("/api/preview/pdf", files={"file": ("t.pptx", T)})
    assert r.status_code == 200 and r.json()["renderer"] == "libreoffice"
    pdf = base64.b64decode(r.json()["pdf_b64"])
    import pypdfium2 as pdfium

    assert pdf.startswith(b"%PDF") and len(pdfium.PdfDocument(pdf)) == 10  # one page per template slide
