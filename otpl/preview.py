"""High-fidelity slide previews: lay the deck out with LibreOffice and hand the browser a PDF to draw (pdf.js).

LibreOffice is the open-source engine closest to PowerPoint's layout; it doesn't fit in a Vercel function, so it runs
either here (a local `soffice`, as in development and CI) or as a small separate service: Gotenberg
(https://gotenberg.dev, MIT, a Docker image wrapping LibreOffice), reached through OTPL_GOTENBERG_URL. Without
either, the UI falls back to drawing the .pptx in the browser (PptxViewJS), which is approximate.
"""
from __future__ import annotations

import os
import urllib.request
import uuid

from .qa import soffice
from .qa import to_pdf as _local_pdf


def gotenberg_url() -> str | None:
    url = (os.environ.get("OTPL_GOTENBERG_URL") or "").strip().rstrip("/")
    return url or None


def renderer() -> str | None:
    """Which high-fidelity renderer is available: 'gotenberg', 'libreoffice' (local) or None."""
    if gotenberg_url():
        return "gotenberg"
    if soffice():
        return "libreoffice"
    return None


def _gotenberg_pdf(pptx: bytes, timeout: int = 90) -> bytes:
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"deck.pptx\"\r\n"
            f"Content-Type: application/vnd.openxmlformats-officedocument.presentationml.presentation\r\n\r\n").encode() + pptx + \
        f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{gotenberg_url()}/forms/libreoffice/convert", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    token = os.environ.get("OTPL_GOTENBERG_TOKEN")  # optional: if the service sits behind basic auth / a proxy token
    if token:
        req.add_header("Authorization", token if " " in token else f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL comes from the operator's config
        return resp.read()


def to_pdf(pptx: bytes) -> bytes:
    """The deck as PDF, laid out by LibreOffice. Raises RuntimeError when no renderer is configured."""
    which = renderer()
    if which == "gotenberg":
        return _gotenberg_pdf(pptx)
    if which == "libreoffice":
        pdf = _local_pdf(pptx)
        if pdf:
            return pdf
    raise RuntimeError("no high-fidelity renderer here: set OTPL_GOTENBERG_URL or install LibreOffice")
