import copy, re, sys
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.util import Pt

DATA = {
 "client": {"name": "Acme Corp"}, "period": {"label": "Oct 2026"},
 "summary": [  # rich text as run list (format-agnostic contract)
   {"text": "Revenue grew "}, {"text": "12%", "bold": True},
   {"text": " month over month. Questions: "},
   {"text": "ops@acme.com", "link": "mailto:ops@acme.com", "underline": True}, {"text": "."}],
 "sales": [  # rows with a row_type discriminator = the 'contract'
 ],
 "chart": {"categories": ["Aug","Sep","Oct"], "series": {"Revenue": [10,12,13.4], "Target":[11,11,12]}},
}
N = int(sys.argv[1]) if len(sys.argv)>1 else 6
for g in range(N):
    DATA["sales"].append({"row_type":"group0","cells":[f"Region {g}","","",""]})
    for k in range(3):
        DATA["sales"].append({"row_type":"detail","cells":["",f"Product {k} with a longer name" if k==1 else f"Product {k}", str(100+k), f"${1000*k:,}"]})
DATA["sales"].append({"row_type":"total","cells":["Total","","999","$9,999"]})

TOKEN = re.compile(r"\{\{([\w.]+)\}\}")
def lookup(path):
    v = DATA
    for p in path.split("."): v = v[p]
    return v

def replace_tokens_in_paragraph(p):
    # Merge-safe: tokens may span runs. Concatenate, locate, keep formatting of the run where token starts.
    runs = p.runs
    full = "".join(r.text for r in runs)
    if "{{" not in full: return
    for r in runs:  # simple case: token wholly inside one run
        r.text = TOKEN.sub(lambda m: str(lookup(m.group(1))), r.text)
    if "{{" in "".join(r.text for r in p.runs):
        print("WARN: token split across runs; needs normalizer")

def set_rich(text_frame, runs_spec):
    p = text_frame.paragraphs[0]
    proto = copy.deepcopy(p.runs[0]._r)  # inherit template run style
    for r in list(p.runs): p._p.remove(r._r)
    for spec in runs_spec:
        new = copy.deepcopy(proto); p._p.append(new)
        run = p.runs[-1]; run.text = spec["text"]
        if spec.get("bold"): run.font.bold = True
        if spec.get("underline"): run.font.underline = True
        if spec.get("link"): run.hyperlink.address = spec["link"]

def fill_table(gframe, rows):
    tbl = gframe.table._tbl
    trs = tbl.tr_lst
    protos = {"group0": trs[1], "group1": trs[2], "detail": trs[3], "total": trs[4]}
    for tr in trs[1:]: tbl.remove(tr)
    for row in rows:
        tr = copy.deepcopy(protos[row["row_type"]]); tbl.append(tr)
    for i,row in enumerate(rows, start=1):
        for c,val in enumerate(row["cells"]):
            cell = gframe.table.cell(i,c)
            r = cell.text_frame.paragraphs[0].runs[0]; r.text = val

prs = Presentation("template.pptx")
s = prs.slides[0]
for sh in s.shapes:
    if sh.has_text_frame:
        for p in sh.text_frame.paragraphs: replace_tokens_in_paragraph(p)
    if sh.name == "slot:summary": set_rich(sh.text_frame, DATA["summary"])
    if sh.name == "slot:sales_table": fill_table(sh, DATA["sales"])
    if sh.name == "slot:rev_chart":
        cd = CategoryChartData(); cd.categories = DATA["chart"]["categories"]
        for k,v in DATA["chart"]["series"].items(): cd.add_series(k, v)
        sh.chart.replace_data(cd)
prs.save(f"out_{N}.pptx"); print("saved")
