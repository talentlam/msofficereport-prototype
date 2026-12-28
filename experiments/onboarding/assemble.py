"""Round 5: put the agreed answer together end to end, with the app's own analyze / rules / journey / render / checks."""
import sys,io,copy,time,yaml; S0=sys.argv[1] if len(sys.argv)>1 else ''  # a folder (with a trailing /) to save the decks in
from otpl import sample_requests as Q
from pptx import Presentation
from otpl import packs, inventory as I, estate as E, shared as S, ooxml as X, qa
from otpl.analyze import analyze
from otpl.models import Manifest
from otpl.contract import contract_summary
from otpl.pipeline import journey
from otpl.manifest_ops import apply_op
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
def lend(dst,src,at):
    lay=next(l for l in dst.slide_layouts if l.name==src.slide_layout.name)
    n=dst.slides.add_slide(lay); X._ensure_unique_partname(dst,n)
    for sh in list(n.shapes): X.remove_shape(sh)
    ids={}
    for rel in src.part.rels.values():
        if rel.reltype==RT.CHART: ids[rel.rId]=n.part.relate_to(X._copy_chart_part(dst,rel.target_part),rel.reltype)
        elif rel.reltype not in (RT.SLIDE_LAYOUT,RT.NOTES_SLIDE): raise ValueError('needs work: '+rel.reltype)
    for el in src.shapes._spTree.iterchildren():
        if el.tag not in (qn('p:nvGrpSpPr'),qn('p:grpSpPr')): n.shapes._spTree.append(copy.deepcopy(el))
    for el in n._element.iter():
        for k,v in list(el.attrib.items()):
            if k.startswith(X.R_NS) and v in ids: el.set(k,ids[v])
    X.move_slide(dst,n,at); return n
def assemble(base,plan,sample):
    """plan: [('ours',slide) | ('theirs',index in sample)] in the client's order"""
    b=I.report(base); prs=Presentation(io.BytesIO(b['template'])); own=dict(zip(packs.PACKS[base]['slides'],list(prs.slides)[2:]))
    m=copy.deepcopy(b['manifest']); at=2; stats=dict(kept=0,lent=0,new=0,dropped=0)
    for kind,key in plan:
        if kind=='ours' and key in own: X.move_slide(prs,own.pop(key),at); stats['kept']+=1
        elif kind=='ours':
            o=next(p for p in packs.PACKS if key in packs.PACKS[p]['slides']); r=I.report(o); src=Presentation(io.BytesIO(r['template'])); s=list(src.slides)[2+packs.PACKS[o]['slides'].index(key)]
            new=lend(prs,s,at); stats['lent']+=1
            for sl in r['manifest']['slots']:
                if sl['locator']['slide_id']==s.slide_id: sl=copy.deepcopy(sl); sl['locator']['slide_id']=new.slide_id; m['slots'].append(sl)
        else: lend(prs,list(Presentation(io.BytesIO(sample)).slides)[key],at); stats['new']+=1
        at+=1
    for s in own.values():
        m['slots']=[x for x in m['slots'] if x['locator']['slide_id']!=s.slide_id]; X.delete_slide(prs,s); stats['dropped']+=1
    buf=io.BytesIO(); prs.save(buf); deck=buf.getvalue()
    a=analyze(deck,'request',Manifest.model_validate(m)); mm=a['manifest']
    keep={s['slide_id'] for s in mm['slides']}
    for spec,s in zip(mm['slides'],Presentation(io.BytesIO(deck)).slides):
        spec['section']=None if spec is mm['slides'][0] or spec is mm['slides'][1] else sorted((sh.top,sh.text_frame.text) for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip())[0][1]
    return deck,Manifest.model_validate(mm),stats
