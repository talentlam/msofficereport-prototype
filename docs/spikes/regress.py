# Regression spike: same payload, template v1 vs v2 -> contract diff + per-slide visual diff
import subprocess, copy, json, sys
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches
from PIL import Image, ImageChops
# v2 = a PM tweak: recolour group0 rows, widen the table, and rename the chart slot (breaking)
prs = Presentation("template.pptx"); s = prs.slides[0]
for sh in s.shapes:
    if sh.name == "slot:sales_table":
        for c in range(4):
            cell = sh.table.cell(1, c); cell.fill.solid(); cell.fill.fore_color.rgb = RGBColor(0x0B,0x6E,0x4F)
        sh.width = Inches(6.4)
        for col in sh.table.columns: col.width = Inches(1.6)
    if sh.name == "slot:rev_chart": sh.name = "slot:revenue_chart"
prs.save("template_v2.pptx")

def slots(path):
    p = Presentation(path); out = {}
    for i, sl in enumerate(p.slides):
        for sh in sl.shapes:
            if sh.name.startswith("slot:"):
                kind = "table" if sh.has_table else "chart" if sh.has_chart else "text"
                out[sh.name[5:]] = {"type": kind, "slide": i}
    return out
a, b = slots("template.pptx"), slots("template_v2.pptx")
removed = sorted(set(a) - set(b)); added = sorted(set(b) - set(a))
changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
print("CONTRACT DIFF:", json.dumps({"removed (BREAKING)": removed, "added": added, "type_changed (BREAKING)": changed}))

def render(tpl, tag):
    src = open("fill.py").read().replace('Presentation("template.pptx")', f'Presentation("{tpl}")') \
          .replace('sh.name == "slot:rev_chart"', 'sh.name in ("slot:rev_chart","slot:revenue_chart")') \
          .replace('prs.save(f"out_{N}.pptx")', f'prs.save("reg_{tag}.pptx")')
    subprocess.run([sys.executable, "-c", src, "2"], check=True, capture_output=True)
    subprocess.run(["soffice","--headless","--convert-to","pdf",f"reg_{tag}.pptx"], check=True, capture_output=True)
    subprocess.run(["pdftoppm","-r","60","-png",f"reg_{tag}.pdf",f"reg_{tag}"], check=True)
render("template.pptx", "v1"); render("template_v2.pptx", "v2")
i1, i2 = Image.open("reg_v1-1.png").convert("RGB"), Image.open("reg_v2-1.png").convert("RGB")
d = ImageChops.difference(i1, i2); bbox = d.getbbox()
px = sum(1 for p in d.getdata() if max(p) > 32); pct = px / (i1.width*i1.height)
print(f"VISUAL DIFF slide 1: {pct:.1%} pixels changed, region {bbox}")
mask = d.convert("L").point(lambda v: 255 if v > 32 else 0)
overlay = Image.blend(i2, Image.new("RGB", i2.size, (255,0,0)), 0.0); overlay.paste((255,0,0), mask=mask)
w,h = i1.size; sheet = Image.new("RGB",(w*3,h),"white")
for k,im in enumerate([i1,i2,overlay]): sheet.paste(im,(k*w,0))
sheet.save("regress_sheet.png")
