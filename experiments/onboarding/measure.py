"""Rounds 3 and 4: python measure.py R | H"""
import sys,io
import samples as Q, matcher as M
from otpl import packs
from pptx import Presentation
O=M.ours(); Rs=getattr(Q,sys.argv[1] if len(sys.argv)>1 else 'R')  # R: tuned on; H: written afterwards
print('ROUND 3: whole report, best of the four (true slides covered)')
for k,r in Rs.items():
    tr=[s['truth'] for s in r['slides']]
    print(' ',k,{p[:8]:f"{sum(t in packs.PACKS[p]['slides'] for t in tr if t)}/{len(tr)}" for p in packs.PACKS})
tot={m:[0,0,0,0] for m in('title','cols','both')}
for k,r in Rs.items():
    prs=Presentation(io.BytesIO(Q.build(k) if Rs is Q.R else Q.deck(r['slides'],r['title'],r['who'],False)))
    print(k)
    for spec,s in zip(r['slides'],list(prs.slides)[1:]):
        a=M.read(s); line=[]
        for m in tot:
            (x,key),(x2,_)=M.best(a,O,m); v=M.verdict(x,x2) if m=='both' else ('same' if x>=.5 else 'new')
            t=spec['truth']; right=(v!='new' and key==t) or (v=='new' and t is None)
            i=0 if right and v!='check' else 1 if v=='check' and (key==t) else 2 if v=='check' or (v=='new' and t) else 3
            tot[m][i]+=1; line.append(f"{m}:{'ok' if right else '--'} {v} {key if v!='new' else ''} {x}")
        print('   ',(spec['t'] or '(none)')[:36].ljust(36),'| truth',str(spec['truth']).ljust(16),'|',' | '.join(line))
print('right | right, but asks | asks or misses | WRONG with confidence', tot)
print('Is the right slide on a short list?')
for nm in 'RH':
    n=[0]*5; miss=[]; cov=[]
    for k,r in getattr(Q,nm).items():
        prs=Presentation(io.BytesIO(Q.deck(r['slides'],r['title'],r['who'],False))); tot={p:0 for p in packs.PACKS}; 
        for spec,s in zip(r['slides'],list(prs.slides)[1:]):
            a=M.read(s); rk=sorted(((M.score(a,b,'both'),k2) for k2,b in O.items()),reverse=True)
            for p in packs.PACKS: tot[p]+=max((x for x,k2 in rk if k2 in packs.PACKS[p]['slides']))
            if spec['truth']:
                pos=[k2 for _,k2 in rk].index(spec['truth']); n[0]+=1; n[1]+=pos<1; n[2]+=pos<3; n[3]+=pos<5
                if pos>=3: miss.append((spec['t'],spec['truth'],pos+1))
        tr=[x['truth'] for x in r['slides']]; real=max(packs.PACKS,key=lambda p:sum(t in packs.PACKS[p]['slides'] for t in tr))
        cov.append((k[:2],max(tot,key=tot.get)[:8],real[:8]))
    print(nm,'ours:',n[0],'first',n[1],'top3',n[2],'top5',n[3],miss); print('  best report guessed / true',cov)
