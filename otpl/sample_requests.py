"""Made-up samples as clients would send them, with typed values (generated in code; no file is kept).

The app offers a few to try (`OFFERED`); all are used to measure how well otpl/compare.py matches pages.
truth: which of our slides says the same (None = we have nothing).
"""
import io
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE as X
def deck(slides, title, who, legal=True, when="Quarter ended 30 June 2026"):
    prs=Presentation(); prs.slide_width,prs.slide_height=Inches(13.333),Inches(7.5)
    def tb(s,x,y,w,h,t,sz=14,b=False):
        f=s.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h)).text_frame; f.word_wrap=True
        for k,l in enumerate(t.split('\n')):
            p=f.paragraphs[0] if k==0 else f.add_paragraph(); r=p.add_run(); r.text=l; r.font.size=Pt(sz); r.font.bold=b
    s=prs.slides.add_slide(prs.slide_layouts[6]); tb(s,1,2,11,1,title,40,True); tb(s,1,3.2,10,.6,'Prepared for '+who,20); tb(s,1,3.9,10,.5,when,16)
    for sl in slides:
        s=prs.slides.add_slide(prs.slide_layouts[6])
        if sl.get('t'): tb(s,.5,.3,12,.7,sl['t'],26,True)
        y=1.3
        for x in sl.get('text',[]): tb(s,.5,y,12,.6 if len(x)<90 else 3,x,13); y+=.6 if len(x)<90 else 3
        n=len(sl.get('tables',[]))+len(sl.get('charts',[])); w=12.3/max(n,1); k=0
        for hdr,rows in sl.get('tables',[]):
            t=s.shapes.add_table(len(rows)+1,len(hdr),Inches(.5+k*w),Inches(y),Inches(w-.2),Inches(.35*(len(rows)+1))).table; k+=1
            for r,row in enumerate([hdr]+rows):
                for c,v in enumerate(row): t.cell(r,c).text=str(v)
        for kind,cats,ser in sl.get('charts',[]):
            d=CategoryChartData(); d.categories=cats
            for nme,v in ser: d.add_series(nme,v)
            s.shapes.add_chart(getattr(X,kind),Inches(.5+k*w),Inches(y),Inches(w-.2),Inches(5),d); k+=1
        if sl.get('pic'):
            from PIL import Image
            b=io.BytesIO(); Image.new('RGB',(900,400),(235,238,242)).save(b,'PNG'); b.seek(0); s.shapes.add_picture(b,Inches(.5),Inches(1.5),Inches(12))
    if legal:
        s=prs.slides.add_slide(prs.slide_layouts[6]); tb(s,.5,.3,12,.7,'Disclaimer',26,True)
        tb(s,.5,1.3,12,5,'Past performance is not a reliable indicator of future results. The value of investments can fall as well as rise and you may not get back the amount invested.\nThis document was prepared by the previous manager and may not be reproduced without written consent.',10)
    b=io.BytesIO(); prs.save(b); return b.getvalue()
