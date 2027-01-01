"""Conservative parsing of public performance schedules. No booking APIs."""
import datetime as dt
import re
import unicodedata
from html.parser import HTMLParser

def norm(s): return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', s)).strip()
def compact(s): return re.sub(r'\s+', '', norm(s))
class Tables(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.tables=[]; self.stack=[]; self.skip=0
        self.feed(html)
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag in ('script','style'): self.skip+=1
        if self.skip:return
        if tag=='table':self.stack.append({'rows':[],'row':None,'cell':None})
        if not self.stack:return
        t=self.stack[-1]
        if tag=='tr':t['row']=[]
        if tag in ('th','td') and t['row'] is not None:t['cell']=[]
        if t['cell'] is not None:
            if tag=='br':t['cell'].append(' ')
            for k in ('alt','aria-label'):
                if a.get(k):t['cell'].append(' '+a[k]+' ')
    def handle_startendtag(self,tag,attrs):self.handle_starttag(tag,attrs)
    def handle_endtag(self, tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1);return
        if self.skip or not self.stack:return
        t=self.stack[-1]
        if tag in ('td','th') and t['cell'] is not None and t['row'] is not None:
            t['row'].append(norm(''.join(t['cell'])));t['cell']=None
        if tag=='tr' and t['row'] is not None:
            t['rows'].append(t['row']);t['row']=None;t['cell']=None
        if tag=='table':self.tables.append(self.stack.pop()['rows'])
    def handle_data(self,data):
        if self.stack and not self.skip and self.stack[-1]['cell'] is not None:self.stack[-1]['cell'].append(data)
TIME=r'(?:[01]?\d|2[0-3]):[0-5]\d'
def rows_shiki(html, today, updated, url):
    out={}; year=month=None
    for rows in Tables(html).tables:
        # Only accept identifiable monthly day / matinee / evening tables.
        if not any(len(r)==3 and compact(r[1])=='昼' and compact(r[2])=='夜' for r in rows):continue
        ym=None
        for i,row in enumerate(rows):
            if not row:continue
            h=compact(row[0])
            m=re.fullmatch(r'(?:(\d{4})年)?(\d{1,2})月',h)
            if m and all(not x for x in row[1:]) and (m[1] or (i+1<len(rows) and len(rows[i+1])==3 and compact(rows[i+1][1])=='昼' and compact(rows[i+1][2])=='夜')):
                newmonth=int(m[2])
                if not 1<=newmonth<=12:continue
                if m[1]:year=int(m[1])
                elif year is None or month is None or newmonth!=month%12+1:year=None
                elif month==12:year+=1
                month=newmonth;ym=(year,month) if year else None
                continue
            if not ym or len(row)!=3:continue
            d=re.fullmatch(r'(\d{1,2})日?\(?([月火水木金土日])\)?',h)
            if not d:continue
            try:date=dt.date(*ym,int(d[1]))
            except ValueError:continue
            if '月火水木金土日'[date.weekday()]!=d[2] or not today<=date<=today+dt.timedelta(days=30):continue
            for cell in row[1:]:
                x=compact(cell); times=re.findall(TIME,x)
                if len(times)!=1:continue
                time=times[0].zfill(5)
                marks=[]
                for token, status in [('◎','available'),('○','available'),('〇','available'),('△','available'),('▽','limited'),('×','soldout')]:
                    if token in x:marks.append(status)
                for token,status in [('十分な余裕あり','available'),('余裕あり','available'),('空席あり','available'),('残りわずか','limited')]:
                    if token in x:marks.append(status)
                if '車いす' in x or '車椅子' in x or '※' in x or '●' in x or '貸切' in x:st='unknown'
                elif len(set(marks))==1:st=marks[0]
                elif not marks and '売り切れ' in x:st='soldout'
                else:st='unknown'
                obj=dict(date=date.isoformat(),time=time,status=st,updated=updated,url=url,channel='劇団四季 公式',statusNote='公式の公演回別残席表示' if st!='unknown' else '公式表示から一般席の残席を判定できません')
                k=(obj['date'],time)
                old=out.get(k)
                # A duplicated times-only calendar is not evidence against the actual inventory table.
                if old is None or old['status']=='unknown':out[k]=obj
                elif st!='unknown' and old['status']!=st:out[k]=obj|{'status':'unknown','statusNote':'公式表示が一致しません'}
    return sorted(out.values(),key=lambda x:(x['date'],x['time']))

# Eplus performance headings are scoped to one date/time and venue. Only general first-come sales.
class Headings(HTMLParser):
    def __init__(self,html):
        super().__init__(convert_charrefs=True);self.lines=[];self.buf=[];self.kind='';self.skip=0;self.feed(html);self.flush()
    def flush(self):
        t=norm(''.join(self.buf));self.buf=[]
        if t:self.lines.append((self.kind,t))
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
        if self.skip:return
        if tag in ('h1','h2','h3','h4','h5','p','div','li','dl','dt','dd','br','section','article'):
            self.flush()
            if tag in ('h1','h2','h3','h4','h5'):self.kind=tag
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag in ('h1','h2','h3','h4','h5','p','div','li','dl','dt','dd','section','article'):
            self.flush()
            if tag.startswith('h'):self.kind=''
    def handle_data(self,data):
        if not self.skip:self.buf.append(data)
def rows_eplus(html, now, updated, url, venue):
    lines=Headings(html).lines; out={}; session=None; general=False; period=False
    datepat=r'(\d{4})[/.年](\d{1,2})[/.月](\d{1,2})日?'
    for tag,t in lines:
        x=compact(t)
        if tag in ('h1','h2','h3'):
            session=None;general=False;period=False
            m=re.search(datepat,x)
            # Require the opening time and the venue in the same heading.
            times=re.findall(r'開演[：:]('+TIME+r')',x)
            if m and len(times)==1 and compact(venue) in x:
                try:d=dt.date(*map(int,m.groups()))
                except ValueError:continue
                if now.date()<=d<=now.date()+dt.timedelta(days=30):session=(d.isoformat(),times[0].zfill(5))
        if tag=='h4':
            general=x=='先着一般発売';period=False
        if not session or not general:continue
        if x.startswith('受付期間:'):
            p=re.findall(datepat+r'(?:\([^)]*\))?('+TIME+r')',x)
            if len(p)==2:
                try:
                    a,b=[dt.datetime(*map(int,z[:3]),*map(int,z[3].split(':')),tzinfo=now.tzinfo) for z in p]
                    period=a<=now<=b
                except ValueError:period=False
            continue
        if period and x in ('受付中','予定枚数終了','受付終了'):
            status={'受付中':'on_sale','予定枚数終了':'soldout','受付終了':'closed'}[x]
            out[session]=dict(date=session[0],time=session[1],status=status,updated=updated,url=url,channel='イープラス 一般発売',statusNote='販売窓口の受付状況（劇場全体の残席ではありません）')
            general=False
    return sorted(out.values(),key=lambda s:(s['date'],s['time']))
