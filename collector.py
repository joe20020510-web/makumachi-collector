#!/usr/bin/env python3
"""Public factual metadata collector. No login, payment pages, browser bypass or AI.
Robots checks fail closed; per-source limits. Only explicit evidence becomes inventory."""
import argparse, datetime as dt, hashlib, json, re, sys, time, unicodedata
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse, urljoin
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener
from urllib.robotparser import RobotFileParser
from urllib.error import HTTPError
from zoneinfo import ZoneInfo
from inventory import rows_shiki, rows_eplus
from discovery import eplus_list, corich_list, pia_detail, canon, green_sessions, lawson_list
ROOT=Path(__file__).resolve().parent
JST=ZoneInfo('Asia/Tokyo')
UA='MakumachiCatalog/1.0 (public event metadata; no booking)'
NOW=lambda:dt.datetime.now(JST)
def clean(s): return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',str(s or ''))).strip()
def stamp():return NOW().isoformat(timespec='seconds')
def digest(s):return hashlib.sha256(s.encode()).hexdigest()[:20]
def day(s):
    try:return dt.date.fromisoformat(str(s)[:10]).isoformat()
    except (ValueError,TypeError):return None
def tokyo_date(y,m,d):
    try:return dt.date(int(y),int(m),int(d)).isoformat()
    except (ValueError,TypeError):return None
def url_ok(s):
    try:
        u=urlparse(s);return bool(u.scheme=='https' and u.hostname and not u.username and not u.password and u.port in (443,None))
    except ValueError:return False
def origin(s):
    u=urlparse(s);return (u.scheme,u.hostname,u.port)
class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not url_ok(newurl) or origin(req.full_url)!=origin(newurl):raise ValueError('別オリジンへの転送は確認が必要')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
OPENER=build_opener(SafeRedirect)
class Fetcher:
    def __init__(self):self.robots={};self.last={};self.cache={}
    def request(self,url,limit=2_000_000):
        if not url_ok(url):raise ValueError('HTTPSのみ')
        host=origin(url)
        delay=max(0,2-(time.monotonic()-self.last.get(host,0)))
        if delay:time.sleep(delay)
        self.last[host]=time.monotonic()
        with OPENER.open(Request(url,headers={'User-Agent':UA,'Accept':'text/html,application/ld+json,text/plain;q=0.8'}),timeout=15) as r:
            if r.status!=200:raise ValueError('HTTP '+str(r.status))
            body=r.read(limit+1)
            if len(body)>limit:raise ValueError('ページ容量上限')
            enc=r.headers.get_content_charset() or 'utf-8'
            return body.decode(enc,errors='replace')
    def allowed(self,url):
        u=urlparse(url);key=origin(url)
        if key not in self.robots:
            ru=f'{u.scheme}://{u.netloc}/robots.txt';rp=RobotFileParser();rp.set_url(ru)
            try:rp.parse(self.request(ru,300000).splitlines());self.robots[key]=rp
            except HTTPError as e:
                if e.code==404:
                    rp.parse(['User-agent: *','Disallow:']);self.robots[key]=rp
                else:self.robots[key]=None
            except Exception:self.robots[key]=None
        rp=self.robots[key]
        if rp is None or not rp.can_fetch(UA,url):raise PermissionError('robots.txt の許可を確認できません')
        if (rp.crawl_delay(UA) or rp.crawl_delay('*') or 0)>10:raise PermissionError('指定巡回間隔が長いため自動取得を保留')
        delay=rp.crawl_delay(UA) or rp.crawl_delay('*') or 2
        wait=delay-(time.monotonic()-self.last.get(key,0))
        if wait>0:time.sleep(wait)
    def fetch(self,url):
        if url not in self.cache:
            self.allowed(url);self.cache[url]=self.request(url)
        return self.cache[url]
