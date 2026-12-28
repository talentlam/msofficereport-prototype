"""Experiment, not part of the app: how well can a slide of a client's sample be matched to one of ours by its title, table columns and words?"""
import io,re
from pptx import Presentation
from otpl import packs, inventory as I
from otpl.models import Manifest
SYN=[('weight','percent','allocation','exposure','portfolio weight'),('rating','credit','quality'),('maturity','ladder','bucket','years'),('issuer','bond'),('holding','security','company','stock','position','investment','name'),
 ('benchmark','index'),('portfolio','fund','current portfolio'),('difference','active','relative','excess','+/-'),('country','geographic','region','geography'),('contributor','detractor','attribution','helped','hurt'),
 ('gain','capital gain','realised','loss'),('transaction','trade','activity'),('amount','current','net amount'),('previous','prior'),('line','description','item'),('bought','acquired'),('income','profit','expense'),
 ('asset','balance sheet','net asset'),('commentary','comment','outlook','review'),('carbon','emission','footprint','emitter'),('engagement','stewardship'),('exclusion','screen','policy'),('limit','threshold'),('result','status','outcome'),
 ('topic','theme'),('fee','charge'),('market value','value'),('basis','charged on'),('summary','overview','glance'),('largest','top','ten','10'),('return','performance'),('sector','industry')]
CAN={}
for g in SYN:
    for w in g: CAN[w]=g[0]
STOP={'of','the','and','to','vs','a','in','what','by','for','still','quarterly','report','net','list','your'}
def one(w): 
    w=w.lower().strip(); 
    if w in CAN: return CAN[w]
    s=re.sub(r's$','',w) if len(w)>3 else w
    return CAN.get(s,s)
def concept(col):  # a column header -> one concept
    c=re.sub(r'\(.*?\)','',col.lower().replace('_',' ')).replace('% of','').replace('%','percent').strip()
    c=re.sub(r'^(avg|average|net|qtd|qtr|trade) ','',c); return CAN.get(c) or CAN.get(re.sub(r's$','',c)) or ' '.join(one(x) for x in c.split())
def words(t): return {one(w) for w in re.findall(r'[a-z0-9+/-]+',t.lower())}-STOP
def ours():
    out={}
    for slug,p in packs.PACKS.items():
        prs=Presentation(io.BytesIO(I.report(slug)['template']))
        for key,s in zip(p['slides'],list(prs.slides)[2:]):
            if key in out: continue
            out[key]=read(s,packs.SLIDES[key]['title']); out[key]['fields']=packs.SLIDES[key]['fields']
            out[key]['title']|=words(' '.join(key.split('_')))
            out[key]['said']=TEXT(key)
    return out
def TEXT(key):
    from otpl.sample import portfolio_data
    d=portfolio_data('GBP')
    t={'commentary':d['market_commentary']+d['outlook'],'bond_commentary':packs.TEXTS['bond_commentary']+packs.TEXTS['bond_outlook']}.get(key,'')
    return set(re.findall(r'[a-z]{5,}',t.lower()))
def read(s,title=None):
    r={'tables':[],'charts':[],'body':'','pic':False,'name':title or ''}
    tops=[]
    for sh in s.shapes:
        if getattr(sh,'has_table',False) and sh.has_table: r['tables'].append([concept(c.text) for c in sh.table.rows[0].cells])
        elif getattr(sh,'has_chart',False) and sh.has_chart:
            r['charts'].append({one(x.name) for x in sh.chart.plots[0].series})
        elif sh.shape_type==13: r['pic']=True
        elif sh.has_text_frame and sh.text_frame.text.strip(): tops.append((sh.top,sh.text_frame.text.strip()))
    tops.sort()
    if title is None and tops and len(tops[0][1])<80: r['name']=tops.pop(0)[1]
    r['body']=' '.join(t for _,t in tops); r['title']=words(r['name']); return r
def score_title(a,b): return len(a['title']&b['title'])/max(1,len(a['title']|b['title']))
def score_cols(a,b):
    if not a['tables'] or not b['tables']: return None
    A=set().union(*map(set,a['tables'])); best=max(len(A&set(t))/len(A) for t in b['tables']); return best
def score(a,b,mode):
    t,c=score_title(a,b),score_cols(a,b)
    if mode=='title': return t
    if mode=='cols': return c if c is not None else 0
    if c is not None: return .7*c+.3*min(1,2*t)
    if a['tables']: return 0        # they have a table, we have none
    w=set(re.findall(r'[a-z]{5,}',a['body'].lower()))
    if not a['charts'] and len(w)>12: return len(w&b['said'])/len(w)*1.6 if b['said'] else 0
    if b['said']: return 0
    lab=len(words(a['body'])&(words(b['body'])))/max(1,len(words(a['body']))) if a['body'] else 0
    return min(1,1.4*t+.6*lab)
def best(a,O,mode):
    r=sorted(((round(score(a,b,mode),2),k) for k,b in O.items()),reverse=True); return r[0],r[1]
def verdict(x,runner): return 'new' if x<.45 else 'same' if x>=.72 and x-runner>=.08 else 'check'
