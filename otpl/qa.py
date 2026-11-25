"""Optional render QA with LibreOffice: convert to PDF, look for content past the slide edge, make thumbnails.

LibreOffice is not available on Vercel functions; everything here degrades to {"available": False}.
"""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def to_pdf(pptx: bytes, timeout: int = 120, prepare: bool = True) -> bytes | None:
    """The deck as PDF from a local LibreOffice (None without one). `prepare`: write PowerPoint's automatic chart
    choices into the copy first (renderprep), so the PDF looks like PowerPoint rather than LibreOffice's defaults."""
    exe = soffice()
    if not exe:
        return None
    if prepare:
        from .renderprep import prepare_bytes

        pptx = prepare_bytes(pptx)
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "deck.pptx"
        src.write_bytes(pptx)
        profile = Path(d) / "profile"
        env = None
        from .fonts import user_font_dirs

        dirs = [p for p in user_font_dirs() if p.exists()]
        if dirs:  # uploaded fonts (Setup → Fonts): add their folders to the system's font configuration
            conf = Path(d) / "fonts.conf"
            conf.write_text('<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
                            '<include ignore_missing="yes">/etc/fonts/fonts.conf</include>'
                            + "".join(f"<dir>{p.resolve()}</dir>" for p in dirs)
                            + f"<cachedir>{Path(d) / 'fc-cache'}</cachedir></fontconfig>")
            env = {**os.environ, "FONTCONFIG_FILE": str(conf)}
        subprocess.run([exe, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", "pdf", "--outdir", d, str(src)],
                       check=True, capture_output=True, timeout=timeout, env=env)
        return (Path(d) / "deck.pdf").read_bytes()


def thumbnails(pdf: bytes, dpi: int = 50) -> list[bytes]:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        pdfium = None
    out = []
    if pdfium is not None:
        doc = pdfium.PdfDocument(pdf)
        for page in doc:
            img = page.render(scale=dpi / 72).to_pil()
            buf = io.BytesIO()
            img.save(buf, "PNG")
            out.append(buf.getvalue())
        return out
    if shutil.which("pdftoppm"):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.pdf").write_bytes(pdf)
            subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(Path(d) / "x.pdf"), str(Path(d) / "p")], check=True)
            for f in sorted(Path(d).glob("p-*.png"), key=lambda p: int(p.stem.split("-")[-1])):
                out.append(f.read_bytes())
    return out


def qa_check(pptx: bytes, report=None, with_thumbs: bool = False) -> dict:
    if not soffice():
        return {"available": False, "reason": "LibreOffice (soffice) not installed here; run QA locally or in CI"}
    pdf = to_pdf(pptx)
    import pdfplumber

    overflow = []
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        pages = len(doc.pages)
        for i, pg in enumerate(doc.pages):
            bottom = max([c["bottom"] for c in pg.chars] + [r["bottom"] for r in pg.rects] + [0])
            right = max([c["x1"] for c in pg.chars] + [0])
            if bottom > pg.height + 1 or right > pg.width + 1:
                overflow.append({"slide": i + 1, "bottom_pt": round(bottom, 1), "page_height_pt": round(pg.height, 1)})
    res = {"available": True, "pages": pages, "overflow": overflow}
    if report is not None:
        for o in overflow:
            report.add("warning", "qa_overflow", f"rendered content runs past the slide edge (bottom {o['bottom_pt']}pt > {o['page_height_pt']}pt)", slide=o["slide"])
    if with_thumbs:
        res["thumbnails"] = [base64.b64encode(t).decode() for t in thumbnails(pdf)]
    return res


