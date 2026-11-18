# Estimate table row heights from font metrics (no renderer)
import subprocess, sys
from PIL import ImageFont
from pptx import Presentation
from pptx.util import Emu
def font_path(name): return subprocess.check_output(["fc-match","-f","%{file}",name]).decode()
def wrap_lines(text, font, width_pt):
    lines, cur = 0, ""
    for para in text.split("\n"):
        words = para.split(" "); cur = ""; n = 1
        for w in words:
            trial = (cur+" "+w).strip()
            if font.getlength(trial) <= width_pt or not cur: cur = trial
            else: n += 1; cur = w
        lines += n
    return lines
prs = Presentation(sys.argv[1])
sh = [s for s in prs.slides[0].shapes if s.name=="slot:sales_table"][0]
tbl = sh.table; y = Emu(sh.top).pt; tops=[]
for ri,row in enumerate(tbl.rows):
    h = Emu(row.height).pt
    for ci,cell in enumerate(row.cells):
        run = cell.text_frame.paragraphs[0].runs[0] if cell.text_frame.paragraphs[0].runs else None
        size = (run.font.size.pt if run is not None and run.font.size else 18)
        f = ImageFont.truetype(font_path("Calibri:bold" if run is not None and run.font.bold else "Calibri"), size=int(size*10))  # scale x10 for precision
        width = Emu(tbl.columns[ci].width).pt - 7.2*2  # default L/R margins 0.1in
        lines = wrap_lines(cell.text_frame.text, type("F",(),{"getlength":lambda s,t: f.getlength(t)/10})(), width)
        h = max(h, lines*size*1.2 + 3.6*2)  # default T/B margins 0.05in
    tops.append(round(y,1)); y += h
print("est row tops", tops); print("est bottom", round(y,1), "slide h", Emu(prs.slide_height).pt)
