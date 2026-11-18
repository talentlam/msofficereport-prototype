from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.dml.color import RGBColor

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
s = prs.slides.add_slide(prs.slide_layouts[6])
tb = s.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(0.8)); tb.name = "title"
p = tb.text_frame.paragraphs[0]
r = p.add_run(); r.text = "{{client.name}}"; r.font.bold = True; r.font.size = Pt(32)
r = p.add_run(); r.text = " — Monthly Report {{period.label}}"; r.font.size = Pt(32)
# rich text slot
tb2 = s.shapes.add_textbox(Inches(0.5), Inches(1.2), Inches(6), Inches(1.5)); tb2.name = "slot:summary"
tb2.text_frame.word_wrap = True
tb2.text_frame.paragraphs[0].add_run().text = "placeholder summary"
tb2.text_frame.paragraphs[0].runs[0].font.size = Pt(14)
# table with prototype rows: header, group0, group1, detail, total
rows, cols = 5, 4
gt = s.shapes.add_table(rows, cols, Inches(0.5), Inches(3.0), Inches(6), Inches(2.0)); gt.name = "slot:sales_table"
t = gt.table
hdr = ["Region","Product","Units","Revenue"]
for c,h in enumerate(hdr): t.cell(0,c).text = h
labels = ["{{group0}}","{{group1}}","{{detail}}","{{total}}"]
fills = [RGBColor(0x1F,0x3A,0x5F), RGBColor(0xD9,0xE2,0xF3), RGBColor(0xFF,0xFF,0xFF), RGBColor(0xEE,0xEE,0xEE)]
for i,(lab,f) in enumerate(zip(labels,fills), start=1):
    for c in range(cols):
        cell = t.cell(i,c); cell.text = f"{lab}.{c}"
        cell.fill.solid(); cell.fill.fore_color.rgb = f
        cell.text_frame.paragraphs[0].runs[0].font.size = Pt(11)
        if i==1: cell.text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(255,255,255); cell.text_frame.paragraphs[0].runs[0].font.bold=True
# chart
cd = CategoryChartData(); cd.categories = ["Jan","Feb","Mar"]; cd.add_series("Revenue",(1,2,3))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(7), Inches(1.2), Inches(5.8), Inches(4), cd); gf.name = "slot:rev_chart"
prs.save("template.pptx"); print("ok")