def render_public_schedule(url,fetcher,listing=False):
    """Optional JS rendering of the allowed public page only, not a booking flow."""
    try:from playwright.sync_api import sync_playwright
    except ImportError:return ''
    # Raw page must have been successfully fetched first. Never retry blocked pages.
    if url not in fetcher.cache:return ''
    rp=fetcher.robots.get(origin(url))
    if rp is None or not rp.can_fetch(UA,url):return ''
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(headless=True)
            try:
                context=browser.new_context(user_agent=UA,locale='ja-JP',timezone_id='Asia/Tokyo',service_workers='block')
                page=context.new_page()
                requests=0
                def route(r):
                    nonlocal requests
                    u=r.request.url
                    if (requests>=70 or r.request.method!='GET' or not url_ok(u) or origin(u)!=origin(url)
                        or r.request.resource_type in ('image','media','font') or not rp.can_fetch(UA,u)
                        or re.search(r'/[^/?]*(?:login|reserve|booking|purchase|checkout|payment)[^/?]*',urlparse(u).path,re.I)):
                        r.abort();return
                    if r.request.resource_type=='document' and u!=url:
                        r.abort();return
                    requests+=1;r.continue_()
                page.route('**/*',route)
                page.goto(url,wait_until='domcontentloaded',timeout=15000)
                try:page.wait_for_function("Array.from(document.querySelectorAll('a')).some(a=>a.href.includes('/sf/detail/')) && /開演/.test(document.body.innerText)" if listing else "Array.from(document.querySelectorAll('table')).some(t=>/昼/.test(t.textContent)&&/夜/.test(t.textContent)&&/[0-9]{1,2}:[0-9]{2}/.test(t.textContent))",timeout=10000)
                except Exception:pass
                return page.content() if page.url==url else ''
            finally:browser.close()
    except Exception:return ''

class Page(HTMLParser):
    BLOCK={'h1','h2','h3','h4','h5','p','div','li','td','th','tr','br','dt','dd','section','article','main'}
    def __init__(self,html):
        super().__init__(convert_charrefs=True);self.lines=[];self.current=[];self.links=[];self.anchor=None;self.ld=[];self.script=None;self.skip=0;self.headings=[];self.heading=None;self.feed(html);self.flush()
    def flush(self):
        s=clean(''.join(self.current));self.current=[]
        if s:self.lines.append(s)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='script':
            self.script=[] if 'ld+json' in a.get('type','') else None;self.skip+=1
        elif tag=='style':self.skip+=1
        elif self.skip:return
        elif tag in self.BLOCK:self.flush()
        if tag in ('h1','h2') and not self.skip:self.heading=[tag,[]]
        if tag=='a' and not self.skip:self.anchor=[a.get('href',''),[]]
        if tag=='img' and not self.skip and a.get('alt'):self.current.append(' '+a['alt']+' ')
    def handle_endtag(self,tag):
        if tag=='script':
            if self.script is not None:
                try:self.ld.append(json.loads(''.join(self.script)))
                except (json.JSONDecodeError,TypeError):pass
            self.script=None;self.skip=max(0,self.skip-1);return
        if tag=='style':self.skip=max(0,self.skip-1);return
        if self.skip:return
        if self.heading and tag==self.heading[0]:self.headings.append((tag,clean(''.join(self.heading[1]))));self.heading=None
        if tag=='a' and self.anchor:self.links.append((self.anchor[0],clean(''.join(self.anchor[1]))));self.anchor=None
        if tag in self.BLOCK:self.flush()
    def handle_data(self,data):
        if self.skip:
            if self.script is not None:self.script.append(data)
        else:
            self.current.append(data)
            if self.anchor:self.anchor[1].append(data)
            if self.heading:self.heading[1].append(data)
def walk(x):
    if isinstance(x,dict):
        yield x
        for v in x.values():yield from walk(v)
    elif isinstance(x,list):
        for v in x:yield from walk(v)
def get_type(d):
    a=d.get('@type',[])
    return {str(x).split('/')[-1] for x in (a if isinstance(a,list) else [a])}
def identity(source,title,venue,start,end):
    return source['id']+'-'+digest('|'.join([clean(title),clean(venue),start,end]))
def event(source,title,venue,start,end,url,**kw):
    return dict(id=identity(source,title,venue,start,end),title=title,org=source['name'],venue=venue,genre=source['genre'],start=start,end=end,url=url,sourceId=source['id'],updated=stamp(),price=None,offers=[],sales=[],sessions=[],status='unknown',statusNote='',note='',**{} ) | kw
def offer_price(o):
    if o.get('priceCurrency')!='JPY':return None
    try:
        n=float(o.get('price'));return int(n) if n>=0 and n.is_integer() else None
    except (ValueError,TypeError):return None