Y=['2022','2023','2024','2025']
R={}
R['A bond client, close to ours']=dict(client='CPF',want='fixed-income-pack',title='Quarterly Bond Report',who='Contoso Pension Fund',slides=[
 dict(t='Portfolio overview',truth='bond_summary',text=['Market value $84.2m   Yield to maturity 4.1%   Duration 6.2 years'],tables=[(['Sector','Market value','Weight','Yield'],[['Government','$40.1m','47.6%','3.6%'],['Corporate','$30.2m','35.9%','4.6%'],['Total','$84.2m','100%','4.1%']])]),
 dict(t='Rating breakdown',truth='credit_quality',tables=[(['Rating','Market value','% of portfolio'],[['AAA','$20.0m','23.8%'],['AA','$25.0m','29.7%'],['BBB','$39.2m','46.5%']])],charts=[('BAR_CLUSTERED',['AAA','AA','BBB'],[('Weight',(.238,.297,.465))])]),
 dict(t='Maturity ladder',truth='maturity_profile',charts=[('COLUMN_CLUSTERED',['0-3 yrs','3-5 yrs','5-10 yrs','10+ yrs'],[('% of portfolio',(.2,.3,.3,.2))])]),
 dict(t='Top issuers',truth='bond_holdings',tables=[(['Issuer','Coupon','Maturity','Rating','Weight'],[['Government of Example','3.5%','Jun 2031','AAA','9.1%'],['Woodgrove Financial','4.0%','Mar 2030','A','6.0%']])]),
 dict(t='Performance',truth='performance',tables=[(['Period','Portfolio','Benchmark','Relative'],[['3 months','1.2%','1.0%','0.2%'],['1 year','4.9%','4.4%','0.5%']])],charts=[('LINE',['Jul','Aug','Sep'],[('Portfolio',(100,101,102)),('Benchmark',(100,100.5,101))])]),
 dict(t='Manager comments',truth='bond_commentary',text=['Government bond yields fell over the quarter as inflation eased. Corporate bonds did better than government bonds and the portfolio duration added to returns. We expect central banks to move slowly and prefer higher quality issuers from here.']),
])
R['B equity plus sustainability']=dict(client='FCT',want=None,title='Endowment Equity Review',who='Fabrikam Charitable Trust',slides=[
 dict(t='Sector allocation',truth='sector_weights',tables=[(['Sector','Fund','Index','Active'],[['Technology','24%','22%','+2%'],['Energy','2%','5%','-3%']])]),
 dict(t='Geographic allocation',truth='country_weights',tables=[(['Country','Portfolio','Benchmark','+/-'],[['United States','61%','64%','-3%'],['Japan','8%','6%','+2%']])]),
 dict(t='Ten largest positions',truth='holdings',tables=[(['Company','Sector','Market value','Weight'],[['Contoso Technology','Technology','$2.1m','5.8%'],['Proseware Energy','Energy','$1.2m','3.1%']])]),
 dict(t='Attribution: contributors and detractors',truth='contributors',tables=[(['Stock','Weight','Return','Contribution'],[['Contoso','5.8%','9%','0.5%']]),(['Stock','Weight','Return','Contribution'],[['Fabrikam','4.8%','-9%','-0.4%']])]),
 dict(t='Carbon intensity',truth='carbon_trend',charts=[('LINE',Y,[('Portfolio',(150,140,130,120)),('Benchmark',(180,175,170,165))])]),
 dict(t='Engagement activity',truth='engagement',tables=[(['Company','Theme','Meetings','Outcome'],[['Litware','Board pay','2','Ongoing']])]),
 dict(t='Ethical screens',truth='exclusions',tables=[(['Screen','Threshold','Exposure','Status'],[['Tobacco','0%','0%','Pass']])]),
])
R['C accounting, other words']=dict(client='FCT',want='accounting-pack',title='Custodian Statement',who='Fabrikam Charitable Trust',slides=[
 dict(t='Balance sheet',truth='net_assets',tables=[(['Description','Current','Prior','Change'],[['Investments','$20.1m','$19.8m','$0.3m'],['Cash','$0.4m','$0.5m','-$0.1m'],['Fees payable','-$0.1m','-$0.1m','$0'],['Net assets','$20.4m','$20.2m','$0.2m']])]),
 dict(t='Profit and loss',truth='income_statement',tables=[(['Description','Current','Prior'],[['Dividends','$60k','$58k'],['Interest','$12k','$10k'],['Management fee','-$30k','-$30k'],['Net income','$42k','$38k']])]),
 dict(t='Trade list',truth='transactions',tables=[(['Trade date','Type','Security','Quantity','Price','Net amount'],[['01/07/2026','Buy','Contoso','100','$12.10','-$1,210']])]),
 dict(t='Capital gains',truth='realised_gains',tables=[(['Security','Acquired','Sold','Proceeds','Cost','Gain/loss'],[['Litware','01/02/2024','03/07/2026','$10k','$8k','$2k']])]),
 dict(t='Tax lots still held',truth=None,tables=[(['Security','Acquired','Quantity','Cost','Unrealised gain'],[['Litware','01/02/2024','100','$8k','$2k']])]),
 dict(t='Reclaimable withholding tax',truth=None,tables=[(['Country','Withheld','Treaty rate','Reclaimable'],[['France','$2k','15%','$1k']])]),
])
R['D private markets, mostly new']=dict(client='GGP',want=None,title='Private Markets Report',who='Woodgrove Foundation',slides=[
 dict(t='Commitments and capital calls',truth=None,tables=[(['Fund','Commitment','Called','Distributed','NAV'],[['Growth Fund II','$10m','$6m','$2m','$7m']])]),
 dict(t='IRR and multiples',truth=None,tables=[(['Fund','Vintage','Net IRR','TVPI','DPI'],[['Growth Fund II','2019','14%','1.5x','0.3x']])]),
 dict(t='J-curve',truth=None,charts=[('LINE',Y,[('Net cash flow',(-2,-3,-1,1))])]),
 dict(t='Pipeline',truth=None,text=['Two deals are in final review. We expect to close the logistics investment next quarter and are looking at a health care roll-up in the region.']),
 dict(t='Market outlook',truth='commentary',text=['We expect growth to slow modestly while inflation normalises. Global equities rose over the quarter, and technology led returns. We keep a neutral equity weight tilted to quality companies.']),
])
R['E looks the same, means something else']=dict(client='GBP',want=None,title='Risk Review',who='Northwind Family Office',slides=[
 dict(t='Portfolio summary',truth=None,tables=[(['Measure','Portfolio','Limit'],[['Volatility','9.1%','12%'],['Value at risk','2.1%','3%']])]),
 dict(t='Performance',truth=None,tables=[(['Period','Tracking error','Information ratio','Beta'],[['1 year','2.1%','0.6','0.98']])]),
 dict(t='Top 10 holdings',truth=None,tables=[(['Rank','Security','Contribution to risk','Marginal VaR'],[['1','Contoso','12%','0.3%']])]),
 dict(t='Credit quality',truth=None,text=['Counterparty exposure is spread over four banks. No counterparty holds more than one quarter of cash balances, and collateral is exchanged daily under the usual agreements.']),
 dict(t='Transactions',truth=None,tables=[(['Broker','Trades','Commission','Average cost (bp)'],[['Alpine','42','$8k','3.1']])]),
])
R['F messy: no titles, pictures of tables']=dict(client='GBP',want=None,title='Report',who='Northwind Family Office',slides=[
 dict(t='',truth='holdings',tables=[(['Security','Sector','Market value','Weight','Return'],[['Contoso','Technology','$2.1m','5.8%','3%']])]),
 dict(t='Sector weights',truth='sector_weights',pic=True),
 dict(t='Overview',truth='equity_summary',text=['Market value $24.4m, quarter return 2.1%, year to date 6.2%, dividends $70k'],charts=[('BAR_CLUSTERED',['Contoso','Litware','Proseware'],[('Weight',(.06,.05,.04))])]),
 dict(t='Page 5',truth='fees',tables=[(['Fee','Basis','Rate','Amount'],[['Management','Market value','0.15%','$36k']])]),
],legal=False)
def build(k): r=R[k]; return deck(r['slides'],r['title'],r['who'],r.get('legal',True))

