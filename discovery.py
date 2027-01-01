"""Public listing adapters. No hidden APIs, no login, no seat-selection endpoint.
Only explicit facts from a bounded public card are accepted."""
import re, datetime as dt, unicodedata
from html.parser import HTMLParser
from urllib.parse import urljoin,urlparse
from inventory import norm, compact, TIME
DATE=r'(\d{4})[/.年](\d{1,2})[/.月](\d{1,2})日?(?:\([^)]*\))?'
def dates(text):
    out=[]
    for m in re.finditer(DATE,norm(text)):
        try:out.append((dt.date(*map(int,m.groups())).isoformat(),m.start(),m.end()))
        except ValueError:pass
    return out
class Node:
    def __init__(self,tag='',attrs=None):self.tag=tag;self.attrs=attrs or {};self.children=[]
    def text(self):return norm(' '.join(c.text() if isinstance(c,Node) else c for c in self.children))
    def leaves(self):
        if self.tag in ('script','style','noscript'):return
        if self.tag in ('h1','h2','h3','h4','h5','p','dt','dd','time','a','span','div','li') and not any(isinstance(c,Node) and c.tag not in ('img','br','i','b','strong','em','small','sup') for c in self.children):
            t=self.text()
            if t:yield t
        else:
            for c in self.children:
                if isinstance(c,Node):yield from c.leaves()
                elif norm(c):yield norm(c)
    def walk(self):
        yield self
        for c in self.children:
            if isinstance(c,Node):yield from c.walk()
class Tree(HTMLParser):
    VOID={'img','input','br','hr','meta','link','area','base','col','embed','param','source','track','wbr'}
    def __init__(self,html):
        super().__init__(convert_charrefs=True);self.root=Node();self.stack=[self.root];self.feed(html)
    def handle_starttag(self,tag,attrs):
        n=Node(tag,dict(attrs));self.stack[-1].children.append(n)
        if tag not in self.VOID:self.stack.append(n)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.VOID:self.handle_endtag(tag)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i].tag==tag:del self.stack[i:];break
    def handle_data(self,data):
        if not any(x.tag in ('script','style','noscript') for x in self.stack):self.stack[-1].children.append(data)
def safe_link(base,href,pat):
    u=urljoin(base,href or '')
    return u if urlparse(u).scheme=='https' and urlparse(u).hostname==urlparse(base).hostname and re.search(pat,urlparse(u).path) else ''
def cards(html,base,pattern):
    # smallest public card containing a link to one title and exactly scoped facts
    root=Tree(html).root
    for n in root.walk():
        if n.tag not in ('li','article','section','div','tr','a'):continue
        links={safe_link(base,x.attrs.get('href'),pattern) for x in n.walk() if x.tag=='a'}-{''}
        if len(links)!=1:continue
        t=n.text()
        if not 15<len(t)<1800 or not dates(t):continue
        yield n,next(iter(links))
def canon(s):return re.sub(r'[\s「」『』【】（）()・･／/‐―－-]','',unicodedata.normalize('NFKC',s)).casefold()
def eplus_list(html,base,now):
    found={}
    for n,url in cards(html,base,r'^/sf/detail/\d+'):
        t=n.text(); ds=dates(t)
        if len(ds)!=1 or '東京都' not in t or 'リセール' in t or '抽選' in t:continue
        if not now.date().isoformat()<=ds[0][0]<=(now.date()+dt.timedelta(days=45)).isoformat():continue
        op=re.search(r'開演\s*[:：]\s*('+TIME+')',t)
        if not op:continue
        statuses=[x for x in ('受付中','予定枚数終了','受付前','受付終了') if x in t]
        if len(statuses)!=1 or '先着' not in t:continue
        # Require distinct title and venue elements, not an unscoped page.
        ls=list(n.leaves());venue_candidates=[re.sub(r'\s*\(東京都\).*','',x).strip() for x in ls if re.search(r'\(東京都\)',x) and not dates(x) and '開演' not in x]
        if len(set(venue_candidates))!=1:continue
        venue=venue_candidates[0]
        if len(venue)>100 or not venue:continue
        title_candidates=[]
        for x in n.walk():
            if x.tag not in ('h2','h3','h4','a'):continue
            txt=x.text()
            if 1<len(txt)<=160 and not dates(txt) and '東京都' not in txt and not any(k in txt for k in ('受付中','予定枚数終了','開演','詳細','チケットを買う','先着')):
                title_candidates.append(txt)
        if not title_candidates:
            # The list sometimes puts '先着' in its own badge, followed by title.
            for i,x in enumerate(ls):
                if x.startswith('先着') and len(x)>2 and len(x)<=160:title_candidates.append(x[2:].strip())
                elif x=='先着' and i+1<len(ls) and 1<len(ls[i+1])<=160 and not dates(ls[i+1]) and '東京都' not in ls[i+1]:title_candidates.append(ls[i+1])
            # Title may be the leaf immediately preceding the explicitly Tokyo venue.
            if not title_candidates:
                for i,x in enumerate(ls):
                    if '(東京都)' in x and i>0 and 1<len(ls[i-1])<=160 and not dates(ls[i-1]) and ls[i-1] not in statuses:title_candidates.append(ls[i-1])
        if not title_candidates:continue
        title=max(title_candidates,key=len)
        if canon(title)==canon(venue):continue
        date=ds[0][0];time=op[1].zfill(5);st={'受付中':'on_sale','予定枚数終了':'soldout','受付前':'upcoming','受付終了':'closed'}[statuses[0]]
        key=(canon(title),canon(venue),date,time)
        found[key]=dict(title=title,venue=venue,start=date,end=date,url=url,sessions=[dict(date=date,time=time,status=st,updated=now.isoformat(),url=url,channel='イープラス',statusNote='先着受付の表示（残席数は未確認）')])
    return list(found.values())