def jsonld_events(page,source,url):
    results=[]
    for n in walk(page.ld):
        types=get_type(n)
        if not types.intersection({'Event','TheaterEvent','DanceEvent','MusicEvent','Festival'}) or 'EventSeries' in types:continue
        start=day(n.get('startDate'));end=day(n.get('endDate')) or start
        title=clean(n.get('name'))
        loc=n.get('location')
        if not isinstance(loc,dict):continue
        addr=loc.get('address',{})
        if not isinstance(addr,dict):addr={'addressRegion':str(addr)}
        region=clean(addr.get('addressRegion'));venue=clean(loc.get('name'))
        # Never classify all-tour events as Tokyo just because the source is a Tokyo theater.
        if region and not re.search(r'東京都|東京|\bTokyo\b',region,re.I):continue
        if not region and not (source.get('venue') and clean(source['venue'])==venue):continue
        if not title or not start or not end or end<start or end<NOW().date().isoformat():continue
        eurl=urljoin(url,str(n.get('url') or url))
        if not url_ok(eurl):eurl=url
        e=event(source,title,venue,start,end,eurl)
        offer=n.get('offers',[]);offer=offer if isinstance(offer,list) else [offer]
        offer=[o for o in offer if isinstance(o,dict) and 'AggregateOffer' not in get_type(o)]
        if re.search(r'Cancelled|Postponed|Rescheduled',str(n.get('eventStatus','')),re.I):
            e['status']='unknown';e['note']='公演状態が変更されています。公式情報を確認。';results.append(e);continue
        amounts=[p for p in map(offer_price,offer) if p is not None]
        if amounts:e['price']=min(amounts)
        seen=[]
        for o in offer:
            avail=str(o.get('availability','')).split('/')[-1]
            valid=day(o.get('validFrom'))
            if valid:e['sales'].append(dict(date=valid,kind='general',label='公式構造化データ 販売開始',time=''))
            # Only explicit availability and single occurrence, not a long run or future offer.
            if valid and valid>NOW().date().isoformat():continue
            if start==end and avail in ('InStock','LimitedAvailability','SoldOut','OutOfStock'):seen.append(avail)
        if start==end:
            e['sessions']=[dict(date=start,time=str(n.get('startDate'))[11:16] if 'T' in str(n.get('startDate')) else '',status='unknown',updated=e['updated'],url=eurl,channel='公式' if source['id'] not in ('lawson-play',) else 'ローチケ')]
        if seen and len(seen)==len(offer):
            if 'InStock' in seen:e['status']='available'
            elif 'LimitedAvailability' in seen:e['status']='limited'
            elif all(x in ('SoldOut','OutOfStock') for x in seen):e['status']='soldout'
            e['statusNote']='公式構造化データの明示的な在庫情報。売切れ・変更の可能性あり。'
            e['sessions']=[dict(date=start,time=str(n.get('startDate'))[11:16] if 'T' in str(n.get('startDate')) else '',status=e['status'],updated=e['updated'],url=eurl,channel='ローチケ' if source['id']=='lawson-play' else '公式')]
        results.append(e)
    return results
DATE=r'(?:(\d{4})年\s*)?(\d{1,2})月\s*(\d{1,2})日'
def exact_dates(s,default_year=None):
    result=[]
    for m in re.finditer(DATE,clean(s)):
        y,mo,da=m.groups()
        if y or default_year:
            val=tokyo_date(y or default_year,mo,da)
            if val:result.append(val)
    return result
def range_match(s):
    s=clean(s)
    r=re.search(r'(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日(?:\([^)]*\)|\[[^]]*\])?\s*[-~〜～–—]\s*(?:(\d{4})年\s*)?(\d{1,2})月\s*(\d{1,2})日',s)
    if not r:return None
    y,m,d,y2,m2,d2=r.groups();a=tokyo_date(y,m,d);b=tokyo_date(y2 or (int(y)+(int(m2)<int(m))),m2,d2)
    return (a,b) if a and b and b>=a else None
def nearby_date(s,show_start):
    # Resolve missing year to closest date in the 18 months before or 30 days after start.
    start=dt.date.fromisoformat(show_start);out=[]
    for m in re.finditer(DATE,clean(s)):
        y,mo,da=m.groups()
        candidates=[tokyo_date(y,mo,da)] if y else [tokyo_date(z,mo,da) for z in (start.year-1,start.year,start.year+1)]
        valid=[x for x in candidates if x and -550<=(dt.date.fromisoformat(x)-start).days<=30]
        if valid:out.append(max(valid))
    return out
def times(s):return re.findall(r'(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d',s)
def normtime(s):
    t=times(s)
    return t[0].zfill(5) if t else ''
