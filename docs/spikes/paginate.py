import copy, sys, subprocess
from pptx import Presentation
from pptx.util import Emu
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.packuri import PackURI
from pptx.parts.chart import ChartPart
from PIL import ImageFont
sys.argv=[sys.argv[0]]+sys.argv[1:]
exec(open("fill.py").read().split("prs = Presentation")[0])  # reuse DATA + helpers

def clone_slide(prs, src):
    dst = prs.slides.add_slide(src.slide_layout)
    for shp in list(dst.shapes): shp._element.getparent().remove(shp._element)
    rid_map = {}
    for rel in src.part.rels.values():
        if rel.is_external:
            rid_map[rel.rId] = dst.part.rels.get_or_add_ext_rel(rel.reltype, rel.target_ref); continue
        if rel.reltype == RT.SLIDE_LAYOUT or rel.reltype == RT.NOTES_SLIDE: continue
        target = rel.target_part
        if rel.reltype == RT.CHART:  # charts must be deep-copied (own data + embedded xlsx)
            pn = prs.part.package.next_partname(ChartPart.partname_template)
            new = ChartPart.load(pn, target.content_type, prs.part.package, target.blob)
            xd = new._element.find('{http://schemas.openxmlformats.org/drawingml/2006/chart}externalData')
            if xd is not None: new._element.remove(xd)
            if target.chart_workbook.xlsx_part is not None:
                new.chart_workbook.update_from_xlsx_blob(target.chart_workbook.xlsx_part.blob)
            target = new
        rid_map[rel.rId] = dst.part.relate_to(target, rel.reltype)
    for el in src.shapes._spTree.iterchildren():
        if el.tag.endswith("}nvGrpSpPr") or el.tag.endswith("}grpSpPr"): continue
        dst.shapes._spTree.append(copy.deepcopy(el))
    # rewrite r:id / r:embed / r:link references
    for el in dst.shapes._spTree.iter():
        for k,v in list(el.attrib.items()):
            if k.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}") and v in rid_map:
                el.set(k, rid_map[v])
    return dst

def move_slide(prs, slide, new_idx):
    lst = prs.slides._sldIdLst; el = [e for e in lst if e.rId == prs.part.relate_to(slide.part, RT.SLIDE)][0]
    lst.remove(el); lst.insert(new_idx, el)

FONT = {}
def font(bold, size):
    k=(bold,size)
    if k not in FONT:
        p = subprocess.check_output(["fc-match","-f","%{file}","Calibri:bold" if bold else "Calibri"]).decode()
        FONT[k]=ImageFont.truetype(p, size=int(size*10))
    return FONT[k]
def row_height(row, cols):
    h = Emu(row.height).pt
    for ci,cell in enumerate(row.cells):
        rr = cell.text_frame.paragraphs[0].runs
        size = rr[0].font.size.pt if rr and rr[0].font.size else 18; bold = bool(rr and rr[0].font.bold)
        f = font(bold,size); width = Emu(cols[ci].width).pt-14.4; n=0
        for para in cell.text_frame.text.split("\n"):
            cur="";k=1
            for w in para.split(" "):
                t=(cur+" "+w).strip()
                if f.getlength(t)/10<=width or not cur: cur=t
                else: k+=1; cur=w
            n+=k
        h=max(h, n*size*1.2+7.2)
    return h

def plan_pages(gframe, rows, max_bottom_pt):
    """Split data rows into pages; repeat header; keep group header with next row; return list of row-index chunks."""
    tbl = gframe.table; hdr_h = row_height(tbl.rows[0], tbl.columns)
    avail = max_bottom_pt - Emu(gframe.top).pt - hdr_h
    heights = [row_height(tbl.rows[i+1], tbl.columns) for i in range(len(rows))]
    pages, cur, used = [], [], 0
    for i,h in enumerate(heights):
        if used+h > avail and cur:
            # keep-with-next: don't leave a group header orphaned at page bottom
            if rows[cur[-1]]["row_type"] in ("group0","group1"): carry=[cur.pop()]; used_c = heights[carry[0]]
            else: carry=[]; used_c=0
            pages.append(cur); cur=carry; used=used_c
        cur.append(i); used+=h
    pages.append(cur); return pages

prs = Presentation("template.pptx"); src = prs.slides[0]
for sh in src.shapes:
    if sh.has_text_frame:
        for p in sh.text_frame.paragraphs: replace_tokens_in_paragraph(p)
    if sh.name=="slot:summary": set_rich(sh.text_frame, DATA["summary"])
    if sh.name=="slot:rev_chart":
        cd=CategoryChartData(); cd.categories=DATA["chart"]["categories"]
        for k,v in DATA["chart"]["series"].items(): cd.add_series(k,v)
        sh.chart.replace_data(cd)
tbl_shape = [s for s in src.shapes if s.name=="slot:sales_table"][0]
fill_table(tbl_shape, DATA["sales"])   # fill everything once to measure
pages = plan_pages(tbl_shape, DATA["sales"], Emu(prs.slide_height).pt - 36)
print("pages:", [len(p) for p in pages])
# snapshot filled table, then build pages: clone first, trim rows per page
filled_rows = [copy.deepcopy(tr) for tr in tbl_shape.table._tbl.tr_lst[1:]]
slides = [src] + [clone_slide(prs, src) for _ in pages[1:]]
for pi,(sl,chunk) in enumerate(zip(slides,pages)):
    t = [s for s in sl.shapes if s.name=="slot:sales_table"][0]._element.graphic.graphicData.tbl
    for tr in t.tr_lst[1:]: t.remove(tr)
    for i in chunk: t.append(copy.deepcopy(filled_rows[i]))
    if pi>0:  # continuation slide: retitle, drop non-repeating shapes
        for s in list(sl.shapes):
            if s.name in ("slot:summary","slot:rev_chart"): s._element.getparent().remove(s._element)
            if s.name=="title": s.text_frame.paragraphs[0].runs[-1].text += f" (cont. {pi+1}/{len(pages)})"
prs.save("paged.pptx"); print("slides:", len(prs.slides))