def corich_list(html,base,now):
    found={}
    for n,url in cards(html,base,r'^/stage/\d+/?$'):
        t=n.text();ds=dates(t)
        if len(ds)!=2 or '(東京都)' not in t or ds[0][0]>ds[1][0] or ds[1][0]<now.date().isoformat():continue
        if ds[0][0]>(now.date()+dt.timedelta(days=180)).isoformat():continue
        if 'デモ用' in t:continue
        ls=list(n.leaves());venues=[re.sub(r'\s*\(東京都\).*','',x).strip() for x in ls if '(東京都)' in x and not dates(x)]
        titles=[x.text() for x in n.walk() if x.tag=='a' and safe_link(base,x.attrs.get('href'),r'^/stage/\d+/?$')==url and 1<len(x.text())<150 and not dates(x.text())]
        if not titles or len(set(venues))!=1:continue
        title=max(titles,key=len);venue=venues[0]
        if not venue or len(venue)>100:continue
        found[url]=dict(title=title,venue=venue,start=ds[0][0],end=ds[1][0],url=url,sessions=[])
    return list(found.values())
def pia_detail(html,base,now):
    # General sale for a multi-day period is NOT per-performance inventory.
    # Parse only explicit sales row; single day with explicit opening time qualifies.
    root=Tree(html).root;found={}
    for n in root.walk():
        if n.tag not in ('li','tr','article','div'):continue
        t=n.text();ds=dates(t)
        if not 25<len(t)<700 or '一般発売' not in t or '(東京都)' not in t or any(x in t for x in ('リセール','抽選','先行')):continue
        if len(ds)<1 or len(ds)>3:continue
        m=re.search(r'一般発売\s*/\s*(.+?)\s*(?='+DATE+r')',t)
        if not m:continue
        title=m[1].strip();end=ds[1][0] if len(ds)>=2 and re.search(r'[~〜～-]',t[ds[0][2]:ds[1][1]]) else ds[0][0];start=ds[0][0]
        endindex=ds[1][2] if end!=start else ds[0][2]
        text=t[endindex:];v=re.match(r'\s*(.*?)\s*\(東京都\)',text)
        if not v or not v[1] or len(v[1])>100:continue
        venue=v[1].strip()
        if start>end or end<now.date().isoformat():continue
        sales=[];sessions=[]
        status='on_sale' if '販売期間中' in text else 'soldout' if '予定枚数終了' in text else 'unknown'
        if status=='on_sale':
            z=re.search(r'販売期間中\s*[~〜～]\s*'+DATE+r'\s*('+TIME+')',text)
            if z:
                try:deadline=dt.date(*map(int,z.groups()[:3])).isoformat();sales.append(dict(date=deadline,time=z.groups()[3].zfill(5),kind='general_end',label='ぴあ一般発売',url=base,channel='チケットぴあ'))
                except ValueError:pass
        opening=re.search(r'開演\s*[:：]\s*('+TIME+')',text)
        if start==end and opening and status!='unknown':sessions=[dict(date=start,time=opening[1].zfill(5),status=status,updated=now.isoformat(),url=base,channel='チケットぴあ')]
        found[(canon(title),canon(venue),start,end)]=dict(title=title,venue=venue,start=start,end=end,url=base,sales=sales,sessions=sessions,listings=[dict(start=start,end=end,status=status,channel='チケットぴあ',updated=now.isoformat(),url=base)])
    return list(found.values())