def takarazuka(page,source,url):
    if not re.search(r'/ticket_tokyo\.html$',url):return []
    # Only Tokyo detail, public explicit schedule labels, no prose copying.
    lines=page.lines;idx=next((i for i,x in enumerate(lines) if x=='東京宝塚劇場公演'),None)
    if idx is None:return []
    pi=next((i for i,x in enumerate(lines[idx:idx+80],idx) if x.startswith('公演期間:') and range_match(x)),None)
    if pi is None:return []
    dates=range_match(lines[pi]);start,end=dates
    title='／'.join(re.findall(r'『([^』]+)』',' '.join(lines[idx:pi])))
    if not title:return []
    e=event(source,title,'東京宝塚劇場',start,end,url,genre='宝塚')
    label='先行抽選'; group=''
    for line in lines[pi+1:]:
        if line in ('宝塚友の会','宝塚歌劇共通ID+(プラス)'):group=line
        if '抽選方式' in line and len(line)<40:label=group+' '+line.strip('■「」')
        kind=None
        if line.startswith('申込期間:'):
            ds=nearby_date(line,start); ts=times(line)
            if len(ds)==2:
                for k,d,t in zip(['lottery_start','lottery_end'],ds,(ts+['',''])[:2]):e['sales'].append(dict(kind=k,date=d,time=t.zfill(5) if t else '',label=label))
        elif line.startswith(('結果照会:','抽選結果発表:')):
            kind='result'
        elif line.startswith('一般前売') and ('前売開始' in line or '発売開始' in line):
            kind='general';label='一般前売'
        if kind:
            ds=nearby_date(line,start)
            if len(ds)==1:e['sales'].append(dict(kind=kind,date=ds[0],time=normtime(line),label=label))
    if any(s['kind']=='general' and s['date']>NOW().date().isoformat() for s in e['sales']):e['status']='upcoming'
    return [e]
def nntt(page,source,url):
    # One explicitly dated Tokyo detail page; reject ambiguous multi-period listings.
    m=re.search(r'/(opera|ballet|play|dance)/[^/]+/(?:index\.html)?$',url)
    if not m:return []
    ranges=[range_match(x) for x in page.lines if range_match(x)]
    if len(set(ranges))!=1:return []
    title=next((x for tag,x in page.headings if tag=='h1' and x not in ('新国立劇場','公演情報') and 2<=len(x)<=100),None)
    if not title:return []
    start,end=ranges[0]
    genre={'opera':'オペラ','ballet':'バレエ','play':'演劇','dance':'ダンス'}[m.group(1)]
    venue='新国立劇場'
    for v in ('オペラパレス','中劇場','小劇場'):
        if any(x==v or x=='新国立劇場 '+v for x in page.lines):venue+=' '+v;break
    result=event(source,title,venue,start,end,url,genre=genre,note='U25/U39の対象公演・対象回は優待案内で要確認')
    for line in page.lines:
        if len(line)>100:continue
        for k,pat in [('general',r'一般発売(?:日)?[:：]'),('presale',r'会員先行販売(?:期間)?[:：]')]:
            if not re.search(pat,line):continue
            ds=exact_dates(line)
            if ds:result['sales'].append(dict(date=ds[0],kind=k,label='一般発売' if k=='general' else '会員先行',time=normtime(line)))
            if k=='presale' and len(ds)==2:result['sales'].append(dict(date=ds[1],kind='presale_end',label='会員先行終了',time=''))
    return [result]
def youth(page,source,url):
    text=' '.join(page.lines)
    if not ('U25優待' in text and '25歳以下' in text and 'U39' in text and '39歳以下' in text):return []
    rows=[]
    for id,label,age in [('nntt-u25','U25優待',25),('nntt-u39','U39優待',39)]:
        rows.append(dict(updateProgram=id,label=label,maxAge=age,verified=stamp(),url=url))
    return rows
def horipro(page,source,url):
    # Prefer a single Tokyo ticket-news article with an explicit year and title.
    if not re.search(r'/news/[^/]+_ticket/?$',url):return []
    titleline=next((x for tag,x in page.headings if '東京公演' in x and '『' in x),None)
    if not titleline:return []
    title=re.search(r'『([^』]+)』',titleline)
    if not title:return []
    title=title.group(1);lines=page.lines
    ix=next((i for i,x in enumerate(lines) if x.startswith('期間:') and range_match(x)),None)
    if ix is None:return []
    start,end=range_match(lines[ix])
    venue=next((x.split(':',1)[1].strip() for x in lines[ix:ix+8] if x.startswith('会場:')),None)
    if not venue:return []
    result=event(source,title,venue,start,end,url,genre='ミュージカル')
    for i,line in enumerate(lines):
        if not line.startswith('■'):continue
        block=' '.join(lines[i:i+8])
        if re.search(r'U[- ]?25',line,re.I) and '25歳以下' in block:
            amount=re.search(r'価格:([\d,]+)円',block)
            o=dict(label='U25',kind='age',maxAge=25,studentOnly=False,price=int(amount.group(1).replace(',','')) if amount else None,ageOn='performance' if '観劇日当日' in block else 'unknown',conditions='25歳以下。本人確認書類・当日引換・その他条件は公式で確認。',url=url,status='unknown',updated=stamp())
            if '終了いたしました' in line:o['status']='closed'
            result['offers'].append(o)
        if re.search(r'一般発売|U[- ]?25',line,re.I):
            ds=nearby_date(' '.join(lines[i+1:i+3]),start)
            if len(ds)==1:result['sales'].append(dict(date=ds[0],kind='special' if '25' in line else 'general',label='U25発売' if '25' in line else '一般発売',time=normtime(' '.join(lines[i+1:i+3]))))
    return [result]
