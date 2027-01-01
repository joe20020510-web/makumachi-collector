import unittest
from unittest.mock import patch
import datetime as dt
from collector import Page, jsonld_events, takarazuka, shiki, merge, JST, range_match, collect_source
from pathlib import Path
import json
SRC={'id':'test','name':'テスト劇場','genre':'演劇','venue':'テスト劇場'}
NOW=dt.datetime(2027,1,1,10,0,tzinfo=JST)
class Tests(unittest.TestCase):
    def setUp(self):
        self.patch=patch('collector.NOW',lambda:NOW);self.patch.start()
    def tearDown(self):self.patch.stop()
    def test_structured_inventory(self):
        e={'@type':'TheaterEvent','name':'テスト','startDate':'2027-01-05T14:00:00+09:00','location':{'name':'テスト劇場','address':{'addressRegion':'東京都'}},'offers':{'@type':'Offer','availability':'https://schema.org/InStock','priceCurrency':'JPY','price':'3000'}}
        html='<script type="application/ld+json">'+json.dumps(e)+'</script>'
        row=jsonld_events(Page(html),SRC,'https://example.org/')[0]
        self.assertEqual(row['status'],'available');self.assertEqual(row['price'],3000)
        e['endDate']='2027-02-01';html='<script type="application/ld+json">'+json.dumps(e)+'</script>'
        self.assertEqual(jsonld_events(Page(html),SRC,'https://example.org/')[0]['status'],'unknown')
        e['location']['address']['addressRegion']='大阪府';e['location']['name']='大阪';html='<script type="application/ld+json">'+json.dumps(e)+'</script>'
        self.assertFalse(jsonld_events(Page(html),SRC,'https://example.org/'))
    def test_takarazuka(self):
        html='<h4>東京宝塚劇場公演</h4><p>『架空公演』</p><p>公演期間：2027年2月13日（土） - 3月28日（日）</p><h3>宝塚友の会</h3><p>■「第1抽選方式」</p><p>申込期間：12月5日（土）10:00〜12月6日（日）23:00</p><p>結果照会：12月9日（水）10:00〜</p><h3>一般前売 ※1月17日（日）前売開始</h3>'
        row=takarazuka(Page(html),SRC,'https://example.org/ticket_tokyo.html')[0]
        self.assertEqual(row['start'],'2027-02-13')
        self.assertEqual(row['sales'][0]['date'],'2026-12-05');self.assertEqual(row['sales'][-1]['date'],'2027-01-17')
    def test_shiki(self):
        html='<h1>『架空』東京公演のお知らせ</h1><p>2027年1月24日（日）「四季の会」会員先行予約開始／2027年1月31日（日）一般発売開始</p>'
        arr=shiki(Page(html),SRC,'https://example.org/navi/news/renewinfo/123.html')
        self.assertEqual(len(arr[0]['sales']),2)
    def test_merge(self):
        old={'id':'seed','title':'a','venue':'v','start':'2027-01-01','end':'2027-01-01','offers':[{'label':'U25'}],'sales':[],'status':'available','price':100}
        rows=[old];new=old | {'id':'new','offers':[],'status':'unknown','price':None}
        self.assertTrue(merge(rows,new));self.assertEqual(rows[0]['id'],'seed');self.assertEqual(rows[0]['offers'][0]['label'],'U25');self.assertEqual(rows[0]['status'],'unknown')
    def test_failure(self):
        class F:
            def fetch(self,url):raise PermissionError('robots')
        self.assertEqual(collect_source(SRC|{'url':'https://example.org','mode':'structured'},F(),[])[1],'blocked')
if __name__=='__main__':unittest.main()