def green_sessions(html, start,end,now,url):
    """Time × day matrix on public Theater Green detail pages.
    A cast code or circle indicates a scheduled performance, not a seat."""
    from inventory import Tables
    out={}
    for r in Tables(html).tables:
        if not r or len(r[0])<2:continue
        m=re.fullmatch(r'(\d{4})年(\d{1,2})月',compact(r[0][0]))
        if not m:continue
        cols=[]
        for c in r[0][1:]:
            z=re.fullmatch(r'(\d{1,2})日?\(([月火水木金土日])\)',compact(c))
            try:
                d=dt.date(int(m[1]),int(m[2]),int(z[1])) if z else None
                cols.append(d.isoformat() if d and '月火水木金土日'[d.weekday()]==z[2] else None)
            except ValueError:cols.append(None)
        for row in r[1:]:
            if len(row)!=len(cols)+1 or not re.fullmatch(TIME,compact(row[0])):continue
            for date,c in zip(cols,row[1:]):
                if date and start<=date<=end and date>=now.date().isoformat() and re.fullmatch(r'(?:[○〇●◎△]|\[[0-9A-Za-z]+\])',compact(c)):
                    time=compact(row[0]).zfill(5)
                    out[(date,time)]=dict(date=date,time=time,status='unknown',updated=now.isoformat(),url=url,channel='劇場公式',statusNote='上演日時確認済み、残席未確認')
    return list(out.values())

def lawson_list(html,base,now):
    root=Tree(html).root;found={}
    for n in root.walk():
        if n.tag not in ('article','div','li','section'):continue
        h=[x.text() for x in n.walk() if x.tag=='h3' and 1<len(x.text())<150]
        if len(h)!=1:continue
        t=n.text()
        if len(t)>1800 or '公演日' not in t or '会場' not in t or '受付期間' not in t:continue
        m=re.search(r'公演日\s*:\s*(.*?)\s*会場\s*:\s*(.*?)\s*\(東京都\)',t)
        if not m:continue
        ds=dates(m[1]);venue=m[2].strip()
        if len(ds) not in (1,2) or not venue or len(venue)>100:continue
        start,end=ds[0][0],ds[-1][0]
        if start>end or end<now.date().isoformat() or start>(now.date()+dt.timedelta(days=180)).isoformat():continue
        # Discrete dates separated by a middle dot are not a continuous range.
        if len(ds)==2 and not re.search(r'[~〜～-]',m[1]):continue
        suffix=t[m.end():]
        if '先着' not in suffix or '一般発売' not in suffix or '抽選' in suffix or 'リセール' in suffix:continue
        if suffix.count('受付期間')!=1:continue
        period=suffix.split('受付期間',1)[1]
        st='on_sale' if '発売中' in period else 'soldout' if '予定枚数終了' in period else 'upcoming' if '発売前' in period else 'closed' if '受付終了' in period else 'unknown'
        z=re.search(DATE+r'\s*('+TIME+r')\s*[~〜～-]\s*'+DATE+r'\s*('+TIME+r')',period)
        sales=[]
        if z:
            try:
                a=dt.datetime(*map(int,z.groups()[:3]),*map(int,z.groups()[3].split(':')),tzinfo=now.tzinfo)
                b=dt.datetime(*map(int,z.groups()[4:7]),*map(int,z.groups()[7].split(':')),tzinfo=now.tzinfo)
                if st=='on_sale' and not a<=now<=b:st='unknown'
                sales=[dict(date=a.date().isoformat(),time=a.strftime('%H:%M'),kind='general',label='ローチケ一般発売',channel='ローチケ',url=base),dict(date=b.date().isoformat(),time=b.strftime('%H:%M'),kind='general_end',label='ローチケ一般発売',channel='ローチケ',url=base)]
            except ValueError:pass
        listing=dict(start=start,end=end,status=st,channel='ローチケ',updated=now.isoformat(),url=base)
        sessions=[dict(date=start,time='',status='unknown',updated=now.isoformat(),url=base,channel='ローチケ',statusNote='上演日確認済み。開演時刻・回別残席未確認')] if start==end else []
        found[(canon(h[0]),canon(venue),start,end)]=dict(title=h[0],venue=venue,start=start,end=end,url=base,sales=sales,sessions=sessions,listings=[listing])
    return list(found.values())