def shiki(page,source,url):
    # Explicit news text for a single Tokyo production. A missing year on ticket date is not inferred.
    if not re.search(r'/navi/(?:news|info)/renewinfo/\d+\.html$',url):return []
    head=next((x for tag,x in page.headings if '東京公演' in x and '『' in x and len(x)<160),None) or next((x for x in page.lines if '東京公演' in x and '『' in x and len(x)<160),None)
    if not head:return []
    m=re.search(r'『([^』]+)』',head)
    if not m:return []
    found=[]
    for x in page.lines:
        for k,pat in [('presale',r'(\d{4}年\s*\d{1,2}月\s*\d{1,2}日)(?:\([^)]*\))?\s*「四季の会」会員先行予約開始'),('general',r'(\d{4}年\s*\d{1,2}月\s*\d{1,2}日)(?:\([^)]*\))?\s*一般発売開始')]:
            z=re.search(pat,x)
            if z:
                val=exact_dates(z.group(1))
                if val:found.append(dict(date=val[0],kind=k,time='',label='四季の会先行' if k=='presale' else '一般発売'))
    # Explicit cross-year end date allows inference of start year only when it precedes end.
    for x in page.lines:
        if '受付期間' in x:
            m2=re.search(r'(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?\s*(\d{1,2}:\d{2})\s*[~〜～-]\s*(\d{4})年(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?\s*(\d{1,2}:\d{2})',x)
            if m2:
                mo,da,t,y,mb,db,tb=m2.groups()
                a=tokyo_date(int(y)-(int(mo)>int(mb)),mo,da);b=tokyo_date(y,mb,db)
                if a and b and a<=b:found.extend([dict(date=a,kind='lottery_start',time=t.zfill(5),label='事前抽選'),dict(date=b,kind='lottery_end',time=tb.zfill(5),label='事前抽選')])
        if '当落結果' in x and '発表' in x:
            ds=exact_dates(x)
            if len(ds)==1:found.append(dict(date=ds[0],kind='result',time='',label='抽選結果（公式案内）'))
    # enrich matching known event only; never turn news date into performance date.
    return [{'updateTitle':m.group(1),'sales':found,'sourceId':source['id'],'url':url}] if found else []
def dedup_sales(sales):
    out={}
    for s in sales:
        if s.get('kind') and day(s.get('date')):
            key=(s['kind'],s['date'],s.get('time',''),clean(s.get('label')),s.get('channel',''),s.get('url',''))
            out[key]=s
    return sorted(out.values(),key=lambda s:(s['date'],s.get('time',''),s['kind']))
def match(old,new):
    if new.get('id')==old.get('id'):return True
    # Known single-event detail URL, with identical period: retain seed ID despite title punctuation changes.
    if old.get('url')==new.get('url') and old.get('sourceId')==new.get('sourceId') and old.get('start')==new.get('start') and old.get('end')==new.get('end') and re.search(r'(?:/ticket_tokyo\.html|/news/[^/]+_ticket/?|/(?:opera|ballet|play|dance)/[^/]+/(?:index\.html)?)$',urlparse(new.get('url','')).path):return True
    # Preserve stable IDs for manual seed matches, not fuzzy titles across venues.
    return clean(old.get('title'))==clean(new.get('title')) and clean(old.get('venue'))==clean(new.get('venue')) and old.get('start')==new.get('start') and old.get('end')==new.get('end')