def ooxml_validate(pptx: bytes, max_errors: int = 50) -> dict | None:
    """Validate the package against the Open XML schemas and semantic rules, like Microsoft's Open XML SDK
    OpenXmlValidator (the check that predicts PowerPoint's 'repair' prompt), using the pure-Python
    openxml-audit. Needs no LibreOffice or .NET, so it runs on Vercel too. None if the package is missing.
    """
    try:
        from importlib.metadata import version

        from openxml_audit import FileFormat, OpenXmlValidator
    except ImportError:
        return None
    import os
    import tempfile

    fd, path = tempfile.mkstemp(suffix=".pptx")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(pptx)
        result = OpenXmlValidator(file_format=FileFormat.MICROSOFT_365, max_errors=max_errors).validate(path)
    finally:
        os.unlink(path)
    errors = [{"part": e.part_uri, "path": e.path, "node": e.node, "message": e.description} for e in result.errors]
    return {"validator": f"openxml-audit {version('openxml-audit')}", "format": "microsoft365",
            "valid": result.is_valid, "errors": errors, "truncated": len(errors) >= max_errors}


def structural_check(pptx: bytes) -> list[str]:
    """Cheap checks for the usual causes of PowerPoint's 'repair' prompt. Returns a list of problems."""
    import posixpath
    import zipfile

    from lxml import etree

    problems: list[str] = []
    z = zipfile.ZipFile(io.BytesIO(pptx))
    names = z.namelist()
    if len(names) != len(set(names)):
        problems.append("duplicate part names in the package")
    present = set(names)
    ct = etree.fromstring(z.read("[Content_Types].xml"))
    ns_ct = "{http://schemas.openxmlformats.org/package/2006/content-types}"
    defaults = {d.get("Extension").lower() for d in ct.iter(f"{ns_ct}Default")}
    overrides = {o.get("PartName").lstrip("/") for o in ct.iter(f"{ns_ct}Override")}
    for n in names:
        if n.endswith("/") or n == "[Content_Types].xml":
            continue
        if n not in overrides and n.rsplit(".", 1)[-1].lower() not in defaults:
            problems.append(f"no content type for {n}")
    for n in names:
        if not n.endswith(".rels"):
            continue
        base = posixpath.dirname(posixpath.dirname(n))
        for rel in etree.fromstring(z.read(n)):
            if rel.get("TargetMode") == "External":
                continue
            target = rel.get("Target")
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(base, target))
            if path not in present:
                problems.append(f"{n}: relationship {rel.get('Id')} points at missing part {path}")
    for n in names:
        if n.startswith("ppt/slides/slide") and n.endswith(".xml"):
            root = etree.fromstring(z.read(n))
            ids = [e.get("id") for e in root.iter("{http://schemas.openxmlformats.org/presentationml/2006/main}cNvPr")]
            dupes = {i for i in ids if ids.count(i) > 1}
            if dupes:
                problems.append(f"{n}: duplicate shape ids {sorted(dupes)}")
            problems += [f"{n}: {p}" for p in _table_merge_problems(root)]
    return problems


def _table_merge_problems(root) -> list[str]:
    """Every rowSpan anchor must be followed by rowSpan-1 vMerge cells in its column, and every vMerge cell covered."""
    a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    out = []
    for t, tbl in enumerate(root.iter(f"{a}tbl")):
        trs = tbl.findall(f"{a}tr")
        grid = [tr.findall(f"{a}tc") for tr in trs]
        covered: set[tuple[int, int]] = set()
        for r, row in enumerate(grid):
            for c, tc in enumerate(row):
                n = int(tc.get("rowSpan", "1"))
                for k in range(1, n):
                    if r + k >= len(grid) or c >= len(grid[r + k]) or grid[r + k][c].get("vMerge") not in ("1", "true"):
                        out.append(f"table {t + 1}: rowSpan={n} at row {r}, col {c} is not followed by vMerge cells")
                        break
                    covered.add((r + k, c))
        for r, row in enumerate(grid):
            for c, tc in enumerate(row):
                if tc.get("vMerge") in ("1", "true") and (r, c) not in covered:
                    out.append(f"table {t + 1}: vMerge cell at row {r}, col {c} has no rowSpan anchor above it")
    return out