# ---- second set, written after the matcher was fixed; the matcher was not changed for it
H: dict={}
H['G insurer, bonds and books']=dict(client='CPF',title='Investment Accounting Pack',who='An insurer',slides=[
 dict(t='Fixed income snapshot',truth='bond_summary',text=['Average yield 4.4%   Modified duration 4.9   Total assets $310m'],tables=[(['Segment','Value ($m)','Share'],[['Sovereign','120','39%'],['Credit','190','61%']])]),
 dict(t='Holdings by rating band',truth='credit_quality',tables=[(['Band','Value ($m)','Share','No. of issues'],[['AAA','80','26%','12'],['AA','110','35%','20']])]),
 dict(t='When our bonds mature',truth='maturity_profile',charts=[('COLUMN_CLUSTERED',['2027','2028','2029','2030+'],[('Share',(.2,.2,.2,.4))])]),
 dict(t='Statement of financial position',truth='net_assets',tables=[(['Item','30 Jun 2026','31 Mar 2026'],[['Investments','310','301'],['Cash','4','6'],['Creditors','-2','-2']])]),
 dict(t='Solvency capital by asset class',truth=None,tables=[(['Asset class','Market value','Capital charge','Rating'],[['Corporate bonds','190','14','A']])]),
 dict(t='Charges for the period',truth='fees',tables=[(['Charge','Rate p.a.','Amount'],[['Management','0.15%','$120k']])]),
])
H['H foundation, green mandate']=dict(client='FCT',title='Responsible Investment Update',who='A foundation',slides=[
 dict(t='ESG scorecard',truth='esg_summary',tables=[(['Theme','Fund','Index'],[['Environmental','6.1','5.8'],['Social','6.0','5.9'],['Governance','7.0','6.6']])]),
 dict(t='Financed emissions over time',truth='carbon_trend',charts=[('LINE',Y,[('Fund',(150,140,130,120)),('Index',(180,175,170,165))])]),
 dict(t='Biggest carbon contributors',truth='top_emitters',tables=[(['Company','Industry','Weight','tCO2e / $m','% of total'],[['Proseware Energy','Energy','2%','700','18%']])]),
 dict(t='Proxy voting record',truth=None,tables=[(['Company','Resolution','Vote','Result'],[['Litware','Board pay','Against','Passed']])]),
 dict(t='Our conversations with companies',truth='engagement',tables=[(['Company','Issue','Status'],[['Litware','Water use','Open']])]),
 dict(t='SDG alignment',truth=None,charts=[('BAR_CLUSTERED',['Climate','Health','Water'],[('Revenue share',(.1,.2,.05))])]),
])
H['I family, simple equity pack']=dict(client='GBP',title='Quarterly Letter',who='A family',slides=[
 dict(t='Where you stand',truth='equity_summary',text=['Your portfolio is worth $12.4m, up 2.1% this quarter and 6.0% this year. It paid $31k of dividends.']),
 dict(t='What you own',truth='holdings',tables=[(['Name','Value','% of portfolio'],[['Contoso','$0.8m','6.4%']])]),
 dict(t='How you did',truth='performance',tables=[(['','You','Market'],[['Quarter','2.1%','1.9%'],['Year','6.0%','5.5%']])]),
 dict(t='Winners and losers',truth='contributors',tables=[(['Winners','Return'],[['Litware','12%']]),(['Losers','Return'],[['Fabrikam','-8%']])]),
 dict(t='What moved markets',truth='commentary',text=['Shares rose for a third quarter as price rises slowed and central banks hinted at lower rates. Technology and health care companies did best while energy fell with the oil price. We made no big changes this quarter.']),
 dict(t='Money in and out',truth='transactions',tables=[(['Date','What','Amount'],[['3 Jul','Withdrawal','-$50k'],['1 Aug','Dividend','$2k']])]),
 dict(t='Gifts made this year',truth=None,tables=[(['Date','Charity','Amount'],[['4 Jul','Food bank','$5k']])]),
])