def merge(events,new):
    if 'discovered' in new:
        x=new['discovered'];src=new['source']
        # Match same title AND venue AND overlapping dates, not a general fuzzy title.
        candidates=[e for e in events if canon(e['title'])==canon(x['title']) and canon(e['venue'])==canon(x['venue']) and e['end']>=x['start'] and e['start']<=x['end']]
        # A ticket listing may contain separate show days. Reuse stable public detail ID.
        def stable(u):
            q=urlparse(u);return q.scheme+'://'+q.netloc+re.sub(r'-P[0-9A-Z]+$','',q.path) if src['mode']=='eplus_list' else u
        key=('eplus' if src['mode']=='eplus_list' else src['id'])+'-'+digest(stable(x['url'])+'|'+canon(x['title'])+'|'+canon(x['venue']))
        prev=next((e for e in events if e.get('id')==key),None)
        if prev is None and len(candidates)==1:prev=candidates[0]
        if prev is None:
            prev=event(src,x['title'],x['venue'],x['start'],x['end'],x['url'],id=key,firstSeen=stamp(),note='公演日・販売状況は公開掲載の範囲。期間内の休演日は個別確認。')
            events.append(prev)
        prev['start']=min(prev['start'],x['start']);prev['end']=max(prev['end'],x['end'])
        prev['sales']=dedup_sales(prev.get('sales',[])+x.get('sales',[]))
        lk=lambda a:(a['channel'],a['start'],a['end'])
        old={lk(a):a for a in prev.get('listings',[])}
        old.update({lk(a):a for a in x.get('listings',[])})
        prev['listings']=list(old.values())
        k=lambda r:(r['date'],r.get('time',''),r.get('channel',''))
        merged={k(r):r for r in prev.get('sessions',[])}
        merged.update({k(r):r for r in x.get('sessions',[])})
        prev['sessions']=sorted(merged.values(),key=k)
        return True
    if 'inventory' in new:
        sessions=new['inventory'];eid=new['event_id'];src=new['source']
        prev=next((e for e in events if e.get('id')==eid),None)
        if prev is None:
            if src['mode']!='shiki_inventory':return False
            prev=event(src,src['title'],src['venue'],sessions[0]['date'],sessions[-1]['date'],src['url'],org='劇団四季',id=eid,firstSeen=stamp(),note='公演期間は取得できた日程の範囲。全日程は公式サイトを確認。')
            events.append(prev)
        prev['start']=min(prev['start'],sessions[0]['date']);prev['end']=max(prev['end'],sessions[-1]['date'])
        # Only replace observations from this channel. Never turn missing data into fresh seats.
        old=prev.get('sessions',[])
        key=lambda x:(x['date'],x.get('time',''),x.get('channel',''))
        merged={key(x):x for x in old if x['date']>=NOW().date().isoformat()}
        observed={key(x):x for x in sessions}
        channels={x['channel'] for x in sessions}
        for k,x in list(merged.items()):
            if x.get('channel') in channels and k not in observed:
                merged[k]=x|{'status':'unknown','statusNote':'今回の巡回ではこの回の状況を確認できません'}
        merged.update(observed)
        prev['sessions']=sorted(merged.values(),key=key)
        return True
    if 'updateTitle'in new:
        candidates=[e for e in events if e.get('org')=='劇団四季' and clean(e['title'])==clean(new['updateTitle'])]
        if len(candidates)!=1:return False
        e=candidates[0];e['sales']=dedup_sales(e.get('sales',[])+[s|{'url':new['url']} for s in new['sales']]);return True
    prev=next((x for x in events if match(x,new)),None)
    if prev:
        # Never erase hand-verified offers or dates with an empty extraction.
        p=prev.copy();p.update(new);p['id']=prev['id']
        p['offers']=new.get('offers') or prev.get('offers',[])
        p['sales']=dedup_sales(prev.get('sales',[])+new.get('sales',[]))
        session_key=lambda x:(x['date'],x.get('time',''),x.get('channel',''))
        combined={session_key(x):x for x in prev.get('sessions',[])}
        combined.update({session_key(x):x for x in new.get('sessions',[])})
        p['sessions']=sorted(combined.values(),key=session_key)
        if new.get('price') is None:p['price']=prev.get('price')
        if not new.get('note'):p['note']=prev.get('note','')
        # Old availability must not get a new timestamp simply because metadata was found.
        if new.get('status')=='unknown':p['status']='unknown'
        events[events.index(prev)]=p
    else:events.append(new|{'firstSeen':stamp()})
    return True