doc=E.demo_doc('2026-12-28')
want={'I family, simple equity pack':('equity-pack',[('ours','equity_summary'),('ours','holdings'),('ours','performance'),('ours','contributors'),('ours','commentary'),('ours','transactions'),('theirs',7)],'GBP'),
 'B equity plus sustainability':('equity-pack',[('ours',k) for k in('sector_weights','country_weights','holdings','contributors','carbon_trend','engagement','exclusions')],'FCT'),
 'C accounting, other words':('accounting-pack',[('ours',k) for k in('net_assets','income_statement','transactions','realised_gains')]+[('theirs',5),('theirs',6)],'FCT')}
for k,(base,plan,cid) in want.items():
    t=time.time(); src=(Q.R if k in Q.R else Q.H)[k]; sample=Q.deck(src['slides'],src['title'],src['who'])
    deck,m,st=assemble(base,plan,sample); rules=yaml.safe_load(packs.bindings()); fs=contract_summary(m)
    conn=[f for f in fs]; j=journey(m,packs.bindings(),I.workbook(),params={'portfolio_id':cid})
    nodes=[n for n in j['nodes'] if n['id'].startswith('f:') and n['name']!='disclosures']
    ok=[n['name'] for n in nodes if n.get('status')=='ok' and not I._no_rows(n.get('output'))]; bad=[(n['name'],str(n.get('error') or n.get('status'))[:60]) for n in nodes if n['name'] not in ok]
    alone=contract_summary(Manifest.model_validate(analyze(sample,'x')['manifest']))
    print('\n',k,'->',base,st,'| fields',len(nodes),'filled',len(ok),'| straight onboarding: fields to connect',len(alone))
    print('   not filled:',bad); print('   clash of names:',[s.id for s in m.slots if s.id.endswith('_2')])
    c=dict(E.client('GBP'),id=cid,name=src['who']); d=E.data_for(E.client('GBP')) # render with the client that has all data
    from otpl.contract import sample_payload
    try: sp=sample_payload(m)
    except Exception as e: sp={}
    d={**{kk:v for kk,v in sp.items() if kk.startswith(('table_','chart_'))},**d}
    out,rep=S.render_with(S.Pages(doc=doc,on='2026-12-28',client=c),deck,m,d)
    print('   render ok',rep.ok,rep.slides_out,'structure',qa.structural_check(out),[f.message[:90] for f in rep.findings if f.level!='info'],round(time.time()-t,1),'s')
    if S0: open(S0+'asm-'+k[0]+'.pptx','wb').write(out); open(S0+'req-'+k[0]+'.pptx','wb').write(sample)
# the client insists on their own look: keep their slide, take only our data connection
src=Q.H['I family, simple equity pack']; sample=Q.deck(src['slides'],src['title'],src['who']); m=analyze(sample,'own look')['manifest']
s=next(x for x in m['slots'] if x['columns']==['name','value','of_portfolio']); print('\nOWN LOOK',s['id'],s['columns'],s['column_formats'],s['row_types'])
n=0
ops=[{'op':'rename_slot','from':s['id'],'to':'holdings'},{'op':'set','slot':'holdings','path':'columns','value':['security','market_value','weight']},{'op':'set','slot':'holdings','path':'column_formats','value':{'market_value':'currency','weight':'pct:1'}}]
for op in ops: m,_=apply_op(m,op)
m=Manifest.model_validate(m); d=E.data_for(E.client('GBP')); from otpl.engine import render
out,rep=render(sample,m,{**{kk:v for kk,v in __import__('otpl.contract',fromlist=['x']).sample_payload(m).items() if kk!='holdings'},'holdings':[{a:v for a,v in r.items() if a in ('security','market_value','weight')} for r in d['holdings'] if r.get('row_type')!='total']}); 
p=Presentation(io.BytesIO(out)); 
for sh in p.slides[2].shapes:
    if getattr(sh,'has_table',False) and sh.has_table: print([[c.text for c in r.cells] for r in sh.table.rows][:4])
print([f.message[:120] for f in rep.findings][:5])
print('typed text left in their deck:',[sh.text_frame.text for s in p.slides for sh in s.shapes if sh.has_text_frame and ('$' in sh.text_frame.text or 'June' in sh.text_frame.text or 'Prepared' in sh.text_frame.text)])
