"""Rounds 3 and 4, on the matching the app uses (otpl/compare.py). R: tuned on; H: written afterwards, then tuned on too;
N: written after that and never tuned on, so N is the honest number. python measure.py [-v]"""
import io
import sys

from pptx import Presentation

from otpl import compare as C, packs, sample_requests as Q

OURS = C.our_pages()
KEY = {k: [q for q, p in OURS.items() if p["title"] == s["title"] and set(p["slots"]) & set(s["fields"])] for k, s in packs.SLIDES.items()}
for name in "RHN":
    n = dict(pages=0, ours=0, first=0, short_list=0, sure_right=0, sure_wrong=0, nothing_close_but_we_have_it=0)
    for r in getattr(Q, name).values():
        deck = Presentation(io.BytesIO(Q.deck(r["slides"], r["title"], r["who"], False)))
        for spec, s in zip(r["slides"], list(deck.slides)[1:]):
            near, how = C.closest(C.read(s))
            keys, truth = [x["key"] for x in near], KEY[spec["truth"]] if spec["truth"] else []
            n["pages"] += 1
            n["ours"] += bool(truth)
            n["first"] += keys[0] in truth
            n["short_list"] += any(k in truth for k in keys)
            n["sure_right"] += how == "sure" and keys[0] in truth
            n["sure_wrong"] += how == "sure" and keys[0] not in truth
            n["nothing_close_but_we_have_it"] += how == "none" and bool(truth)
            if "-v" in sys.argv:
                print(f"  {(spec['t'] or '(none)')[:36]:36} {how:5} {str(spec['truth']):17} {[(x['key'], x['score']) for x in near]}")
    print(name, n)