def collect_source(src,fetcher,existing):
    if src['mode']=='green_list':
        try:page=Page(fetcher.fetch(src['url']))
        except PermissionError as ex:return [],'blocked',str(ex)
        except Exception as ex:return [],'error',str(ex)[:150]
        urls=[]
        for href,label in page.links:
            u=urljoin(src['url'],href)
            if origin(u)==origin(src['url']) and url_ok(u) and re.fullmatch(r'/events/detail/\d+/',urlparse(u).path) and u not in urls:urls.append(u)
        found=[]
        for u in urls[:8]:
            try:
                html=fetcher.fetch(u);p=Page(html);title=next((t for tag,t in p.headings if tag=='h1'),None)
                period=next((range_match(t) for t in p.lines if range_match(t)),None)
                if not title or not period or period[1]<NOW().date().isoformat():continue
                a,b=period
                sessions=green_sessions(html,a,b,NOW(),u)
                found.append({'discovered':dict(title=title,venue=src['venue'],start=a,end=b,url=u,sessions=sessions),'source':src})
            except Exception:continue
        return found,'ok' if found else 'no_data',f'劇場公式 公演 {len(found)}件（個別上演時刻は表から確認できた範囲）'
    if src.get('enabled') is False:return [],'link','公開データの自動利用許可を確認するまでリンクのみ'
    if src.get('mode') in ('eplus_list','corich_list','pia_list','lawson_list'):
        mode=src['mode'];url=src['url']
        try:html=fetcher.fetch(url)
        except PermissionError as ex:return [],'blocked',str(ex)
        except Exception as ex:return [],'error',str(ex)[:150]
        results=[];errors=0
        if mode in ('eplus_list','corich_list'):
            parser=eplus_list if mode=='eplus_list' else corich_list
            results+=parser(html,url,NOW())
            if mode=='eplus_list' and not results:
                rendered=render_public_schedule(url,fetcher,listing=True)
                if rendered:html=rendered;results+=parser(html,url,NOW())
            # Follow only public pagination links observed in the actual page.
            pages=[]
            for href,label in Page(html).links:
                u=urljoin(url,href)
                if origin(u)!=origin(url) or not url_ok(u):continue
                if mode=='eplus_list' and re.fullmatch(re.escape(urlparse(url).path)+r'/p[2-9][0-9]?',urlparse(u).path) and u not in pages:pages.append(u)
                if mode=='corich_list' and urlparse(u).path=='/stage/search' and re.search(r'(?:[?&])page=\d+',u) and u not in pages:pages.append(u)
            for u in pages[:max(0,src.get('pages',1)-1)]:
                try:
                    raw=fetcher.fetch(u);r=parser(raw,u,NOW())
                    if not r and mode=='eplus_list':
                        rendered=render_public_schedule(u,fetcher,listing=True)
                        if rendered:r=parser(rendered,u,NOW())
                    results+=r
                except Exception:errors+=1
        elif mode=='pia_list':
            pages=src.get('extra_urls',[])[:]
            for href,label in Page(html).links:
                u=urljoin(url,href)
                if origin(u)==origin(url) and url_ok(u) and urlparse(u).path=='/pia/event/event.do' and u not in pages:pages.append(u)
            for u in pages[:12]:
                try:results+=pia_detail(fetcher.fetch(u),u,NOW())
                except Exception:errors+=1
        else:
            results+=lawson_list(html,url,NOW())
            # Only observed pagination of the same search and same origin.
            pages=[]
            for href,label in Page(html).links:
                u=urljoin(url,href)
                if origin(u)==origin(url) and url_ok(u) and urlparse(u).path=='/search/' and re.search(r'(?:[?&])(?:page|p)=\d+',u) and 'pref=13' in u and 'tig=' in u and u not in pages:pages.append(u)
            for u in pages[:4]:
                try:results+=lawson_list(fetcher.fetch(u),u,NOW())
                except Exception:errors+=1
        if results:return [{'discovered':x,'source':src} for x in results],'partial' if errors else 'ok',f'公開公演・受付情報 {len(results)}件'
        return [],'no_data','公開ページから明示情報を抽出できません。既存情報を維持'
    if src.get('mode') in ('shiki_inventory','eplus_inventory'):
        try:
            html=fetcher.fetch(src['url']);page=Page(html)
            # Fixed title-specific public source; do not accept an unrelated show.
            visible=clean(' '.join(page.lines))
            if src['mode']=='shiki_inventory':
                if clean(src['title']) not in visible or '東京' not in visible or '空席' not in visible:
                    return [],'no_data','作品名・東京・残席表示を確認できません'
                sessions=rows_shiki(html,NOW().date(),stamp(),src['url'])
                if not any(x['status']!='unknown' for x in sessions):
                    rendered=render_public_schedule(src['url'],fetcher)
                    if rendered:sessions=rows_shiki(rendered,NOW().date(),stamp(),src['url'])
            else:
                if 'ネバーランド' not in visible:return [],'no_data','作品名を確認できません'
                sessions=rows_eplus(html,NOW(),stamp(),src['url'],src['venue'])
            if not sessions or not any(x['status']!='unknown' for x in sessions):
                return [],'no_data','個別回の明示的な残席・受付情報を確認できません'
            counts={x:sum(s['status']==x for s in sessions) for x in ('available','limited','on_sale','soldout','closed','unknown')}
            return [{'inventory':sessions,'event_id':src['event_id'],'source':src}],'ok',f"個別回 {len(sessions)}件（空席 {counts['available']+counts['limited']}／受付中 {counts['on_sale']}／終了 {counts['soldout']+counts['closed']}／未確認 {counts['unknown']}）"
        except PermissionError as ex:return [],'blocked',str(ex)
        except Exception as ex:return [],'error',str(ex)[:150]
    if src.get('mode')=='link':return [],'link','公式リンクのみ。自動抽出対象外。'
    urls=[src['url']];pages=[];errors=[];results=[]
    try:first=Page(fetcher.fetch(urls[0]));pages.append((urls[0],first))
    except PermissionError as ex:return [],'blocked',str(ex)
    except Exception as ex:return [],'error',str(ex)[:150]
    pat=src.get('detail_pattern')
    if pat:
        discovered=[]
        for href,label in first.links:
            u=urljoin(src['url'],href).split('#')[0]
            if not url_ok(u) or origin(u)!=origin(src['url']) or not re.search(pat,urlparse(u).path):continue
            if src['mode']=='shiki' and '東京公演' not in label:continue
            if u not in urls and u not in discovered:discovered.append(u)
        # prioritize already tracked details where same source/origin/path fits
        for e in existing:
            u=e.get('url','')
            if e.get('sourceId')==src['id'] and url_ok(u) and origin(u)==origin(src['url']) and re.search(pat,urlparse(u).path) and u not in urls and u not in discovered:discovered.append(u)
        for u in src.get('extra_urls',[]):
            if url_ok(u) and origin(u)==origin(src['url']) and re.search(pat,urlparse(u).path) and u not in urls and u not in discovered:discovered.insert(0,u)
        for u in discovered[:5]:
            try:pages.append((u,Page(fetcher.fetch(u))))
            except Exception as ex:errors.append(str(ex)[:70])
    for url,page in pages:
        results += jsonld_events(page,src,url)
        if src['mode']=='takarazuka':results += takarazuka(page,src,url)
        elif src['mode']=='nntt':results += nntt(page,src,url)
        elif src['mode']=='shiki':results += shiki(page,src,url)
        elif src['mode']=='horipro':results += horipro(page,src,url)
        elif src['mode']=='nntt_youth':results += youth(page,src,url)
    if results:return results,'partial' if errors else 'ok',f'{len(results)}件の明示情報を抽出' + (f'、{len(errors)}ページ取得不可' if errors else '')
    return [],'no_data','明示的な機械可読情報なし。既存データを保持し、公式リンクで確認。'
