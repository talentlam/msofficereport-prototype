import pdfplumber, sys
from pptx import Presentation
from pptx.util import Emu
f = sys.argv[1]
prs = Presentation(f.replace(".pdf",".pptx"))
sh = [s for s in prs.slides[0].shapes if s.name=="slot:sales_table"][0]
with pdfplumber.open(f) as pdf:
    pg = pdf.pages[0]
    scale = pg.width / Emu(prs.slide_width).pt
    x0 = Emu(sh.left).pt*scale; x1 = Emu(sh.left+sh.width).pt*scale
    rects = [r for r in pg.rects if r["x0"]>=x0-2 and r["x1"]<=x1+2]
    print("page h", pg.height, "rects in table x-range", len(rects))
    tops = sorted({round(r["top"],1) for r in rects})
    print("row tops", tops[:40])
    print("table bottom", max(r["bottom"] for r in rects) if rects else None)
    words = [w for w in pg.extract_words() if x0<=w["x0"]<=x1]
    print("last words", [(w["text"], round(w["bottom"],1)) for w in words[-4:]])
