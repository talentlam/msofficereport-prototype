# Feasibility spikes (reference only)
Run in order with python-pptx 1.0.2, Pillow, pdfplumber, LibreOffice (soffice) and pdftoppm installed.
- make_template.py  -> template.pptx (title tokens, rich-text slot, table with prototype rows, chart)
- fill.py [N]       -> out_N.pptx: tokens, rich text (bold + mailto link), row cloning by row_type, chart replace_data
- split_runs.py     -> paragraph-level token replace when PowerPoint splits {{tokens}} across runs
- measure_est.py F  -> font-metric row height estimate (matched LibreOffice within 1pt)
- measure_render.py F.pdf -> exact row geometry from LibreOffice PDF via pdfplumber
- paginate.py N     -> paged.pptx: slide clone (incl. chart parts), repeat header, keep-with-next
- regress.py        -> template v1 vs v2 on the same payload: contract diff + visual diff sheet (run after fill.py)
Known gaps (see plan): stranded total row (needs min_rows_last_page), continuation layout, empty runs not pruned.