def run(root=ROOT,source_filter=None,phase='all'):
    path=root/'catalog.json';catalog=json.loads(path.read_text());sources=json.loads((root/'sources.json').read_text())
    fetcher=Fetcher();statuses={s['id']:s for s in catalog.get('sources',[])};changes=0
    for src in sources:
        if source_filter and src['id']!=source_filter:continue
        if phase=='inventory' and not (src.get('interval')=='inventory' or src['mode'] in ('shiki_inventory','eplus_inventory')):continue
        found,state,message=collect_source(src,fetcher,catalog['events'])
        accepted=0
        for item in found:
            if 'updateProgram' in item:
                program=next((x for x in catalog.get('programs',[]) if x.get('id')==item['updateProgram']),None)
                if program:
                    program['updated']=item['verified'];accepted+=1
            else:accepted+=merge(catalog['events'],item)
        changes+=accepted
        statuses[src['id']]=dict(id=src['id'],name=src['name'],url=src['url'],mode=src['mode'],state=state,message=message,checked=stamp(),count=accepted)
        print(src['id'],state,message,flush=True)
    catalog['sources']=list(statuses.values());catalog['generatedAt']=stamp();catalog['origin']='自動巡回結果（取得失敗は既存情報保持）'
    # Archive past events after 90 days, retaining a useful recently ended history.
    cut=(NOW().date()-dt.timedelta(days=90)).isoformat()
    catalog['events']=[e for e in catalog['events'] if e['end']>=cut]
    for e in catalog['events']:e['sessions']=[s for s in e.get('sessions',[]) if s['date']>=NOW().date().isoformat()]
    target_path=root/'theater_targets.json'
    if target_path.exists():
        try:
            target=json.loads(target_path.read_text())['groups']
            names=[n for g in target.values() for n in g]
            current={canon(e['venue']) for e in catalog['events'] if e['end']>=NOW().date().isoformat()}
            catalog['coverage']={'targetCount':len(names),'matchedCount':sum(canon(n) in current for n in names),'currentVenues':len(current),'note':'候補名の完全一致。別名は未集計。公演のない劇場は未収録。'}
            print('Coverage',catalog['coverage'])
        except Exception:pass
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n');tmp.replace(path)
    print(f'Accepted {changes}, catalog {len(catalog["events"])}')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source');p.add_argument('--phase',choices=['all','inventory'],default='all');p.add_argument('--root',type=Path,default=ROOT);a=p.parse_args();run(a.root,a.source,a.phase)
