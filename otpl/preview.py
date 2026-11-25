"""High-fidelity slide previews: lay the deck out with LibreOffice and hand the browser a PDF to draw (pdf.js).

LibreOffice is the open-source engine closest to PowerPoint's layout; it doesn't fit in a Vercel function, so it runs
either here (a local `soffice`, as in development and CI) or as a small separate service: Gotenberg
(https://gotenberg.dev, MIT, a Docker image wrapping LibreOffice), reached through OTPL_GOTENBERG_URL. Without
either, the UI falls back to drawing the .pptx in the browser (PptxViewJS), which is approximate.
"""
from __future__ import annotations

import base64
import os
import time
import urllib.error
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


def _auth_headers() -> dict[str, str]:
    """Gotenberg's own basic auth (--api-enable-basic-auth): OTPL_GOTENBERG_USER + OTPL_GOTENBERG_PASSWORD.
    Or OTPL_GOTENBERG_TOKEN for a service behind a token-checking proxy (sent as Bearer unless it has a scheme)."""
    user, pw = os.environ.get("OTPL_GOTENBERG_USER"), os.environ.get("OTPL_GOTENBERG_PASSWORD")
    if user and pw:
        return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}
    token = os.environ.get("OTPL_GOTENBERG_TOKEN")
    if token:
        return {"Authorization": token if " " in token else f"Bearer {token}"}
    return {}


def _gotenberg_pdf(pptx: bytes, timeout: int = 50) -> bytes:  # under the function's 60 s limit (vercel.json)
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"deck.pptx\"\r\n"
            f"Content-Type: application/vnd.openxmlformats-officedocument.presentationml.presentation\r\n\r\n").encode() + pptx + \
        f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{gotenberg_url()}/forms/libreoffice/convert", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    for k, v in _auth_headers().items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL comes from the operator's config
        return resp.read()


def to_pdf(pptx: bytes) -> bytes:
    """The deck as PDF, laid out by LibreOffice. Raises RuntimeError when no renderer is configured."""
    return to_pdf_report(pptx)[0]


def to_pdf_report(pptx: bytes) -> tuple[bytes, dict]:
    """The deck as PDF plus what the preview did to match PowerPoint: {"filled": [...], "risks": [...]}.

    PowerPoint's automatic chart choices (theme colours, markers, axis ranges) are written into the copy that goes to
    LibreOffice (renderprep.prepare); `risks` lists slides that may still look different. Raises RuntimeError when
    no renderer is configured."""
    from .renderprep import prepare, risks

    try:
        laid_out, filled = prepare(pptx)
    except Exception as exc:  # noqa: BLE001 - never block a preview on this
        laid_out, filled = pptx, [{"slide": 0, "chart": "", "what": f"charts left as they are ({type(exc).__name__})"}]
    try:
        warn = risks(pptx)
    except Exception:  # noqa: BLE001
        warn = []
    which = renderer()
    if which == "gotenberg":
        return _gotenberg_pdf(laid_out), {"filled": filled, "risks": warn}
    if which == "libreoffice":
        pdf = _local_pdf(laid_out, prepare=False)
        if pdf:
            return pdf, {"filled": filled, "risks": warn}
    raise RuntimeError("no high-fidelity renderer here: set OTPL_GOTENBERG_URL or install LibreOffice")


def pdf_fonts(pdf: bytes) -> list[str]:
    """Font names embedded in a PDF (subset prefixes like ABCDEF+ removed)."""
    import re

    names = {m.decode("latin-1") for m in re.findall(rb"/BaseFont\s*/(?:[A-Z]{6}\+)?([^\s/<>\[\]()]+)", pdf)}
    return sorted(names)


def _norm(name: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]", "", name.lower().replace("#20", ""))


def check(families: list[str] | None = None) -> dict:
    """Is the renderer reachable and working? Lays out one slide (a line in each of `families`) and reports how
    long it took and, per family, whether the renderer had the font or substituted another one."""
    import io

    from pptx import Presentation
    from pptx.util import Inches, Pt

    which = renderer()
    out: dict = {"renderer": which, "gotenberg_url": gotenberg_url(), "auth": bool(_auth_headers())}
    if which is None:
        return {**out, "ok": False, "error": "no renderer configured: set OTPL_GOTENBERG_URL"}
    families = [f for f in dict.fromkeys(families or []) if f][:30]
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.5))
    tb.text_frame.text = "Renderer check"
    for i, fam in enumerate(families):
        box = slide.shapes.add_textbox(Inches(0.5), Inches(0.8 + 0.22 * i), Inches(9), Inches(0.3))
        run = box.text_frame.paragraphs[0].add_run()
        run.text, run.font.name, run.font.size = f"{fam} 0123456789", fam, Pt(10)
    buf = io.BytesIO()
    prs.save(buf)
    t0 = time.monotonic()
    try:
        pdf = to_pdf(buf.getvalue())
    except urllib.error.HTTPError as exc:
        hint = " (wrong or missing OTPL_GOTENBERG_USER / OTPL_GOTENBERG_PASSWORD)" if exc.code == 401 else ""
        return {**out, "ok": False, "seconds": round(time.monotonic() - t0, 2), "error": f"HTTP {exc.code}{hint}"}
    except Exception as exc:  # noqa: BLE001 - report, don't raise: this is a diagnostic
        return {**out, "ok": False, "seconds": round(time.monotonic() - t0, 2), "error": f"{type(exc).__name__}: {exc}"}
    embedded = pdf_fonts(pdf)
    keys = [_norm(e) for e in embedded]
    from .fonts import font_status

    def match(name: str) -> str | None:
        return next((e for e, k in zip(embedded, keys) if k.startswith(_norm(name))), None)

    rows = []
    for fam in families:
        hit = match(fam)
        twin = font_status(fam).get("twin")
        if hit:
            rows.append({"family": fam, "status": "installed", "as": hit})
        elif twin and match(twin):  # e.g. Calibri laid out with Carlito: same widths, same line breaks
            rows.append({"family": fam, "status": "twin", "as": match(twin)})
        else:
            rows.append({"family": fam, "status": "substituted", "as": None})
    return {**out, "ok": pdf.startswith(b"%PDF"), "seconds": round(time.monotonic() - t0, 2), "bytes": len(pdf),
            "embedded": embedded, "fonts": rows}