# ---- third set, written after otpl/compare.py was tuned on R and H; the matching was not changed for it
N: dict = {}
N['J charity, mixed']=dict(client='FCT',title='Investment Committee Paper',who='A charity',slides=[
 dict(t='Fund at a glance',truth='equity_summary',text=['Valuation $18.2m','Quarter +1.8%','Income received $44k'],charts=[('BAR_CLUSTERED',['Contoso','Litware','Fabrikam'],[('Size of position',(.06,.05,.04))])]),
 dict(t='Where the money is invested',truth='country_weights',tables=[(['Market','Fund %','Index %'],[['United States','60%','63%'],['Japan','8%','6%'],['Germany','4%','3%']])]),
 dict(t='Industry breakdown',truth='sector_weights',charts=[('PIE',['Technology','Health care','Energy','Financials'],[('Fund',(.3,.2,.1,.4))])]),
 dict(t='Voting and dialogue',truth='engagement',tables=[(['Company','Subject','Next step'],[['Litware','Water use','Meet the chair']])]),
 dict(t='What we will not own',truth='exclusions',tables=[(['Activity','Our limit','Held today'],[['Tobacco','0%','0%'],['Thermal coal','5%','1%']])]),
 dict(t='Spending rule and distributions',truth=None,tables=[(['Year','Opening value','Spending rate','Distribution'],[['2026','$18m','4%','$720k']])]),
 dict(t='Investment committee calendar',truth=None,tables=[(['Date','Meeting','Papers due'],[['12 Sep','Q3 review','5 Sep']])]),
])
N['K corporate treasury']=dict(client='CPF',title='Treasury Portfolio Report',who='A company',slides=[
 dict(t='Rating distribution',truth='credit_quality',charts=[('PIE',['AAA','AA','A','BBB'],[('Exposure',(.2,.3,.3,.2))])]),
 dict(t='Bonds held',truth='bond_holdings',tables=[(['Description','Coupon %','Matures','S&P rating','Value'],[['Woodgrove Financial 4%','4.0','Mar 2030','A','$1.2m']])]),
 dict(t='Bond market review',truth='bond_commentary',text=['Yields on government bonds declined and credit spreads were little changed. The portfolio kept a duration close to six years, and we added to investment grade corporate issuers. Central banks are expected to cut rates slowly.']),
 dict(t='Purchases and sales',truth='transactions',tables=[(['Settled','Buy/sell','Bond','Nominal','Price','Consideration'],[['3 Jul 2026','Buy','Woodgrove 4%','500,000','99.2','$496k']])]),
 dict(t='Realised results',truth='realised_gains',tables=[(['Bond','Sale date','Book cost','Proceeds','Profit'],[['Fabrikam 3%','4 Aug 2026','$200k','$204k','$4k']])]),
 dict(t='Cash forecast',truth=None,charts=[('COLUMN_CLUSTERED',['Oct','Nov','Dec'],[('Net cash',(2,-1,3))])]),
 dict(t='Counterparty limits',truth=None,tables=[(['Bank','Rating','Limit','Used'],[['Alpine Bank','A','$20m','$12m']])]),
])

# ---- the ones the app offers to try: one per outcome
OFFERED = {"bonds": ("A bond client, close to ours", "Bond report: a pension fund, close to one of ours"),
           "equity-and-sustainability": ("B equity plus sustainability", "Equity review: an endowment, pages from two of our reports"),
           "accounting": ("C accounting, other words", "Custodian statement: a trust, with two pages we don't have"),
           "private-markets": ("D private markets, mostly new", "Private markets report: a foundation, mostly new to us")}
