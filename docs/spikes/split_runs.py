# Token split across runs (PowerPoint does this after spellcheck/edits). Paragraph-level replace:
import re, copy
from pptx import Presentation
from pptx.util import Inches
TOKEN = re.compile(r"\{\{\s*([\w.\[\]]+)(?:\s*\|\s*([\w:,.%-]+))?\s*\}\}")
def replace_paragraph(p, resolve):
    runs = p.runs
    text = "".join(r.text for r in runs)
    matches = list(TOKEN.finditer(text))
    if not matches: return 0
    # map char offset -> run index
    owner = []; 
    for i,r in enumerate(runs): owner += [i]*len(r.text)
    new_text = [list(r.text) for r in runs]
    for m in reversed(matches):
        s,e = m.span(); first = owner[s]
        val = resolve(m.group(1), m.group(2))
        # blank out token chars in all runs, put value in the run where token starts (inherits its style)
        for pos in range(s,e):
            ri = owner[pos]; off = pos - sum(len(runs[k].text) for k in range(ri))
            new_text[ri][off] = "\x00"
        ri = first; off = s - sum(len(runs[k].text) for k in range(ri))
        new_text[ri][off] = val
    for r,chars in zip(runs,new_text): r.text = "".join(c for c in chars if c!="\x00")
    return len(matches)
prs = Presentation(); s = prs.slides.add_slide(prs.slide_layouts[6])
p = s.shapes.add_textbox(0,0,Inches(5),Inches(1)).text_frame.paragraphs[0]
for t,b in [("Revenue: {{",False),("kpi.rev",True),("enue | currency}} up ",False),("{{kpi.delta|pct}}",True)]:
    r=p.add_run(); r.text=t; r.font.bold=b
fmt = {"currency": lambda v:f"${v:,.0f}", "pct": lambda v:f"{v:.1%}", None: str}
D = {"kpi.revenue": 1234567, "kpi.delta": 0.123}
n = replace_paragraph(p, lambda path,f: fmt[f](D[path]))
print(n, [(r.text, r.font.bold) for r in p.runs])
